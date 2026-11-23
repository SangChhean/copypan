# -*- coding: utf-8 -*-
"""done.tip_only：规则早退 / 未找到 / 多选 → 前端隐藏三语与朗读。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from pipeline.context import RequestContext
from pipeline.orchestrator import _done_payload
from pipeline.schemas import Answer, Plan, QType, SubQuestion


def _ctx(**kw) -> RequestContext:
    ctx = RequestContext(request_id="t1", question="q", question_orig="q")
    for k, v in kw.items():
        setattr(ctx, k, v)
    return ctx


class TestDoneTipOnly(unittest.TestCase):
    def test_rule_early_tip_sets_tip_only(self):
        ctx = _ctx(
            rule_early_done=True,
            plan=Plan(
                main_type=QType.生命读经.value,
                source="life_rule",
                subquestions=[SubQuestion(text="约翰生命读经", qtype=QType.生命读经.value)],
            ),
            answer=Answer(text="「约翰」对应多卷生命读经，请指明"),
        )
        d = _done_payload(ctx)
        self.assertTrue(d["tip_only"])
        self.assertFalse(d["not_found"])

    def test_not_found_sets_tip_only(self):
        ctx = _ctx(
            not_found=True,
            plan=Plan(
                main_type=QType.经文.value,
                source="scripture_rule",
                subquestions=[SubQuestion(text="约99:1", qtype=QType.经文.value)],
            ),
            answer=Answer(text="没有这一节", not_found=True),
        )
        d = _done_payload(ctx)
        self.assertTrue(d["tip_only"])
        self.assertTrue(d["not_found"])

    def test_awaiting_choice_sets_tip_only(self):
        ctx = _ctx(
            rule_early_done=True,
            awaiting_choice=True,
            plan=Plan(
                main_type=QType.诗歌.value,
                source="lyrics_rule",
                subquestions=[SubQuestion(text="主爱", qtype=QType.诗歌.value)],
            ),
            answer=Answer(text="找到多首", awaiting_choice=True, choose_candidates=[{"hymn_number": 1}]),
        )
        d = _done_payload(ctx)
        self.assertTrue(d["tip_only"])
        self.assertTrue(d["awaiting_choice"])

    def test_normal_answer_not_tip_only(self):
        ctx = _ctx(
            plan=Plan(
                main_type=QType.默认.value,
                source="llm",
                subquestions=[SubQuestion(text="神的经纶", qtype=QType.默认.value)],
            ),
            answer=Answer(text="神的经纶是祂的计划。"),
        )
        d = _done_payload(ctx)
        self.assertFalse(d["tip_only"])
        self.assertFalse(d["not_found"])


if __name__ == "__main__":
    unittest.main()
