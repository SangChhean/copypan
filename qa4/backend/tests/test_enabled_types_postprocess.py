# -*- coding: utf-8 -*-
"""step3 题型白名单：被关题型并入「真理」；汇集与定向保持。"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

import unittest

from pipeline.step03_plan import apply_enabled_qtypes, enabled_qtypes, postprocess


class _Deps:
    def __init__(self):
        self.cfg = {"max_subquestions": 4}
        self.life_books = [{"book_title": "罗马书生命读经"}]
        self.feasts = [
            {"year": 2020, "month_code": "04", "name": "2020年夏季训练"},
        ]
        self.bible = None


class TestEnabledTypesPostprocess(unittest.TestCase):
    def setUp(self):
        self.deps = _Deps()

    def test_whitelist_contents(self):
        en = enabled_qtypes()
        for name in ("真理", "汇集", "生命读经", "节期纲目", "注解", "诗歌", "经文"):
            self.assertIn(name, en)
        for name in ("话语检索", "比较", "发展", "反找经文", "默认", "话题注解"):
            self.assertNotIn(name, en)

    def _pp(self, main: str, *, qtype: str | None = None, extra: dict | None = None):
        qtype = qtype or main
        raw = {
            "main_type": main,
            "restrictions": [],
            "complex": False,
            "subquestions": [
                {
                    "text": f"关于{main}",
                    "qtype": qtype,
                    "scope": None,
                    "synthesis": False,
                    "depends_on": [],
                    "compare_objects": (extra or {}).pop("compare_objects", []),
                }
            ],
            "sensitive": False,
            "understanding": "测",
            "locator": None,
            "source": "model",
            "hymn_refs": [],
        }
        if extra:
            raw.update(extra)
            if "subquestions" in extra:
                raw["subquestions"] = extra["subquestions"]
        return postprocess(raw, raw["subquestions"][0]["text"], self.deps)

    def test_disabled_coerced_to_truth(self):
        for name in ("话语检索", "比较", "发展", "反找经文"):
            with self.subTest(name=name):
                if name == "比较":
                    plan = self._pp(
                        name,
                        extra={
                            "subquestions": [
                                {
                                    "text": "比较魂与灵",
                                    "qtype": "比较",
                                    "compare_objects": ["魂", "灵"],
                                    "depends_on": [],
                                    "synthesis": False,
                                }
                            ]
                        },
                    )
                else:
                    plan = self._pp(name)
                self.assertEqual(plan.main_type, "真理", name)
                self.assertEqual(plan.subquestions[0].qtype, "真理", name)
                self.assertEqual(plan.subquestions[0].compare_objects, [])

    def test_collection_kept(self):
        plan = self._pp("汇集")
        self.assertEqual(plan.main_type, "汇集")
        self.assertEqual(plan.subquestions[0].qtype, "汇集")

    def test_truth_kept(self):
        plan = self._pp("真理")
        self.assertEqual(plan.main_type, "真理")

    def test_life_kept(self):
        raw = {
            "main_type": "生命读经",
            "restrictions": [],
            "complex": False,
            "subquestions": [
                {
                    "text": "请给我罗马书生命读经第3篇",
                    "qtype": "生命读经",
                    "depends_on": [],
                    "compare_objects": [],
                    "synthesis": False,
                }
            ],
            "sensitive": False,
            "understanding": "取篇",
            "locator": {"book_title": "罗马书生命读经", "message_number": 3},
            "source": "model",
            "hymn_refs": [],
        }
        plan = postprocess(raw, raw["subquestions"][0]["text"], self.deps)
        self.assertEqual(plan.main_type, "生命读经")
        self.assertFalse(plan.degraded)

    def test_topic_notes_becomes_annotation(self):
        raw = {
            "main_type": "话题注解",
            "restrictions": [],
            "complex": False,
            "subquestions": [
                {
                    "text": "生命的注解有什么",
                    "qtype": "话题注解",
                    "depends_on": [],
                    "compare_objects": [],
                    "synthesis": False,
                }
            ],
            "sensitive": False,
            "understanding": "话题",
            "locator": {"note_topic": "生命"},
            "source": "model",
            "hymn_refs": [],
        }
        plan = postprocess(raw, "生命的注解有什么", self.deps)
        self.assertEqual(plan.main_type, "注解")
        self.assertEqual(plan.subquestions[0].qtype, "注解")

    def test_apply_enabled_clears_compare_when_forced(self):
        from pipeline.schemas import Plan, SubQuestion

        plan = Plan(
            main_type="比较",
            subquestions=[
                SubQuestion(text="比较甲与乙", qtype="比较", compare_objects=["甲", "乙"])
            ],
        )
        plan = apply_enabled_qtypes(plan)
        self.assertEqual(plan.main_type, "真理")
        self.assertEqual(plan.subquestions[0].compare_objects, [])


if __name__ == "__main__":
    unittest.main()
