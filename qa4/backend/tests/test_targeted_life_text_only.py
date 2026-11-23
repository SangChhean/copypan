
# -*- coding: utf-8 -*-
"""生命读经定向读 HTML：不访问 ES text_life / outline；life_books 表仍可用。"""

from __future__ import annotations

import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from _helpers import quiet

from retrieval.fake import FakeSearchES
from retrieval.targeted import OK, TargetedFetcher
from tools.gen_lookups import build_life_books

quiet("qa4.retrieval")

_LOOKUPS = Path(__file__).resolve().parents[2] / "data" / "lookups" / "life_books.json"

_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "reading_json"

class TestLifeStudyHtmlOnly(unittest.TestCase):
    def test_life_study_does_not_hit_es(self):
        es = FakeSearchES(
            {
                "outline_12490": [
                    {
                        "_id": "ol-1",
                        "book_title": "以弗所书生命读经",
                        "message_number": 2,
                        "chunk_index": 1,
                        "chunk_total": 1,
                        "text": "不应被取到",
                    }
                ],
                "text_life": [
                    {
                        "_id": "t1",
                        "chunk_id": "life_49-2-1",
                        "book_title": "以弗所书生命读经",
                        "message_number": 2,
                        "text": "ES正文不应被取到",
                    }
                ],
            }
        )
        r = asyncio.run(
            TargetedFetcher(
                es,
                life_books=[{"book_title": "以弗所书生命读经", "message_count": 97}],
                reading_json_dir=_FIXTURES,
            ).life_study("以弗所书生命读经", 2)
        )
        self.assertEqual(r.status, OK)
        self.assertTrue(all(b.get("index") == "life_html" for b in r.blocks))
        self.assertNotIn("outline_12490", r.meta.get("parts") or {})
        self.assertIn("life_html", r.meta.get("parts") or {})
        self.assertFalse(es.bodies)  # 未查 ES
        html = r.blocks[0].get("html_zh") or r.blocks[0].get("html") or ""
        self.assertIn("life-title", html)
        self.assertNotIn("ES正文不应被取到", html)

    def test_life_study_one_block_from_html(self):
        r = asyncio.run(
            TargetedFetcher(
                FakeSearchES({}),
                life_books=[{"book_title": "以弗所书生命读经", "message_count": 97}],
                reading_json_dir=_FIXTURES,
            ).life_study("以弗所书生命读经", 2)
        )
        self.assertEqual(len(r.blocks), 1)
        self.assertEqual(r.blocks[0]["index"], "life_html")
        self.assertTrue(r.blocks[0].get("html") or r.blocks[0].get("html_zh"))

class TestLifeBooksFromTextLife(unittest.TestCase):
    def test_build_life_books_matches_checked_in_json(self):
        """build_life_books 以 text_life 为源；与已入库 life_books.json 等价（结构+计数）。"""
        if not _LOOKUPS.is_file():
            self.skipTest("缺 data/lookups/life_books.json")
        existing = json.loads(_LOOKUPS.read_text(encoding="utf-8"))
        self.assertEqual(len(existing), 63)
        self.assertEqual(sum(int(x.get("message_count") or 0) for x in existing), 1984)

        for row in existing:
            self.assertIn("book_title", row)
            self.assertIn("message_count", row)
            self.assertIn("chunk_count", row)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            lines: list[str] = []
            for row in existing:
                bt = row["book_title"]
                mc = int(row["message_count"])
                cc = int(row["chunk_count"])
                base, rem = divmod(cc, mc) if mc else (0, 0)
                n_written = 0
                for mi in range(1, mc + 1):
                    n_chunks = base + (1 if mi <= rem else 0)
                    if n_chunks <= 0:
                        n_chunks = 1
                    for ci in range(1, n_chunks + 1):
                        lines.append(
                            json.dumps(
                                {
                                    "book_title": bt,
                                    "message_number": mi,
                                    "chunk_id": f"life_x-{mi}-{ci}",
                                    "text": "x",
                                },
                                ensure_ascii=False,
                            )
                        )
                        n_written += 1
                self.assertEqual(n_written, cc, msg=bt)
            shard = root / "shard.jsonl"
            shard.write_text("\n".join(lines) + "\n", encoding="utf-8")
            built = build_life_books(root)
        by_e = {r["book_title"]: r for r in existing}
        by_b = {r["book_title"]: r for r in built}
        self.assertEqual(set(by_e), set(by_b))
        for t in by_e:
            self.assertEqual(int(by_e[t]["message_count"]), int(by_b[t]["message_count"]), msg=t)
            self.assertEqual(int(by_e[t]["chunk_count"]), int(by_b[t]["chunk_count"]), msg=t)

if __name__ == "__main__":
    unittest.main()
