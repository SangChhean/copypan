# -*- coding: utf-8 -*-
"""step3 draft：比较题型已关闭；提示词无比较 JSON 示例；后处理把「比较」收成真理。"""

from __future__ import annotations

import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

import json
import re
import unittest
from types import SimpleNamespace

from prompts.loader import PromptRegistry
from pipeline.step03_plan import postprocess

_JSON_OBJ_RE = re.compile(r"\{\{[^{}]*(?:\{\{[^{}]*\}\}[^{}]*)*\}\}", re.DOTALL)


def _extract_plans(text: str) -> list[dict]:
    out: list[dict] = []
    for m in _JSON_OBJ_RE.finditer(text):
        raw = m.group(0)
        if "main_type" not in raw:
            continue
        fixed = raw.replace("{{", "{").replace("}}", "}")
        try:
            obj = json.loads(fixed)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "main_type" in obj:
            out.append(obj)
    return out


class TestStep3CompareJsonExample(unittest.TestCase):
    def test_draft_prompt_has_no_compare_example(self):
        """v0.3 一般类已关掉比较：draft 提示词 JSON 示例不应再出现 main_type=比较。"""
        tpl = PromptRegistry(channel="draft").get("step3")
        self.assertEqual(tpl.version, "v0.3")
        plans = _extract_plans(tpl.text)
        compares = [p for p in plans if p.get("main_type") == "比较"]
        self.assertEqual(len(compares), 0, msg=f"draft 不应再含比较示例：{compares}")

    def test_postprocess_compare_becomes_truth(self):
        deps = SimpleNamespace(
            cfg={"max_subquestions": 4},
            life_books=[],
            feasts=[],
            bible=None,
        )
        raw = {
            "main_type": "比较",
            "restrictions": [],
            "complex": False,
            "subquestions": [
                {
                    "text": "比较魂与灵",
                    "qtype": "比较",
                    "scope": None,
                    "synthesis": False,
                    "depends_on": [],
                    "compare_objects": ["魂", "灵"],
                }
            ],
            "sensitive": False,
            "understanding": "比较魂与灵两个对象",
            "locator": None,
            "source": "model",
            "hymn_refs": [],
        }
        plan = postprocess(raw, "比较魂与灵", deps)
        self.assertFalse(plan.degraded)
        self.assertEqual(plan.main_type, "真理")
        self.assertEqual(plan.subquestions[0].qtype, "真理")
        self.assertEqual(plan.subquestions[0].compare_objects, [])


if __name__ == "__main__":
    unittest.main()
