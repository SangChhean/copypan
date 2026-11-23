# -*- coding: utf-8 -*-
"""QA4_DEBUG_TRACE：开关默认关；开启时打印 [TRACE]；不含密钥样式。"""

from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from typing import AsyncIterator

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from core.debug_trace import (
    clear_enabled_cache,
    debug_trace_enabled,
    format_request_trace,
    set_enabled_for_tests,
)


class TestDebugTraceFlag(unittest.TestCase):
    def tearDown(self):
        set_enabled_for_tests(None)
        clear_enabled_cache()
        os.environ.pop("QA4_DEBUG_TRACE", None)

    def test_default_off(self):
        os.environ.pop("QA4_DEBUG_TRACE", None)
        clear_enabled_cache()
        self.assertFalse(debug_trace_enabled())

    def test_on_via_env(self):
        os.environ["QA4_DEBUG_TRACE"] = "1"
        clear_enabled_cache()
        self.assertTrue(debug_trace_enabled())


@unittest.skipUnless(
    (_BACKEND.parent / "data" / "bible_data").is_dir(), "bible_data 未就绪"
)
class TestDebugTracePipeline(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        set_enabled_for_tests(None)
        clear_enabled_cache()
        os.environ.pop("QA4_DEBUG_TRACE", None)

    async def _run(self, question: str, *, history=None) -> tuple[dict, str]:
        os.environ.setdefault("QA4_LLM_MODE", "fake")
        os.environ.setdefault("QA4_RETRIEVAL_MODE", "fake")
        os.environ.setdefault("QA4_PROMPT_CHANNEL", "draft")
        os.environ.setdefault("QA4_JWT_SECRET", "dev-fake-jwt-not-a-real-secret")

        from config import get_settings, reset_settings_cache
        from core.llm_fake import PipelineFakeLLM
        from core.neo4j_client import FakeNeo4jClient
        from core.redis_store import MemoryStore
        from pipeline.deps import build_deps
        from pipeline.orchestrator import run_pipeline
        from tools.dev_server_fake import SeededFakeEs

        reset_settings_cache()
        settings = get_settings(require_runtime=False)
        tmp = Path(tempfile.mkdtemp(prefix="qa4_dbg_"))
        settings.traces_db_path = tmp / "t.db"
        deps = build_deps(
            settings,
            store=MemoryStore(prefix="dbg:"),
            es=SeededFakeEs(reachable=True),
            neo4j=FakeNeo4jClient(reachable=True),
            traces_db=tmp / "t.db",
        )
        deps.llm = PipelineFakeLLM()
        buf = io.StringIO()
        events = []
        with redirect_stderr(buf):
            async for ev in run_pipeline(
                deps, question=question, history=history or [], request_id="dbgtrace01"
            ):
                events.append(ev)
        done = next(e for e in events if e.get("event") == "done")
        return done, buf.getvalue()

    async def test_off_no_trace_output(self):
        set_enabled_for_tests(False)
        _done, err = await self._run("约三16注5")
        self.assertNotIn("[TRACE]", err)

    async def test_on_rule_hit_zero_llm(self):
        set_enabled_for_tests(True)
        done, err = await self._run("约三16注5")
        self.assertIn("[TRACE]", err)
        self.assertIn("模型调用：0 次", err)
        self.assertIn("notes_rule", err)
        self.assertTrue(done.get("tip_only"))
        # 不得出现密钥样式
        self.assertNotIn("sk-", err.lower())
        self.assertNotIn("api_key", err.lower())
        self.assertNotIn("Bearer ", err)

    async def test_on_model_path_shows_model(self):
        set_enabled_for_tests(True)
        _done, err = await self._run("什么是神的经纶？")
        self.assertIn("[TRACE]", err)
        self.assertIn("claude-haiku-5-5", err)
        self.assertIn("step3 分类", err)
        self.assertNotIn("模型调用：0 次", err)

    async def test_format_sanitizes_secretish(self):
        set_enabled_for_tests(True)
        from pipeline.context import RequestContext
        from pipeline.schemas import Answer, Plan, SubQuestion
        from core.debug_trace import begin_request, end_request, on_llm_usage

        begin_request()
        try:
            on_llm_usage(
                {
                    "step": "step3",
                    "role": "haiku",
                    "request_model": "claude-haiku-5-5",
                    "usage": {"input_tokens": 1, "output_tokens": 1},
                    "elapsed_s": 0.1,
                }
            )
            ctx = RequestContext(request_id="x", question_orig="sk-abc123456789 password=secret")
            ctx.plan = Plan(
                main_type="真理",
                source="model",
                subquestions=[SubQuestion(text="q", qtype="真理")],
            )
            ctx.answer = Answer(text="ok")
            text = format_request_trace(ctx, {"elapsed_ms": 1, "cost": 0, "tip_only": False})
            self.assertIn("[已屏蔽]", text)
            self.assertNotIn("sk-abc", text)
            self.assertNotIn("password=secret", text)
        finally:
            end_request()


if __name__ == "__main__":
    unittest.main()
