# -*- coding: utf-8 -*-
"""步骤 1：reading_json 加载器、场次码映射、全时间索引。夹具不依赖 qa4/data。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "reading_json"


class TestReadingJsonLoader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from retrieval.reading_json import clear_reading_json_caches

        clear_reading_json_caches()
        cls.root = _FIXTURES
        assert (cls.root / "life" / "life_49-2.json").is_file()
        assert (cls.root / "life" / "life_45-13.json").is_file()
        assert (cls.root / "feasts" / "feasts_2020-st_1.json").is_file()

    def tearDown(self):
        from retrieval.reading_json import clear_reading_json_caches

        clear_reading_json_caches()

    def test_load_life_attaches_levels(self):
        from retrieval.reading_json import load_message

        doc = load_message("life_49-2", root=self.root, use_cache=False)
        self.assertEqual(doc.get("id"), "life_49-2")
        blocks = doc.get("blocks") or []
        self.assertGreater(len(blocks), 3)
        title = blocks[0]
        self.assertEqual(title.get("type"), "title")
        self.assertEqual(title.get("level"), 0)
        self.assertEqual(title.get("level_en"), 0)
        # heading 壹 → level 1
        heading = next(b for b in blocks if b.get("type") == "heading")
        self.assertEqual(heading.get("level"), 1)
        self.assertEqual(heading.get("level_en"), heading.get("level"))

    def test_load_life_empty_dujing_level_zero(self):
        from retrieval.reading_json import load_message
        from retrieval.reading_dujing import is_empty_dujing_label

        doc = load_message("life_45-13", root=self.root, use_cache=False)
        blocks = doc.get("blocks") or []
        duj = next(b for b in blocks if is_empty_dujing_label(str(b.get("zh") or "")))
        self.assertEqual(duj.get("level"), 0)
        self.assertTrue(str(duj.get("en") or "").startswith("Scripture Reading"))

    def test_load_feast_levels(self):
        from retrieval.reading_json import load_message

        doc = load_message("feasts_2020-st_1", root=self.root, use_cache=False)
        self.assertEqual(doc.get("year"), 2020)
        self.assertEqual(doc.get("conference_code"), "st")
        blocks = doc.get("blocks") or []
        b_read = next(b for b in blocks if b.get("type") == "b_read")
        self.assertEqual(b_read.get("level"), 0)
        ot1 = next(b for b in blocks if b.get("type") == "ot1")
        self.assertEqual(ot1.get("level"), 1)

    def test_cache_returns_same_object(self):
        from retrieval.reading_json import clear_reading_json_caches, load_message

        clear_reading_json_caches()
        a = load_message("life_49-2", root=self.root, use_cache=True)
        b = load_message("life_49-2", root=self.root, use_cache=True)
        self.assertIs(a, b)

    def test_missing_dir_clear_error(self):
        from retrieval.reading_json import ReadingJsonError, load_message

        missing = Path(tempfile.mkdtemp()) / "no_such_reading_json"
        with self.assertRaises(ReadingJsonError) as ctx:
            load_message("life_49-2", root=missing)
        self.assertIn("目录不存在", str(ctx.exception))

    def test_missing_file_clear_error(self):
        from retrieval.reading_json import ReadingJsonError, load_message

        with self.assertRaises(ReadingJsonError) as ctx:
            load_message("life_999-999", root=self.root)
        self.assertIn("缺少文件", str(ctx.exception))

    def test_feast_index_from_fixtures(self):
        from retrieval.reading_json import build_feast_index

        idx = build_feast_index(self.root)
        info = idx.get((2020, "st"))
        self.assertIsNotNone(info)
        self.assertEqual(info.conference_name, "2020年夏训")
        self.assertIn(1, info.message_numbers)


class TestFeastCodeMap(unittest.TestCase):
    def test_month_to_codes_table(self):
        from retrieval.reading_json import (
            conference_code_to_month_code,
            load_feast_code_map,
            month_code_to_conference_codes,
        )

        m = load_feast_code_map()
        table = m.get("month_to_codes") or {}
        self.assertEqual(table.get("01"), ["ic"])
        self.assertEqual(table.get("02"), ["is"])
        self.assertEqual(table.get("03"), ["mdc"])
        self.assertEqual(table.get("04"), ["st"])
        self.assertEqual(table.get("05"), ["if"])
        self.assertEqual(table.get("06"), ["tgc"])
        self.assertEqual(table.get("07"), ["wt"])
        self.assertEqual(month_code_to_conference_codes("08")[0], "ftta-s")
        self.assertIn("ftta", month_code_to_conference_codes("08"))
        self.assertEqual(month_code_to_conference_codes("09")[0], "ftta-f")
        self.assertEqual(conference_code_to_month_code("st"), "04")
        self.assertEqual(conference_code_to_month_code("ftta"), "08")


class TestFttaIndexBehavior(unittest.TestCase):
    """全时间歧义：有全量 reading_json 时用索引；否则回退 feasts.json（夹具年不足）。"""

    def test_resolve_uses_reading_json_when_available(self):
        from pipeline.step03_rules import resolve_ftta_ambiguous
        from retrieval.reading_json import clear_reading_json_caches, resolve_reading_json_dir

        clear_reading_json_caches()
        # 默认 data/reading_json（本机 junction → server 导出）
        root = resolve_reading_json_dir()
        if not (root / "feasts").is_dir():
            self.skipTest("无全量 reading_json/feasts，跳过索引行为断言")

        class D:
            reading_json_dir = root
            feasts = []

        r = resolve_ftta_ambiguous("2020年全时间训练第1篇", deps=D())
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["month_code"], "08")
        self.assertIn("春季", r.get("scope_note") or "")

        r2 = resolve_ftta_ambiguous("2019年全时间训练第1篇", deps=D())
        self.assertEqual(r2["status"], "ask")
        self.assertIn("安那翰春季全时间训练", r2["message"])
        self.assertIn("安那翰秋季全时间训练", r2["message"])

        r3 = resolve_ftta_ambiguous("2030年全时间训练第1篇", deps=D())
        self.assertEqual(r3["status"], "none")

        r4 = resolve_ftta_ambiguous("1999年全时间训练第1篇", deps=D())
        self.assertEqual(r4["status"], "ok")
        self.assertEqual(r4["feast_name"], "1999年安那翰全时间训练")
        self.assertNotIn("春", r4.get("scope_note") or "")


if __name__ == "__main__":
    unittest.main()
