# -*- coding: utf-8 -*-
"""步骤 2：生命读经 reading_json 渲染、读经显隐、三语、skip_llm。"""
from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, AsyncIterator, Optional

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "reading_json"


class _FailIfCalledLLM:
    """任何模型调用即失败。"""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def stream(self, *a, **k) -> AsyncIterator[str]:
        self.calls.append({"op": "stream", "step": k.get("step")})
        raise AssertionError(f"不应调用模型 stream step={k.get('step')}")
        yield  # pragma: no cover

    async def complete(self, *a, **k):
        self.calls.append({"op": "complete", "step": k.get("step")})
        raise AssertionError(f"不应调用模型 complete step={k.get('step')}")


class TestReadingLifeRender(unittest.TestCase):
    def test_empty_dujing_hidden_in_zh_shown_in_en(self):
        from retrieval.reading_json import load_message
        from retrieval.reading_render import render_life_html_from_blocks

        doc = load_message("life_45-13", root=_FIXTURES, use_cache=False)
        zh = render_life_html_from_blocks(doc["blocks"], lang="zh")
        en = render_life_html_from_blocks(doc["blocks"], lang="en")
        self.assertNotIn("hanging-indent", zh)
        self.assertNotIn('dujing-label', zh)
        self.assertIn("hanging-indent", en)
        self.assertIn("Scripture Reading", en)

    def test_three_lang_html_in_block(self):
        from retrieval.fake import FakeSearchES
        from retrieval.targeted import TargetedFetcher, OK

        r = asyncio.run(
            TargetedFetcher(
                FakeSearchES({}),
                life_books=[{"book_title": "以弗所书生命读经", "message_count": 97}],
                reading_json_dir=_FIXTURES,
            ).life_study("以弗所书生命读经", 2)
        )
        self.assertEqual(r.status, OK)
        b = r.blocks[0]
        self.assertIn("life-title", b["html_zh"])
        self.assertTrue(b["html_zh_tw"])
        self.assertIn("Message", b["html_en"] or "")
        # 繁體应含繁体字（與/方面 等）
        self.assertNotEqual(b["html_zh"], b["html_zh_tw"])

    def test_ideographic_space_normalized_only_in_en_display(self):
        from retrieval.reading_render import normalize_en_display, render_life_html_from_blocks

        blocks = [
            {"type": "title", "zh": "篇题", "en": "Title\u3000One", "level": 0},
            {"type": "text", "zh": "中文", "en": "Hello\u3000World", "level": 0},
        ]
        en = render_life_html_from_blocks(blocks, lang="en")
        self.assertIn("Hello World", en)
        self.assertNotIn("\u3000", en)
        self.assertEqual(normalize_en_display("a\u3000b"), "a b")
        # 原始块未改
        self.assertEqual(blocks[1]["en"], "Hello\u3000World")


class TestLifeSkipLlmOrchestrator(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        from config import reset_settings_cache
        from retrieval.reading_json import clear_reading_json_caches

        # 勿把 settings.reading_json_dir 永久改成夹具，否则后续测试会误挂生产补充
        reset_settings_cache()
        clear_reading_json_caches()

    async def test_pipeline_life_no_llm(self):
        import os
        import tempfile

        os.environ.setdefault("QA4_LLM_MODE", "fake")
        os.environ.setdefault("QA4_RETRIEVAL_MODE", "fake")
        os.environ.setdefault("QA4_PROMPT_CHANNEL", "draft")
        os.environ.setdefault("QA4_JWT_SECRET", "dev-fake-jwt-not-a-real-secret")

        from config import get_settings, reset_settings_cache
        from core.neo4j_client import FakeNeo4jClient
        from core.redis_store import MemoryStore
        from pipeline.deps import build_deps
        from pipeline.orchestrator import run_pipeline
        from retrieval.fake import FakeSearchES
        from retrieval.targeted import TargetedFetcher
        from tools.dev_server_fake import SeededFakeEs

        reset_settings_cache()
        settings = get_settings(require_runtime=False)
        settings.reading_json_dir = _FIXTURES
        tmp = Path(tempfile.mkdtemp(prefix="qa4_life_skip_"))
        settings.traces_db_path = tmp / "t.db"
        deps = build_deps(
            settings,
            store=MemoryStore(prefix="life_skip:"),
            es=SeededFakeEs(reachable=True),
            neo4j=FakeNeo4jClient(reachable=True),
            traces_db=tmp / "t.db",
        )
        deps.targeted = TargetedFetcher(
            FakeSearchES({}),
            bible=deps.bible,
            feasts=list(deps.feasts or []),
            life_books=list(deps.life_books or []),
            reading_json_dir=_FIXTURES,
            include_reading_supplement=False,
        )
        llm = _FailIfCalledLLM()
        deps.llm = llm

        evs = []
        async for ev in run_pipeline(deps, question="以弗所书生命读经第2篇", history=[]):
            evs.append(ev)
        directs = [e for e in evs if e.get("event") == "direct"]
        self.assertTrue(directs)
        self.assertTrue(directs[0].get("html_zh"))
        self.assertTrue(directs[0].get("html_en"))
        self.assertTrue(directs[0].get("html_zh_tw"))
        done = next(e for e in evs if e.get("event") == "done")
        # 无摘录正文
        self.assertFalse(str(done.get("answer") or "").strip())
        self.assertEqual(llm.calls, [])


if __name__ == "__main__":
    unittest.main()
