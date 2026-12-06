# -*- coding: utf-8 -*-
"""进展命令行：按主题或完整问句查篇目（A/B/C）。

  python qa4/scripts/advance_query.py --topic 国度
  python qa4/scripts/advance_query.py --question "国度的进展"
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


def _print_hits(res: Any) -> None:
    print(
        f"HITS\tcount={len(res.hits)}\tmode={res.mode}\t"
        f"path={res.match_path}\ttopic={res.topic}"
    )
    if res.tip:
        print(f"TIP\t{res.tip}")
    for h in res.hits:
        flag = "exact" if h.exact else "partial"
        key = f"\tkey={h.matched_key}" if h.matched_key else ""
        print(f"  {flag}\t{h.title}\tid={h.id}{key}")


def _rule_from_question(question: str) -> tuple[str, str | None, Any | None]:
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
    if out.plan and (out.plan.source or "") == "advance_rule":
        loc = out.plan.locator
        topic = ""
        if loc is not None:
            topic = str(getattr(loc, "advance_topic", "") or "")
        path = ""
        for h in out.rule_hits or []:
            if h.get("kind") == "advance":
                path = str(h.get("match_path") or "")
                break
        return "advance", topic, path
    return "none", None, None


def main(argv: list[str] | None = None) -> int:
    from advance.catalog import reset_catalog
    from advance.query import query_advance, resolve_advance

    p = argparse.ArgumentParser()
    p.add_argument("--topic", default="", help="直接按主题查（仅 A 正向）")
    p.add_argument(
        "--question",
        default="",
        help="完整问句：走与线上相同的 step3 规则层（A/B/C）",
    )
    args = p.parse_args(argv)
    topic = (args.topic or "").strip()
    question = (args.question or "").strip()
    if not topic and not question:
        p.error("需要 --topic 或 --question")

    reset_catalog()

    if question:
        kind, ruled_topic, path = _rule_from_question(question)
        if kind == "advance" and ruled_topic is not None:
            print(f"RULE advance topic={ruled_topic}\tpath={path}")
            from advance.parse import match_advance_question

            t = match_advance_question(question) or ruled_topic
            res = resolve_advance(question, t)
            _print_hits(res)
            return 0
        print("RULE none")
        return 0

    print(f"RULE advance topic={topic}\tpath=A")
    _print_hits(query_advance(topic))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
