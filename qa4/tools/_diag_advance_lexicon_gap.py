# -*- coding: utf-8 -*-
"""进展 × 2373 词条缺口摸底（只报告，不改匹配逻辑）。

用法（在 backend 为 PYTHONPATH 时）：
  python qa4/tools/_diag_advance_lexicon_gap.py
"""
from __future__ import annotations

import sys
from pathlib import Path

_QA4 = Path(__file__).resolve().parents[1]
_BACKEND = _QA4 / "backend"
_REPO = _QA4.parent
for p in (_BACKEND, _QA4 / "tools"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from advance.catalog import get_entries, reset_catalog
from advance.parse import match_advance_question
from advance.catalog import load_layer1_lexicon_names
from advance.query import (
    c_key_accepted,
    c_key_passes_gates,
    query_advance,
    resolve_advance,
    strip_de_particle,
    _advance_key_set,
    _entry_keys,
)
from advance.parse import strip_advance_modifiers

LEXICON_TXT = _REPO / "docs" / "panai4_graph" / "2373个词条（已确定一一对应为concept节点）.txt"


def _c_raw_candidates(question: str, entries: list) -> list[str]:
    keys = []
    for e in entries:
        for k in _entry_keys(e):
            if len(k) >= 2 and k in question:
                keys.append(k)
    return keys


def classify_one(word: str, entries: list) -> tuple[str, object]:
    q = f"{word}的进展"
    topic = match_advance_question(q)
    if topic is None:
        return "未触发", None

    # 正向 raw（不去的）探测
    def forward_raw(t: str) -> bool:
        for e in entries:
            for k in _entry_keys(e):
                if k == t or t in k:
                    return True
        return False

    a = query_advance(topic, entries=entries)
    if a.hits:
        if a.used_de_norm:
            return "靠去的命中", a
        return "直接命中", a

    t1 = strip_advance_modifiers(topic)
    if t1 and t1 != topic:
        b = query_advance(t1, entries=entries)
        if b.hits:
            if b.used_de_norm or (not forward_raw(t1) and strip_de_particle(t1)):
                # B 命中：若 raw 也行算直接；仅归一算靠去的
                if b.used_de_norm:
                    return "靠去的命中", b
                return "直接命中", b

    lex = load_layer1_lexicon_names()
    adv_keys = _advance_key_set(entries)
    cands = _c_raw_candidates(q, entries)
    r = resolve_advance(q, topic, entries=entries, lexicon_names=lex)
    if r.match_path == "C" and r.hits:
        return "走C被接受", r
    if cands:
        # 有原始候选但闸门/覆盖拒绝后无命中
        any_pass = any(
            c_key_passes_gates(q, k, topic, lex, adv_keys) for k in cands
        )
        if (not any_pass) or not r.hits:
            return "走C被拒", r
    return "零命中", r


def main() -> int:
    if not LEXICON_TXT.is_file():
        print(f"NOT_FOUND lexicon: {LEXICON_TXT}")
        return 2
    words = [
        ln.strip()
        for ln in LEXICON_TXT.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    print(f"lexicon_path={LEXICON_TXT}")
    print(f"lexicon_n={len(words)}")
    print(f"layer1_lexicon_json_n={len(load_layer1_lexicon_names())}")

    reset_catalog()
    entries = get_entries()
    print(f"advance_entries_n={len(entries)}")

    buckets: dict[str, list[str]] = {
        "直接命中": [],
        "靠去的命中": [],
        "走C被接受": [],
        "走C被拒": [],
        "零命中": [],
        "未触发": [],
    }
    details_de: list[tuple[str, str, list[str]]] = []
    details_c: list[tuple[str, str, list[str]]] = []

    for w in words:
        kind, res = classify_one(w, entries)
        buckets.setdefault(kind, []).append(w)
        if kind == "靠去的命中" and res is not None:
            details_de.append(
                (w, res.topic, [h.title for h in res.hits])  # type: ignore[union-attr]
            )
        if kind == "走C被接受" and res is not None:
            details_c.append(
                (w, res.topic, [h.title for h in res.hits])  # type: ignore[union-attr]
            )

    print("--- counts ---")
    for k in ("直接命中", "靠去的命中", "走C被接受", "走C被拒", "零命中", "未触发"):
        print(f"{k}: {len(buckets.get(k, []))}")

    print("--- 靠去的命中 全部 ---")
    for w, topic, titles in details_de:
        print(f"  {w} | topic={topic} | hits={titles}")

    print("--- 走C被接受 全部 ---")
    for w, topic, titles in details_c:
        print(f"  {w} | topic={topic} | hits={titles}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
