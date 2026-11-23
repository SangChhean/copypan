# -*- coding: utf-8 -*-
"""诗歌中/英/西首数对照：解析 reference；首数与歌词路径共用 hymn_data。"""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from hymn.payload import build_hymn_data, parse_hymn_reference
from retrieval.fake import FakeSearchES
from retrieval.targeted import OK, TargetedFetcher


class TestHymnReferenceParse(unittest.TestCase):
    def test_en_and_es(self):
        r = parse_hymn_reference("（英 1　西 1）")
        self.assertEqual(r["number_en"], 1)
        self.assertEqual(r["number_es"], 1)
        self.assertIn("英", r["reference"])

    def test_en_only(self):
        r = parse_hymn_reference("（英 2）")
        self.assertEqual(r["number_en"], 2)
        self.assertIsNone(r["number_es"])

    def test_missing_ok(self):
        r = parse_hymn_reference("")
        self.assertEqual(r["reference"], "")
        self.assertIsNone(r["number_en"])
        self.assertIsNone(r["number_es"])
        r2 = parse_hymn_reference(None)
        self.assertIsNone(r2["number_en"])


class TestHymnDataReference(unittest.TestCase):
    def test_big_with_reference(self):
        data = build_hymn_data(
            {
                "blocks": [
                    {
                        "series": "诗歌",
                        "hymn_number": 1,
                        "name": "诗歌第1首　颂赞三一神",
                        "text": "一　但愿荣耀归于圣父",
                        "reference": "（英 1　西 1）",
                    }
                ]
            }
        )
        h = data["hymns"][0]
        self.assertEqual(h["number_zh"], 1)
        self.assertEqual(h["number_en"], 1)
        self.assertEqual(h["number_es"], 1)
        self.assertEqual(h["reference"], "（英 1　西 1）")

    def test_sup_and_fu(self):
        for series, n, series_zh in (
            ("补充本诗歌", 1, "补充本"),
            ("诗歌附", 3, "诗歌附"),
        ):
            data = build_hymn_data(
                {
                    "blocks": [
                        {
                            "series": series,
                            "hymn_number": n,
                            "text": "一　占位",
                            "reference": "（英 99）" if series.startswith("补充") else "",
                        }
                    ]
                }
            )
            h = data["hymns"][0]
            self.assertEqual(h["series_zh"], series_zh)
            self.assertEqual(h["hymn_number"], n)
            if series.startswith("补充"):
                self.assertEqual(h["number_en"], 99)
                self.assertIsNone(h["number_es"])
            else:
                self.assertIsNone(h["number_en"])

    def test_lyrics_path_same_builder(self):
        """歌词命中后 blocks 同样走 build_hymn_data。"""
        targeted = {
            "blocks": [
                {
                    "series": "诗歌",
                    "hymn_number": 7,
                    "text": "一　哦神你是永远父",
                    "reference": "（英 10　西 5）",
                }
            ],
            "meta": {"from_lyrics": True},
        }
        data = build_hymn_data(targeted)
        self.assertEqual(data["hymns"][0]["number_en"], 10)
        self.assertEqual(data["hymns"][0]["number_es"], 5)

    def test_missing_lang_no_error(self):
        data = build_hymn_data(
            {"blocks": [{"series": "诗歌", "hymn_number": 15, "text": "一　若无流血", "reference": ""}]}
        )
        h = data["hymns"][0]
        self.assertIsNone(h["number_en"])
        self.assertIsNone(h["number_es"])
        self.assertEqual(h["reference"], "")


class TestTargetedHymnReference(unittest.IsolatedAsyncioTestCase):
    async def test_hymn_copies_reference_field(self):
        docs = {
            "hymns": [
                {
                    "_id": "h1",
                    "series": "诗歌",
                    "hymn_number": 1,
                    "chunk_index": 0,
                    "chunk_total": 1,
                    "name": "诗歌第1首",
                    "title": "颂赞",
                    "text": "一　但愿",
                    "reference": "（英 1　西 1）",
                }
            ]
        }
        es = FakeSearchES(docs)
        r = await TargetedFetcher(es).hymn(1)
        self.assertEqual(r.status, OK)
        self.assertEqual(r.blocks[0].get("reference"), "（英 1　西 1）")
        data = build_hymn_data(r.to_dict())
        self.assertEqual(data["hymns"][0]["number_en"], 1)
        self.assertEqual(data["hymns"][0]["number_es"], 1)


if __name__ == "__main__":
    unittest.main()
