# -*- coding: utf-8 -*-
"""prompts/prompts.py：登记表完整、变量与正文一致、能渲染、无草稿标记。"""

from __future__ import annotations

import string
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from prompts.loader import PromptError, PromptRegistry, PromptVariableError  # noqa: E402
from prompts.prompts import ASR_CORRECTION, PROMPTS, STEP5_SYSTEM_PREFIX  # noqa: E402

STEPS = {"step2", "step3", "step4", "step5", "step7", "step8"}


class TestPromptsFile(unittest.TestCase):
    def test_all_steps_registered(self):
        self.assertEqual(set(PROMPTS), STEPS)

    def test_variables_match_text(self):
        for step, spec in PROMPTS.items():
            fields = {f for _, f, _, _ in string.Formatter().parse(spec.text) if f}
            self.assertEqual(fields, set(spec.variables), step)

    def test_render_and_no_leftovers(self):
        reg = PromptRegistry()
        for step in reg.steps():
            tpl = reg.get(step)
            out = tpl.render(**{v: f"<{v}>" for v in tpl.variables})
            for v in tpl.variables:
                self.assertIn(f"<{v}>", out, step)
            self.assertNotIn("草稿，待 Srey 审", out, step)
            self.assertNotIn("【占位】", out, step)

    def test_missing_variable_and_unknown_step(self):
        reg = PromptRegistry()
        with self.assertRaises(PromptVariableError):
            reg.get("step8").render(question="q")
        with self.assertRaises(PromptError):
            reg.get("step8_excerpt")

    def test_version_key_format(self):
        key = PromptRegistry().version_key()
        self.assertEqual(key, ";".join(f"{s}={PROMPTS[s].version}" for s in sorted(PROMPTS)))

    def test_extra_templates_format(self):
        self.assertIn("甲、乙", STEP5_SYSTEM_PREFIX.format(zui_neizai="甲、乙", groups="·x：y"))
        self.assertIn("待校对文本：你好{不}", ASR_CORRECTION.format(text="你好{不}"))


if __name__ == "__main__":
    unittest.main()
