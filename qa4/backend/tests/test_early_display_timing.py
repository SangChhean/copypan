# -*- coding: utf-8 -*-
"""B1：direct / verse_data 在摘录/职事模型完成之前已发出。"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any, AsyncIterator, Optional

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

os.environ.setdefault("QA4_LLM_MODE", "fake")
os.environ.setdefault("QA4_RETRIEVAL_MODE", "fake")
os.environ.setdefault("QA4_PROMPT_CHANNEL", "draft")
os.environ.setdefault("QA4_JWT_SECRET", "dev-fake-jwt-not-a-real-secret")
os.environ.pop("QA4_ANTHROPIC_API_KEY", None)

from config import get_settings, reset_settings_cache
from core.llm_fake import PipelineFakeLLM
from core.neo4j_client import FakeNeo4jClient
from core.redis_store import MemoryStore
from pipeline.deps import build_deps
from pipeline.orchestrator import run_pipeline
from tools.dev_server_fake import SeededFakeEs, _targeted_with_seeds


class _SlowExcerptLLM(PipelineFakeLLM):
    """摘录 / 经文职事：先睡 1 秒再流式，便于测 early display。"""

    async def stream(
        self, role, system, messages, *, step, max_tokens=None, cache=None
    ) -> AsyncIterator[str]:
        if step in {"step8_excerpt", "step8_bible_ministry"}:
            await asyncio.sleep(1.0)
        async for ch in super().stream(
            role, system, messages, step=step, max_tokens=max_tokens, cache=cache
        ):
            yield ch


class TestEarlyDisplayTiming(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        reset_settings_cache()
        cls.settings = get_settings(require_runtime=False)
        tmp = Path(tempfile.mkdtemp(prefix="qa4_early_"))
        cls.settings.traces_db_path = tmp / "t.db"
        es = SeededFakeEs(reachable=True)
        cls.deps = build_deps(
            cls.settings,
            store=MemoryStore(prefix="early:"),
            es=es,
            neo4j=FakeNeo4jClient(reachable=True),
            traces_db=tmp / "t.db",
        )
        cls.deps.targeted = _targeted_with_seeds(cls.deps)
        cls.deps.llm = _SlowExcerptLLM()

    async def _timed_events(self, q: str) -> tuple[list[dict], dict[str, float]]:
        marks: dict[str, float] = {}
        evs: list[dict] = []
        t0 = time.perf_counter()
        async for ev in run_pipeline(self.deps, question=q, history=[]):
            evs.append(ev)
            name = str(ev.get("event") or "")
            if name == "direct" and "direct" not in marks:
                marks["direct"] = time.perf_counter() - t0
            if name == "verse_data" and "verse_data" not in marks:
                marks["verse_data"] = time.perf_counter() - t0
            if name == "done" and "done" not in marks:
                marks["done"] = time.perf_counter() - t0
        return evs, marks

    async def test_life_direct_no_excerpt_llm(self):
        """生命读经已 skip_llm：不应再等 step8_excerpt；耗时为数据读取级。"""
        # 夹具/全量均有：以弗所书第2篇
        evs, marks = await self._timed_events("以弗所书生命读经第2篇")
        directs = [e for e in evs if e.get("event") == "direct"]
        self.assertTrue(directs, msg="应有 direct")
        self.assertIn("done", marks)
        self.assertIn("direct", marks)
        self.assertTrue(directs[0].get("html_zh") or directs[0].get("html"))
        # stub 摘录若被调用会 sleep 1s；直出路径 done 应紧随 direct
        gap = marks["done"] - marks["direct"]
        self.assertLess(
            gap,
            0.8,
            msg=f"生命读经不应再等摘录模型，gap={gap:.3f} marks={marks}",
        )

    async def test_verse_data_no_ministry_llm(self):
        """经文定向已 skip bible_ministry：verse_data 后很快 done，无 token。"""
        evs, marks = await self._timed_events("约3:16")
        vds = [e for e in evs if e.get("event") == "verse_data"]
        self.assertTrue(vds, msg="应有 verse_data")
        self.assertIn("done", marks)
        self.assertIn("verse_data", marks)
        self.assertFalse(any(e.get("event") == "token" for e in evs))
        gap = marks["done"] - marks["verse_data"]
        self.assertLess(
            gap,
            0.8,
            msg=f"经文不应再等职事模型，gap={gap:.3f} marks={marks}",
        )


if __name__ == "__main__":
    unittest.main()
