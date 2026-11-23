# -*- coding: utf-8 -*-
"""第 2 步：有历史才做。历史取最近 3 轮，每轮回答只取前 300 字；Haiku 改写；失败用原问题。

与 3.0 差异：
- 3.0 只把最近 3 轮「问题」塞进概念抽取；qa4 改写提示含问答。
- 定向直出类上一轮（经文/注解/诗歌/生命读经/节期纲目/话题注解）不进改写上下文。
- 改写守卫：结果凭空引入出处/诗歌编号/篇号/年份且原句无指代 → 丢弃改写。
"""

from __future__ import annotations

import re
from typing import Any, Optional

from pipeline.context import RequestContext
from pipeline.schemas import TARGETED_TYPES

# 指代 / 追问痕迹：有则允许改写承接上文。
# 「这块」是话题口语（生命这块…），不把其中的「这」当成跨轮指代。
_DEIXIS_RE = re.compile(
    r"(上面|刚才|以上|上述|前述|前面|这个|那个|这些|那些|"
    r"为什么呢|怎么说呢|第二点|下一点|再说|继续|同上|还是|"
    r"这(?!块)|那(?![边块])|它|其|该|此|祂|她|他|"
    r"呢\s*$)"
)

# 年份（节期）：19xx / 20xx，可带「年」
_YEAR_RE = re.compile(r"(?:19|20)\d{2}\s*年?")

# 生命读经篇号
_LIFE_MSG_RE = re.compile(
    r"(?:第\s*[0-9０-９〇零一二三四五六七八九十百千两廿卅]+\s*[篇章课]"
    r"|[0-9０-９〇零一二三四五六七八九十百千两廿卅]+\s*[篇章课]"
    r"|生命读经\s*[0-9０-９〇零一二三四五六七八九十百千两廿卅]+)"
)

# 注 N（单条注解编号）
_NOTE_NUM_RE = re.compile(r"注\s*[0-9０-９一二三四五六七八九十百]+")


def build_history(history: list[dict[str, Any]], *, turns: int, answer_chars: int) -> list[dict[str, str]]:
    recent = list(history or [])[-max(0, int(turns)) :] if turns else []
    return [
        {"question": str(h.get("question") or ""), "answer": str(h.get("answer") or "")[: int(answer_chars)]}
        for h in recent
    ]


def history_text(turns: list[dict[str, str]]) -> str:
    return "\n".join(f"问：{t['question']}\n答：{t['answer']}" for t in turns)


def _turn_main_type(turn: dict[str, Any]) -> str:
    return str(turn.get("main_type") or turn.get("mainType") or "").strip()


def _turn_plan_source(turn: dict[str, Any]) -> str:
    return str(turn.get("plan_source") or turn.get("planSource") or "").strip()


def is_targeted_history_turn(turn: dict[str, Any], deps: Any = None) -> bool:
    """上一轮是否定向直出类（不进改写上下文）。"""
    mt = _turn_main_type(turn)
    if mt in TARGETED_TYPES:
        return True
    src = _turn_plan_source(turn)
    if src in {
        "scripture_rule",
        "notes_rule",
        "topic_notes_rule",
        "topic_notes_model",
        "life_rule",
        "feast_rule",
        "hymn_rule",
        "lyrics_rule",
    }:
        return True
    q = str(turn.get("question") or "").strip()
    if not q or deps is None:
        return False
    try:
        from pipeline.step03_rules import apply_rule_plan

        bible = getattr(deps, "bible", None)
        outcome = apply_rule_plan(q, q, deps, bible=bible)
    except Exception:
        return False
    plan = outcome.plan
    src = str(getattr(plan, "source", "") or "") if plan is not None else ""
    if outcome.early_done:
        # lyrics_too_short：任意短问句都会命中，不能当作「定向直出上一轮」
        # （否则「旧问」「上文问」等通用短历史被滤光，step2/traces 空转）
        if src == "lyrics_too_short":
            return False
        return True
    if outcome.skip_llm and plan is not None and str(plan.main_type or "") in TARGETED_TYPES:
        return True
    return False


def filter_history_for_rewrite(
    history: list[dict[str, Any]],
    deps: Any = None,
    *,
    turns: int = 3,
    answer_chars: int = 300,
) -> list[dict[str, str]]:
    """最近 N 轮里去掉定向直出类；保留通用流程问答。"""
    recent = list(history or [])[-max(0, int(turns)) :] if turns else []
    kept: list[dict[str, str]] = []
    for h in recent:
        if is_targeted_history_turn(h, deps):
            continue
        kept.append(
            {
                "question": str(h.get("question") or ""),
                "answer": str(h.get("answer") or "")[: int(answer_chars)],
            }
        )
    return kept


