# -*- coding: utf-8 -*-
"""节期纲目 HTML：去前缀、层级、转义、单块、读经、独立 feast-* class。"""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional
from unittest.mock import AsyncMock

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from pipeline.step08_answer import targeted_summary
from retrieval.feast_html import (
    feast_message_to_block,
    outline_lines_from_docs,
    segments_from_feast_docs,
    strip_feast_prefix,
)
from retrieval.life_html import outline_level, parse_life_html, render_display_html
from retrieval.targeted import OK, TargetedFetcher


_DOCS = [
    {
        "chunk_index": 1,
        "chunk_total": 2,
        "message_title": "篇题甲",
        "message_number": 1,
        "text": "2020年夏季训练　篇题甲\n\n壹　总纲要点。\n　一　细目甲。",
    },
    {
        "chunk_index": 2,
        "chunk_total": 2,
        "message_title": "篇题甲",
        "message_number": 1,
        "text": "2020年夏季训练　篇题甲\n\n贰　第二大点。<script>x</script>",
    },
]

_DOCS_WITH_DUJING = [
    {
        "chunk_index": 1,
        "chunk_total": 1,
        "message_title": "篇题乙",
        "message_number": 2,
        "text": "2020年夏季训练　篇题乙\n\n读经：耶一1～10。\n壹　大点。",
    },
]

_DOCS_EMPTY_DUJING = [
    {
        "chunk_index": 1,
        "chunk_total": 1,
        "message_title": "篇题丙",
        "message_number": 3,
        "text": "2020年夏季训练　篇题丙\n\n读经：\n壹　大点。",
    },
]


