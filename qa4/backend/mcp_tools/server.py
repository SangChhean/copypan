# -*- coding: utf-8 -*-
"""PanAI 4.0 问答 MCP server：第一类 6 个工具（进展待定）。

每个工具只做两件事：
1. 把大模型填好的参数拼成标准写法；
2. 交给现有规则层（apply_rule_plan / 歌词查询）核对、规范化，得到与规则模式完全相同的 Plan。

工具不显示原文，只返回：status、给大模型的一句摘要（summary）、以及供后端接续的 outcome。
取资料、显示卡片仍由后端 step06 与前端负责（与规则模式同一套代码）。

运行方式：
- 后端进程内：mcp_tools.client 用内存传输（in-memory）连接本 server，走完整 MCP 协议。
- 独立进程（stdio）：python -m mcp_tools.server（见 __main__），供其他 MCP 客户端使用。
"""

from __future__ import annotations

import asyncio
import functools
import re
from pathlib import Path
from typing import Any, Optional

from mcp.server.fastmcp import FastMCP

SERVER_NAME = "panai-qa4"

mcp = FastMCP(SERVER_NAME)

_DEPS: Any = None


def _threaded(fn):
    """工具内是同步查表：放后台线程执行，不卡住后端同时处理的其他请求。"""

    @functools.wraps(fn)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        return await asyncio.to_thread(fn, *args, **kwargs)

    return wrapper


def bind_deps(deps: Any) -> None:
    """后端启动后绑定流水线依赖（bible、feasts、life_books、cfg 等）。"""
    global _DEPS
    _DEPS = deps


def _deps() -> Any:
    if _DEPS is None:
        raise RuntimeError("MCP server 未绑定 deps")
    return _DEPS


# ---------------------------------------------------------------- 公共


def _outcome_dict(o: Any) -> dict[str, Any]:
    return {
        "plan": o.plan.model_dump() if o.plan is not None else None,
        "skip_llm": bool(o.skip_llm),
        "early_done": bool(o.early_done),
        "rule_hits": list(o.rule_hits or []),
        "lyrics_status": o.lyrics_status,
        "choose_candidates": list(o.choose_candidates or []),
        "answer_text": o.answer_text or "",
        "awaiting_choice": bool(o.awaiting_choice),
    }


def _early(text: str, *, main_type: str, source: str) -> dict[str, Any]:
    """工具内核对不过：本轮结束，直接把说明给用户（与规则早退同一形状）。"""
    from pipeline.schemas import Plan, SubQuestion

    plan = Plan(
        main_type=main_type,
        source=source,
        understanding=text,
        subquestions=[SubQuestion(text=text, qtype=main_type)],
    )
    return {
        "plan": plan.model_dump(),
        "skip_llm": True,
        "early_done": True,
        "rule_hits": [],
        "lyrics_status": None,
        "choose_candidates": [],
        "answer_text": text,
        "awaiting_choice": False,
    }


def _run_rules(canonical: str, expect_type: str) -> dict[str, Any]:
    """标准写法 → 现有规则层。命中预期题型 → ok；早退（超出范围、多选）→ 照规则文案；否则 invalid。"""
    from pipeline.step03_rules import apply_rule_plan

    d = _deps()
    o = apply_rule_plan(canonical, canonical, d, bible=getattr(d, "bible", None))
    out = _outcome_dict(o)
    if o.early_done:
        status = "choose" if o.awaiting_choice else "not_found"
        return {"status": status, "canonical": canonical, "summary": o.answer_text or "", "outcome": out}
    if o.skip_llm and o.plan is not None and o.plan.main_type == expect_type:
        return {
            "status": "ok",
            "canonical": canonical,
            "summary": f"已取出「{canonical}」，系统会直接显示给用户。",
            "outcome": out,
        }
    return {
        "status": "invalid",
        "canonical": canonical,
        "summary": f"「{canonical}」核对不过，请检查参数（书名、篇号、经节写法等）后重试，或改按一般问题处理。",
        "outcome": None,
    }


