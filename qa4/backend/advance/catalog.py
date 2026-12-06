# -*- coding: utf-8 -*-
"""进展篇目表加载；第1层词条名（与 lookups/lexicon.json 同一份）。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional, Sequence

_ENTRIES: Optional[list[dict[str, Any]]] = None
_BY_ID: Optional[dict[str, dict[str, Any]]] = None
_LAYER1_NAMES: Optional[tuple[str, ...]] = None


def default_advance_dir(data_dir: Optional[Path] = None) -> Path:
    if data_dir is None:
        from config.settings import get_settings

        data_dir = get_settings(require_runtime=False).data_dir
    return Path(data_dir) / "advance"


def resolve_advance_dir(advance_dir: Optional[Path] = None) -> Path:
    if advance_dir is not None:
        return Path(advance_dir)
    try:
        from config.settings import get_settings

        s = get_settings(require_runtime=False)
        override = getattr(s, "advance_dir", None)
        if override:
            return Path(override)
        return default_advance_dir(Path(s.data_dir))
    except Exception:
        return default_advance_dir()


def entries_path(advance_dir: Optional[Path] = None) -> Path:
    return resolve_advance_dir(advance_dir) / "advance_entries.json"


def load_entries(advance_dir: Optional[Path] = None) -> list[dict[str, Any]]:
    path = entries_path(advance_dir)
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else []


def reset_catalog() -> None:
    global _ENTRIES, _BY_ID
    _ENTRIES = None
    _BY_ID = None
    try:
        from advance.co_bring import reset_co_bring

        reset_co_bring()
    except Exception:
        pass


def get_entries(advance_dir: Optional[Path] = None) -> list[dict[str, Any]]:
    global _ENTRIES, _BY_ID
    if _ENTRIES is None:
        _ENTRIES = load_entries(advance_dir)
        _BY_ID = {str(e.get("id") or ""): e for e in _ENTRIES if e.get("id")}
    return _ENTRIES


def get_by_id(eid: str, advance_dir: Optional[Path] = None) -> Optional[dict[str, Any]]:
    get_entries(advance_dir)
    assert _BY_ID is not None
    return _BY_ID.get(str(eid or "").strip())


def reset_layer1_lexicon_names() -> None:
    global _LAYER1_NAMES
    _LAYER1_NAMES = None


def _default_lexicon_json() -> Path:
    try:
        from config.settings import get_settings

        return Path(get_settings(require_runtime=False).lookup_dir) / "lexicon.json"
    except Exception:
        # backend/advance → qa4/data/lookups
        return Path(__file__).resolve().parents[2] / "data" / "lookups" / "lexicon.json"


def load_layer1_lexicon_names(
    names: Optional[Sequence[str]] = None,
    *,
    lookups: Any = None,
) -> tuple[str, ...]:
    """第1层取词同一词条表的 name 列表（lookups.lexicon / lexicon.json）。"""
    if names is not None:
        return tuple(str(n) for n in names if str(n).strip())
    if lookups is not None:
        lex = getattr(lookups, "lexicon", None) or []
        return tuple(str(e.get("name") or "") for e in lex if isinstance(e, dict) and e.get("name"))
    global _LAYER1_NAMES
    if _LAYER1_NAMES is not None:
        return _LAYER1_NAMES
    path = _default_lexicon_json()
    if not path.is_file():
        _LAYER1_NAMES = tuple()
        return _LAYER1_NAMES
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        _LAYER1_NAMES = tuple()
        return _LAYER1_NAMES
    _LAYER1_NAMES = tuple(
        str(e.get("name") or "") for e in data if isinstance(e, dict) and e.get("name")
    )
    return _LAYER1_NAMES


def get_layer1_lexicon_names() -> tuple[str, ...]:
    return load_layer1_lexicon_names()
