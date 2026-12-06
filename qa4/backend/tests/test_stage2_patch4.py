
# -*- coding: utf-8 -*-
"""补丁四：preprocess 制表符/全角冒号；源比对工具离线单元。"""

from __future__ import annotations

import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

import json
import tempfile
import unittest
from pathlib import Path

from scripture.normalize import parse_refs, preprocess_ref_text
from tests._helpers import bible

class TestPreprocessTabColon(unittest.TestCase):
    def test_tab_fullwidth_colon_to_vendor_form(self):
        raw = "腓\t1：5"
        self.assertEqual(preprocess_ref_text(raw), "腓一5")
        refs = parse_refs(raw, bible=bible(), validate=True)
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0].book, "腓")
        self.assertEqual(refs[0].chapter, 1)
        self.assertEqual(refs[0].v_start, 5)

    def test_arabic_colon_without_tab(self):
        self.assertEqual(preprocess_ref_text("太3：16"), "太三16")
        refs = parse_refs("太3：16", bible=bible(), validate=True)
        self.assertEqual(len(refs), 1)
        self.assertEqual((refs[0].book, refs[0].chapter, refs[0].v_start), ("太", 3, 16))

    def test_normal_forms_unchanged(self):
        self.assertEqual(preprocess_ref_text("腓一5"), "腓一5")
        self.assertEqual(preprocess_ref_text("诗十〇二14"), "诗一〇二14")
        self.assertEqual(preprocess_ref_text("诗二十三"), "诗二十三")
        self.assertEqual(preprocess_ref_text("林前三10"), "林前三10")
        refs = parse_refs("腓一5", bible=bible(), validate=True)
        self.assertEqual(len(refs), 1)

if __name__ == "__main__":
    unittest.main()
