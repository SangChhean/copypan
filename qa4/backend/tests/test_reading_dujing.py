# -*- coding: utf-8 -*-
from __future__ import annotations

import sys
import unittest
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from retrieval.reading_dujing import (
    block_level,
    block_level_info,
    has_dujing_in_head,
    is_dujing_block,
    is_empty_dujing_label,
)


class ReadingDujingTest(unittest.TestCase):
    def test_text_not_type(self):
        self.assertTrue(is_dujing_block("读经：耶一1", "", es_type="ot1"))
        self.assertTrue(is_dujing_block("", "Scripture Reading: Jer. 1:1", es_type="text"))
        self.assertFalse(is_dujing_block("壹　大纲", "I. Outline", es_type="b_read"))

    def test_level_zero_for_dujing(self):
        self.assertEqual(block_level(zh="读经：罗一1", es_type="ot2"), 0)
        self.assertEqual(block_level(en="Scripture Reading: Rom. 1:1", es_type="text"), 0)
        self.assertEqual(block_level(zh="壹　总纲", es_type="ot1", kind="feast"), 1)

    def test_level_src_derived(self):
        lv, src = block_level_info(zh="读经：创一1", es_type="b_read", kind="feast")
        self.assertEqual(lv, 0)
        self.assertEqual(src, "dujing_text")

    def test_has_dujing_in_head(self):
        zh = [["第一篇　题", "title"], ["读经：创一1", "ot1"], ["壹　点", "ot1"]]
        en = [["Message One", "title"], ["Scripture Reading: Gen. 1:1", "ot1"]]
        self.assertTrue(has_dujing_in_head(zh, en, head_n=5))
        self.assertFalse(
            has_dujing_in_head(
                [["第一篇", "title"], ["壹　点", "ot1"]],
                [["Message One", "title"], ["I. Point", "ot1"]],
                head_n=5,
            )
        )

    def test_empty_dujing_label(self):
        self.assertTrue(is_empty_dujing_label("读经"))
        self.assertTrue(is_empty_dujing_label("读经："))
        self.assertFalse(is_empty_dujing_label("读经：罗一1"))


if __name__ == "__main__":
    unittest.main()
