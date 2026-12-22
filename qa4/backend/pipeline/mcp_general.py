# -*- coding: utf-8 -*-
"""MCP 模式 · 一般问答：大模型自己查资料（经 MCP 调工具），再写回答；引文由程序落实。

流程：
1. 查资料：Opus 5.5 带 5 个工具（取定义、取辩证资料、检索职事原文、查词与词的关系、取经文与注解），
   每轮看结果决定下一步；材料够了就停，输出「写作要点」（不给用户看）。上限：8 轮、检索原文约 5 万字。
2. 写回答：把问题、写作要点、全部材料（[P n] 编号）交给 Opus 5.5 流式写；
   引文写「原文」〔P n〕，程序边收边改：换成真正原文、编号按出处排，书目由程序生成。
3. 记录：每轮的工具、参数、返回段数、写作要点、引文落实统计，记进 ctx.steps["step6"]["mcp_general"]。

产出事件：step（带 note 进度文字）、token、error；结束时 ctx.answer 已就绪。
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, AsyncIterator, Optional

from pipeline.context import RequestContext, step_event
from pipeline.schemas import Answer, Citation, Plan

logger = logging.getLogger("qa4.mcp_general")
for _n in ("mcp", "mcp.server", "mcp.server.lowlevel.server"):
    logging.getLogger(_n).setLevel(logging.WARNING)


def _tool_text(res: Any) -> str:
    parts = []
    for c in getattr(res, "content", None) or []:
        t = getattr(c, "text", None)
        if t:
            parts.append(t)
    if parts:
        return "\n".join(parts)
    sc = getattr(res, "structuredContent", None)
    if isinstance(sc, dict):
        v = sc.get("result", sc)
        return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    return "（工具无返回）"


def _anthropic_tools(listed: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for t in getattr(listed, "tools", None) or []:
        schema = dict(getattr(t, "inputSchema", None) or {"type": "object", "properties": {}})
        schema.pop("title", None)
        props = schema.get("properties") or {}
        for v in props.values():
            if isinstance(v, dict):
                v.pop("title", None)
        out.append({"name": t.name, "description": t.description or "", "input_schema": schema})
    if out:
        out[-1]["cache_control"] = {"type": "ephemeral"}
    return out


def _history_block(ctx: RequestContext, deps: Any) -> str:
    turns = list(ctx.history or [])[-int(deps.cfg.get("history_turns", 3)):]
    if not turns:
        return ""
    n = int(deps.cfg.get("history_answer_chars", 300))
    lines = []
    for h in turns:
        q = str(h.get("question") or "").strip()
        a = str(h.get("answer") or "").strip()[:n]
        if q:
            lines.append(f"问：{q}\n答：{a}")
    return ("前面的对话（供理解追问用）：\n" + "\n".join(lines) + "\n\n") if lines else ""


def _materials_block(mats: Any, pids: Optional[list[int]] = None) -> str:
    items = mats.items if not pids else [m for m in mats.items if m.pid in set(pids)]
    return "\n\n".join(f"[P{m.pid}]（{m.label}）\n{m.text.strip()}" for m in items)


_PREF = re.compile(r"P\s*(\d+)(?:\s*[~～\-–—至到]\s*P?\s*(\d+))?")


def notes_pids(notes: str, n_items: int) -> list[int]:
    """写作要点里点到的段号（含 P3~P5 这类范围）。"""
    out: set[int] = set()
    for m in _PREF.finditer(notes or ""):
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        if b < a or b - a > 20:
            b = a
        for k in range(a, b + 1):
            if 1 <= k <= n_items:
                out.add(k)
    return sorted(out)


def pick_for_writing(mats: Any, notes: str, *, min_refs: int = 5) -> Optional[list[int]]:
    """写回答只给写作要点点到的段落，再加同一出处紧挨的前后段；点到太少就全给（返回 None）。"""
    refs = notes_pids(notes, len(mats.items))
    if len(refs) < min_refs:
        return None
    keep = set(refs)
    for k in refs:
        m = mats.get(k)
        for j in (k - 1, k + 1):
            n = mats.get(j)
            if m and n and n.label == m.label and n.kind == m.kind:
                keep.add(j)
    return sorted(keep)


def _short(v: Any, n: int = 60) -> Any:
    if isinstance(v, str) and len(v) > n:
        return v[:n] + "…"
    return v


_TARGETED = ("get_life_study", "get_feast_outline", "get_verse", "get_verse_notes", "search_topic_notes", "get_hymn")


def outline_heads(notes: str) -> list[str]:
    """写作要点里「小标题：A｜B｜C」一行 → [A, B, C]，给页面先显示「接下来会讲」。"""
    for line in (notes or "").splitlines():
        m = re.match(r"^\s*[\-\*]?\s*小标题\s*[:：]\s*(.+)$", line)
        if m:
            parts = [x.strip(" 　*") for x in re.split(r"[｜|]", m.group(1)) if x.strip(" 　*")]
            return parts[:8]
    return []


async def run(ctx: RequestContext, deps: Any, *, unified: bool = False) -> AsyncIterator[dict[str, Any]]:
    """unified=True：前台判断与查资料合成一次——大模型同时看得到 6 个定向工具；
    第一轮若调了定向工具且核对通过，把规则结果放进 ctx.mcp_targeted 后结束，由编排器按定向直出。"""
    from mcp.shared.memory import create_connected_server_and_client_session

    from mcp_tools.cite import CitationRewriter
    from mcp_tools.general import Materials, build_server, progress_text
    from prompts.prompts import MCP_GENERAL_RESEARCH, MCP_GENERAL_TARGETED, MCP_GENERAL_VERSION, MCP_GENERAL_WRITE

    cfg = deps.cfg
    max_rounds = int(cfg.get("mcp_general_max_rounds", 8))
    mats = Materials(char_budget=int(cfg.get("mcp_general_char_budget", 50000)))
    srv, gt = build_server(deps, mats, per_call=int(cfg.get("mcp_general_per_call", 10)), with_targeted=unified)
    question = ctx.question_orig or ctx.question
    gt.question = question
    ctx.plan = Plan(main_type="默认", source="mcp_general", understanding="")
    info: dict[str, Any] = {"version": MCP_GENERAL_VERSION, "rounds": [], "notes": "", "stop": ""}
    ctx.record(6, mcp_general=info)
    t0 = time.perf_counter()

    yield step_event(6, "开始", note="正在理解问题…")
    import datetime as _dt

    sys_text = MCP_GENERAL_RESEARCH + (MCP_GENERAL_TARGETED.format(today=_dt.date.today().isoformat()) if unified else "")
    system = [{"type": "text", "text": sys_text, "cacheable": True}]
    notes = ""
    async with create_connected_server_and_client_session(srv) as session:
        listed = await session.list_tools()
        tools = _anthropic_tools(listed)
        messages: list[dict[str, Any]] = [
            {"role": "user", "content": _history_block(ctx, deps) + f"用户的问题：{question}"}
        ]
        for rnd in range(1, max_rounds + 2):
            step_key = f"mcp_research{rnd}"
            try:
                blocks, res = await deps.llm.complete_tools(
                    "sonnet", system, messages, tools, step=step_key,
                    max_tokens=int(cfg.get("mcp_general_research_max_tokens", 16000)),
                )
            except Exception as e:
                logger.warning("mcp research round %s failed: %s", rnd, type(e).__name__)
                info["stop"] = f"error:{type(e).__name__}"
                ctx.degrade(f"mcp_research:{type(e).__name__}")
                break
            ctx.note_llm(step_key, res)
            uses = [b for b in blocks if b.get("type") == "tool_use"]
            text = "\n".join(str(b.get("text") or "") for b in blocks if b.get("type") == "text").strip()
            rec: dict[str, Any] = {"round": rnd, "calls": [], "elapsed_s": round(getattr(res, "elapsed_s", 0) or 0, 1)}
            info["rounds"].append(rec)
            if not uses:
                notes = text
                info["stop"] = info["stop"] or "done"
                break
            if rnd > max_rounds:  # 上限后仍要查：不再执行
                notes = text
                info["stop"] = "max_rounds"
                break
            messages.append({"role": "assistant", "content": blocks})
            results: list[dict[str, Any]] = []
            hint = "、".join(dict.fromkeys(progress_text(u.get("name"), dict(u.get("input") or {})).rstrip("…") for u in uses))
            yield step_event(6, "进行中", note=hint + "…", round=rnd)
            for u in uses:
                name = str(u.get("name") or "")
                args = dict(u.get("input") or {})
                n_before = len(mats.items)
                try:
                    tres = await session.call_tool(name, args)
                    content = _tool_text(tres)
                    is_err = bool(getattr(tres, "isError", False))
                except Exception as e:
                    tres = None
                    content = f"工具出错（{type(e).__name__}），请换个方法查。"
                    is_err = True
                if name in _TARGETED and tres is not None:
                    from pipeline.mcp_router import _tool_payload

                    payload = _tool_payload(tres)
                    status = str(payload.get("status") or "invalid")
                    rec["calls"].append({"tool": name, "args": {k: _short(v) for k, v in args.items() if v not in (None, "", [])},
                                         "status": status, "canonical": payload.get("canonical")})
                    if status in ("ok", "not_found", "choose") and payload.get("outcome"):
                        # 定向：交回编排器直出原文，不再查资料、不写回答
                        ctx.mcp_targeted = {"tool": name, "args": args, "status": status, "payload": payload}
                        info["stop"] = f"targeted:{name}"
                        ctx.record(6, mcp_general=info)
                        return
                    content = str(payload.get("summary") or "核对不过") + "（如果用户其实是问意思、真理，就改用查资料的工具。）"
                    is_err = True
                    results.append({"type": "tool_result", "tool_use_id": u.get("id"), "content": content, "is_error": True})
                    continue
                rec["calls"].append(
                    {"tool": name, "args": {k: _short(v) for k, v in args.items() if v not in (None, "", [])},
                     "new_passages": len(mats.items) - n_before, "error": is_err}
                )
                results.append({"type": "tool_result", "tool_use_id": u.get("id"), "content": content, "is_error": is_err})
            if rnd == max_rounds:
                results.append({"type": "text", "text": "已到查资料的轮数上限。请不要再调用工具，直接输出写作要点。"})
            elif mats.retrieved_chars >= mats.char_budget:
                results.append({"type": "text", "text": "检索原文已达上限。请不要再调用工具，直接输出写作要点。"})
            messages.append({"role": "user", "content": results})

    info["notes"] = notes
    info["passages"] = len(mats.items)
    info["retrieved_chars"] = mats.retrieved_chars
    info["research_s"] = round(time.perf_counter() - t0, 1)
    ctx.record(6, mcp_general=info)

    if not mats.items:
        ctx.not_found = True
        if "范围外" in notes:
            first = next((l for l in notes.splitlines() if "范围外" in l), "")
            reason = re.sub(r"^\s*范围外\s*[:：]\s*", "", first).strip()
            reason = re.split(r"【写作要点】", reason)[0].strip()
            text = (reason + "\n\n" if reason else "") + "本问答只根据倪柝声、李常受两位弟兄的职事信息回答问题；这类问题请另找合适的资料。"
            info["out_of_scope"] = True
        else:
            text = str(cfg.get("not_found_message"))
        ctx.answer = Answer(text=text, not_found=True)
        yield step_event(6, "完成", passages=0)
        return
    yield step_event(6, "完成", passages=len(mats.items))
    heads = outline_heads(notes)
    if heads:
        info["heads"] = heads
        yield {"event": "outline", "items": heads}

    # ---------------- 写回答 ----------------
    yield step_event(8, "开始", note="资料已备齐，正在写回答…")
    write_pids = pick_for_writing(mats, notes) if cfg.get("mcp_write_only_noted", True) else None
    info["write_passages"] = len(write_pids) if write_pids else len(mats.items)
    texts = [m.text for m in mats.items]
    labels = [m.label for m in mats.items]
    rw = CitationRewriter(texts, labels)
    user = (
        _history_block(ctx, deps)
        + f"用户的问题：{question}\n\n"
        + f"【写作要点】（查资料时整理的，不给用户看）\n{notes or '（无）'}\n\n"
        + f"【材料】\n{_materials_block(mats, write_pids)}"
    )
    parts: list[str] = []
    out_parts: list[str] = []
    try:
        async for delta in deps.llm.stream(
            "sonnet", [{"type": "text", "text": MCP_GENERAL_WRITE, "cacheable": True}],
            [{"role": "user", "content": user}], step="mcp_write",
            max_tokens=int(cfg.get("mcp_general_write_max_tokens", 20000)),
        ):
            parts.append(delta)
            s = rw.feed(delta)
            if s:
                out_parts.append(s)
                yield {"event": "token", "text": s}
        tail = rw.finish()
        if tail:
            out_parts.append(tail)
            yield {"event": "token", "text": tail}
        ctx.note_llm("mcp_write", getattr(deps.llm, "last_stream_result", None))
    except Exception as e:
        ctx.degrade(f"mcp_write:{type(e).__name__}")
        ctx.record(8, stream_error=type(e).__name__)
        yield {"event": "error", "message": "生成回答时出错，已发出的文字作废", "invalidate_streamed": True}
        ctx.answer = Answer(text="未能生成完整回答（已降级）。", degraded=True)
        return

    body = "".join(out_parts).strip()
    cites: list[Citation] = []
    for lab, n in sorted(rw.num_of_label.items(), key=lambda kv: kv[1]):
        m = mats.get(rw.first_pid_of_label.get(lab, 0))
        if m is None:
            continue
        cites.append(
            Citation(
                n=n,
                book_title=m.book_title or lab,
                message_title=m.message_title,
                location=dict(m.location or {}),
                index=m.index,
                source_en=(m.location or {}).get("source_en") or None,
            )
        )
    ctx.answer = Answer(text=body, citations=cites)
    used_kinds: dict[str, int] = {}
    for lab, pid in rw.first_pid_of_label.items():
        m = mats.get(pid)
        if m:
            used_kinds[m.kind] = used_kinds.get(m.kind, 0) + 1
    ctx.record(
        8,
        mcp_write=True,
        raw_chars=sum(len(p) for p in parts),
        quote_stats={k: v for k, v in rw.stats.items()},
        sources=len(cites),
        used_kinds=used_kinds,
    )
    info["quote_stats"] = {k: v for k, v in rw.stats.items() if k != "unmatched_examples"}
    info["sources"] = len(cites)
    ctx.record(6, mcp_general=info)
    yield step_event(8, "完成")