def _int(v: Any) -> Optional[int]:
    try:
        return int(str(v).strip())
    except Exception:
        return None


# ---------------------------------------------------------------- 1 生命读经


@mcp.tool()
@_threaded
def get_life_study(book: str, message_number: int) -> dict[str, Any]:
    """取生命读经某一篇的原文，由系统原样显示。

    用于：用户要看某卷书的生命读经某一篇，例如「罗马书生命读经第3篇」「我想看创世记生命读经第一篇」。
    book：圣经书卷全名，如「罗马书」「创世记」（不要带「生命读经」）。
    message_number：篇号，阿拉伯数字。
    用户没说篇号、或是问生命读经的内容/意义时，不要用本工具。
    """
    d = _deps()
    b = re.sub(r"生命读经$", "", (book or "").strip())
    n = _int(message_number)
    title = f"{b}生命读经"
    row = next((x for x in (getattr(d, "life_books", None) or []) if x.get("book_title") == title), None)
    if row is None:
        return {
            "status": "invalid",
            "canonical": title,
            "summary": f"没有「{title}」，请用圣经书卷全名重试。",
            "outcome": None,
        }
    total = _int(row.get("message_count"))
    if n is None or n < 1 or (total and n > total):
        text = f"{title}共 {total} 篇，没有第 {n} 篇。"
        return {"status": "not_found", "canonical": title, "summary": text, "outcome": _early(text, main_type="生命读经", source="mcp_tool")}
    return _run_rules(f"{title}第{n}篇", "生命读经")


# ---------------------------------------------------------------- 2 节期纲目

_FEAST_NAMES = (
    "春季长老训练、国殇节特会、夏季训练、秋季长老训练、冬季训练、国际华语特会、"
    "感恩节特会、感恩节相调特会、安那翰春季全时间训练、安那翰秋季全时间训练、安那翰全时间训练"
)


@mcp.tool()
@_threaded
def get_feast_outline(year: int, feast: str, message_number: Optional[int] = None) -> dict[str, Any]:
    """取节期（训练、特会）纲目原文，由系统原样显示。

    用于：「2020年夏季训练纲目第三篇」「98冬训第六篇」「去年夏训第三篇」这类问法。
    year：四位公元年份。「去年」「前年」等请按今天的日期换算成年份；「98」即 1998。
    feast：节期名称，必须是以下之一：春季长老训练、国殇节特会、夏季训练、秋季长老训练、冬季训练、国际华语特会、
    感恩节特会、感恩节相调特会、安那翰春季全时间训练、安那翰秋季全时间训练、安那翰全时间训练。
    「夏训」=夏季训练，「冬训」=冬季训练，「秋季长老训练」「春季长老训练」照写。
    message_number：篇号（阿拉伯数字）；用户没说篇号时不填。
    """
    y = _int(year)
    f = (feast or "").strip()
    if not y or not f:
        return {"status": "invalid", "canonical": "", "summary": "缺少年份或节期名称。", "outcome": None}
    n = _int(message_number) if message_number not in (None, "") else None
    canonical = f"{y}年{f}纲目" + (f"第{n}篇" if n else "")
    res = _run_rules(canonical, "节期纲目")
    if res["status"] != "ok" or not n:
        return res
    # 先核对这一场在不在资料里、篇号有没有超出，再交给取资料
    loc = ((res["outcome"] or {}).get("plan") or {}).get("locator") or {}
    text = _feast_check(y, str(loc.get("feast_month") or ""), n, f)
    if text:
        return {
            "status": "not_found",
            "canonical": canonical,
            "summary": text,
            "outcome": _early(text, main_type="节期纲目", source="mcp_tool"),
        }
    return res


