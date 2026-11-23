# -*- coding: utf-8 -*-
"""话题注解本地 map_note_json 加载器：读篇、建篇题索引（不依赖 ES）。

目录：QA4_MAP_NOTE_JSON_DIR，默认 {data_dir}/map_note_json。
每篇文件含 id / book_title / message_title / message_number / blocks[[text,type],…]。
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("qa4.retrieval")


class MapNoteJsonError(RuntimeError):
    """map_note_json 目录/文件问题。"""


def default_map_note_json_dir(data_dir: Optional[Path] = None) -> Path:
    if data_dir is None:
        from config.settings import get_settings

        data_dir = get_settings().data_dir
    return Path(data_dir) / "map_note_json"


def resolve_map_note_json_dir(
    *,
    map_note_json_dir: Optional[Path] = None,
    data_dir: Optional[Path] = None,
) -> Path:
    if map_note_json_dir is not None:
        return Path(map_note_json_dir)
    try:
        from config.settings import get_settings

        s = get_settings()
        override = getattr(s, "map_note_json_dir", None)
        if override:
            return Path(override)
        return default_map_note_json_dir(Path(s.data_dir))
    except Exception:
        return default_map_note_json_dir(data_dir)


def load_message(path: Path) -> dict[str, Any]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or not doc.get("id"):
        raise MapNoteJsonError(f"无效篇文件：{path}")
    blocks = doc.get("blocks") or []
    if not isinstance(blocks, list) or not blocks:
        raise MapNoteJsonError(f"块为空：{path}")
    return doc


def iter_message_paths(root: Path) -> list[Path]:
    return sorted(root.glob("map_note_*.json"))


def load_all_messages(root: Path) -> list[dict[str, Any]]:
    root = Path(root)
    if not root.is_dir():
        raise MapNoteJsonError(f"map_note_json 目录不存在：{root}")
    paths = iter_message_paths(root)
    if not paths:
        raise MapNoteJsonError(f"map_note_json 无篇文件：{root}")
    return [load_message(p) for p in paths]


def build_catalog_from_map_note_json(
    root: Path,
) -> Any:
    """读目录 → MapNoteTitleCatalog（供 topic_notes 匹配）。"""
    from retrieval.topic_notes import (
        MapNoteMessage,
        MapNoteTitleCatalog,
        base_title,
        core_title,
        normalize_topic,
        series_ord,
    )

    t0 = time.perf_counter()
    docs = load_all_messages(root)
    messages: list[MapNoteMessage] = []
    by_base: dict[str, list[MapNoteMessage]] = {}
    for doc in docs:
        mt = str(doc.get("message_title") or "").strip()
        bt = str(doc.get("book_title") or "").strip()
        try:
            mno = int(doc.get("message_number") or 0)
        except (TypeError, ValueError):
            mno = 0
        blocks = []
        for b in doc.get("blocks") or []:
            if isinstance(b, (list, tuple)) and len(b) >= 2:
                blocks.append([str(b[0] or ""), str(b[1] or "")])
            elif isinstance(b, dict):
                blocks.append([str(b.get("text") or ""), str(b.get("type") or "")])
        core = core_title(mt)
        base = base_title(mt)
        nb = normalize_topic(base)
        nc = normalize_topic(core) if core != base else nb
        msg = MapNoteMessage(
            book_title=bt,
            message_title=mt,
            message_number=mno,
            n_chunks=len(blocks),
            chunks=[],
            blocks=blocks,
            doc_id=str(doc.get("id") or ""),
            core=core,
            base=base,
            norm_base=nb,
            norm_core=nc,
            series_ord=series_ord(bt),
        )
        messages.append(msg)
        by_base.setdefault(nb, []).append(msg)
    messages.sort(key=lambda m: m.sort_key())
    cat = MapNoteTitleCatalog(messages=messages, by_norm_base=by_base)
    cat.build_ms = round((time.perf_counter() - t0) * 1000, 1)
    cat.source_index = str(Path(root).resolve())
    cat.n_chunks_loaded = sum(len(m.blocks or []) for m in messages)
    logger.info(
        "map_note_json 篇题索引就绪 dir=%s messages=%s ms=%s",
        root,
        len(messages),
        cat.build_ms,
    )
    return cat
