# -*- coding: utf-8 -*-
"""reading_json blocks → 白名单展示 HTML（life-* / feast-* class，与现网一致）。

- 中文空「读经」标签：简/繁视图不输出；英文视图用同下标 en（Scripture Reading）
- 中文有读经内容：简/繁照常；英文用 en
- English 显示层把 U+3000 规整为普通空格（不改 JSON）
- 繁體：简体文本经 core.translate.to_traditional 再组 HTML
"""
from __future__ import annotations

import re
from typing import Any, Literal, Optional

from retrieval.life_html import (
    _DUJING_SPLIT_RE,
    escape_text,
    is_empty_dujing_line,
)
from retrieval.reading_dujing import (
    is_empty_dujing_label,
    is_en_scripture_text,
    is_zh_dujing_text,
)

Lang = Literal["zh", "zh_tw", "en"]

_IDEOGRAPHIC_SPACE = "\u3000"


def normalize_en_display(text: str) -> str:
    """仅显示层：全角空格 → 普通空格。"""
    return (text or "").replace(_IDEOGRAPHIC_SPACE, " ")


def _to_traditional(text: str) -> str:
    if not (text or "").strip():
        return text or ""
    from core.translate import to_traditional

    return to_traditional(text)


def _block_text(block: dict[str, Any], lang: Lang) -> tuple[str, bool]:
    """返回 (text, used_zh_fallback_for_en)。"""
    if lang == "en":
        en = str(block.get("en") or "")
        if en.strip():
            return normalize_en_display(en), False
        zh = str(block.get("zh") or "")
        return zh, bool(zh.strip())
    zh = str(block.get("zh") or "")
    if lang == "zh_tw":
        return _to_traditional(zh), False
    return zh, False

_EN_FALLBACK_NOTE = "（English 暂无，显示中文）"
_EN_FALLBACK_NOTE_HTML = f'<div class="reading-en-fallback-note">{_EN_FALLBACK_NOTE}</div>'


def _is_dujing_block(block: dict[str, Any]) -> bool:
    zh = str(block.get("zh") or "")
    en = str(block.get("en") or "")
    typ = str(block.get("type") or "")
    if typ in {"b_read", "bible_reading"}:
        return True
    return is_zh_dujing_text(zh) or is_en_scripture_text(en) or is_empty_dujing_label(zh)


def _zh_dujing_empty(block: dict[str, Any]) -> bool:
    zh = str(block.get("zh") or "").strip()
    if not zh:
        # 仅有 en Scripture Reading、无中文读经标签
        return is_en_scripture_text(str(block.get("en") or ""))
    return is_empty_dujing_label(zh) or is_empty_dujing_line(zh)


def _split_dujing_label_rest(text: str, *, lang: Lang) -> tuple[str, str]:
    t = (text or "").strip()
    if lang == "en":
        m = re.match(r"^(Scripture Reading)\s*[:：]?\s*(.*)$", t, re.I | re.S)
        if m:
            return m.group(1), (m.group(2) or "").strip()
        return "Scripture Reading", t
    m = _DUJING_SPLIT_RE.match(t)
    if m:
        return m.group(1), (m.group(2) or "").strip()
    if t in {"读经", "讀經"}:
        return t, ""
    return ("读经" if lang == "zh" else "讀經"), t


def _render_life_dujing(text: str, *, lang: Lang) -> Optional[str]:
    label, rest = _split_dujing_label_rest(text, lang=lang)
    if not rest.strip():
        return None
    return (
        f'<div class="hanging-indent">'
        f'<span class="dujing-label">{escape_text(label)}：</span>'
        f"{escape_text(rest)}</div>"
    )


def _render_feast_dujing(text: str, *, lang: Lang) -> Optional[str]:
    label, rest = _split_dujing_label_rest(text, lang=lang)
    if not rest.strip():
        return None
    return (
        f'<div class="feast-dujing">'
        f'<span class="feast-dujing-label">{escape_text(label)}：</span>'
        f"{escape_text(rest)}</div>"
    )


