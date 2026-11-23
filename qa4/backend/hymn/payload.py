# -*- coding: utf-8 -*-
"""诗歌 hymn_data SSE 载荷（供前端 HymnMessage）。"""

from __future__ import annotations

import re
from typing import Any, Optional

from hymn.format import (
    convert_stanzas_traditional,
    parse_hymn_stanzas,
    strip_duplicate_title_line,
)
from hymn.parse import SERIES_LABEL

# 索引 reference 样例：「（英 1　西 1）」「（英 2）」；无独立英/西数字段
_REF_EN = re.compile(r"英\s*(\d+)")
_REF_ES = re.compile(r"西\s*(\d+)")


def _series_zh(series: str) -> str:
    s = (series or "").strip()
    if s in SERIES_LABEL:
        return SERIES_LABEL[s]
    if "补充" in s:
        return "补充本"
    if "附" in s:
        return "诗歌附"
    if s in {"诗歌", "大本"}:
        return "大本"
    return s or "大本"


def parse_hymn_reference(raw: Any) -> dict[str, Any]:
    """从 reference 字符串解析英/西首数；缺则字段为 None（不造数）。"""
    s = str(raw or "").strip()
    en = es = None
    if s:
        m = _REF_EN.search(s)
        if m:
            en = int(m.group(1))
        m2 = _REF_ES.search(s)
        if m2:
            es = int(m2.group(1))
    return {"reference": s, "number_en": en, "number_es": es}


def _to_tw(text: str) -> str:
    if not (text or "").strip():
        return text or ""
    try:
        from core.translate import to_traditional

        return to_traditional(text)
    except Exception:
        return text or ""


def build_hymn_data(
    targeted: Optional[dict[str, Any]],
    *,
    plan: Any = None,
) -> Optional[dict[str, Any]]:
    """从定向诗歌结果构造 {hymns, notes}；无块则 None（留给 not_found 文案）。

    歌词组装：去掉与标题重复的首行；附带节结构与繁体字段（前端瞬间切换，不发翻译）。
    """
    t = targeted or {}
    blocks = list(t.get("blocks") or [])
    meta = dict(t.get("meta") or {})
    notes = [str(x) for x in (meta.get("notes") or []) if x]
    hymns: list[dict[str, Any]] = []

    # 优先：每个成功块一首
    for b in blocks:
        if not isinstance(b, dict):
            continue
        text_raw = str(b.get("text") or "")
        if not text_raw.strip():
            continue
        series = str(b.get("series") or "")
        number = b.get("hymn_number")
        if number is None and plan and getattr(plan, "locator", None):
            number = plan.locator.hymn_number
            series = series or (plan.locator.hymn_series or "big")
        # ES 中文系列名 → 展示名
        series_zh = _series_zh(series)
        xref = parse_hymn_reference(b.get("reference"))
        name = str(b.get("name") or b.get("book_title") or "")
        title = str(b.get("title") or b.get("message_title") or "")
        text = strip_duplicate_title_line(text_raw, name=name, title=title)
        stanzas = parse_hymn_stanzas(text)
        stanzas_tw = convert_stanzas_traditional(stanzas)
        text_tw = _to_tw(text)
        row = {
            "series": series,
            "series_zh": series_zh,
            "series_zh_tw": _to_tw(series_zh),
            "hymn_number": int(number) if number is not None else None,
            "number_zh": int(number) if number is not None else None,
            "name": name,
            "name_zh_tw": _to_tw(name),
            "title": title,
            "title_zh_tw": _to_tw(title),
            "text": text,
            "text_zh_tw": text_tw,
            "stanzas": stanzas,
            "stanzas_zh_tw": stanzas_tw,
            "reference": xref["reference"],
            "reference_zh_tw": _to_tw(xref["reference"]),
            "number_en": xref["number_en"],
            "number_es": xref["number_es"],
            # 可用语言（通用契约；诗歌不含 en）
            "langs": ["zh", "zh_tw"],
        }
        hymns.append(row)

    # 无正文时不发 hymn_data（留给 not_found / 文案）
    if not hymns:
        return None
    return {"hymns": hymns, "notes": notes, "langs": ["zh", "zh_tw"]}
