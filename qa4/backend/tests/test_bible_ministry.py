# -*- coding: utf-8 -*-
"""经文定向：编排层不调 step8_bible_ministry（职事摘要已停用）。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from typing import AsyncIterator

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

import os

from core.llm_fake import PipelineFakeLLM
from core.neo4j_client import FakeNeo4jClient
from core.redis_store import MemoryStore
from config import get_settings, reset_settings_cache
from pipeline.deps import build_deps
from pipeline.orchestrator import run_pipeline
from retrieval.types import Passage as RetPassage
from tools.dev_server_fake import SeededFakeEs, _targeted_with_seeds


class _FakeRet:
    def __init__(self, passages: list[RetPassage]):
        self.passages = passages

    async def retrieve(self, spec):
        return type("R", (), {"passages": list(self.passages)})()


class TestBibleMinistrySkipped(unittest.IsolatedAsyncioTestCase):
    async def test_pipeline_scripture_skips_ministry(self):
        """编排：经文只推 verse_data；不调 step8_bible_ministry；无 token。"""
        os.environ.setdefault("QA4_LLM_MODE", "fake")
        os.environ.setdefault("QA4_RETRIEVAL_MODE", "fake")
        os.environ.setdefault("QA4_PROMPT_CHANNEL", "draft")
        os.environ.setdefault("QA4_JWT_SECRET", "dev-fake-jwt-not-a-real-secret")

        class _FailMinistryLLM(PipelineFakeLLM):
            def __init__(self):
                super().__init__()
                self.steps: list[str] = []

            async def stream(
                self, role, system, messages, *, step, max_tokens=None, cache=None
            ) -> AsyncIterator[str]:
                self.steps.append(str(step))
                if step == "step8_bible_ministry":
                    raise AssertionError("经文定向不应调用 step8_bible_ministry")
                async for ch in super().stream(
                    role, system, messages, step=step, max_tokens=max_tokens, cache=cache
                ):
                    yield ch

        reset_settings_cache()
        settings = get_settings(require_runtime=False)
        tmp = Path(tempfile.mkdtemp(prefix="qa4_bm_"))
        settings.traces_db_path = tmp / "t.db"
        deps = build_deps(
            settings,
            store=MemoryStore(prefix="bm:"),
            es=SeededFakeEs(reachable=True),
            neo4j=FakeNeo4jClient(reachable=True),
            traces_db=tmp / "t.db",
        )
        deps.targeted = _targeted_with_seeds(deps)
        deps.retrieval = _FakeRet(
            [
                RetPassage(
                    id="fx1",
                    index="text_cwwl",
                    book_title="示例文集",
                    message_title="第一章",
                    text="占位段落三：在召会生活中经历神的爱，这是一段占位文字。",
                )
            ]
        )
        llm = _FailMinistryLLM()
        deps.llm = llm
        events = []
        async for ev in run_pipeline(deps, question="约3:16", history=[]):
            events.append(ev.get("event"))
        self.assertIn("verse_data", events)
        self.assertIn("done", events)
        self.assertNotIn("token", events)
        self.assertNotIn("step8_bible_ministry", llm.steps)
        self.assertLess(events.index("verse_data"), events.index("done"))


if __name__ == "__main__":
    unittest.main()
