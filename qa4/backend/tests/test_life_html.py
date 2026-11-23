# -*- coding: utf-8 -*-
"""生命读经 HTML 解析 / 书号 / 展示转义 / 定向取篇。"""

from __future__ import annotations

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from pipeline.orchestrator import _chunk_direct
from retrieval.life_html import (
    book_no_for_life_title,
    canonical_life_book_title,
    load_life_message,
    outline_level,
    parse_life_html,
    render_display_html,
)
from retrieval.targeted import NOT_FOUND, OK, TargetedFetcher

_SAMPLE = """
<html><body>
<h3>示例书生命读经</h3>
<h3>第一篇　总题</h3>
<div style="text-align: center; font-weight: bold;">壹　总纲</div>
<div style="text-align: center; font-weight: bold;">一　细目</div>
<div style="text-align: center; font-weight: bold;">１　条目</div>
<div style="text-align: center; font-weight: bold;">a　小点</div>
<div style="text-align: center; font-weight: bold;">（一）括号</div>
<div style="text-align: center; font-weight: bold;">无编号小标题</div>
<div style="text-align: justify;">正文甲，含 &lt;script&gt;alert(1)&lt;/script&gt; 字面。</div>
<div style="text-align: justify;">正文乙。</div>
</body></html>
"""


class TestParseAndLevels(unittest.TestCase):
    def test_parse_title_levels_body(self):
        segs = parse_life_html(_SAMPLE)
        kinds = [s.kind for s in segs]
        self.assertEqual(kinds.count("title"), 2)
        outlines = [s for s in segs if s.kind == "outline"]
        self.assertEqual(outlines[0].level, 1)  # 壹
        self.assertEqual(outlines[1].level, 2)  # 一
        self.assertEqual(outlines[2].level, 3)  # 全角数字
        self.assertEqual(outlines[3].level, 4)  # a
        self.assertEqual(outlines[4].level, 3)  # （一）
        self.assertEqual(outlines[5].level, 0)  # 无编号
        bodies = [s for s in segs if s.kind == "body"]
        self.assertEqual(len(bodies), 2)
        self.assertIn("正文甲", bodies[0].text)

    def test_outline_level_halfwidth_digit(self):
        self.assertEqual(outline_level("1　半角"), 3)
        self.assertEqual(outline_level("普通标题"), 0)


class TestDisplayEscape(unittest.TestCase):
    def test_script_escaped_in_display_html(self):
        segs = parse_life_html(_SAMPLE)
        html = render_display_html(segs, message_title="第一篇　总题")
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>", html)
        self.assertIn('class="outline level1"', html)
        self.assertIn('class="outline level0"', html)
        self.assertIn('class="body"', html)
        self.assertIn("<h3 class=\"life-title\">", html)

    def test_dujing_line_hanging_indent(self):
        from retrieval.life_html import LifeSegment, render_display_html as render

        segs = [
            LifeSegment(kind="title", text="篇题", level=0),
            LifeSegment(kind="body", text="读经", level=0),
            LifeSegment(kind="body", text="读经：", level=0),
            LifeSegment(kind="body", text="读经：罗一1～5", level=0),
            LifeSegment(kind="body", text="普通正文。", level=0),
        ]
        html = render(segs, message_title="篇题")
        self.assertIn('class="hanging-indent"', html)
        self.assertIn('class="dujing-label"', html)
        self.assertIn("罗一1～5", html)
        self.assertIn('class="body"', html)
        self.assertIn("普通正文", html)
        # 空读经行不输出
        self.assertEqual(html.count("dujing-label"), 1)
        self.assertNotIn(">读经</span></div>", html)

    def test_empty_dujing_dropped_from_load_and_model(self):
        from retrieval.life_html import (
            LifeSegment,
            drop_empty_dujing_segments,
            is_empty_dujing_line,
            load_life_message,
            message_to_block,
        )

        self.assertTrue(is_empty_dujing_line("读经"))
        self.assertTrue(is_empty_dujing_line("读经："))
        self.assertTrue(is_empty_dujing_line("讀經：  "))
        self.assertFalse(is_empty_dujing_line("读经：罗一1"))
        self.assertFalse(is_empty_dujing_line("普通正文"))

        kept = drop_empty_dujing_segments(
            [
                LifeSegment(kind="body", text="读经", level=0),
                LifeSegment(kind="body", text="读经：创一1", level=0),
                LifeSegment(kind="outline", text="壹　纲", level=1),
            ]
        )
        self.assertEqual([s.text for s in kept], ["读经：创一1", "壹　纲"])

        html_dir = Path(__file__).resolve().parents[2] / "data" / "zhi_shi_html" / "read_life_v2"
        if not (html_dir / "life_45-13.json").is_file():
            self.skipTest("缺罗马书第13篇 HTML")
        msg = load_life_message(
            "罗马书生命读经",
            13,
            life_books=[{"book_title": "罗马书生命读经", "message_count": 69}],
            html_dir=html_dir,
        )
        self.assertTrue(msg.ok)
        for s in msg.segments:
            self.assertFalse(is_empty_dujing_line(s.text), s.text)
        blk = message_to_block(msg)
        joined = "\n".join(str(x.get("text") or "") for x in (blk.get("segments") or []))
        self.assertNotIn("读经\n", joined + "\n")
        # 模型用的 segments 不含裸「读经」
        self.assertFalse(any(str(x.get("text") or "").strip() in {"读经", "讀經"} for x in blk["segments"]))
        self.assertNotIn(">读经</span>", blk.get("html") or "")


