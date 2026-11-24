# -*- coding: utf-8 -*-
"""汇集篇目表：启动时读 jsonl，进程内缓存。"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("qa4.collection")

_LOCK = threading.Lock()
_CATALOG: Optional[list[dict[str, Any]]] = None
_CATALOG_KEY: Optional[str] = None

GROUP_LABELS = {
    1: "倪柝声弟兄职事",
    2: "李常受弟兄职事第一阶段（1932-1960）",
    3: "李常受弟兄职事第二阶段（1961-1973）",
    4: "李常受弟兄职事第三阶段（1974-1984）",
    5: "李常受弟兄职事第四阶段（1985-1990）",
    6: "高峰阶段（1991-1997）",
    7: "节期纲目",
}


def default_collection_dir(data_dir: Optional[Path] = None) -> Path:
    if data_dir is None:
        from config.settings import get_settings

        data_dir = get_settings(require_runtime=False).data_dir
    return Path(data_dir) / "collection"


def resolve_collection_dir(collection_dir: Optional[Path] = None) -> Path:
    if collection_dir is not None:
        return Path(collection_dir)
    try:
        from config.settings import get_settings

        s = get_settings(require_runtime=False)
        override = getattr(s, "collection_dir", None)
        if override:
            return Path(override)
        return default_collection_dir(Path(s.data_dir))
    except Exception:
        return default_collection_dir()


def catalog_path(collection_dir: Optional[Path] = None) -> Path:
    return resolve_collection_dir(collection_dir) / "collection_catalog.jsonl"


def load_catalog(collection_dir: Optional[Path] = None) -> list[dict[str, Any]]:
    path = catalog_path(collection_dir)
    if not path.is_file():
        raise FileNotFoundError(f"汇集篇目表不存在：{path}")
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        rows.append(json.loads(line))
    rows.sort(key=lambda r: (str(r.get("sort") or ""), str(r.get("id") or "")))
    return rows


def get_catalog(
    *,
    collection_dir: Optional[Path] = None,
    force: bool = False,
) -> list[dict[str, Any]]:
    global _CATALOG, _CATALOG_KEY
    path = catalog_path(collection_dir)
    key = str(path.resolve()) if path.exists() else str(path)
    with _LOCK:
        if not force and _CATALOG is not None and _CATALOG_KEY == key:
            return _CATALOG
        _CATALOG = load_catalog(collection_dir)
        _CATALOG_KEY = key
        logger.info("collection catalog loaded n=%s path=%s", len(_CATALOG), path)
        return _CATALOG


def reset_catalog() -> None:
    global _CATALOG, _CATALOG_KEY
    with _LOCK:
        _CATALOG = None
        _CATALOG_KEY = None