def render_life_html_from_blocks(blocks: list[dict[str, Any]], *, lang: Lang = "zh") -> str:
    parts: list[str] = []
    en_fallback = False
    for b in blocks or []:
        if not isinstance(b, dict):
            continue
        typ = str(b.get("type") or "")
        lv = int(b.get("level") or 0)
        if _is_dujing_block(b):
            if lang in {"zh", "zh_tw"} and _zh_dujing_empty(b):
                continue
            text, fb = _block_text(b, lang)
            en_fallback = en_fallback or fb
            if not text.strip():
                continue
            # 回退中文时按中文读经样式
            piece = _render_life_dujing(text, lang="zh" if fb else lang)
            if piece:
                parts.append(piece)
            continue
        text, fb = _block_text(b, lang)
        en_fallback = en_fallback or fb
        if not text.strip():
            continue
        if typ == "title":
            parts.append(f'<h3 class="life-title">{escape_text(text)}</h3>')
        elif typ == "heading":
            parts.append(f'<div class="outline level{lv}">{escape_text(text)}</div>')
        else:
            if typ == "heading" or (lang != "en" and lv > 0 and typ not in {"text", "title"}):
                parts.append(f'<div class="outline level{lv}">{escape_text(text)}</div>')
            else:
                parts.append(f'<div class="body">{escape_text(text)}</div>')
    if lang == "en" and en_fallback:
        # 提示放在篇题上方
        if parts and 'class="life-title"' in parts[0]:
            parts.insert(0, _EN_FALLBACK_NOTE_HTML)
        else:
            parts.insert(0, _EN_FALLBACK_NOTE_HTML)
    return "\n".join(parts)


def render_feast_html_from_blocks(blocks: list[dict[str, Any]], *, lang: Lang = "zh") -> str:
    parts: list[str] = []
    en_fallback = False
    for b in blocks or []:
        if not isinstance(b, dict):
            continue
        typ = str(b.get("type") or "")
        lv = int(b.get("level") or 0)
        if _is_dujing_block(b):
            if lang in {"zh", "zh_tw"} and _zh_dujing_empty(b):
                continue
            text, fb = _block_text(b, lang)
            en_fallback = en_fallback or fb
            if not text.strip():
                continue
            piece = _render_feast_dujing(text, lang="zh" if fb else lang)
            if piece:
                parts.append(piece)
            continue
        text, fb = _block_text(b, lang)
        en_fallback = en_fallback or fb
        if not text.strip():
            continue
        if typ == "title":
            parts.append(f'<h3 class="feast-title">{escape_text(text)}</h3>')
        else:
            parts.append(
                f'<div class="feast-outline feast-level{lv}">{escape_text(text)}</div>'
            )
    if lang == "en" and en_fallback:
        parts.insert(0, _EN_FALLBACK_NOTE_HTML)
    return "\n".join(parts)


def life_doc_to_block(doc: dict[str, Any]) -> dict[str, Any]:
    """定向单块：三语 HTML + meta。"""
    blocks = list(doc.get("blocks") or [])
    title = ""
    for b in blocks:
        if isinstance(b, dict) and b.get("type") == "title":
            title = str(b.get("zh") or "")
            break
    html_zh = render_life_html_from_blocks(blocks, lang="zh")
    html_zh_tw = render_life_html_from_blocks(blocks, lang="zh_tw")
    html_en = render_life_html_from_blocks(blocks, lang="en")
    book_no = doc.get("book_no")
    msg_no = doc.get("message_number")
    mid = str(doc.get("id") or f"life_{book_no}-{msg_no}")
    return {
        "index": "life_html",
        "id": mid,
        "order": 0,
        "book_title": _book_title_from_doc(doc),
        "message_title": title,
        "message_number": int(msg_no or 0),
        "book_no": int(book_no or 0),
        "html": html_zh,
        "html_zh": html_zh,
        "html_zh_tw": html_zh_tw,
        "html_en": html_en,
        "text": "",
        "source": "reading_json",
        "content_type": "html",
    }