class TestBookNo(unittest.TestCase):
    def test_yage_shu_alias(self):
        self.assertEqual(canonical_life_book_title("雅歌书生命读经"), "雅歌生命读经")
        self.assertEqual(book_no_for_life_title("雅歌书生命读经"), 22)
        self.assertEqual(book_no_for_life_title("雅歌生命读经"), 22)
        self.assertEqual(book_no_for_life_title("罗马书生命读经"), 45)
        self.assertEqual(book_no_for_life_title("撒母耳记生命读经"), 9)
        self.assertEqual(book_no_for_life_title("列王纪生命读经"), 11)
        self.assertEqual(book_no_for_life_title("历代志生命读经"), 13)


class TestLoadAndTargeted(unittest.TestCase):
    def _dir_with_sample(self, book_no: int = 99, msg_no: int = 1) -> Path:
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        (root / f"life_{book_no}-{msg_no}.json").write_text(_SAMPLE, encoding="utf-8")
        return root

    def test_file_missing(self):
        root = self._dir_with_sample(99, 1)
        msg = load_life_message(
            "罗马书生命读经",
            999,
            life_books=[{"book_title": "罗马书生命读经", "message_count": 69}],
            html_dir=root,
        )
        self.assertEqual(msg.error, "没有这一篇")

    def test_load_ok_and_life_study_one_block(self):
        # load_life_message 仍覆盖 read_life_v2 解析；定向取篇改走 reading_json 夹具
        root = self._dir_with_sample(45, 3)
        books = [{"book_title": "罗马书生命读经", "message_count": 69, "chunk_count": 1}]
        msg = load_life_message("罗马书生命读经", 3, life_books=books, html_dir=root)
        self.assertFalse(msg.error)
        self.assertEqual(msg.message_title, "第一篇　总题")
        self.assertTrue(any(s.kind == "body" for s in msg.segments))

        fixtures = Path(__file__).resolve().parent / "fixtures" / "reading_json"
        r = asyncio.run(
            TargetedFetcher(
                None,
                life_books=[{"book_title": "以弗所书生命读经", "message_count": 97}],
                reading_json_dir=fixtures,
            ).life_study("以弗所书生命读经", 2)
        )
        self.assertEqual(r.status, OK)
        self.assertEqual(len(r.blocks), 1)
        self.assertEqual(r.blocks[0]["index"], "life_html")
        self.assertIn("html", r.blocks[0])
        self.assertEqual(r.meta.get("source"), "reading_json")
        self.assertIn("life-title", r.blocks[0].get("html_zh") or r.blocks[0].get("html") or "")

    def test_life_study_not_found(self):
        fixtures = Path(__file__).resolve().parent / "fixtures" / "reading_json"
        r = asyncio.run(
            TargetedFetcher(
                None,
                life_books=[{"book_title": "罗马书生命读经", "message_count": 69}],
                reading_json_dir=fixtures,
            ).life_study("罗马书生命读经", 3)
        )
        self.assertEqual(r.status, NOT_FOUND)
        self.assertIn("没有这一篇", " ".join(r.meta.get("notes") or []) + str(r.meta.get("missing")))


class TestDirectOneBlock(unittest.TestCase):
    def test_chunk_direct_html_single(self):
        blocks = [
            {
                "index": "life_html",
                "html": '<h3 class="life-title">题</h3><div class="body">正</div>',
                "text": "",
                "segments": [{"kind": "body", "text": "正", "level": 0}],
                "book_title": "罗马书生命读经",
                "message_number": 3,
            }
        ]
        chunks = _chunk_direct(blocks, 800)
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0]["html"], blocks[0]["html"])
        self.assertEqual(chunks[0]["meta"].get("content_type"), "html")
        self.assertNotIn("segments", chunks[0]["meta"])


class TestFeastUnaffected(unittest.TestCase):
    def test_feast_uses_reading_json_not_es(self):
        from retrieval.fake import FakeSearchES

        fixtures = Path(__file__).resolve().parent / "fixtures" / "reading_json"
        feasts = [{"year": 2020, "month_code": "04", "name": "2020年夏季训练"}]
        es = FakeSearchES(
            {
                "outline_feasts": [
                    {
                        "_id": "a",
                        "book_title": "2020年夏季训练",
                        "message_number": 1,
                        "chunk_index": 1,
                        "chunk_total": 1,
                        "text": "不应被取到",
                    }
                ]
            }
        )
        r = asyncio.run(
            TargetedFetcher(es, feasts=feasts, reading_json_dir=fixtures).feast(2020, "04", 1)
        )
        self.assertEqual(r.status, OK)
        self.assertEqual(r.meta.get("source"), "reading_json")
        self.assertTrue(all(b["index"] == "feast_html" for b in r.blocks))
        self.assertFalse(es.bodies)


if __name__ == "__main__":
    unittest.main()
