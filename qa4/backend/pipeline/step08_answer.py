# -*- coding: utf-8 -*-
"""第 8 步：生成回答（Sonnet 流式）。

输入：保留的段落（带编号）、题型与限定、把关结论、理解说明、3a 定义、各层词、辩理材料；
不带对话历史，只带改写后的问题。不传 temperature（封装层保证）。
完成后：[n] → citations（书目由程序按编号生成）；超范围编号标出并记录；引文核对；核对不过的标 unverified 并加小标记。
流式出错：已发文本视为无效，发 error 事件，done 里 degraded=true，answer 换成说明性文字。
取具体对象：原文由系统直接显示；生命读经与节期纲目的「重点摘录」由模型只摘原文「」句，程序逐字核对。
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, AsyncIterator

from core.llm_client import LLMStopReasonError
from pipeline.citations import build_citations, mark_unverified, verify_quotes
from pipeline.context import RequestContext
from pipeline.schemas import Answer, Passage
from pipeline.step07_judge import format_passages, kept_passages

SUMMARY_TYPES = {"生命读经", "节期纲目"}
_EXCERPT_INDEX = {"生命读经": "life_html", "节期纲目": "feast_html"}
# 兼容旧测/缓存块仍带 text_life / outline_feasts
_EXCERPT_INDEX_ALT = {
    "生命读经": ("life_html", "text_life"),
    "节期纲目": ("feast_html", "outline_feasts"),
}
_ZERO_EXCERPT_NOTE = "未能从本篇原文中摘出可核对的重点句。"
logger = logging.getLogger("qa4.step8")


def _step8_token_log_enabled() -> bool:
    return (os.environ.get("QA4_LOG_STEP8_TOKENS") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def fallback_text(passages: list[Passage]) -> str:
    lines = ["未能生成完整回答（已降级）。以下是找到的材料，供参考："]
    for p in passages[:20]:
        lines.append(f"[{p.number}] {p.book_title} {p.message_title}".strip())
    return "\n".join(lines)


def _restrictions_text(ctx: RequestContext) -> str:
    plan = ctx.plan
    rs = "；".join(f"{r.kind}={r.value}（{r.role}）" for r in plan.restrictions) or "无"
    return f"{plan.main_type}；限定：{rs}"


def _verdict_text(ctx: RequestContext) -> str:
    return "；".join(f"#{v.subq}:{v.overall}" + (f"（{v.note}）" if v.note else "") for v in ctx.verdicts)


def _layers_text(ctx: RequestContext) -> str:
    return json.dumps([l.model_dump(exclude={"layer1_is_entry"}) for l in ctx.layers], ensure_ascii=False)


def build_prompt(ctx: RequestContext, deps: Any, passages: list[Passage]) -> str:
    tpl = deps.prompts.get("step8")
    return tpl.render(
        question=ctx.question,
        qtype=_restrictions_text(ctx),
        understanding=ctx.plan.understanding,
        verdict=_verdict_text(ctx),
        definitions="\n".join(f"【{k}】{v}" for k, v in ctx.definitions.items()),
        layers=_layers_text(ctx),
        devine="\n".join(d["content"] for d in ctx.devine),
        passages=format_passages(passages, 100000),
    )


def finalize(ctx: RequestContext, deps: Any, text: str, passages: list[Passage]) -> Answer:
    years = {}
    for i, cov in ctx.retrieval_cov.items():
        yr = (cov or {}).get("year_range_covered")
        if yr:
            for p in ctx.passages_by_subq.get(int(i), []):
                years[p.number] = list(yr)
    cites, invalid = build_citations(text, passages, years_by_n=years)
    checks = verify_quotes(text, passages)
    marked = mark_unverified(text, checks, str(deps.cfg.get("unverified_quote_mark", "〔未核实〕")))
    if invalid:
        ctx.record(8, invalid_refs=invalid)
    bad = [c for c in checks if not c.ok]
    if bad:
        ctx.record(8, unverified_quotes=len(bad))
    return Answer(text=marked, citations=cites, quote_checks=checks, invalid_refs=invalid, premise_note=ctx.plan.understanding)


async def run(ctx: RequestContext, deps: Any) -> AsyncIterator[dict[str, Any]]:
    """产出 token / error 事件；结束时 ctx.answer 已就绪。"""
    if ctx.not_found:
        ctx.answer = Answer(text=str(deps.cfg.get("not_found_message")), not_found=True, premise_note=ctx.plan.understanding)
        return
    passages = kept_passages(ctx) or list(ctx.passages)
    prompt = build_prompt(ctx, deps, passages)
    parts: list[str] = []
    log_tok = _step8_token_log_enabled()
    t0 = time.perf_counter()
    token_times: list[float] = []
    try:
        async for delta in deps.llm.stream(
            "sonnet", "", [{"role": "user", "content": prompt}], step="step8", max_tokens=int(deps.cfg.get("step8_max_tokens", 6000))
        ):
            parts.append(delta)
            if log_tok:
                token_times.append(time.perf_counter() - t0)
            yield {"event": "token", "text": delta}
        if log_tok:
            n = len(token_times)
            span = (token_times[-1] - token_times[0]) if n >= 2 else 0.0
            first5 = [round(x, 4) for x in token_times[:5]]
            # 直接 print：不依赖 logger 配置，uvicorn 控制台可见
            print(
                f"[QA4_LOG_STEP8_TOKENS] request={(ctx.request_id or '')[:8]} "
                f"count={n} span_s={span:.4f} first5_s={first5}",
                flush=True,
            )
            logger.info(
                "step8 tokens request=%s count=%s span_s=%.4f first5_s=%s",
                (ctx.request_id or "")[:8],
                n,
                span,
                first5,
            )
            ctx.record(
                8,
                token_log={
                    "count": n,
                    "span_s": round(span, 4),
                    "first5_s": first5,
                    "first_s": round(token_times[0], 4) if token_times else None,
                    "last_s": round(token_times[-1], 4) if token_times else None,
                },
            )
        ctx.note_llm("step8", getattr(deps.llm, "last_stream_result", None))
        ctx.answer = finalize(ctx, deps, "".join(parts), passages)
    except Exception as e:
        ctx.degrade(f"step8:{type(e).__name__}")
        ctx.record(8, stream_error=type(e).__name__, streamed_chars_invalidated=sum(len(p) for p in parts))
        yield {"event": "error", "message": "生成回答时出错，已发出的文字作废", "invalidate_streamed": True}
        ctx.answer = Answer(text=fallback_text(passages), degraded=True, premise_note=ctx.plan.understanding)


def _excerpt_blocks(main_type: str, blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    alts = _EXCERPT_INDEX_ALT.get(main_type)
    if not alts:
        want = _EXCERPT_INDEX.get(main_type)
        return [b for b in blocks if b.get("index") == want] if want else []
    return [b for b in blocks if b.get("index") in alts]


def _format_excerpt_passages(passages: list[Passage]) -> str:
    return "\n\n".join(f"[{p.number}]\n{p.text or ''}" for p in passages)


def _passages_from_excerpt_blocks(blocks: list[dict[str, Any]]) -> list[Passage]:
    """生命读经：每段正文与每个小标题行各一 Passage；篇题也纳入供整篇顺序。"""
    out: list[Passage] = []
    n = 0
    for b in blocks:
        segs = b.get("segments")
        if isinstance(segs, list) and segs:
            for s in segs:
                kind = str((s or {}).get("kind") or "")
                text = str((s or {}).get("text") or "")
                if kind not in {"title", "outline", "body"} or not text.strip():
                    continue
                n += 1
                out.append(
                    Passage(
                        number=n,
                        id=f"{b.get('id') or n}-{kind}-{n}",
                        index=str(b.get("index") or ""),
                        book_title=str(b.get("book_title") or ""),
                        message_title=str(b.get("message_title") or ""),
                        text=text,
                    )
                )
            continue
        n += 1
        out.append(
            Passage(
                number=n,
                id=str(b.get("id") or n),
                index=str(b.get("index") or ""),
                book_title=str(b.get("book_title") or ""),
                message_title=str(b.get("message_title") or ""),
                text=str(b.get("text") or ""),
            )
        )
    return out


def extract_excerpt_quotes(raw: str) -> tuple[list[str], bool]:
    """解析「…」完整条目；未闭合的最后一条丢弃并标 had_unclosed。

    保留「」外过渡句见 extract_excerpt_body。
    """
    body, quotes, had_unclosed = extract_excerpt_body(raw)
    _ = body
    return quotes, had_unclosed


def extract_excerpt_body(raw: str) -> tuple[str, list[str], bool]:
    """保留「」外过渡句；未闭合的最后一条（及其后文字）丢弃。

    返回 (重组正文, 摘录列表, had_unclosed)。
    """
    quotes: list[str] = []
    had_unclosed = False
    parts: list[str] = []
    pos = 0
    src = raw or ""
    while True:
        start = src.find("「", pos)
        if start < 0:
            parts.append(src[pos:])
            break
        parts.append(src[pos:start])
        end = src.find("」", start + 1)
        if end < 0:
            had_unclosed = True
            # 丢弃未闭合条目：不把「…尾巴写入正文
            break
        inner = src[start + 1 : end]
        if inner:
            quotes.append(inner)
            parts.append(f"「{inner}」")
        pos = end + 1
    return "".join(parts).rstrip(), quotes, had_unclosed


_EXCERPT_TITLE = "重点原文摘录"


def _range_line(*, main_type: str, meta: dict[str, Any], blocks: list[dict[str, Any]]) -> str:
    """程序生成的范围句（无「重点原文摘录」前缀、不含「」）。"""
    title = ""
    if blocks:
        title = str(blocks[0].get("message_title") or "").strip()
    if main_type == "生命读经":
        book = str(meta.get("book_title") or (blocks[0].get("book_title") if blocks else "") or "").strip()
        mn = meta.get("message_number")
        if mn is None and blocks:
            mn = blocks[0].get("message_number")
        bit = book
        if mn not in (None, ""):
            bit += f"第{int(mn)}篇"
        if title:
            bit += f"（{title}）"
        return bit
    feast = str(meta.get("feast_name") or (blocks[0].get("book_title") if blocks else "") or "").strip()
    mn = None
    if blocks:
        mns = {b.get("message_number") for b in blocks if b.get("message_number") not in (None, "")}
        if len(mns) == 1:
            mn = next(iter(mns))
    bit = feast
    if mn not in (None, ""):
        bit += f"第{int(mn)}篇"
    if title:
        bit += f"（{title}）"
    return bit


def _excerpt_header(*, main_type: str, meta: dict[str, Any], blocks: list[dict[str, Any]]) -> str:
    """## 重点原文摘录 + 范围行；标题经 decorateAnswerHtml → .a-title，且 verify 跳过 ## 行。"""
    return f"## {_EXCERPT_TITLE}\n{_range_line(main_type=main_type, meta=meta, blocks=blocks)}"


