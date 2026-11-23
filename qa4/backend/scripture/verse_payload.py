# -*- coding: utf-8 -*-
"""经文问答 verse_data SSE 载荷（形状对齐 3.0，数据来自 qa4 BibleText）。"""

from __future__ import annotations

from typing import Any, Optional

from scripture.normalize import (
    KIND_BOOK,
    KIND_CHAPTER,
    KIND_CHAPTER_RANGE,
    KIND_CROSS,
    KIND_VERSE,
)


def _query_type_from_refs(refs: list[Any]) -> str:
    if not refs:
        return "verse"
    if any(getattr(r, "kind", None) == KIND_CHAPTER for r in refs):
        return "chapter"
    if any(getattr(r, "kind", None) in {KIND_CHAPTER_RANGE, KIND_CROSS} for r in refs):
        return "range"
    if len(refs) == 1:
        r = refs[0]
        if getattr(r, "kind", None) == KIND_VERSE:
            vs = int(getattr(r, "v_start", 0) or 0)
            ve = int(getattr(r, "v_end", 0) or 0)
            if vs and ve and vs != ve:
                return "range"
            if vs == 0 and ve == 0:
                return "chapter"
        return "verse"
    return "range"


def rows_from_targeted_blocks(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """从 targeted scripture blocks 抽出可给前端的经文行（信息较少时的回退）。"""
    out: list[dict[str, Any]] = []
    for b in blocks or []:
        if not isinstance(b, dict):
            continue
        if b.get("unit") == "book_overview" or b.get("chunk_type") == "book_outline":
            continue
        if b.get("verse") is None:
            continue
        row = dict(b)
        if "book" not in row and row.get("book_no") is not None:
            row["book"] = row["book_no"]
        if "name_gb" not in row and row.get("book_title"):
            row["name_gb"] = row["book_title"]
        if "text_gb" not in row and row.get("text"):
            row["text_gb"] = row["text"]
        out.append(row)
    return out


def strip_crossrefs_for_notes(payload: dict[str, Any]) -> dict[str, Any]:
    """注解展示：去掉串珠，保留经文与注解。"""
    out = dict(payload)

    def _strip_row(row: dict[str, Any]) -> dict[str, Any]:
        r = dict(row)
        r["crossrefs"] = []
        return r

    if "verses" in out and isinstance(out["verses"], list):
        out["verses"] = [_strip_row(v) for v in out["verses"] if isinstance(v, dict)]
    elif isinstance(out, dict) and ("footnotes" in out or "text_gb" in out or "text" in out):
        out = _strip_row(out)
    disp = dict(out.get("display") or {})
    disp["hide_crossrefs"] = True
    out["display"] = disp
    return out


def apply_note_num_filter(
    payload: dict[str, Any], note_num: int
) -> dict[str, Any]:
    """只保留第 note_num 条注解，并去掉串珠（单条注解展示）。"""
    out = dict(payload)

    def _filter_row(row: dict[str, Any]) -> dict[str, Any]:
        r = dict(row)
        fns = [
            fn
            for fn in (r.get("footnotes") or [])
            if int(fn.get("num") or 0) == int(note_num)
        ]
        r["footnotes"] = fns
        r["crossrefs"] = []
        return r

    if "verses" in out and isinstance(out["verses"], list):
        out["verses"] = [_filter_row(v) for v in out["verses"] if isinstance(v, dict)]
    else:
        out = _filter_row(out)
    disp = dict(out.get("display") or {})
    disp["note_num"] = int(note_num)
    disp["hide_crossrefs"] = True
    # 与经文题型同标题（约翰福音第三章第16节）；注N 只过滤注解条
    disp["compact_note_title"] = False
    out["display"] = disp
    return out


def _topic_note_fallback(block: dict[str, Any], source_zh: str) -> dict[str, Any]:
    return {
        "text": str(block.get("text") or "").strip(),
        "book_title": str(block.get("book_title") or "").strip(),
        "message_title": str(block.get("message_title") or "").strip(),
        "source_zh": source_zh,
    }


def build_topic_notes_payload(
    *,
    bible: Any,
    targeted: Optional[dict[str, Any]],
    topic: str,
) -> Optional[dict[str, Any]]:
    """话题注解 SSE：header + items（可解析 → verse+注N；否则 fallback 摘录）。"""
    from retrieval.dedupe import map_note_key
    from scripture.normalize import parse_refs

    blocks = list((targeted or {}).get("blocks") or [])
    topic = (topic or "").strip()
    n = len(blocks)
    header = f"与「{topic}」最相关的 {n} 条注解" if topic else f"最相关的 {n} 条注解"
    disp = {
        "notes_only": True,
        "hide_verse_text": False,
        "hide_biblehub": True,
        "hide_ministry": True,
        "hide_crossrefs": True,
    }
    items: list[dict[str, Any]] = []
    for b in blocks:
        if not isinstance(b, dict):
            continue
        src = str(b.get("source_zh") or "").strip()
        item: dict[str, Any] = {"source_zh": src}
        key = map_note_key(src, bible=bible) if src else None
        verse_obj: Optional[dict[str, Any]] = None
        note_num: Optional[int] = None
        if key and bible is not None:
            bno, ch, vs, _ce, _ve, note_num_raw = key
            note_num = int(note_num_raw) if note_num_raw else None
            name = bible.book_name(int(bno)) or ""
            refs = []
            if name and ch and vs:
                try:
                    refs = parse_refs(f"{name}{int(ch)}:{int(vs)}", bible=bible, validate=True)
                except Exception:
                    refs = []
            vd = build_verse_data(bible=bible, refs=refs) if refs else None
            if isinstance(vd, dict) and "verses" not in vd:
                verse_obj = dict(vd)
            elif isinstance(vd, dict) and vd.get("verses"):
                verse_obj = dict(vd["verses"][0])
            if verse_obj is not None and note_num:
                verse_obj = apply_note_num_filter(verse_obj, int(note_num))
                d = dict(verse_obj.get("display") or {})
                d.update(disp)
                verse_obj["display"] = d
        if verse_obj is not None:
            item["verse"] = verse_obj
            item["note_num"] = note_num
            item["query_type"] = "verse"
            item["display"] = dict(verse_obj.get("display") or disp)
        else:
            item["fallback"] = _topic_note_fallback(b, src)
        items.append(item)
    if not items:
        return None
    return {
        "topic": topic,
        "header": header,
        "count": len(items),
        "items": items,
        "display": disp,
    }


def build_verse_data(
    *,
    bible: Any,
    refs: list[Any],
    targeted: Optional[dict[str, Any]] = None,
    max_verses: Optional[int] = None,
) -> Optional[dict[str, Any]]:
    """构造 SSE verse_data 的 data 字段。

    单节 → verse 对象；多节 → {verses, query_type}。
    max_verses：可选上限（注解整章过大时沿用 scripture_caps）。
    """
    rows: list[dict[str, Any]] = []
    if bible is not None and refs:
        for r in refs:
            kind = getattr(r, "kind", None)
            b = int(getattr(r, "book_no", 0) or 0)
            ch = int(getattr(r, "chapter", 0) or 0)
            vs = int(getattr(r, "v_start", 0) or 0)
            ve = int(getattr(r, "v_end", 0) or 0)
            if kind == KIND_BOOK:
                continue
            if kind == KIND_CHAPTER:
                rows.extend(bible.get_chapter(b, ch))
            elif kind == KIND_CHAPTER_RANGE:
                c1, c2 = ch, int(getattr(r, "end_chapter", ch) or ch)
                for c in range(min(c1, c2), max(c1, c2) + 1):
                    rows.extend(bible.get_chapter(b, c))
            elif kind == KIND_CROSS:
                rows.extend(
                    bible.get_cross(
                        b,
                        ch,
                        vs,
                        int(getattr(r, "end_chapter", ch) or ch),
                        ve,
                    )
                )
            elif kind == KIND_VERSE:
                if vs == 0 and ve == 0:
                    rows.extend(bible.get_chapter(b, ch))
                else:
                    rows.extend(bible.get_range(b, ch, vs or 1, ve or vs or 1))
            else:
                one = bible.get_verse(b, ch, vs or ve or 1)
                if one:
                    rows.append(one)
    if not rows and targeted:
        rows = rows_from_targeted_blocks(list(targeted.get("blocks") or []))
    if not rows:
        return None
    truncated = False
    if max_verses is not None and max_verses > 0 and len(rows) > max_verses:
        rows = rows[:max_verses]
        truncated = True
    qtype = _query_type_from_refs(refs) if refs else ("chapter" if len(rows) > 1 else "verse")
    if len(rows) == 1 and qtype == "verse":
        out: dict[str, Any] = dict(rows[0])
        if truncated:
            out["truncated"] = True
        return out
    payload: dict[str, Any] = {"verses": rows, "query_type": qtype if qtype != "verse" else "range"}
    if truncated:
        payload["truncated"] = True
    return payload