def feast_doc_to_block(doc: dict[str, Any]) -> dict[str, Any]:
    blocks = list(doc.get("blocks") or [])
    title = ""
    for b in blocks:
        if isinstance(b, dict) and b.get("type") == "title":
            title = str(b.get("zh") or "")
            break
    html_zh = render_feast_html_from_blocks(blocks, lang="zh")
    html_zh_tw = render_feast_html_from_blocks(blocks, lang="zh_tw")
    html_en = render_feast_html_from_blocks(blocks, lang="en")
    year = doc.get("year")
    code = doc.get("conference_code")
    msg_no = doc.get("message_number")
    mid = str(doc.get("id") or f"feasts_{year}-{code}_{msg_no}")
    src = "reading_json_supplement" if doc.get("supplement") else "reading_json"
    return {
        "index": "feast_html",
        "id": mid,
        "order": 0,
        "book_title": str(doc.get("conference_name") or ""),
        "message_title": title,
        "message_number": int(msg_no or 0),
        "year": year,
        "conference_code": code,
        "html": html_zh,
        "html_zh": html_zh,
        "html_zh_tw": html_zh_tw,
        "html_en": html_en,
        "text": "",
        "source": src,
        "supplement": bool(doc.get("supplement")),
        "en_status": doc.get("en_status") or ("missing" if doc.get("supplement") else None),
        "content_type": "html",
    }


def _book_title_from_doc(doc: dict[str, Any]) -> str:
    for b in doc.get("bread") or []:
        if not isinstance(b, dict):
            continue
        t = str(b.get("text") or "").strip()
        if t.endswith("生命读经") and t != "生命读经":
            return t
    return str(doc.get("book_title") or "")


def reading_doc_to_payload(doc: dict[str, Any]) -> dict[str, Any]:
    """汇集点开阅读：三语 HTML + 小标题目录元数据（不连 ES）。"""
    kind = str(doc.get("kind") or "")
    if kind == "feasts":
        block = feast_doc_to_block(doc)
    else:
        block = life_doc_to_block(doc)
        if not block.get("book_title"):
            block["book_title"] = str(doc.get("book_title") or "")
        if not block.get("message_title"):
            block["message_title"] = str(doc.get("message_title") or "")
            if not block["message_title"]:
                for b in doc.get("blocks") or []:
                    if isinstance(b, dict) and b.get("type") == "title":
                        block["message_title"] = str(b.get("zh") or "")
                        break
    headings: list[dict[str, Any]] = []
    for b in doc.get("blocks") or []:
        if not isinstance(b, dict) or str(b.get("type") or "") != "heading":
            continue
        zh = str(b.get("zh") or "").strip()
        if not zh:
            continue
        lv = b.get("level")
        if lv is None:
            lv = b.get("src_level") or 1
        # 与正文同一套取字：zh 原文；zh_tw 走 _block_text→to_traditional；en 原字段（无则前端回落 zh）
        zh_tw, _ = _block_text(b, "zh_tw")
        headings.append(
            {
                "i": b.get("i"),
                "level": int(lv or 1),
                "zh": zh,
                "zh_tw": zh_tw,
                "en": str(b.get("en") or ""),
            }
        )
    return {
        "id": str(doc.get("id") or block.get("id") or ""),
        "kind": kind,
        "book_title": str(block.get("book_title") or doc.get("book_title") or ""),
        "message_title": str(
            block.get("message_title") or doc.get("message_title") or ""
        ),
        "message_number": int(
            block.get("message_number") or doc.get("message_number") or 0
        ),
        "html": block.get("html") or block.get("html_zh") or "",
        "html_zh": block.get("html_zh") or "",
        "html_zh_tw": block.get("html_zh_tw") or "",
        "html_en": block.get("html_en") or "",
        "headings": headings,
        "block_count": len(doc.get("blocks") or []),
        "content_type": "html",
        "source": block.get("source") or "reading_json",
    }