# 兼容旧测试名
def _scope_line(*, main_type: str, meta: dict[str, Any], blocks: list[dict[str, Any]]) -> str:
    return _excerpt_header(main_type=main_type, meta=meta, blocks=blocks)


def build_excerpt_prompt(deps: Any, *, message_title: str, passages: list[Passage]) -> str:
    tpl = deps.prompts.get("step8_excerpt")
    return tpl.render(message_title=message_title or "", passages=_format_excerpt_passages(passages))


def _verse_ref_text_from_targeted(ctx: RequestContext, deps: Any) -> tuple[str, str]:
    """从 locator / bible_data 取 ref_gb 与 text_gb_plain（供职事信息提示词）。"""
    loc = ctx.plan.locator if ctx.plan else None
    scripture = (loc.scripture if loc else None) or ctx.question or ""
    ref_gb = scripture.strip()
    text_plain = ""
    bible = getattr(deps, "bible", None)
    if bible is not None and scripture:
        try:
            from scripture.normalize import parse_refs

            refs = parse_refs(scripture, bible=bible, validate=True)
        except Exception:
            refs = []
        parts: list[str] = []
        labels: list[str] = []
        for r in refs[:3]:
            try:
                labels.append(r.label())
            except Exception:
                pass
            b = int(getattr(r, "book_no", 0) or 0)
            ch = int(getattr(r, "chapter", 0) or 0)
            vs = int(getattr(r, "v_start", 0) or 0)
            ve = int(getattr(r, "v_end", vs) or vs)
            if vs and ve:
                for v in range(min(vs, ve), max(vs, ve) + 1):
                    row = bible.get_verse(b, ch, v)
                    if row:
                        parts.append(str(row.get("text_gb_plain") or row.get("text_gb") or "").strip())
                        if not ref_gb or ref_gb == scripture.strip():
                            ref_gb = str(row.get("ref_gb") or ref_gb)
            elif ch:
                rows = bible.get_chapter(b, ch)[:5]
                for row in rows:
                    parts.append(str(row.get("text_gb_plain") or "").strip())
                if rows and not ref_gb:
                    ref_gb = str(rows[0].get("ref_gb") or labels[0] if labels else scripture)
        if labels:
            ref_gb = "；".join(labels)
        text_plain = "\n".join(p for p in parts if p)
    if not text_plain:
        for b in (ctx.targeted or {}).get("blocks") or []:
            t = str(b.get("text") or b.get("text_gb_plain") or "").strip()
            if t:
                text_plain = t
                break
    return ref_gb or scripture, text_plain


