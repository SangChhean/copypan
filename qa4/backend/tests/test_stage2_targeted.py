
# -*- coding: utf-8 -*-
"""阶段 2：定向取篇（完整性数据驱动；节期按篇；诗歌 series；0/1 起始）。"""

from __future__ import annotations

import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

import asyncio
import unittest
from pathlib import Path

from _helpers import BIBLE_DIR, bible, quiet

from retrieval.fake import FakeRetrievalService, FakeSearchES, load_fixture
from retrieval.targeted import (
    INCOMPLETE,
    NOT_FOUND,
    NOT_SUPPORTED,
    OK,
    UNKNOWN_TOTAL,
    TargetedFetcher,
    analyze_orders,
)
from scripture.normalize import parse_refs

quiet("qa4.retrieval")

def _life(ns, bt="甲书生命读经", mn=3):
    return [
        {"_id": f"life_9-{mn}-{i}", "chunk_id": f"life_9-{mn}-{i}", "book_title": bt, "message_number": mn, "text": f"正文段{i}"}
        for i in ns
    ]

class TestAnalyzeOrders(unittest.TestCase):
    def test_base1_complete(self):
        info = analyze_orders([1, 2, 3], expected_total=3, orders_base=1, hits_total=3, fetched=3, has_total_field=True)
        self.assertEqual(info["status"], OK)
        self.assertTrue(info["orders_contiguous"])
        self.assertEqual(info["missing_orders"], [])

    def test_base0_complete(self):
        info = analyze_orders([0, 1, 2], expected_total=3, orders_base=0, hits_total=3, fetched=3, has_total_field=True)
        self.assertEqual(info["status"], OK)
        self.assertEqual(info["orders_base"], 0)

    def test_missing_one(self):
        info = analyze_orders([1, 3], expected_total=3, orders_base=1, hits_total=2, fetched=2, has_total_field=True)
        self.assertEqual(info["status"], INCOMPLETE)
        self.assertEqual(info["missing_orders"], [2])
        self.assertFalse(info["orders_contiguous"])

    def test_extra_and_dup(self):
        info = analyze_orders([1, 2, 2, 9], expected_total=3, orders_base=1, hits_total=4, fetched=4, has_total_field=True)
        self.assertEqual(info["status"], INCOMPLETE)
        self.assertIn(9, info["extra_orders"])
        self.assertIn(2, info["duplicate_orders"])

    def test_text_no_total_gaps_are_unknown(self):
        info = analyze_orders([1, 2, 10], expected_total=None, orders_base=0, hits_total=3, fetched=3, has_total_field=False)
        self.assertEqual(info["status"], UNKNOWN_TOTAL)
        self.assertEqual(info["missing_orders"], [])

    def test_text_truncated_incomplete(self):
        info = analyze_orders([1, 2], expected_total=None, orders_base=0, hits_total=7, fetched=2, has_total_field=False)
        self.assertEqual(info["status"], INCOMPLETE)

class TestLifeStudy(unittest.TestCase):
    """生命读经定向改为 reading_json；不再查 text_life ES。"""

    _FIXTURES = Path(__file__).resolve().parent / "fixtures" / "reading_json"

    def test_one_html_block_ok(self):
        books = [{"book_title": "以弗所书生命读经", "message_count": 97}]
        r = asyncio.run(
            TargetedFetcher(
                FakeSearchES({}),
                life_books=books,
                reading_json_dir=self._FIXTURES,
            ).life_study("以弗所书生命读经", 2)
        )
        self.assertEqual(r.status, OK)
        self.assertEqual(len(r.blocks), 1)
        self.assertEqual(r.blocks[0]["index"], "life_html")
        self.assertEqual(r.meta.get("source"), "reading_json")
        self.assertIn("life-title", r.blocks[0].get("html_zh") or "")
        self.assertIn("html_en", r.blocks[0])
        self.assertIn("html_zh_tw", r.blocks[0])

    def test_does_not_query_es_text_life(self):
        es = FakeSearchES({"text_life": _life([1, 2, 3], bt="以弗所书生命读经", mn=2)})
        r = asyncio.run(
            TargetedFetcher(
                es,
                life_books=[{"book_title": "以弗所书生命读经", "message_count": 97}],
                reading_json_dir=self._FIXTURES,
            ).life_study("以弗所书生命读经", 2)
        )
        self.assertEqual(r.status, OK)
        self.assertTrue(all(b["index"] == "life_html" for b in r.blocks))
        self.assertTrue(all("text_life" not in str(i) for i, _ in (es.bodies or [])))

    def test_not_found(self):
        r = asyncio.run(
            TargetedFetcher(
                FakeSearchES({}),
                life_books=[{"book_title": "罗马书生命读经", "message_count": 69}],
                reading_json_dir=self._FIXTURES,
            ).life_study("无此书生命读经", 1)
        )
        self.assertEqual(r.status, NOT_FOUND)

    def test_missing_file_not_found(self):
        r = asyncio.run(
            TargetedFetcher(
                FakeSearchES({}),
                life_books=[{"book_title": "罗马书生命读经", "message_count": 69}],
                reading_json_dir=self._FIXTURES,
            ).life_study("罗马书生命读经", 3)
        )
        self.assertEqual(r.status, NOT_FOUND)
        self.assertIn("罗马书生命读经", r.meta["missing"])
        self.assertIn("没有这一篇", " ".join(r.meta.get("notes") or []))