def _feast_check(year: int, month_code: str, n: int, feast: str) -> Optional[str]:
    """用取资料同一份节期索引核对；有问题返回给用户的说明，没问题返回 None。"""
    if not month_code:
        return None
    t = getattr(_deps(), "targeted", None)
    try:
        from retrieval.reading_json import resolve_feast_message_id

        root = getattr(t, "reading_json_dir", None)
        supp = getattr(t, "reading_json_supplement_dir", None)
        name = t.feast_name(year, month_code) if t is not None else None
        _mid, err = resolve_feast_message_id(
            int(year),
            month_code,
            int(n),
            feast_name=name,
            root=Path(root) if root else None,
            supplement_dir=Path(supp) if supp else None,
            include_supplement=bool(getattr(t, "include_reading_supplement", True)),
        )
    except Exception:
        return None  # 索引不可用时交给取资料那一步
    if not err:
        return None
    label = name or f"{year}年{feast}"
    if "没有这一场" in err:
        return f"目前资料中没有{label}。"
    m = re.search(r"只有\s*(\d+)\s*篇", err)
    if m:
        return f"{label}共 {m.group(1)} 篇，没有第 {n} 篇。"
    return None


# ---------------------------------------------------------------- 3 经文


@mcp.tool()
@_threaded
def get_verse(reference: str) -> dict[str, Any]:
    """取恢复本经文，由系统原样显示（可切换繁体与英文）。

    用于：用户要看经文本身，例如「约三16」「创一1～5」「罗马书第八章」「约翰福音哪节讲到神爱世人」。
    reference：标准经节出处，用书卷简称加 章:节，例如「约3:16」「创1:1-5」「罗8」「林前15」。
    用户只记得经文内容时，请先根据经文内容判断是哪一节，再填出处。
    用户问经文的意思、解释时，不要用本工具。
    """
    ref = (reference or "").strip()
    if not ref:
        return {"status": "invalid", "canonical": "", "summary": "缺少经节出处。", "outcome": None}
    return _run_rules(ref, "经文")


# ---------------------------------------------------------------- 4 经文注解


@mcp.tool()
@_threaded
def get_verse_notes(reference: str, note_number: Optional[int] = None) -> dict[str, Any]:
    """取某节经文的恢复本注解，由系统原样显示。

    用于：「约三16的注解」「罗八28注2」「神爱世人那节经文的注解」。
    reference：单节经文出处，如「约3:16」「罗8:28」。用户只记得经文内容时，先判断是哪一节。
    note_number：第几条注解（阿拉伯数字）；用户没指定时不填，系统显示这节的全部注解。
    按主题找注解（如「生命相关的注解」）请用 search_topic_notes。
    """
    ref = (reference or "").strip()
    if not ref:
        return {"status": "invalid", "canonical": "", "summary": "缺少经节出处。", "outcome": None}
    n = _int(note_number) if note_number not in (None, "") else None
    canonical = f"{ref}注{n}" if n else f"{ref}的注解"
    return _run_rules(canonical, "注解")


# ---------------------------------------------------------------- 5 查注解（主题）


@mcp.tool()
@_threaded
def search_topic_notes(topic: str) -> dict[str, Any]:
    """按主题找恢复本注解，由系统原样显示。

    用于：「生命相关的注解」「有哪些注解讲到基督的身体」「关于称义的注解」。
    topic：主题词，简短名词，如「生命」「基督的身体」「称义」「召会」。
    有具体经节出处时请用 get_verse_notes。
    """
    t = (topic or "").strip()
    if not t:
        return {"status": "invalid", "canonical": "", "summary": "缺少主题词。", "outcome": None}
    res = _run_rules(f"{t}相关的注解", "注解")
    if res["status"] == "ok":
        loc = ((res["outcome"] or {}).get("plan") or {}).get("locator") or {}
        if not loc.get("note_topic"):
            return {"status": "invalid", "canonical": res["canonical"], "summary": "主题词核对不过。", "outcome": None}
    return res


# ---------------------------------------------------------------- 6 诗歌

_SERIES_CANON = {"big": "大本诗歌", "sup": "补充本诗歌", "fu": "诗歌附", "child": "儿童诗歌"}


