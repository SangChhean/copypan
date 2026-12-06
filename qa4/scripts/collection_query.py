# -*- coding: utf-8 -*-
"""汇集命令行：按主题或完整问句查篇目表。

  python qa4/scripts/collection_query.py --topic 国度
  python qa4/scripts/collection_query.py --question "汇集国度相关的真理"
  python qa4/scripts/collection_query.py --topic 国度 --keep-fixed
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

_TOOLS = Path(__file__).resolve().parent
_BACKEND = _TOOLS.parent / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


def _print_summary(topic: str, *, strip_fixed: bool) -> None:
    from collection.catalog import reset_catalog
    from collection.query import books_summary_counts, query_collection

    reset_catalog()
    res = query_collection(topic, strip_fixed=strip_fixed)
    counts = {i: 0 for i in range(1, 8)}
    for g in res.groups:
        counts[g.group] = g.count
    print(
        "SUMMARY_GROUP\t"
        + "\t".join(f"g{i}={counts[i]}" for i in range(1, 8))
        + f"\ttotal={res.total}\tstrip_fixed={res.strip_fixed}\ttopic={res.topic}"
    )
    book_counts, book_total = books_summary_counts(res)
    print(
        "SUMMARY_BOOKS\t"
        + "\t".join(f"g{i}={book_counts[i]}" for i in range(1, 8))
        + f"\ttotal={book_total}"
    )
    if res.tip:
        print(f"TIP\t{res.tip}")
    for g in res.groups:
        print(f"GROUP\t{g.group}\t{g.label}\tcount={g.count}")
        for it in g.items[:3]:
            print(f"  {it.book_title}｜{it.message_title}")


def _rule_from_question(question: str) -> tuple[str, str | None]:
    """与线上相同：apply_rule_plan。返回 (RULE行用的状态, topic|None)。"""
    from pipeline.step03_rules import apply_rule_plan

    class _Deps:
        cfg: dict[str, Any] = {"rule_preplan_enabled": True}
        bible = None
        lyrics_index = None

    try:
        from scripture.bible_text import get_bible

        _Deps.bible = get_bible()
    except Exception:
        pass

    out = apply_rule_plan(question, question, _Deps(), bible=_Deps.bible)
    if out.plan and (out.plan.source or "") == "collection_rule":
        loc = out.plan.locator
        topic = ""
        if loc is not None:
            topic = str(getattr(loc, "collection_topic", "") or "")
        # 保留空主题（提示请输入具体的主题）
        return "collection", topic
    return "none", None


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--topic", default="", help="直接按主题查（不经规则层）")
    p.add_argument(
        "--question",
        default="",
        help="完整问句：走与线上相同的 step3 规则层，再查篇目",
    )
    p.add_argument(
        "--keep-fixed",
        action="store_true",
        help="保留书名固定字眼参与匹配（关闭剥除）",
    )
    args = p.parse_args(argv)
    topic = (args.topic or "").strip()
    question = (args.question or "").strip()
    if not topic and not question:
        p.error("需要 --topic 或 --question")

    strip_fixed = not args.keep_fixed

    if question:
        kind, ruled_topic = _rule_from_question(question)
        if kind == "collection" and ruled_topic is not None:
            print(f"RULE collection topic={ruled_topic}")
            _print_summary(ruled_topic, strip_fixed=strip_fixed)
            return 0
        print("RULE none")
        return 0

    _print_summary(topic, strip_fixed=strip_fixed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