class TestFeastAndHymn(unittest.TestCase):
    feasts = [
        {"year": 2020, "month_code": "04", "name": "2020年夏季训练"},
        {"year": 1997, "month_code": "08", "name": "1997年示例全时间"},
    ]
    _FIXTURES = Path(__file__).resolve().parent / "fixtures" / "reading_json"

    def test_feast_reading_json_one_block(self):
        r = asyncio.run(
            TargetedFetcher(
                FakeSearchES({}),
                feasts=self.feasts,
                reading_json_dir=self._FIXTURES,
            ).feast(2020, "04", 1)
        )
        self.assertEqual(r.status, OK)
        self.assertEqual(len(r.blocks), 1)
        self.assertEqual(r.blocks[0]["index"], "feast_html")
        self.assertEqual(r.meta.get("source"), "reading_json")

    def test_feast_missing_message_number_not_found(self):
        r = asyncio.run(
            TargetedFetcher(
                FakeSearchES({}),
                feasts=self.feasts,
                reading_json_dir=self._FIXTURES,
            ).feast(2020, "04")
        )
        self.assertEqual(r.status, NOT_FOUND)

    def test_feast_with_message_number_only_that_msg(self):
        r = asyncio.run(
            TargetedFetcher(
                FakeSearchES({}),
                feasts=self.feasts,
                reading_json_dir=self._FIXTURES,
            ).feast(2020, "04", message_number=1)
        )
        self.assertEqual(r.status, OK)
        self.assertEqual([b["message_number"] for b in r.blocks], [1])

    def test_feast_not_in_table_or_index(self):
        f = TargetedFetcher(
            FakeSearchES({}),
            feasts=self.feasts,
            reading_json_dir=self._FIXTURES,
        )
        r1 = asyncio.run(f.feast(1998, "01", 1))
        self.assertEqual(r1.status, NOT_FOUND)
        self.assertIn("当前数据中没有这一场", " ".join(r1.meta.get("notes") or []))
        r2 = asyncio.run(f.feast(2020, "04", message_number=9))
        self.assertEqual(r2.status, NOT_FOUND)
        self.assertIn("没有这一篇", " ".join(r2.meta.get("notes") or []))

    def test_hymn_full_default_series(self):
        hymns = [p for p in load_fixture() if p["_logical"] == "hymns"]
        es = FakeSearchES({"hymns": hymns}, shuffle_seed=3)
        r = asyncio.run(TargetedFetcher(es).hymn(1))
        self.assertEqual(r.status, OK)
        self.assertEqual(len(r.blocks), 1)
        self.assertEqual(r.meta["series"], "诗歌")
        self.assertIn("第一首全文", r.blocks[0]["text"])
        rb = asyncio.run(TargetedFetcher(es).hymn(1, series="补充本诗歌"))
        self.assertIn("补充本", rb.blocks[0]["text"])
        self.assertEqual(asyncio.run(TargetedFetcher(es).hymn(999)).status, NOT_FOUND)

    def test_hymn_overlap_number_series_disambiguates(self):
        """同一号码两 series：默认大本；显式补充本。"""
        docs = [
            {
                "_id": "h-daben",
                "series": "诗歌",
                "hymn_number": 42,
                "chunk_index": 0,
                "chunk_total": 1,
                "unit_type": "full",
                "text": "大本42全文占位",
            },
            {
                "_id": "h-buchong",
                "series": "补充本诗歌",
                "hymn_number": 42,
                "chunk_index": 0,
                "chunk_total": 1,
                "unit_type": "full",
                "text": "补充本42全文占位",
            },
        ]
        es = FakeSearchES({"hymns": docs})
        rd = asyncio.run(TargetedFetcher(es).hymn(42))
        self.assertEqual(rd.status, OK)
        self.assertEqual(rd.meta["series"], "诗歌")
        self.assertIn("大本42", rd.blocks[0]["text"])
        rb = asyncio.run(TargetedFetcher(es).hymn(42, series="补充本诗歌"))
        self.assertIn("补充本42", rb.blocks[0]["text"])

@unittest.skipUnless(BIBLE_DIR.is_dir(), "bible_data 未就绪")
class TestScriptureAndNotes(unittest.TestCase):
    def test_scripture_ranges_and_whole_chapter(self):
        f = TargetedFetcher(None, bible=bible())
        r = asyncio.run(f.scripture(parse_refs("诗篇二十三篇，罗八30～28", bible=bible())))
        self.assertEqual(r.status, OK)
        orders = [b["order"] for b in r.blocks]
        self.assertEqual(len(r.blocks), bible().verse_count(19, 23) + 3)
        self.assertEqual(orders[: bible().verse_count(19, 23)], sorted(orders[: bible().verse_count(19, 23)]))

    def test_footnotes_by_verse(self):
        f = TargetedFetcher(None, bible=bible())
        r = f.footnotes_for(parse_refs("约三16", bible=bible())[0])
        self.assertEqual(r.status, OK)
        self.assertEqual([b["order"] for b in r.blocks], sorted(b["order"] for b in r.blocks))
        # 整章按节展开（不再 NOT_SUPPORTED）；书卷总览仍不支持
        ch = f.footnotes_for(parse_refs("诗篇二十三篇", bible=bible())[0])
        self.assertIn(ch.status, {OK, NOT_FOUND})
        self.assertEqual(ch.meta.get("mode"), "by_verse")
        book = f.footnotes_for(parse_refs("罗马书", bible=bible())[0])
        self.assertEqual(book.status, NOT_SUPPORTED)

if __name__ == "__main__":
    unittest.main()