def _format_ministry_passages(passages: list[Passage]) -> str:
    """对齐 3.0 来源头 + qa4 [n] 编号，便于核对与假模型抽引。"""
    lines: list[str] = []
    for p in passages:
        src = f"{p.book_title} {p.message_title}".strip()
        header = f"[{p.number}] [来源：{src}]"
        lines.append(f"{header}\n{(p.text or '').strip()}")
    return "\n---\n".join(lines)


def build_bible_ministry_prompt(
    deps: Any,
    *,
    ref_gb: str,
    text_gb_plain: str,
    question: str,
    passages: list[Passage],
) -> str:
    tpl = deps.prompts.get("step8_bible_ministry")
    return tpl.render(
        ref_gb=ref_gb or "",
        text_gb_plain=text_gb_plain or "",
        question=question or "",
        passages=_format_ministry_passages(passages),
    )


async def _retrieve_bible_ministry_passages(ctx: RequestContext, deps: Any, *, query: str) -> list[Passage]:
    """用 qa4 检索层取相关职事段（不搬 3.0 Neo4j 概念扩展；记入待确认）。"""
    from retrieval.config import params
    from retrieval.types import SubQuestionSpec

    p = params()
    cap = int(p.get("unsplit_question_cap", 45))
    # 3.0 主路 rerank Top20：此处上限取 min(cap, 20)
    cap = min(cap, 20)
    spec = SubQuestionSpec(
        query=query,
        qtype="经文",
        original_question=ctx.question or "",
        cap=cap,
    )
    try:
        res = await deps.retrieval.retrieve(spec)
    except Exception:
        return []
    out: list[Passage] = []
    for i, rp in enumerate(res.passages or [], start=1):
        out.append(
            Passage(
                number=i,
                id=getattr(rp, "id", "") or f"bm-{i}",
                index=getattr(rp, "index", "") or "",
                book_title=getattr(rp, "book_title", "") or "",
                message_title=getattr(rp, "message_title", "") or "",
                location=dict(getattr(rp, "location", None) or {}),
                text=getattr(rp, "text", "") or "",
                route=getattr(rp, "route", "") or "main",
                meta=dict(getattr(rp, "meta", None) or {}),
                subq=0,
            )
        )
    ctx.passages = out
    ctx.passages_by_subq = {0: list(out)}
    return out


