# -*- coding: utf-8 -*-
"""MCP 模式：大模型（API）理解问题 → 通过 MCP 调用第一类工具 → 得到与规则模式相同的 Plan。

流程（与《MCP 工具调用-各类情况说明》四步一致）：
1. API：把问题和工具清单交给大模型（Opus 5.5），由它判断要哪一份资料；
2. MCP：大模型选工具、填参数；后端作为 MCP 客户端调用 mcp_tools.server；
3. 工具用现有规则层核对参数、生成 Plan；
4. 第一类：Plan 交给后续 step6 取资料、前端直出卡片（不再调用大模型）。
   不是第一类（大模型选 answer_general）→ 返回 None，照现有一般问答流程。

工具核对不过（invalid）时，把原因交回大模型重试一次；仍不过 → 按一般问题处理。
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
from typing import Any, Optional

from pipeline.context import RequestContext
from pipeline.schemas import Plan

logger = logging.getLogger("qa4.mcp_router")
# MCP SDK 每次请求都打 INFO 日志，压到 WARNING
for _n in ("mcp", "mcp.server", "mcp.server.lowlevel.server"):
    logging.getLogger(_n).setLevel(logging.WARNING)

GENERAL_TOOL = {
    "name": "answer_general",
    "description": (
        "不是上面这些「取一份整理过的资料」的问题时用这个：例如问真理、问意思、问经文或诗歌讲什么、"
        "比较、发展、闲谈等，交给一般问答流程处理。"
    ),
    "input_schema": {"type": "object", "properties": {"reason": {"type": "string", "description": "一句话说明"}}},
}

SYSTEM = """你是 PanAI 4.0 问答的前台。你的任务只有一个：判断用户要的是不是「一份整理过的资料」，并调用对应的工具。

可取的资料：生命读经某篇、节期纲目、经文、某节经文的注解、按主题找注解、诗歌（按首数或歌词）。
- 用户要看这些资料本身 → 调用对应工具，参数照工具说明填写；口语、简称、错别字由你理解后规范化。
- 用户问意思、解释、真理、比较等，需要从职事原文中找答案 → 调用 answer_general。
- 每次只调用一个工具；不要输出其他文字。
今天的日期：{today}。"""


def _anthropic_tools(listed: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for t in getattr(listed, "tools", None) or []:
        schema = dict(getattr(t, "inputSchema", None) or {"type": "object", "properties": {}})
        schema.pop("title", None)
        out.append({"name": t.name, "description": t.description or "", "input_schema": schema})
    out.append(GENERAL_TOOL)
    return out


def _tool_payload(res: Any) -> dict[str, Any]:
    sc = getattr(res, "structuredContent", None)
    if isinstance(sc, dict):
        # FastMCP 对非 dict 返回值包成 {"result": ...}；dict 原样
        return sc.get("result", sc) if set(sc.keys()) == {"result"} else sc
    for c in getattr(res, "content", None) or []:
        text = getattr(c, "text", None)
        if text:
            try:
                return json.loads(text)
            except Exception:
                return {"status": "invalid", "summary": text, "outcome": None}
    return {"status": "invalid", "summary": "工具无返回", "outcome": None}


def _outcome_from_dict(d: dict[str, Any]) -> Any:
    from pipeline.step03_rules import RuleOutcome

    plan = Plan.model_validate(d["plan"]) if d.get("plan") else None
    return RuleOutcome(
        plan=plan,
        skip_llm=bool(d.get("skip_llm")),
        early_done=bool(d.get("early_done")),
        rule_hits=list(d.get("rule_hits") or []),
        lyrics_status=d.get("lyrics_status"),
        choose_candidates=list(d.get("choose_candidates") or []),
        answer_text=str(d.get("answer_text") or ""),
        awaiting_choice=bool(d.get("awaiting_choice")),
    )


async def route(ctx: RequestContext, deps: Any) -> Optional[Plan]:
    """返回 Plan → 按第一类直出；返回 None → 走一般问答。"""
    from mcp.shared.memory import create_connected_server_and_client_session

    from mcp_tools import server as mcp_server
    from pipeline import step03_plan

    mcp_server.bind_deps(deps)
    info: dict[str, Any] = {"calls": []}
    ctx.record(3, mcp=info)
    question = ctx.question_orig or ctx.question
    system = [
        {
            "type": "text",
            "text": SYSTEM.format(today=_dt.date.today().isoformat()),
            "cacheable": True,
        }
    ]
    max_tokens = int(deps.cfg.get("mcp_route_max_tokens", 4000))
    max_rounds = int(deps.cfg.get("mcp_route_max_rounds", 2))

    async with create_connected_server_and_client_session(mcp_server.mcp) as session:
        listed = await session.list_tools()
        tools = _anthropic_tools(listed)
        messages: list[dict[str, Any]] = [{"role": "user", "content": question}]
        for rnd in range(1, max_rounds + 1):
            step_key = "mcp_route" if rnd == 1 else f"mcp_route{rnd}"
            blocks, res = await deps.llm.complete_tools(
                "haiku", system, messages, tools, step=step_key, max_tokens=max_tokens
            )
            ctx.note_llm(step_key, res)
            uses = [b for b in blocks if b.get("type") == "tool_use"]
            if not uses:
                info["decision"] = "no_tool"
                return None
            use = uses[0]
            name = str(use.get("name") or "")
            args = dict(use.get("input") or {})
            call = {"round": rnd, "tool": name, "args": args}
            info["calls"].append(call)
            if name == GENERAL_TOOL["name"]:
                info["decision"] = "general"
                return None
            tres = await session.call_tool(name, args)
            payload = _tool_payload(tres)
            status = str(payload.get("status") or "invalid")
            call.update(status=status, canonical=payload.get("canonical"), summary=payload.get("summary"))
            if status in ("ok", "not_found", "choose") and payload.get("outcome"):
                info["decision"] = name
                info["status"] = status
                outcome = _outcome_from_dict(payload["outcome"])
                plan = step03_plan.commit_rule_outcome(ctx, deps, outcome)
                ctx.record(3, mcp=info)
                return plan
            # invalid：原因交回大模型重试
            messages.append({"role": "assistant", "content": blocks})
            messages.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": use.get("id"),
                            "content": str(payload.get("summary") or "核对不过"),
                            "is_error": True,
                        }
                    ],
                }
            )
    info["decision"] = "invalid_fallback"
    return None
