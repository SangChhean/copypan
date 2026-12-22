# -*- coding: utf-8 -*-
"""九步编排：串联步骤；子问题并行（在 step6）；整请求总超时；async generator 产出事件。

事件：step / plan / token / direct / done / error（错误字段统一叫 message）。
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any, AsyncIterator, Optional

from pipeline import (
    step01_entry,
    step02_rewrite,
    step03_plan,
    step04_layer1,
    step05_layers,
    step06_retrieve,
    step07_judge,
    step08_answer,
    step09_record,
)
from pipeline.context import RequestContext, step_event, timed
from pipeline.schemas import TARGETED_TYPES, Answer

logger = logging.getLogger("qa4.pipeline")


def _collection_data_payload(coll: Any, *, topics: Optional[list[str]] = None) -> dict[str, Any]:
    """结构化汇集清单事件载荷。"""
    tip = str(getattr(coll, "tip", "") or "").strip()
    topic = str(getattr(coll, "topic", "") or "")
    tlist = [str(t).strip() for t in (topics or []) if str(t).strip()]
    if not tlist and topic:
        # 兼容规则单主题 / 已拼好的 A」「B
        tlist = [p for p in topic.split("」「") if p]
    return {
        "topic": topic,
        "topics": tlist,
        "total": int(getattr(coll, "total", 0) or 0),
        "need_topic": bool(getattr(coll, "need_topic", False)),
        "tip": tip,
        "groups": [
            {
                "group": g.group,
                "label": g.label,
                "count": g.count,
                "items": [
                    {
                        "id": it.id,
                        "kind": it.kind,
                        "book_title": it.book_title,
                        "message_title": it.message_title,
                        "message_number": it.message_number,
                    }
                    for it in g.items
                ],
            }
            for g in (getattr(coll, "groups", None) or [])
        ],
    }


def _done_payload(ctx: RequestContext) -> dict[str, Any]:
    from core.pricing import estimate_total_cost_usd

    ans = ctx.answer
    not_found = bool(ctx.not_found or ans.not_found)
    awaiting = bool(ctx.awaiting_choice or ans.awaiting_choice)
    # 提示型：规则早退文案 / 未找到 / 多选 — 前端据此隐藏三语与朗读
    tip_only = bool(ctx.rule_early_done or not_found or awaiting or getattr(ctx, "tip_only", False))
    payload = {
        "event": "done",
        "answer": ans.text,
        "citations": [c.model_dump() for c in ans.citations],
        "quote_checks": [c.model_dump() for c in ans.quote_checks],
        "cache_hit": ctx.cache_hit,
        "degraded": bool(ctx.degraded or ans.degraded),
        "degraded_reasons": list(ctx.degraded_reasons),
        "not_found": not_found,
        "tip_only": tip_only,
        "elapsed_ms": ctx.elapsed_ms(),
        "cost": estimate_total_cost_usd(ctx.tokens, ctx.models),
        "request_id": ctx.request_id,
        "main_type": ctx.plan.main_type if ctx.plan else "",
        "premise_note": ans.premise_note,
        "awaiting_choice": awaiting,
        "lyrics_status": ctx.lyrics_status or ans.lyrics_status,
        "plan_source": (ctx.plan.source if ctx.plan else None),
        "choose_candidates": list(ans.choose_candidates or []),
        "rule_hits": list(ctx.rule_hits or []),
        "mode": ctx.mode,
        "mcp": (
            {
                **((ctx.steps.get("step3") or {}).get("mcp") or {}),
                "general": (ctx.steps.get("step6") or {}).get("mcp_general"),
            }
            if ctx.mode == "mcp"
            else None
        ),
    }
    try:
        from core.debug_trace import print_request_trace

        print_request_trace(ctx, payload)
    except Exception:
        pass
    return payload


def _chunk_direct(blocks: list[dict[str, Any]], size: int) -> list[dict[str, Any]]:
    """按顺序分块：每块一个 block；超长 block 再按字数切。

    生命读经/节期 HTML（含 html 字段）：一篇一块，不按字数切，不推 segments。
    若有 html_zh / html_zh_tw / html_en，一并放入事件（前端语言切换直用）。
    """
    out: list[dict[str, Any]] = []
    for i, b in enumerate(blocks):
        html = b.get("html") or b.get("html_zh")
        if html:
            skip_keys = {"text", "html", "html_zh", "html_zh_tw", "html_en", "segments"}
            meta = {k: v for k, v in b.items() if k not in skip_keys}
            meta["content_type"] = "html"
            ev: dict[str, Any] = {
                "index": i,
                "text": "",
                "html": str(html),
                "meta": meta,
                "part": 0,
                "parts": 1,
            }
            if b.get("html_zh") is not None:
                ev["html_zh"] = str(b.get("html_zh") or "")
            if b.get("html_zh_tw") is not None:
                ev["html_zh_tw"] = str(b.get("html_zh_tw") or "")
            if b.get("html_en") is not None:
                ev["html_en"] = str(b.get("html_en") or "")
            out.append(ev)
            continue
        text = str(b.get("text") or "")
        meta = {k: v for k, v in b.items() if k != "text"}
        if size <= 0 or len(text) <= size:
            out.append({"index": i, "text": text, "meta": meta, "part": 0, "parts": 1})
            continue
        parts = [text[j : j + size] for j in range(0, len(text), size)]
        for p, chunk in enumerate(parts):
            out.append({"index": i, "text": chunk, "meta": meta, "part": p, "parts": len(parts)})
    return out


async def run_pipeline(
    deps: Any,
    *,
    question: str,
    history: Optional[list[dict[str, Any]]] = None,
    request_id: Optional[str] = None,
    mode: Optional[str] = None,
    no_cache: bool = False,
) -> AsyncIterator[dict[str, Any]]:
    """产出事件流。调用方已完成鉴权/限额/限流/注入过滤。

    mode：rules（规则识别，无 MCP）| mcp（大模型经 MCP 调工具）；缺省取 pipeline.json qa_mode。
    no_cache：不读入口缓存（对比测试用，保证每次都真跑）。
    """
    cfg = deps.cfg
    total_timeout = float(cfg.get("request_timeout_s", 180))
    step_to = cfg.get("step_timeouts_s") or {}
    ctx = RequestContext(
        request_id=request_id or uuid.uuid4().hex,
        question_orig=question,
        history=list(history or []),
    )
    _mode = str(mode or cfg.get("qa_mode") or "rules").strip().lower()
    ctx.mode = _mode if _mode in ("rules", "mcp") else "rules"
    t_deadline = time.perf_counter() + total_timeout
    _end_trace = lambda: None
    try:
        from core.debug_trace import begin_request, end_request as _end_trace_fn

        begin_request()
        _end_trace = _end_trace_fn
    except Exception:
        pass

    async def _budget(step: int) -> float:
        remain = max(0.1, t_deadline - time.perf_counter())
        named = float(step_to.get(f"step{step}", remain))
        return min(remain, named)

    try:
        # ---- 1 入口缓存 ----
        yield step_event(1, "开始")
        # MCP 模式用带模式的缓存键（见 pipeline/cache.py），不会读到九步流程的答案
        hit = None if no_cache else step01_entry.cache_lookup(ctx, deps)
        # 汇集/进展须发结构化事件；旧缓存一律忽略
        if hit:
            ignore = False
            if hit.get("plan"):
                try:
                    from pipeline.schemas import Plan as _Plan

                    _p = _Plan.model_validate(hit["plan"])
                    src = getattr(_p, "source", None)
                    main = getattr(_p, "main_type", None)
                    if src in {"collection_rule", "advance_rule"} or main in {
                        "汇集",
                        "发展",
                    }:
                        ignore = True
                except Exception:
                    pass
            if not ignore:
                try:
                    from collection.parse import match_collection_question

                    if match_collection_question(ctx.question_orig):
                        ignore = True
                except Exception:
                    pass
            if not ignore:
                try:
                    from advance.parse import match_advance_question
                    from advance.query import resolve_advance

                    _at = match_advance_question(ctx.question_orig)
                    if _at and resolve_advance(ctx.question_orig, _at).hits:
                        ignore = True
                except Exception:
                    pass
            if ignore:
                hit = None
        ctx.record(1, cache_lookup=bool(hit), history=bool(ctx.history))
        if hit:
            ctx.cache_hit = True
            ctx.answer = Answer.model_validate(hit.get("answer") or hit)
            if hit.get("plan"):
                from pipeline.schemas import Plan

                try:
                    ctx.plan = Plan.model_validate(hit["plan"])
                except Exception:
                    pass
            yield step_event(1, "完成", cache_hit=True)
            yield _done_payload(ctx)
            await asyncio.to_thread(step09_record.write_trace, ctx, deps)
            yield step_event(9, "完成")
            return
        yield step_event(1, "完成", cache_hit=False)

        # ---- 规则短路：原问已命中规则则跳过 step2/step3 一切模型（含有历史时）----
        unified = ctx.mode == "mcp" and bool(cfg.get("mcp_unified", True)) and bool(cfg.get("mcp_general_enabled", True))
        if unified:
            # MCP 合并模式：前台判断与查资料一次完成（定向工具和查资料工具一起交给大模型），见下面 mcp_general
            yield step_event(3, "开始")
            rule_plan = None
        elif ctx.mode == "mcp":
            # MCP 模式：大模型经 MCP 调第一类工具；选一般问答 / 出错 → None，照常走 2/3 步
            yield step_event(3, "开始")
            try:
                from pipeline import mcp_router

                rule_plan = await timed(ctx, 3, mcp_router.route(ctx, deps), await _budget(3))
            except Exception as e:
                logger.warning("mcp route failed: %s", type(e).__name__)
                ctx.degrade(f"mcp:{type(e).__name__}")
                rule_plan = None
        else:
            # 规则查表为同步计算：放后台线程，不卡住同时进行的其他请求
            rule_plan = await asyncio.to_thread(step03_plan.try_rule_short_circuit, ctx, deps)
        if rule_plan is None and ctx.mode == "mcp" and cfg.get("mcp_general_enabled", True):
            # ---- MCP 一般问答：大模型自己查资料（工具）→ 写回答（引文由程序落实）----
            from pipeline import mcp_general

            ctx.record(2, skipped=True, reason="mcp_general")
            if not unified:
                yield step_event(3, "完成")
            stream_ok = True
            async for ev in mcp_general.run(ctx, deps, unified=unified):
                if ev.get("event") == "error":
                    stream_ok = False
                yield ev
            tgt = getattr(ctx, "mcp_targeted", None)
            if tgt:
                # 合并模式下大模型选了定向工具：照第一类直出（与原前台判断同一套后续代码）
                from pipeline import step03_plan as _s3
                from pipeline.mcp_router import _outcome_from_dict

                ctx.record(3, mcp={"calls": [{"round": 1, "tool": tgt["tool"], "args": tgt["args"], "status": tgt["status"],
                                              "canonical": tgt["payload"].get("canonical"), "summary": tgt["payload"].get("summary")}],
                                   "decision": tgt["tool"], "status": tgt["status"], "unified": True})
                rule_plan = _s3.commit_rule_outcome(ctx, deps, _outcome_from_dict(tgt["payload"]["outcome"]))
            else:
                ctx.mcp_general_done = True
        if rule_plan is None and ctx.mode == "mcp" and cfg.get("mcp_general_enabled", True) and getattr(ctx, "mcp_general_done", False):
            if ctx.plan is None:
                from pipeline.schemas import Plan as _Plan

                ctx.plan = _Plan(main_type="默认", source="mcp_general")
            yield step_event(9, "开始")
            payload = {
                "answer": ctx.answer.model_dump(),
                "plan": ctx.plan.model_dump() if ctx.plan else None,
                "citations": [c.model_dump() for c in ctx.answer.citations],
            }
            # MCP 一般问答写缓存：键带模式与 MCP 提示词版本；有对话历史（追问）不写
            cached = False
            if not ctx.history and step09_record.should_cache(ctx):
                try:
                    deps.cache.save(
                        ctx.question_orig, ctx.plan.main_type, [], payload,
                        not_found=bool(ctx.not_found or ctx.answer.not_found), targeted=False, mode="mcp",
                    )
                    cached = True
                except Exception as e:
                    ctx.degrade(f"step9_cache:{type(e).__name__}")
            ctx.record(9, cached=cached)
            await asyncio.to_thread(step09_record.write_trace, ctx, deps)
            yield step_event(9, "完成")
            yield _done_payload(ctx)
            return
        if rule_plan is not None:
            ctx.plan = rule_plan
            ctx.record(2, skipped=True, reason="rule_short_circuit")
            yield step_event(2, "跳过")
            yield step_event(3, "完成" if not ctx.plan.degraded else "降级")
            yield {
                "event": "plan",
                "main_type": ctx.plan.main_type,
                "complex": ctx.plan.complex,
                "subquestions": [sq.model_dump() for sq in ctx.plan.subquestions],
                "understanding": ctx.plan.understanding,
                "sensitive": ctx.plan.sensitive,
                "restrictions": [r.model_dump() for r in ctx.plan.restrictions],
                "locator": ctx.plan.locator.model_dump() if ctx.plan.locator else None,
                "source": ctx.plan.source,
                "rule_hits": list(ctx.rule_hits or []),
                "lyrics_status": ctx.lyrics_status,
            }
        else:
            # ---- 2 追问改写 ----
            if ctx.history:
                yield step_event(2, "开始")
                ctx.question = await timed(ctx, 2, step02_rewrite.run(ctx, deps), await _budget(2))
                yield step_event(2, "完成")
                hit2 = deps.cache.lookup(ctx.question)
                if hit2:
                    ctx.cache_hit = True
                    ctx.answer = Answer.model_validate(hit2.get("answer") or hit2)
                    yield _done_payload(ctx)
                    await asyncio.to_thread(step09_record.write_trace, ctx, deps)
                    yield step_event(9, "完成")
                    return
            else:
                ctx.question = ctx.question_orig
                ctx.record(2, skipped=True)

            # ---- 3 计划（含规则前置）----
            yield step_event(3, "开始")
            ctx.plan = await timed(ctx, 3, step03_plan.run(ctx, deps), await _budget(3))
            yield step_event(3, "完成" if not ctx.plan.degraded else "降级")
            yield {
                "event": "plan",
                "main_type": ctx.plan.main_type,
                "complex": ctx.plan.complex,
                "subquestions": [sq.model_dump() for sq in ctx.plan.subquestions],
                "understanding": ctx.plan.understanding,
                "sensitive": ctx.plan.sensitive,
                "restrictions": [r.model_dump() for r in ctx.plan.restrictions],
                "locator": ctx.plan.locator.model_dump() if ctx.plan.locator else None,
                "source": ctx.plan.source,
                "rule_hits": list(ctx.rule_hits or []),
                "lyrics_status": ctx.lyrics_status,
            }

        # 歌词 too_*/多选：本轮结束，不进 4–8
        if ctx.rule_early_done:
            ctx.record(4, skipped=True, reason="rule_early")
            ctx.record(5, skipped=True, reason="rule_early")
            ctx.record(6, skipped=True, reason="rule_early", lyrics_status=ctx.lyrics_status, plan_source=ctx.plan.source)
            ctx.record(7, skipped=True, reason="rule_early")
            ctx.record(8, skipped=True, reason="rule_early")
            if ctx.awaiting_choice:
                slim = []
                for c in ctx.answer.choose_candidates or []:
                    slim.append(
                        {
                            "series": c.get("series"),
                            "series_zh": c.get("series_zh"),
                            "hymn_number": c.get("hymn_number"),
                            "name": c.get("name"),
                            "unit_label": c.get("unit_label"),
                            "snippet": c.get("snippet"),
                            "snippet_len": c.get("snippet_len", len(str(c.get("snippet") or ""))),
                            "match_type": c.get("match_type"),
                        }
                    )
                yield {"event": "choose", "candidates": slim, "answer": ctx.answer.text}
            yield step_event(9, "开始")
            # 歌词早退一律不缓存
            ctx.record(9, cached=False, lyrics_early=True)
            await asyncio.to_thread(step09_record.write_trace, ctx, deps)
            yield step_event(9, "完成")
            yield _done_payload(ctx)
            return

        from pipeline import verse_list as _verse_list

        # ---- 经节清单：问「与某主题有关联的经节」→ 列恢复本经文 + 1~2 句注解/职事说明，不调模型写文章 ----
        if _verse_list.wants_verse_list(ctx, deps.cfg or {}):
            yield step_event(4, "开始")
            ctx.layers = await timed(ctx, 4, step04_layer1.run(ctx, deps), await _budget(4))
            yield step_event(4, "完成")
            ctx.record(5, skipped=True, reason="verse_list")
            yield step_event(6, "开始")
            await timed(ctx, 6, _verse_list.run(ctx, deps), await _budget(6))
            yield step_event(6, "完成")
            ctx.record(7, skipped=True, reason="verse_list")
            yield step_event(8, "开始")
            ctx.record(8, skipped=True, reason="verse_list", skip_llm=True)
            yield step_event(8, "完成")
        # ---- 汇集（规则短路）：只出结构化列表，不调模型、不连 ES ----
        elif (ctx.plan.source or "") == "collection_rule":
            ctx.record(4, skipped=True, reason="collection_rule")
            ctx.record(5, skipped=True, reason="collection_rule")
            yield step_event(6, "开始")
            topic = ""
            if ctx.plan.locator and getattr(ctx.plan.locator, "collection_topic", None):
                topic = str(ctx.plan.locator.collection_topic or "").strip()
            try:
                from collection.query import query_collection

                coll = query_collection(topic)
                tip = str(getattr(coll, "tip", "") or "").strip()
                yield {
                    "event": "collection_data",
                    "data": _collection_data_payload(
                        coll, topics=[topic] if topic else []
                    ),
                }
                if tip:
                    ctx.answer = Answer(text=tip, premise_note=ctx.plan.understanding)
                ctx.record(
                    6,
                    collection=True,
                    topic=topic,
                    total=coll.total,
                    need_topic=bool(getattr(coll, "need_topic", False)),
                    groups={g.group: g.count for g in coll.groups},
                )
            except Exception as e:
                tip = f"汇集篇目不可用（{type(e).__name__}）"
                ctx.answer = Answer(text=tip, premise_note=ctx.plan.understanding)
                ctx.not_found = True
                ctx.record(6, collection=True, error=type(e).__name__)
                yield {
                    "event": "collection_data",
                    "data": {
                        "topic": topic,
                        "topics": [topic] if topic else [],
                        "total": 0,
                        "groups": [],
                        "tip": tip,
                        "need_topic": False,
                        "error": tip,
                    },
                }
            yield step_event(6, "完成")
            ctx.record(7, skipped=True, reason="collection_rule")
            yield step_event(8, "开始")
            if not (ctx.answer and str(ctx.answer.text or "").strip()):
                ctx.answer = Answer(text="", premise_note=ctx.plan.understanding)
            ctx.record(8, skipped=True, reason="collection_rule", skip_llm=True, collection=True)
            yield step_event(8, "完成")
        # ---- 汇集（模型分类）：第1层取词作主题 → 同清单路径，不再推荐词/检索/把关/回答 ----
        elif (ctx.plan.main_type or "") == "汇集":
            yield step_event(4, "开始")
            ctx.layers = await timed(ctx, 4, step04_layer1.run(ctx, deps), await _budget(4))
            yield step_event(4, "完成")

            from collection.parse import filter_collection_topics, format_collection_topic_field
            from collection.query import query_collection_topics
            from pipeline.schemas import Locator

            layer_words: list[str] = []
            for layer in ctx.layers or []:
                layer_words.extend(list(getattr(layer, "layer1", None) or []))
            topics = filter_collection_topics(layer_words)
            topic_field = format_collection_topic_field(topics)
            if topics:
                ctx.plan.understanding = f"模型识别汇集主题：{'、'.join(topics)}"
            else:
                ctx.plan.understanding = "模型识别汇集，但未能抽出主题"
            ctx.plan.locator = Locator(collection_topic=topic_field)

            ctx.record(5, skipped=True, reason="collection_model")
            yield step_event(6, "开始")
            try:
                coll = query_collection_topics(topics)
                tip = str(getattr(coll, "tip", "") or "").strip()
                yield {
                    "event": "collection_data",
                    "data": _collection_data_payload(coll, topics=topics),
                }
                if tip:
                    ctx.answer = Answer(text=tip, premise_note=ctx.plan.understanding)
                ctx.record(
                    6,
                    collection=True,
                    collection_via="model",
                    topics=topics,
                    topic=topic_field,
                    total=coll.total,
                    need_topic=bool(getattr(coll, "need_topic", False)),
                    groups={g.group: g.count for g in coll.groups},
                )
            except Exception as e:
                tip = f"汇集篇目不可用（{type(e).__name__}）"
                ctx.answer = Answer(text=tip, premise_note=ctx.plan.understanding)
                ctx.not_found = True
                ctx.record(6, collection=True, collection_via="model", error=type(e).__name__)
                yield {
                    "event": "collection_data",
                    "data": {
                        "topic": topic_field,
                        "topics": topics,
                        "total": 0,
                        "groups": [],
                        "tip": tip,
                        "need_topic": False,
                        "error": tip,
                    },
                }
            yield step_event(6, "完成")
            ctx.record(7, skipped=True, reason="collection_model")
            yield step_event(8, "开始")
            if not (ctx.answer and str(ctx.answer.text or "").strip()):
                ctx.answer = Answer(text="", premise_note=ctx.plan.understanding)
            ctx.record(
                8,
                skipped=True,
                reason="collection_model",
                skip_llm=True,
                collection=True,
            )
            yield step_event(8, "完成")
        # ---- 进展（规则短路）：SSE 下发全文（对齐注解 direct 做法，无需再点开）----
        elif (ctx.plan.source or "") == "advance_rule":
            ctx.record(4, skipped=True, reason="advance_rule")
            ctx.record(5, skipped=True, reason="advance_rule")
            yield step_event(6, "开始")
            topic = ""
            if ctx.plan.locator and getattr(ctx.plan.locator, "advance_topic", None):
                topic = str(ctx.plan.locator.advance_topic or "").strip()
            try:
                from advance.parse import match_advance_question
                from advance.query import enrich_hit_bodies, resolve_advance

                q = ctx.question_orig or ""
                t = match_advance_question(q) or topic
                adv = resolve_advance(q, t)
                payload = adv.as_event_payload(include_body=False)
                payload["items"] = enrich_hit_bodies(adv.hits)
                payload["total"] = len(payload["items"])
                yield {"event": "advance_data", "data": payload}
                tip = str(payload.get("tip") or "").strip()
                if tip:
                    ctx.answer = Answer(text=tip, premise_note=ctx.plan.understanding)
                ctx.record(
                    6,
                    advance=True,
                    topic=adv.topic or topic,
                    total=len(adv.hits),
                    mode=adv.mode,
                    match_path=adv.match_path,
                    titles=[h.title for h in adv.hits],
                )
            except Exception as e:
                tip = f"进展篇目不可用（{type(e).__name__}）"
                ctx.answer = Answer(text=tip, premise_note=ctx.plan.understanding)
                ctx.not_found = True
                ctx.record(6, advance=True, error=type(e).__name__)
                yield {
                    "event": "advance_data",
                    "data": {
                        "topic": topic,
                        "tip": tip,
                        "mode": "none",
                        "match_path": "",
                        "total": 0,
                        "items": [],
                        "error": tip,
                    },
                }
            yield step_event(6, "完成")
            ctx.record(7, skipped=True, reason="advance_rule")
            yield step_event(8, "开始")
            if not (ctx.answer and str(ctx.answer.text or "").strip()):
                ctx.answer = Answer(text="", premise_note=ctx.plan.understanding)
            ctx.record(
                8, skipped=True, reason="advance_rule", skip_llm=True, advance=True
            )
            yield step_event(8, "完成")
        elif ctx.plan.main_type in TARGETED_TYPES:
            # 跳过 4、5、7
            ctx.record(4, skipped=True)
            ctx.record(5, skipped=True)
            yield step_event(6, "开始")
            ctx.targeted = await timed(ctx, 6, step06_retrieve.run_targeted(ctx, deps), await _budget(6))
            yield step_event(6, "完成", targeted_status=(ctx.targeted or {}).get("status"))
            # 经文 / 注解 / 诗歌：增发结构化展示事件；有载荷则不再推 plain direct
            structured = None
            if ctx.plan.main_type == "注解" and getattr(
                ctx.plan.locator, "note_topic", None
            ):
                # 话题注解：exact → feast 风格 direct HTML；near/none → tip_only 文案
                tmeta = (ctx.targeted or {}).get("meta") or {}
                match_mode = str(tmeta.get("match_mode") or "")
                blocks = list((ctx.targeted or {}).get("blocks") or [])
                if match_mode == "exact" and blocks:
                    for ch in _chunk_direct(
                        blocks, int(cfg.get("direct_chunk_chars", 800))
                    ):
                        yield {"event": "direct", **ch}
                    structured = {"topic_notes": True, "match_mode": "exact"}
                elif match_mode == "near" or tmeta.get("tip_only"):
                    tip = str(tmeta.get("tip") or "").strip()
                    if tip:
                        ctx.answer = Answer(text=tip, premise_note=ctx.plan.understanding)
                    ctx.tip_only = True
                    structured = {"topic_notes": True, "match_mode": match_mode or "near"}
            elif ctx.plan.main_type in {"经文", "注解"}:
                try:
                    from scripture.normalize import parse_refs
                    from scripture.verse_payload import build_verse_data

                    loc = ctx.plan.locator
                    refs = parse_refs(
                        (loc.scripture if loc else None) or "",
                        bible=getattr(deps, "bible", None),
                        validate=getattr(deps, "bible", None) is not None,
                    )
                    max_v = None
                    if ctx.plan.main_type == "注解":
                        from retrieval.targeted import scripture_caps

                        _, max_v = scripture_caps()
                    structured = build_verse_data(
                        bible=getattr(deps, "bible", None),
                        refs=refs,
                        targeted=ctx.targeted,
                        max_verses=max_v,
                    )
                    if structured is not None and ctx.plan.main_type == "注解":
                        # 注解题：经文原文 + 注解；不显示串珠/原文对照/职事
                        from scripture.verse_payload import (
                            apply_note_num_filter,
                            strip_crossrefs_for_notes,
                        )

                        disp = {
                            "notes_only": True,
                            "hide_verse_text": False,
                            "hide_biblehub": True,
                            "hide_ministry": True,
                            "hide_crossrefs": True,
                        }
                        if isinstance(structured, dict):
                            structured = dict(structured)
                            structured["display"] = disp
                            note_num = getattr(loc, "note_num", None) if loc else None
                            if note_num is not None:
                                structured = apply_note_num_filter(
                                    structured, int(note_num)
                                )
                            else:
                                structured = strip_crossrefs_for_notes(structured)
                except Exception:
                    structured = None
                if structured is not None:
                    yield {"event": "verse_data", "data": structured}
            elif ctx.plan.main_type == "诗歌":
                try:
                    from hymn.payload import build_hymn_data

                    structured = build_hymn_data(ctx.targeted, plan=ctx.plan)
                except Exception:
                    structured = None
                if structured is not None:
                    yield {"event": "hymn_data", "data": structured}
            if structured is None:
                for ch in _chunk_direct(
                    list((ctx.targeted or {}).get("blocks") or []),
                    int(cfg.get("direct_chunk_chars", 800)),
                ):
                    yield {"event": "direct", **ch}
            ctx.record(7, skipped=True, targeted_status=(ctx.targeted or {}).get("status"))
            yield step_event(8, "开始")
            if ctx.plan.main_type == "经文":
                # 经文定向：只推 verse_data，不调 bible_ministry / step8_bible_ministry
                ctx.answer = Answer(text="", premise_note=ctx.plan.understanding)
                if (ctx.targeted or {}).get("status") in {"not_found", "not_supported"}:
                    ctx.not_found = True
                    if not ctx.answer.text:
                        ctx.answer = Answer(
                            text=f"没有找到要取的内容（{(ctx.targeted or {}).get('status')}）。",
                            not_found=True,
                            premise_note=ctx.plan.understanding,
                        )
                ctx.record(8, bible_ministry=False, skip_llm=True)
                yield step_event(8, "完成")
            elif ctx.plan.main_type == "注解":
                # 注解只展示结构化内容，不做职事摘要 / 不调模型
                loc = ctx.plan.locator
                topic = str(getattr(loc, "note_topic", None) or "").strip() if loc else ""
                tmeta = (ctx.targeted or {}).get("meta") or {}
                match_mode = str(tmeta.get("match_mode") or "")
                if not (ctx.answer and str(ctx.answer.text or "").strip()):
                    ctx.answer = Answer(text="", premise_note=ctx.plan.understanding)
                if topic and match_mode in {"near", "none", "error"}:
                    tip = str(tmeta.get("tip") or "").strip()
                    if not tip and match_mode in {"none", "near"}:
                        tip = f"没有找到与「{topic}」相关的纲目"
                    if tip:
                        ctx.answer = Answer(
                            text=tip,
                            not_found=(match_mode == "none"),
                            premise_note=ctx.plan.understanding,
                        )
                    ctx.tip_only = True
                    if match_mode == "none":
                        ctx.not_found = True
                elif (ctx.targeted or {}).get("status") in {"not_found", "not_supported"}:
                    ctx.not_found = True
                    tip = (
                        str(tmeta.get("tip") or "").strip()
                        or (
                            f"没有找到与「{topic}」相关的纲目"
                            if topic
                            else f"没有找到要取的内容（{(ctx.targeted or {}).get('status')}）。"
                        )
                    )
                    ctx.answer = Answer(
                        text=tip,
                        not_found=True,
                        premise_note=ctx.plan.understanding,
                    )
                    if topic:
                        ctx.tip_only = True
                ctx.record(8, skip_llm=True, topic_notes=bool(topic), match_mode=match_mode or None)
                yield step_event(8, "完成")
            elif ctx.plan.main_type in {"生命读经", "节期纲目"}:
                # 原文直出：不调 targeted_summary / step8_excerpt / verify_quotes
                t = ctx.targeted or {}
                meta = t.get("meta") or {}
                notes = list(meta.get("notes") or [])
                if t.get("status") in {"not_found", "not_supported"}:
                    ctx.not_found = True
                    missing = meta.get("missing")
                    msg = "；".join(str(x) for x in notes if x) or (
                        f"没有找到要取的内容{('：' + str(missing)) if missing else ''}。"
                    )
                    # 场次缺失 / 篇号越界：用 notes 原文（已是用户可见文案）
                    if any("当前数据中没有这一场" in str(x) for x in notes):
                        msg = "当前数据中没有这一场"
                    elif any("没有这一篇" in str(x) for x in notes):
                        msg = "没有这一篇"
                    ctx.answer = Answer(
                        text=msg,
                        not_found=True,
                        premise_note=ctx.plan.understanding,
                    )
                else:
                    ctx.answer = Answer(text="", premise_note=ctx.plan.understanding)
                if ctx.plan.main_type == "生命读经":
                    ctx.record(8, life_source="reading_json", skip_llm=True)
                else:
                    ctx.record(8, feast_source="reading_json", skip_llm=True)
                yield step_event(8, "完成")
            else:
                ctx.answer = await timed(ctx, 8, step08_answer.targeted_summary(ctx, deps), await _budget(8))
                if (ctx.targeted or {}).get("status") in {"not_found", "not_supported"}:
                    ctx.not_found = True
                    if not ctx.answer.text:
                        ctx.answer = Answer(
                            text=f"没有找到要取的内容（{(ctx.targeted or {}).get('status')}）。",
                            not_found=True,
                            premise_note=ctx.plan.understanding,
                        )
                yield step_event(8, "完成" if not ctx.answer.degraded else "降级")
        else:
            # ---- 4 ----
            yield step_event(4, "开始")
            ctx.layers = await timed(ctx, 4, step04_layer1.run(ctx, deps), await _budget(4))
            yield step_event(4, "完成")

            # ---- 5（核实说法/话语检索 / 反找经文跳过）----
            from pipeline.schemas import is_layer1_only_type

            only_l1 = is_layer1_only_type(ctx.plan.main_type)
            if only_l1:
                ctx.record(5, skipped=True, reason=ctx.plan.main_type)
            else:
                yield step_event(5, "开始")
                ctx.layers = await timed(ctx, 5, step05_layers.run(ctx, deps), await _budget(5))
                yield step_event(5, "完成")

            # ---- 6 ----
            yield step_event(6, "开始")
            await timed(ctx, 6, step06_retrieve.run(ctx, deps), await _budget(6))
            n_sub = len(ctx.plan.subquestions)
            yield step_event(
                6,
                "完成",
                passages=len(ctx.passages),
                subquestions=n_sub,
                progress={"done": n_sub, "total": n_sub} if ctx.plan.complex else None,
            )

            # ---- 7 ----
            yield step_event(7, "开始")
            ctx.verdicts = await timed(ctx, 7, step07_judge.run(ctx, deps), await _budget(7))
            yield step_event(7, "完成", not_found=ctx.not_found, retried=ctx.retried)

            # ---- 8 ----
            yield step_event(8, "开始")
            stream_ok = True
            async for ev in step08_answer.run(ctx, deps):
                if ev.get("event") == "error":
                    stream_ok = False
                yield ev
            yield step_event(8, "完成" if stream_ok and not ctx.answer.degraded else "降级")

        # ---- 9 ----
        yield step_event(9, "开始")
        payload = {
            "answer": ctx.answer.model_dump(),
            "plan": ctx.plan.model_dump() if ctx.plan else None,
            "citations": [c.model_dump() for c in ctx.answer.citations],
        }
        cached = step09_record.save_cache(ctx, deps, payload)
        ctx.record(9, cached=cached)
        await asyncio.to_thread(step09_record.write_trace, ctx, deps)
        yield step_event(9, "完成")
        yield _done_payload(ctx)

    except asyncio.TimeoutError:
        ctx.degrade("request_timeout")
        yield {"event": "error", "message": "请求超时"}
        ctx.answer = Answer(text="请求超时，未能完成回答。", degraded=True)
        await asyncio.to_thread(step09_record.write_trace, ctx, deps)
        yield _done_payload(ctx)
    except Exception as e:
        logger.exception("pipeline failed request=%s", ctx.request_id[:8])
        ctx.degrade(f"orchestrator:{type(e).__name__}")
        yield {"event": "error", "message": f"流水线异常：{type(e).__name__}"}
        if not ctx.answer.text:
            ctx.answer = Answer(text="处理问题时出错。", degraded=True)
        await asyncio.to_thread(step09_record.write_trace, ctx, deps)
        yield _done_payload(ctx)
    finally:
        try:
            _end_trace()
        except Exception:
            pass


async def collect_ask(
    deps: Any,
    *,
    question: str,
    history: Optional[list[dict[str, Any]]] = None,
    request_id: Optional[str] = None,
    mode: Optional[str] = None,
    no_cache: bool = False,
) -> dict[str, Any]:
    """非流式：跑完流水线，返回 done 载荷（附带中间事件名序列）。"""
    events: list[str] = []
    done: Optional[dict[str, Any]] = None
    async for ev in run_pipeline(
        deps, question=question, history=history, request_id=request_id, mode=mode, no_cache=no_cache
    ):
        events.append(str(ev.get("event") or ""))
        if ev.get("event") == "done":
            done = ev
    if done is None:
        done = {"event": "done", "answer": "", "degraded": True, "message": "无完成事件"}
    done = dict(done)
    done["events"] = events
    return done