class TestFeastHtml(unittest.TestCase):
    def test_strip_prefix_once(self):
        t = strip_feast_prefix(_DOCS[0]["text"], "2020年夏季训练", "篇题甲")
        self.assertFalse(t.startswith("2020年夏季训练"))
        self.assertIn("壹　总纲要点", t)

    def test_outline_levels(self):
        lines = outline_lines_from_docs(_DOCS, book_title="2020年夏季训练", message_title="篇题甲")
        self.assertTrue(any(x.startswith("壹") for x in lines))
        self.assertEqual(outline_level("壹　总纲要点。"), 1)
        self.assertEqual(outline_level("一　细目甲。"), 2)

    def test_feast_level_classes_distinct_for_yi_levels(self):
        """壹/一/1/a → feast-level1..4 互不相同（加粗约定由前端 .feast-level1 独占）。"""
        docs = [
            {
                "chunk_index": 1,
                "chunk_total": 1,
                "message_title": "层级测",
                "message_number": 9,
                "text": (
                    "2020年夏季训练　层级测\n\n"
                    "壹　甲。\n"
                    "一　乙。\n"
                    "1　丙。\n"
                    "a　丁。"
                ),
            }
        ]
        blk = feast_message_to_block(
            docs,
            book_title="2020年夏季训练",
            message_title="层级测",
            message_number=9,
        )
        html = blk["html"]
        for lv, marker in ((1, "壹"), (2, "一"), (3, "1"), (4, "a")):
            self.assertIn(f'class="feast-outline feast-level{lv}"', html, marker)
        self.assertEqual(outline_level("壹　甲。"), 1)
        self.assertEqual(outline_level("一　乙。"), 2)
        self.assertEqual(outline_level("1　丙。"), 3)
        self.assertEqual(outline_level("a　丁。"), 4)
        # 四层 class 字符串互不相同
        classes = [f"feast-level{i}" for i in (1, 2, 3, 4)]
        self.assertEqual(len(set(classes)), 4)

    def test_escape_and_single_block_feast_classes(self):
        blk = feast_message_to_block(
            _DOCS,
            book_title="2020年夏季训练",
            message_title="篇题甲",
            message_number=1,
            year=2020,
            month_code="04",
        )
        self.assertEqual(blk["index"], "feast_html")
        html = blk["html"]
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>", html)
        self.assertIn('class="feast-outline feast-level1"', html)
        self.assertIn('class="feast-title"', html)
        # 不含居中内联样式 / 旧 life class
        self.assertNotIn("text-align:center", html.replace(" ", ""))
        self.assertNotIn("text-align: center", html)
        self.assertNotIn('class="outline level', html)
        self.assertNotIn("life-title", html)
        self.assertEqual(html.count("2020年夏季训练"), 0)
        kinds = [s["kind"] for s in blk["segments"]]
        self.assertIn("title", kinds)
        self.assertIn("outline", kinds)

    def test_dujing_shown_when_present(self):
        blk = feast_message_to_block(
            _DOCS_WITH_DUJING,
            book_title="2020年夏季训练",
            message_title="篇题乙",
            message_number=2,
        )
        html = blk["html"]
        self.assertIn("feast-dujing", html)
        self.assertIn("耶一1～10", html)
        # 读经在篇题后、壹之前
        i_title = html.find("feast-title")
        i_duj = html.find("feast-dujing")
        i_yi = html.find("壹　大点")
        self.assertLess(i_title, i_duj)
        self.assertLess(i_duj, i_yi)

    def test_empty_dujing_omitted(self):
        blk = feast_message_to_block(
            _DOCS_EMPTY_DUJING,
            book_title="2020年夏季训练",
            message_title="篇题丙",
            message_number=3,
        )
        self.assertNotIn("feast-dujing", blk["html"])
        self.assertNotIn("读经", blk["html"])

    def test_life_html_unchanged_by_feast_renderer(self):
        """生命读经仍用 life-title / outline level*。"""
        raw = (
            '<h3 style="text-align: center;">罗马书生命读经</h3>'
            '<h3 style="text-align: center;">第三篇</h3>'
            '<div style="text-align: center; font-weight: bold;">壹　总纲</div>'
        )
        segs = parse_life_html(raw)
        html = render_display_html(segs, message_title="第三篇")
        self.assertIn("life-title", html)
        self.assertIn('class="outline level1"', html)
        self.assertNotIn("feast-outline", html)

    def test_feast_fetcher_one_block(self):
        async def _run():
            fetcher = TargetedFetcher(
                es=None,
                feasts=[{"year": 2020, "month_code": "04", "name": "2020年夏季训练"}],
            )

            async def fake_fetch(logical, terms):
                self.assertEqual(logical, "outline_feasts")
                return list(_DOCS), len(_DOCS)

            fetcher._fetch = fake_fetch  # type: ignore
            r = await fetcher.feast(2020, "04", 1)
            self.assertEqual(r.status, OK)
            self.assertEqual(len(r.blocks), 1)
            self.assertEqual(r.blocks[0]["index"], "feast_html")
            self.assertIn("feast-outline", r.blocks[0]["html"])

        asyncio.run(_run())

    def test_excerpt_verify_quotes(self):
        from pipeline.context import RequestContext
        from pipeline.schemas import Plan

        class StubLLM:
            def __init__(self, text: str):
                self.text = text
                self.calls = []

            async def stream(self, *a, **k):
                self.calls.append(k)
                yield self.text

        blk = feast_message_to_block(
            _DOCS,
            book_title="2020年夏季训练",
            message_title="篇题甲",
            message_number=1,
            year=2020,
            month_code="04",
        )
        ok_line = next(s["text"] for s in blk["segments"] if s["kind"] == "outline")
        llm_ok = StubLLM(f"「{ok_line}」")
        ctx = RequestContext(request_id="t", question="q", question_orig="q")
        ctx.plan = Plan(main_type="节期纲目", understanding="t")
        ctx.targeted = {
            "status": "ok",
            "blocks": [blk],
            "meta": {"feast_name": "2020年夏季训练", "message_number": 1},
        }
        deps = SimpleNamespace(
            llm=llm_ok,
            prompts=SimpleNamespace(get=lambda k: SimpleNamespace(render=lambda **kw: "p")),
            cfg={"step8_excerpt_max_tokens": 4096, "unverified_quote_mark": "〔未核实〕"},
        )
        ans = asyncio.run(targeted_summary(ctx, deps))
        self.assertIn(ok_line, ans.text)
        self.assertTrue(all(c.ok for c in ans.quote_checks))
        llm_bad = StubLLM("「这是编造的纲目句」")
        deps.llm = llm_bad
        ans2 = asyncio.run(targeted_summary(ctx, deps))
        self.assertIn("〔未核实〕", ans2.text)


if __name__ == "__main__":
    unittest.main()
