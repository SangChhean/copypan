# -*- coding: utf-8 -*-
"""
「生机关联的进展」识别与输出。

资料：back_qa/qa_data/organic_advance.json（list，每条 name=词条、title=文章名、content=整篇纲目）。
同一 title 可能对应多个 name（如「帐幕」「圣殿」→「帐幕与殿」），同一 name 也可能对应多篇（「圣经」→ 两篇）。

对外：
- prefilter(question)                   本地关键词预筛（零成本）
- judge(question, pre, call_llm)        Haiku 语义判断（失败一律返回 None，调用方照原流程）
- format_articles(titles, ...)          按 markdown 段落格式输出纲目原文
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Awaitable, Callable

from back_qa.qa.translation_service import to_simplified, to_traditional

logger = logging.getLogger("qa")

DATA_PATH = Path(__file__).resolve().parents[1] / "qa_data" / "organic_advance.json"

MAX_ARTICLES = 3
JUDGE_TIMEOUT_S = float(os.environ.get("QA_ORGANIC_JUDGE_TIMEOUT", "8"))
JUDGE_MAX_TOKENS = 400
TRUNCATED_NOTE = "（本次最多输出 3 篇，其余词条请分开提问。）"

# 单字词条的排除词：单字落在任一排除词之内时，不算命中该词条
SINGLE_CHAR_EXCLUDE: dict[str, list[str]] = {
    "信": ["信息", "相信", "书信", "信徒"],
    "约": ["新约", "旧约", "约翰", "约壹", "约贰", "约叁", "约伯", "约书亚", "约拿", "约珥", "约瑟", "约柜", "约但"],
}

# 中日韩文字（含扩展 A、兼容汉字、假名、谚文）
_CJK_RE = re.compile(r"[㐀-䶿一-鿿豈-﫿぀-ヿ가-힯]")


# ---------------------------------------------------------------------------
# 资料加载（模块加载时读入一次）
# ---------------------------------------------------------------------------

def _load_entries(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"organic_advance 资料格式错误（应为 list）：{path}")
    out: list[dict] = []
    for item in data:
        name = str(item.get("name", "")).strip()
        title = str(item.get("title", "")).strip()
        content = str(item.get("content", ""))
        if name and title and content.strip():
            out.append({"name": name, "title": title, "content": content})
    return out


ENTRIES: list[dict] = _load_entries(DATA_PATH)

# title → content（同一 title 的 content 相同，取首条）；保持资料顺序
TITLE_CONTENT: dict[str, str] = {}
# title → 对应的全部 name（资料顺序）
TITLE_NAMES: dict[str, list[str]] = {}
# name → 对应的全部 title（资料顺序）
NAME_TITLES: dict[str, list[str]] = {}
for _e in ENTRIES:
    TITLE_CONTENT.setdefault(_e["title"], _e["content"])
    _names = TITLE_NAMES.setdefault(_e["title"], [])
    if _e["name"] not in _names:
        _names.append(_e["name"])
    _titles = NAME_TITLES.setdefault(_e["name"], [])
    if _e["title"] not in _titles:
        _titles.append(_e["title"])

ALL_TITLES: list[str] = list(TITLE_CONTENT.keys())
# 按长度从长到短，长度相同按资料顺序
_NAMES_BY_LEN: list[str] = sorted(NAME_TITLES.keys(), key=len, reverse=True)


def _in_excluded_word(text: str, pos: int, char: str) -> bool:
    """text[pos] 这个单字是否落在 SINGLE_CHAR_EXCLUDE[char] 的某个排除词之内。"""
    for word in SINGLE_CHAR_EXCLUDE.get(char, []):
        start = 0
        while True:
            w = text.find(word, start)
            if w < 0 or w > pos:
                break
            if w <= pos < w + len(word):
                return True
            start = w + 1
    return False


def _candidate(title: str) -> dict:
    return {"title": title, "names": list(TITLE_NAMES.get(title, []))}


# ---------------------------------------------------------------------------
# 1. 预筛
# ---------------------------------------------------------------------------

def prefilter(question: str) -> dict | None:
    """
    本地预筛：
    - 无中日韩文字 → 视为英文：{"lang":"en","candidates": 全部文章}
    - 中文：在简体化的问题中找词条（长词优先，已被覆盖的位置不再匹配短词）；
      无命中 → None；有 → {"lang":"zh","traditional":bool,"candidates":[...]}
    candidates 每项为 {"title", "names"}，按 title 去重，保持在问题中出现的先后顺序。
    """
    q = question or ""
    if not _CJK_RE.search(q):
        return {"lang": "en", "candidates": [_candidate(t) for t in ALL_TITLES]}

    q_simp = to_simplified(q)
    covered = [False] * len(q_simp)
    hits: list[tuple[int, str]] = []  # (位置, name)
    for name in _NAMES_BY_LEN:
        start = 0
        while True:
            pos = q_simp.find(name, start)
            if pos < 0:
                break
            end = pos + len(name)
            if len(name) == 1 and _in_excluded_word(q_simp, pos, name):
                start = pos + 1
                continue
            if not any(covered[pos:end]):
                for i in range(pos, end):
                    covered[i] = True
                hits.append((pos, name))
            start = pos + 1

    if not hits:
        return None

    hits.sort(key=lambda h: h[0])
    titles: list[str] = []
    for _pos, name in hits:
        for t in NAME_TITLES.get(name, []):
            if t not in titles:
                titles.append(t)

    return {
        "lang": "zh",
        "traditional": q != q_simp,
        "candidates": [_candidate(t) for t in titles],
    }


# ---------------------------------------------------------------------------
# 2. Haiku 判断
# ---------------------------------------------------------------------------

CallLLM = Callable[..., Awaitable[tuple[str, Any]]]


def _format_candidates(candidates: list[dict]) -> str:
    lines = []
    for c in candidates:
        names = "、".join(c.get("names") or [])
        lines.append(f"- {c['title']}（{names}）" if names else f"- {c['title']}")
    return "\n".join(lines)


async def judge(question: str, pre: dict, call_llm: CallLLM) -> dict | None:
    """
    用 Haiku 判断是否在问「在职事中的进展」。
    返回 {"titles","remaining","truncated","usage","lang","traditional"}；
    不是进展问题、或任何异常 / 解析失败 / 超时 → None（调用方照原流程）。
    """
    try:
        from back_qa.qa.prompts import ORGANIC_ADVANCE_DETECTION
        from back_qa.qa.qa_service import STEP3_MODEL, _safe_parse_json

        candidates = list((pre or {}).get("candidates") or [])
        if not candidates:
            return None
        allowed = {c["title"] for c in candidates}

        prompt = ORGANIC_ADVANCE_DETECTION.format(
            candidates=_format_candidates(candidates),
            question=question,
        )
        raw, usage = await asyncio.wait_for(
            call_llm(prompt, STEP3_MODEL, 0, JUDGE_MAX_TOKENS),
            timeout=JUDGE_TIMEOUT_S,
        )

        parsed = _safe_parse_json(raw or "")
        if not parsed:
            logger.warning("[QA] 进展判断 JSON 解析失败，raw=%s", (raw or "")[:200])
            return None

        if parsed.get("is_progression") is not True:
            return None

        raw_titles = parsed.get("titles") or []
        if not isinstance(raw_titles, list):
            logger.warning("[QA] 进展判断 titles 不是数组：%r", raw_titles)
            return None
        titles: list[str] = []
        for t in raw_titles:
            t = str(t).strip()
            if t in allowed and t not in titles:
                titles.append(t)
        if not titles:
            return None

        truncated = len(titles) > MAX_ARTICLES
        titles = titles[:MAX_ARTICLES]

        remaining = parsed.get("remaining_question") or ""
        remaining = str(remaining).strip() if isinstance(remaining, str) else ""

        logger.info(
            "[QA] 进展判断命中 titles=%s truncated=%s remaining=%s",
            titles, truncated, remaining[:80],
        )
        return {
            "titles": titles,
            "remaining": remaining,
            "truncated": truncated,
            "usage": usage,
            "lang": pre.get("lang", "zh"),
            "traditional": bool(pre.get("traditional", False)),
        }
    except asyncio.TimeoutError:
        logger.warning("[QA] 进展判断超时（%ss），照原流程", JUDGE_TIMEOUT_S)
        return None
    except Exception as e:
        logger.warning("[QA] 进展判断失败，照原流程: %s", e)
        return None


# ---------------------------------------------------------------------------
# 3. 输出格式
# ---------------------------------------------------------------------------

def _format_one(title: str) -> str:
    content = TITLE_CONTENT[title]
    lines = [ln.rstrip() for ln in content.splitlines()]
    body = "\n\n".join(ln for ln in lines if ln.strip())
    return f"### 【生机关联的进展】{title}\n\n{body}"


def format_articles(titles: list[str], traditional: bool = False, truncated: bool = False) -> str:
    """
    纲目原文转 markdown：每篇标题行 + 各行以空行分隔；多篇以 "---" 分隔。
    traditional=True 时整段转繁体；truncated=True 时末尾加提示。
    """
    parts = [_format_one(t) for t in titles if t in TITLE_CONTENT]
    text = "\n\n---\n\n".join(parts)
    if truncated:
        text = f"{text}\n\n{TRUNCATED_NOTE}" if text else TRUNCATED_NOTE
    if traditional and text:
        text = to_traditional(text)
    return text
