# -*- coding: utf-8 -*-
"""节期纲目：ES outline_feasts 块 → 单篇白名单 HTML（仅纲目行；独立 feast-* class）。"""

from __future__ import annotations

import re
from typing import Any, Optional

from retrieval.life_html import (
    LifeSegment,
    _DUJING_SPLIT_RE,
    _is_dujing_line,
    escape_text,
    is_empty_dujing_line,
    outline_level,
)
from retrieval.reading_dujing import is_dujing_block  # E2：文本判定，不依赖 b_read

_LEAD_SPACE = re.compile(r"^[\s\u3000]+")


def strip_feast_prefix(text: str, book_title: str, message_title: str) -> str:
    """去掉每块重复的「书名　篇题」前缀。"""
    t = text or ""
    bt = (book_title or "").strip()
    mt = (message_title or "").strip()
    for pref in (
        f"{bt}\u3000{mt}",
        f"{bt} {mt}",
        f"{bt}{mt}",
        bt,
    ):
        if pref and t.startswith(pref):
            t = t[len(pref) :]
            break
    return t.lstrip("\r\n \t\u3000")


def outline_lines_from_docs(
    docs: list[dict[str, Any]],
    *,
    book_title: str,
    message_title: str,
) -> list[str]:
    lines: list[str] = []
    for d in docs:
        body = strip_feast_prefix(str(d.get("text") or ""), book_title, message_title)
        for raw in body.splitlines():
            ln = raw.strip()
            if ln:
                lines.append(ln)
    return lines


def segments_from_feast_docs(
    docs: list[dict[str, Any]],
    *,
    book_title: str,
    message_title: str,
) -> list[LifeSegment]:
    """篇题 + 可选读经行 + 纲目行。

    读经：E0/E2 按文本前缀判定（「读经/讀經」），level 一律 0，不依赖 ES type=b_read。
    outline_feasts 源常无读经行。
    """
    segs: list[LifeSegment] = []
    title = (message_title or "").strip()
    if title:
        segs.append(LifeSegment(kind="title", text=title, level=0))
    for ln in outline_lines_from_docs(docs, book_title=book_title, message_title=message_title):
        bare = _LEAD_SPACE.sub("", ln)
        # is_dujing_block 覆盖中文读经；英文 Scripture Reading 在 outline_feasts 单语源较少见
        if is_dujing_block(bare, "") or _is_dujing_line(bare):
            if is_empty_dujing_line(bare):
                continue
            segs.append(LifeSegment(kind="body", text=bare, level=0))
            continue
        segs.append(LifeSegment(kind="outline", text=bare, level=outline_level(bare)))
    return segs


def render_feast_display_html(segments: list[LifeSegment], *, message_title: str = "") -> str:
    """节期专用白名单 HTML：feast-title / feast-outline / feast-levelN / feast-dujing。

    不输出 text-align:center 内联样式；居中仅由前端 .feast-title 控制篇题。
    """
    parts: list[str] = []
    title = (message_title or "").strip()
    if not title:
        for s in segments:
            if s.kind == "title":
                title = s.text
                break
    if title:
        parts.append(f'<h3 class="feast-title">{escape_text(title)}</h3>')
    for s in segments:
        if s.kind == "title":
            continue
        if s.kind == "outline":
            lv = int(s.level or 0)
            parts.append(
                f'<div class="feast-outline feast-level{lv}">{escape_text(s.text)}</div>'
            )
        elif s.kind == "body":
            if is_empty_dujing_line(s.text):
                continue
            if _is_dujing_line(s.text):
                raw = (s.text or "").strip()
                m = _DUJING_SPLIT_RE.match(raw)
                if m and (m.group(2) or "").strip():
                    label, rest = m.group(1), m.group(2).strip()
                    parts.append(
                        f'<div class="feast-dujing">'
                        f'<span class="feast-dujing-label">{escape_text(label)}：</span>'
                        f"{escape_text(rest)}</div>"
                    )
                else:
                    continue
            else:
                # 节期纲目不应有正文段；若有则按纲目行处理
                parts.append(f'<div class="feast-outline feast-level0">{escape_text(s.text)}</div>')
    return "\n".join(parts)


def feast_message_to_block(
    docs: list[dict[str, Any]],
    *,
    book_title: str,
    message_title: str,
    message_number: int,
    year: Optional[int] = None,
    month_code: Optional[str] = None,
) -> dict[str, Any]:
    segs = segments_from_feast_docs(docs, book_title=book_title, message_title=message_title)
    html = render_feast_display_html(segs, message_title=message_title)
    return {
        "index": "feast_html",
        "id": f"feast_{year or ''}_{month_code or ''}_{message_number}",
        "order": 0,
        "book_title": book_title,
        "message_title": message_title,
        "message_number": int(message_number),
        "year": year,
        "month_code": month_code,
        "html": html,
        "text": "",
        "segments": [{"kind": s.kind, "text": s.text, "level": s.level} for s in segs],
        "source": "outline_feasts",
    }
