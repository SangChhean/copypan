# -*- coding: utf-8 -*-
"""步骤 3：节期纲目 reading_json、场次缺失、读经行、skip_llm。"""
from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path
from typing import Any, AsyncIterator

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "reading_json"


class _FailIfCalledLLM:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def stream(self, *a, **k) -> AsyncIterator[str]:
        self.calls.append({"op": "stream", "step": k.get("step")})
        raise AssertionError(f"不应调用模型 stream step={k.get('step')}")
        yield  # pragma: no cover

    async def complete(self, *a, **k):
        self.calls.append({"op": "complete", "step": k.get("step")})
        raise AssertionError(f"不应调用模型 complete step={k.get('step')}")


class TestFeastRender(unittest.TestCase):
    def test_feast_dujing_and_levels(self):
        from retrieval.reading_json import load_message
        from retrieval.reading_render import render_feast_html_from_blocks

        doc = load_message("feasts_2020-st_1", root=_FIXTURES, use_cache=False)
        zh = render_feast_html_from_blocks(doc["blocks"], lang="zh")
        self.assertIn("feast-title", zh)
        self.assertIn("feast-dujing", zh)
        self.assertIn("feast-level1", zh)
        en = render_feast_html_from_blocks(doc["blocks"], lang="en")
        self.assertIn("Scripture Reading", en)
        # en 全角空格规整
        self.assertNotIn("\u3000", en)

    def test_feast_targeted_ok(self):
        from retrieval.fake import FakeSearchES
        from retrieval.targeted import OK, TargetedFetcher

        feasts = [{"year": 2020, "month_code": "04", "name": "2020年夏季训练"}]
        r = asyncio.run(
            TargetedFetcher(
                FakeSearchES({}),
                feasts=feasts,
                reading_json_dir=_FIXTURES,
            ).feast(2020, "04", 1)
        )
        self.assertEqual(r.status, OK)
        self.assertEqual(r.meta.get("source"), "reading_json")
        self.assertIn("feast-title", r.blocks[0].get("html_zh") or "")
        self.assertTrue(r.blocks[0].get("html_en"))


class TestFeastMissing(unittest.TestCase):
    def setUp(self):
        from retrieval.reading_json import clear_reading_json_caches

        clear_reading_json_caches()

    def test_missing_conference(self):
        from retrieval.fake import FakeSearchES
        from retrieval.targeted import NOT_FOUND, TargetedFetcher

        # 夹具只有 2020-st；1999 if 不在夹具索引（且不挂生产补充）
        feasts = [{"year": 1999, "month_code": "05", "name": "1999年秋季长老训练"}]
        r = asyncio.run(
            TargetedFetcher(
                FakeSearchES({}),
                feasts=feasts,
                reading_json_dir=_FIXTURES,
                include_reading_supplement=False,
            ).feast(1999, "05", 1)
        )
        self.assertEqual(r.status, NOT_FOUND)
        self.assertIn("当前数据中没有这一场", " ".join(r.meta.get("notes") or []))

    def test_missing_message(self):
        from retrieval.fake import FakeSearchES
        from retrieval.targeted import NOT_FOUND, TargetedFetcher

        feasts = [{"year": 2020, "month_code": "04", "name": "2020年夏季训练"}]
        r = asyncio.run(
            TargetedFetcher(
                FakeSearchES({}),
                feasts=feasts,
                reading_json_dir=_FIXTURES,
                include_reading_supplement=False,
            ).feast(2020, "04", 999)
        )
        self.assertEqual(r.status, NOT_FOUND)
        self.assertIn("没有这一篇", " ".join(r.meta.get("notes") or []))


class TestFeastSkipLlm(unittest.IsolatedAsyncioTestCase):
    async def test_pipeline_feast_no_llm(self):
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
        tmp = Path(tempfile.mkdtemp(prefix="qa4_feast_skip_"))
        settings.traces_db_path = tmp / "t.db"
        deps = build_deps(
            settings,
            store=MemoryStore(prefix="feast_skip:"),
            es=SeededFakeEs(reachable=True),
            neo4j=FakeNeo4jClient(reachable=True),
            traces_db=tmp / "t.db",
        )
        deps.feasts = [{"year": 2020, "month_code": "04", "name": "2020年夏季训练"}]
        deps.targeted = TargetedFetcher(
            FakeSearchES({}),
            bible=deps.bible,
            feasts=deps.feasts,
            life_books=list(deps.life_books or []),
            reading_json_dir=_FIXTURES,
        )
        llm = _FailIfCalledLLM()
        deps.llm = llm

        evs = []
        async for ev in run_pipeline(deps, question="2020年夏训第1篇", history=[]):
            evs.append(ev)
        directs = [e for e in evs if e.get("event") == "direct"]
        self.assertTrue(directs)
        self.assertIn("feast", str((directs[0].get("meta") or {}).get("index")))
        done = next(e for e in evs if e.get("event") == "done")
        self.assertFalse(str(done.get("answer") or "").strip())
        self.assertEqual(llm.calls, [])

    async def test_pipeline_supplemented_1999_hits(self):
        """补充目录接入后：1999 秋长老应命中，不再「没有这一场」。"""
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
        if not (Path(settings.reading_json_supplement_dir) / "feasts").is_dir():
            self.skipTest("无 reading_json_supplement")
        tmp = Path(tempfile.mkdtemp(prefix="qa4_feast_supp_"))
        settings.traces_db_path = tmp / "t.db"
        deps = build_deps(
            settings,
            store=MemoryStore(prefix="feast_supp:"),
            es=SeededFakeEs(reachable=True),
            neo4j=FakeNeo4jClient(reachable=True),
            traces_db=tmp / "t.db",
        )
        deps.targeted = TargetedFetcher(
            FakeSearchES({}),
            bible=deps.bible,
            feasts=list(deps.feasts or []),
            life_books=list(deps.life_books or []),
            reading_json_dir=settings.reading_json_dir,
            reading_json_supplement_dir=settings.reading_json_supplement_dir,
        )
        deps.llm = _FailIfCalledLLM()

        evs = []
        async for ev in run_pipeline(deps, question="1999年秋季长老训练第1篇", history=[]):
            evs.append(ev)
        directs = [e for e in evs if e.get("event") == "direct"]
        self.assertTrue(directs, msg="补充场应出 direct")
        done = next(e for e in evs if e.get("event") == "done")
        self.assertNotIn("没有这一场", str(done.get("answer") or ""))


if __name__ == "__main__":
    unittest.main()
