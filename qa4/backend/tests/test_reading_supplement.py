# -*- coding: utf-8 -*-
"""补充 reading_json：索引合并、主站优先、English 回退、缺场命中。"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

_MAIN_FIX = Path(__file__).resolve().parent / "fixtures" / "reading_json"
_SUPP_FIX = Path(__file__).resolve().parent / "fixtures" / "reading_json_supplement"


class TestReadingSupplement(unittest.TestCase):
    def tearDown(self):
        from retrieval.reading_json import clear_reading_json_caches

        clear_reading_json_caches()

    def test_supplement_id_loads(self):
        from retrieval.reading_json import load_message

        doc = load_message(
            "feasts_1999-if_1",
            root=_MAIN_FIX,
            supplement_dir=_SUPP_FIX,
            use_cache=False,
        )
        self.assertEqual(doc.get("id"), "feasts_1999-if_1")
        self.assertTrue(doc.get("supplement"))
        self.assertTrue(doc.get("blocks"))

    def test_main_wins_over_supplement(self):
        from retrieval.reading_json import load_message

        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        main = Path(td.name) / "main"
        supp = Path(td.name) / "supp"
        (main / "feasts").mkdir(parents=True)
        (supp / "feasts").mkdir(parents=True)
        mid = "feasts_1999-if_1"
        main_doc = {
            "id": mid,
            "kind": "feasts",
            "year": 1999,
            "conference_code": "if",
            "conference_name": "1999年秋季长老训练",
            "message_number": 1,
            "blocks": [{"i": 0, "type": "title", "zh": "主站篇题", "en": "Main EN"}],
        }
        supp_doc = {
            "id": mid,
            "kind": "feasts",
            "year": 1999,
            "conference_code": "if",
            "conference_name": "1999年秋季长老训练",
            "message_number": 1,
            "supplement": True,
            "en_status": "missing",
            "blocks": [{"i": 0, "type": "title", "zh": "补充篇题", "en": ""}],
        }
        (main / "feasts" / f"{mid}.json").write_text(
            json.dumps(main_doc, ensure_ascii=False), encoding="utf-8"
        )
        (supp / "feasts" / f"{mid}.json").write_text(
            json.dumps(supp_doc, ensure_ascii=False), encoding="utf-8"
        )
        doc = load_message(mid, root=main, supplement_dir=supp, use_cache=False)
        self.assertEqual(doc["blocks"][0]["zh"], "主站篇题")
        self.assertEqual(doc["blocks"][0]["en"], "Main EN")

    def test_en_fallback_note(self):
        from retrieval.reading_json import load_message
        from retrieval.reading_render import render_feast_html_from_blocks

        doc = load_message(
            "feasts_1999-if_1",
            root=_MAIN_FIX,
            supplement_dir=_SUPP_FIX,
            use_cache=False,
        )
        en = render_feast_html_from_blocks(doc["blocks"], lang="en")
        self.assertIn("English 暂无", en)
        self.assertIn("feast-title", en)
        # 回退中文正文
        self.assertTrue(any(b.get("zh") and b["zh"] in en for b in doc["blocks"] if b.get("type") != "title") or "feast-outline" in en)

    def test_index_includes_supplement(self):
        from retrieval.reading_json import build_feast_index, resolve_feast_message_id

        idx = build_feast_index(_MAIN_FIX, supplement_dir=_SUPP_FIX)
        self.assertIn((1999, "if"), idx)
        self.assertIn(1, idx[(1999, "if")].message_numbers)
        mid, err = resolve_feast_message_id(
            1999, "05", 1, feast_name="1999年秋季长老训练", root=_MAIN_FIX, supplement_dir=_SUPP_FIX
        )
        self.assertEqual(mid, "feasts_1999-if_1")
        self.assertIsNone(err)
        mid2, err2 = resolve_feast_message_id(
            1999, "05", 999, root=_MAIN_FIX, supplement_dir=_SUPP_FIX
        )
        self.assertIsNone(mid2)
        self.assertIn("没有这一篇", err2 or "")

    def test_missing_supplement_dir_ok(self):
        from retrieval.reading_json import build_feast_index, resolve_reading_supplement_dir

        missing = Path(tempfile.mkdtemp()) / "no_supp"
        self.assertIsNone(resolve_reading_supplement_dir(supplement_dir=missing))
        idx = build_feast_index(_MAIN_FIX, supplement_dir=missing)
        self.assertIn((2020, "st"), idx)

    def test_targeted_three_supplemented_conferences(self):
        from retrieval.fake import FakeSearchES
        from retrieval.targeted import OK, NOT_FOUND, TargetedFetcher

        feasts = [
            {"year": 1999, "month_code": "05", "name": "1999年秋季长老训练"},
            {"year": 2000, "month_code": "02", "name": "2000年春季长老训练"},
            {"year": 2026, "month_code": "05", "name": "2026年秋季长老训练"},
        ]
        # 用真实补充目录（build 产物）；主站夹具
        from config.settings import get_settings, reset_settings_cache

        reset_settings_cache()
        settings = get_settings(require_runtime=False)
        supp = Path(settings.reading_json_supplement_dir)
        if not (supp / "feasts").is_dir():
            self.skipTest("无 reading_json_supplement")
        t = TargetedFetcher(
            FakeSearchES({}),
            feasts=feasts,
            reading_json_dir=_MAIN_FIX,
            reading_json_supplement_dir=supp,
        )
        for y, mc, n in ((1999, "05", 1), (2000, "02", 1), (2026, "05", 1)):
            r = asyncio.run(t.feast(y, mc, n))
            self.assertEqual(r.status, OK, msg=f"{y}/{mc}")
            self.assertTrue(r.blocks)
        r_bad = asyncio.run(t.feast(1999, "05", 999))
        self.assertEqual(r_bad.status, NOT_FOUND)
        self.assertIn("没有这一篇", " ".join(r_bad.meta.get("notes") or []))


if __name__ == "__main__":
    unittest.main()
