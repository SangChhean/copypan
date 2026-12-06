# -*- coding: utf-8 -*-
"""进展匹配样本表（≥25）。"""
from __future__ import annotations

import sys
from pathlib import Path

_QA4 = Path(__file__).resolve().parents[1]
_BACKEND = _QA4 / "backend"
for p in (_BACKEND, _QA4 / "tools"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from advance.catalog import get_entries, reset_catalog
from advance.parse import match_advance_question
from advance.query import resolve_advance

SAMPLES = [
    "敌基督的进展",
    "基督教的进展",
    "吃基督的进展",
    "活基督的进展",
    "基督的死的进展",
    "基督的灵的进展",
    "大聚会的进展",
    "家聚会的进展",
    "召会的进展",
    "国度的进展",
    "关于圣经在职事信息中的进展",
    "基督的身体的进展",
    "请问从倪柝声到李常受召会的进展大概怎样",
    "基督的进展",
    "火星人的进展",
    "神的经纶的进展",
    "神经纶的进展",
    "圣经的进展",
]


def path_label(r) -> str:
    if not r or not r.hits:
        return "零命中"
    if r.match_path == "C":
        return "C"
    if r.match_path == "B":
        return "B/归一" if r.used_de_norm else "B"
    if r.match_path == "A":
        return "A/归一" if r.used_de_norm else "A"
    return r.match_path or "零命中"


def main() -> int:
    reset_catalog()
    entries = get_entries()
    print(f"| # | 问句 | 触发主题 | 路径 | 命中篇题 |")
    print(f"|---|------|----------|------|----------|")
    for i, q in enumerate(SAMPLES, 1):
        topic = match_advance_question(q)
        if topic is None:
            print(f"| {i} | {q} | — | 未触发 | — |")
            continue
        r = resolve_advance(q, topic, entries=entries)
        titles = "、".join(h.title for h in r.hits) if r.hits else "—"
        print(f"| {i} | {q} | {topic} | {path_label(r)} | {titles} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
