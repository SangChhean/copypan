# -*- coding: utf-8 -*-
"""进展「同时带出」对应表：数据文件加载与按提问词查表（只一层，不连锁）。

表文件与本模块同目录：advance/co_bring.csv（列：提问词、同时带出；顿号分隔多值）。
不改 entries 里的 aliases（那是单篇 A/C 键）。
文件缺失时返回空表并打警告日志，进展检索退回无对应表时的行为。
"""
from __future__ import annotations

import csv
import logging
from pathlib import Path
from typing import Optional, Sequence

from advance.catalog import get_entries

logger = logging.getLogger(__name__)

_CO_BRING: Optional[dict[str, tuple[str, ...]]] = None


class CoBringError(ValueError):
    """对应表校验失败。"""


def default_co_bring_path() -> Path:
    """与 co_bring.py 同目录的 co_bring.csv。"""
    return Path(__file__).resolve().parent / "co_bring.csv"


def co_bring_path(path: Optional[Path] = None) -> Path:
    if path is not None:
        return Path(path)
    return default_co_bring_path()


def reset_co_bring() -> None:
    global _CO_BRING
    _CO_BRING = None


def _split_cell(raw: str) -> list[str]:
    s = (raw or "").strip()
    if not s:
        return []
    return [p.strip() for p in s.split("、") if p.strip()]


def _title_set(entries: Sequence[dict]) -> set[str]:
    return {
        str(e.get("title") or "").strip()
        for e in entries
        if str(e.get("title") or "").strip()
    }


def load_co_bring(
    path: Optional[Path] = None,
    *,
    entries: Optional[Sequence[dict]] = None,
) -> dict[str, tuple[str, ...]]:
    """加载并校验对应表。返回 提问词 → 同时带出题目元组（保序）。

    文件不存在 → 空 dict + warning（不抛错）。
    """
    p = co_bring_path(path)
    if not p.is_file():
        logger.warning("进展同时带出表不存在，跳过对应表：%s", p)
        return {}
    rows = entries if entries is not None else get_entries()
    titles = _title_set(rows)
    mapping: dict[str, tuple[str, ...]] = {}
    with p.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if (
            not reader.fieldnames
            or "提问词" not in reader.fieldnames
            or "同时带出" not in reader.fieldnames
        ):
            raise CoBringError(f"对应表缺少列「提问词」「同时带出」: {p}")
        for i, row in enumerate(reader, start=2):  # 含表头，数据从第 2 行
            keys = _split_cell(row.get("提问词") or "")
            brings = _split_cell(row.get("同时带出") or "")
            if not keys:
                raise CoBringError(f"对应表第 {i} 行：提问词为空")
            if not brings:
                raise CoBringError(f"对应表第 {i} 行：同时带出为空")
            for b in brings:
                if b not in titles:
                    raise CoBringError(
                        f"对应表第 {i} 行：同时带出「{b}」不是已有进展题目"
                    )
            bring_t = tuple(brings)
            for k in keys:
                if k in mapping:
                    raise CoBringError(f"对应表第 {i} 行：提问词「{k}」重复")
                mapping[k] = bring_t
    return mapping


def get_co_bring() -> dict[str, tuple[str, ...]]:
    global _CO_BRING
    if _CO_BRING is None:
        _CO_BRING = load_co_bring()
    return _CO_BRING


def lookup_co_bring(
    topic: str,
    *,
    mapping: Optional[dict[str, tuple[str, ...]]] = None,
) -> Optional[tuple[str, ...]]:
    """按提问词精确查表；未命中返回 None。只一层。"""
    t = (topic or "").strip()
    if not t:
        return None
    m = mapping if mapping is not None else get_co_bring()
    return m.get(t)


def order_co_bring_titles(
    query_word: str,
    members: Sequence[str],
    *,
    title_set: Optional[set[str]] = None,
    entries: Optional[Sequence[dict]] = None,
) -> list[str]:
    """同名题目排第一，其余按表内顺序。"""
    mem = [m for m in members if m]
    if not mem:
        return []
    titles = title_set if title_set is not None else _title_set(entries or get_entries())
    q = (query_word or "").strip()
    if q and q in titles and q in mem:
        return [q] + [m for m in mem if m != q]
    return list(mem)