def has_deixis(text: str) -> bool:
    return bool(_DEIXIS_RE.search(text or ""))


def _scripture_keys(text: str, *, bible: Any = None) -> set[str]:
    try:
        from scripture.normalize import KIND_BOOK, parse_refs

        refs = parse_refs(text or "", bible=bible, validate=False)
    except Exception:
        return set()
    keys: set[str] = set()
    for r in refs or []:
        if getattr(r, "kind", None) == KIND_BOOK:
            continue
        try:
            keys.add(r.label())
        except Exception:
            pass
        raw = str(getattr(r, "raw", "") or "").strip()
        if raw:
            keys.add(raw)
    return keys


def _hymn_keys(text: str) -> set[str]:
    try:
        from hymn.parse import parse_hymn_refs

        refs = parse_hymn_refs(text or "")
    except Exception:
        return set()
    return {f"{r.series}:{int(r.number)}" for r in (refs or [])}


def _life_msg_keys(text: str) -> set[str]:
    return {m.group(0) for m in _LIFE_MSG_RE.finditer(text or "")}


def _year_keys(text: str) -> set[str]:
    return {m.group(0).replace(" ", "") for m in _YEAR_RE.finditer(text or "")}


def _note_num_keys(text: str) -> set[str]:
    return {m.group(0).replace(" ", "") for m in _NOTE_NUM_RE.finditer(text or "")}


def rewrite_guard_reason(
    original: str,
    rewritten: str,
    *,
    bible: Any = None,
) -> Optional[str]:
    """若改写凭空引入出处/编号且原句无指代，返回否决原因；否则 None。"""
    orig = (original or "").strip()
    out = (rewritten or "").strip()
    if not out or out == orig:
        return None
    if has_deixis(orig):
        return None

    reasons: list[str] = []
    new_refs = _scripture_keys(out, bible=bible) - _scripture_keys(orig, bible=bible)
    if new_refs:
        reasons.append("经文出处")
    new_hymn = _hymn_keys(out) - _hymn_keys(orig)
    if new_hymn:
        reasons.append("诗歌编号")
    new_life = _life_msg_keys(out) - _life_msg_keys(orig)
    if new_life:
        reasons.append("篇号")
    new_year = _year_keys(out) - _year_keys(orig)
    if new_year:
        reasons.append("年份")
    new_note = _note_num_keys(out) - _note_num_keys(orig)
    if new_note:
        reasons.append("注解编号")
    if not reasons:
        return None
    return "、".join(reasons)


async def run(ctx: RequestContext, deps: Any) -> str:
    cfg = deps.cfg or {}
    turns = filter_history_for_rewrite(
        ctx.history,
        deps,
        turns=int(cfg.get("history_turns", 3)),
        answer_chars=int(cfg.get("history_answer_chars", 300)),
    )
    ctx.history_for_rewrite = turns
    ctx.record(
        2,
        history_turns=len(turns),
        answer_lens=[len(t["answer"]) for t in turns],
        history_filtered=len(ctx.history or []) - len(turns),
    )
    if not turns:
        # 历史全是定向直出或本无可用上文 → 不改写
        ctx.record(2, skipped=True, reason="no_general_history")
        return ctx.question_orig

    tpl = deps.prompts.get("step2")
    prompt = tpl.render(history=history_text(turns), question=ctx.question_orig)
    try:
        res = await deps.llm.complete(
            "haiku",
            "",
            [{"role": "user", "content": prompt}],
            step="step2",
            max_tokens=int(cfg.get("json_max_tokens", 2000)),
        )
        ctx.note_llm("step2", res)
        out = (res.text or "").strip()
        if not out:
            raise ValueError("empty rewrite")
        reason = rewrite_guard_reason(ctx.question_orig, out, bible=getattr(deps, "bible", None))
        if reason:
            ctx.record(2, rewritten_len=len(out), guard_veto=reason, fallback="原问题")
            return ctx.question_orig
        ctx.record(2, rewritten_len=len(out))
        return out
    except Exception as e:
        ctx.degrade(f"step2:{type(e).__name__}")
        ctx.record(2, fallback="原问题")
        return ctx.question_orig