@mcp.tool()
@_threaded
def get_hymn(series: Optional[str] = None, number: Optional[int] = None, lyric: Optional[str] = None) -> dict[str, Any]:
    """取整首诗歌，由系统原样显示。两种查法二选一：

    1. 按首数：series + number。series 取值 big（大本，默认）、sup（补充本）、fu（诗歌附）、child（儿童诗歌）。
       例如「诗歌第15首」→ series=big, number=15；「补充本第十二首」→ series=sup, number=12。
    2. 按歌词：lyric 填用户给的那句歌词原文（只填歌词本身，不要加别的字）。
       例如「有一首唱『自基督来住在我心』的诗歌」→ lyric=自基督来住在我心。
    用户问诗歌讲的是什么真理、意义时，不要用本工具。
    """
    d = _deps()
    ly = (lyric or "").strip().strip("「」『』\"'“”")
    if ly:
        from hymn.lyrics import find_lyrics
        from pipeline.step03_rules import RuleOutcome, _apply_lyrics_found

        found = find_lyrics(ly)
        status = str(found.get("status") or "")
        matches = list(found.get("matches") or [])
        if status.startswith("found") and matches:
            o = _apply_lyrics_found(RuleOutcome(), dict(getattr(d, "cfg", None) or {}), ly, status, matches)
            out = _outcome_dict(o)
            if o.awaiting_choice:
                return {"status": "choose", "canonical": ly, "summary": o.answer_text, "outcome": out}
            loc = (o.plan.locator if o.plan else None)
            label = f"{_SERIES_CANON.get(getattr(loc, 'hymn_series', '') or 'big', '诗歌')}第{getattr(loc, 'hymn_number', '')}首"
            return {"status": "ok", "canonical": label, "summary": f"按歌词找到{label}，系统会直接显示给用户。", "outcome": out}
        text = f"没有找到含「{ly}」的诗歌。"
        return {"status": "not_found", "canonical": ly, "summary": text, "outcome": _early(text, main_type="诗歌", source="mcp_tool")}
    s = (series or "big").strip() or "big"
    if s not in _SERIES_CANON:
        s = {"大本": "big", "补充本": "sup", "诗歌附": "fu", "儿童诗歌": "child"}.get(s, "big")
    n = _int(number)
    if not n:
        return {"status": "invalid", "canonical": "", "summary": "缺少诗歌首数或歌词。", "outcome": None}
    if s != "child":
        try:
            from hymn.catalog import get_catalog

            cat = get_catalog()
            cat.ensure_loaded()
            nums = cat.numbers(s)
            if nums and n not in nums:
                text = f"{_SERIES_CANON[s]}没有第 {n} 首。"
                return {"status": "not_found", "canonical": f"{_SERIES_CANON[s]}第{n}首", "summary": text, "outcome": _early(text, main_type="诗歌", source="mcp_tool")}
        except Exception:
            pass  # 目录不可用时交给规则层核对
    return _run_rules(f"{_SERIES_CANON[s]}第{n}首", "诗歌")


TOOL_NAMES = ("get_life_study", "get_feast_outline", "get_verse", "get_verse_notes", "search_topic_notes", "get_hymn")


if __name__ == "__main__":  # pragma: no cover - 独立 stdio 运行
    import json
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

    class _D:  # 只含第一类工具需要的轻量依赖
        pass

    from config import load_config_json
    from config.settings import get_settings

    st = get_settings()
    dd = _D()
    dd.cfg = load_config_json("pipeline.json")
    try:
        from scripture.bible_text import BibleText

        dd.bible = BibleText(st.bible_dir)
    except Exception:
        dd.bible = None
    dd.feasts = json.loads((Path(st.lookup_dir) / "feasts.json").read_text(encoding="utf-8"))
    dd.life_books = json.loads((Path(st.lookup_dir) / "life_books.json").read_text(encoding="utf-8"))
    bind_deps(dd)
    mcp.run("stdio")