async def bible_ministry(ctx: RequestContext, deps: Any) -> AsyncIterator[dict[str, Any]]:
    """经文定向：先已 yield verse_data；此处检索职事段并流式生成相关职事信息（含「」核对）。"""
    ref_gb, text_plain = _verse_ref_text_from_targeted(ctx, deps)
    query = f"{ref_gb} {text_plain} {ctx.question}".strip()
    passages = await _retrieve_bible_ministry_passages(ctx, deps, query=query)
    if not passages:
        ctx.answer = Answer(
            text="没有找到与这节经文相关的职事信息。",
            not_found=True,
            premise_note=ctx.plan.understanding,
        )
        ctx.record(8, bible_ministry="no_passages")
        return

    prompt = build_bible_ministry_prompt(
        deps,
        ref_gb=ref_gb,
        text_gb_plain=text_plain,
        question=ctx.question,
        passages=passages,
    )
    parts: list[str] = []
    try:
        async for delta in deps.llm.stream(
            "sonnet",
            "你是一位专注于倪柝声与李常受弟兄职事著作的经文查考助手，严格基于所提供的段落作答。",
            [{"role": "user", "content": prompt}],
            step="step8_bible_ministry",
            max_tokens=int(deps.cfg.get("step8_max_tokens", 6000)),
        ):
            parts.append(delta)
            yield {"event": "token", "text": delta}
        ctx.note_llm("step8_bible_ministry", getattr(deps.llm, "last_stream_result", None))
        ctx.answer = finalize(ctx, deps, "".join(parts), passages)
        ctx.record(8, bible_ministry="ok", passages=len(passages))
    except Exception as e:
        ctx.degrade(f"step8_bible_ministry:{type(e).__name__}")
        ctx.record(8, stream_error=type(e).__name__)
        yield {"event": "error", "message": "生成相关职事信息时出错，已发出的文字作废", "invalidate_streamed": True}
        ctx.answer = Answer(
            text=fallback_text(passages),
            degraded=True,
            premise_note=ctx.plan.understanding,
        )


async def targeted_summary(ctx: RequestContext, deps: Any) -> Answer:
    t = ctx.targeted or {}
    blocks = t.get("blocks") or []
    meta = t.get("meta") or {}
    notes = list(meta.get("notes") or [])
    if t.get("status") in {"not_found", "not_supported"} or not blocks:
        missing = meta.get("missing")
        msg = "；".join(str(x) for x in notes if x) or (
            f"没有找到要取的内容{('：' + str(missing)) if missing else ''}。"
        )
        return Answer(text=msg, not_found=True, premise_note=ctx.plan.understanding)
    # 诗歌：fallback 等说明拼到 premise；正文靠 direct
    if ctx.plan.main_type == "诗歌" and notes:
        return Answer(text="\n".join(str(x) for x in notes), premise_note=ctx.plan.understanding)
    if ctx.plan.main_type not in SUMMARY_TYPES:
        return Answer(text="", premise_note=ctx.plan.understanding)

    src_blocks = _excerpt_blocks(ctx.plan.main_type, blocks)
    if not src_blocks:
        missing = meta.get("missing")
        msg = f"没有找到要取的内容{('：' + str(missing)) if missing else ''}。"
        return Answer(text=msg, not_found=True, premise_note=ctx.plan.understanding)

    pseudo = _passages_from_excerpt_blocks(src_blocks)
    message_title = str(src_blocks[0].get("message_title") or "").strip()
    scope = _scope_line(main_type=ctx.plan.main_type, meta=meta, blocks=src_blocks)
    prompt = build_excerpt_prompt(deps, message_title=message_title, passages=pseudo)
    mark = str(deps.cfg.get("unverified_quote_mark", "〔未核实〕"))
    parts: list[str] = []
    hit_max_tokens = False
    try:
        # 用 stream：max_tokens 时封装层会抛错，但已产出的增量仍可作摘录素材
        async for delta in deps.llm.stream(
            "sonnet",
            "",
            [{"role": "user", "content": prompt}],
            step="step8_excerpt",
            max_tokens=int(deps.cfg.get("step8_excerpt_max_tokens", 4096)),
        ):
            parts.append(delta)
        ctx.note_llm("step8_excerpt", getattr(deps.llm, "last_stream_result", None))
    except LLMStopReasonError as e:
        if getattr(e, "stop_reason", None) != "max_tokens":
            ctx.degrade(f"step8_excerpt:{type(e).__name__}")
            return Answer(text="", degraded=True, premise_note=ctx.plan.understanding)
        hit_max_tokens = True
        ctx.note_llm("step8_excerpt", None)
    except Exception as e:
        ctx.degrade(f"step8_excerpt:{type(e).__name__}")
        return Answer(text="", degraded=True, premise_note=ctx.plan.understanding)

    body, quotes, had_unclosed = extract_excerpt_body("".join(parts))
    truncated = hit_max_tokens or had_unclosed
    if truncated:
        ctx.record(8, truncated=True)
    if not quotes:
        ctx.record(8, unverified_quotes=0)
        return Answer(text=f"{scope}\n{_ZERO_EXCERPT_NOTE}", premise_note=ctx.plan.understanding)
    checks = verify_quotes(body, pseudo)
    marked = mark_unverified(body, checks, mark)
    bad = [c for c in checks if not c.ok]
    unverified_n = len(bad)
    ctx.record(8, unverified_quotes=unverified_n)
    if ctx.plan.main_type == "生命读经":
        ctx.record(8, life_source="html")
    return Answer(
        text=f"{scope}\n{marked}",
        quote_checks=checks,
        premise_note=ctx.plan.understanding,
    )
