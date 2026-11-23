# -*- coding: utf-8 -*-
"""经文越界：规则早退提示；约3:36 正常；0 次模型调用。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from typing import AsyncIterator

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from config import load_config_json
from pipeline.step03_rules import apply_rule_plan, scripture_oob_message
from scripture.bible_text import BibleText
from scripture.normalize import parse_refs
from tests._helpers import BIBLE_DIR


def _deps(bible: BibleText):
    class D:
        cfg = load_config_json("pipeline.json")
        bible = None

    d = D()
    d.bible = bible
    return d


class TestScriptureOob(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bible = BibleText(BIBLE_DIR)
        cls.deps = _deps(cls.bible)

    def test_verse_oob_tip(self):
        q = "约翰福音3:99"
        o = apply_rule_plan(q, q, self.deps, bible=self.bible)
        self.assertTrue(o.early_done, o)
        self.assertTrue(o.skip_llm)
        self.assertEqual(o.answer_text, "约翰福音第3章只有36节，没有第99节")
        self.assertTrue(any(h.get("kind") == "scripture_oob" for h in o.rule_hits))

    def test_chapter_oob_tip(self):
        q = "约翰福音第30章"
        o = apply_rule_plan(q, q, self.deps, bible=self.bible)
        self.assertTrue(o.early_done)
        self.assertTrue(o.skip_llm)
        self.assertEqual(o.answer_text, "约翰福音只有21章，没有第30章")

    def test_range_end_oob_tip(self):
        q = "约3:30-40"
        o = apply_rule_plan(q, q, self.deps, bible=self.bible)
        self.assertTrue(o.early_done)
        self.assertTrue(o.skip_llm)
        self.assertEqual(o.answer_text, "约翰福音第3章只有36节，没有第40节")

    def test_last_verse_ok(self):
        q = "约3:36"
        o = apply_rule_plan(q, q, self.deps, bible=self.bible)
        self.assertTrue(o.skip_llm)
        self.assertFalse(o.early_done)
        self.assertEqual(o.plan.main_type, "经文")
        self.assertEqual(o.plan.source, "scripture_rule")
        self.assertFalse(any(h.get("kind") == "scripture_oob" for h in o.rule_hits))

    def test_non_scripture_still_falls_through(self):
        q = "神的经纶是什么"
        o = apply_rule_plan(q, q, self.deps, bible=self.bible)
        self.assertFalse(o.skip_llm)
        self.assertFalse(o.early_done)

    def test_oob_helper_matches_samples(self):
        r99 = parse_refs("约翰福音3:99", bible=self.bible, validate=False)[0]
        self.assertEqual(
            scripture_oob_message(r99, self.bible),
            "约翰福音第3章只有36节，没有第99节",
        )
        r36 = parse_refs("约3:36", bible=self.bible, validate=False)[0]
        self.assertIsNone(scripture_oob_message(r36, self.bible))


class TestScriptureOobNoLlm(unittest.IsolatedAsyncioTestCase):
    async def test_pipeline_oob_zero_llm_calls(self):
        import os
        import tempfile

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

        class _CountLLM(PipelineFakeLLM):
            def __init__(self):
                super().__init__()
                self.n_stream = 0
                self.n_complete = 0

            async def stream(self, role, system, messages, *, step, max_tokens=None, cache=None) -> AsyncIterator[str]:
                self.n_stream += 1
                raise AssertionError(f"越界经文不应调用模型 stream step={step}")
                yield ""  # pragma: no cover

            async def complete(self, role, system, messages, *, step, max_tokens=None, cache=None):
                self.n_complete += 1
                raise AssertionError(f"越界经文不应调用模型 complete step={step}")

        reset_settings_cache()
        settings = get_settings(require_runtime=False)
        tmp = Path(tempfile.mkdtemp(prefix="qa4_oob_"))
        settings.traces_db_path = tmp / "t.db"
        deps = build_deps(
            settings,
            store=MemoryStore(prefix="oob:"),
            es=SeededFakeEs(reachable=True),
            neo4j=FakeNeo4jClient(reachable=True),
            traces_db=tmp / "t.db",
        )
        llm = _CountLLM()
        deps.llm = llm
        events = []
        async for ev in run_pipeline(deps, question="约翰福音3:99", history=[]):
            events.append(ev)
        done = next(e for e in events if e.get("event") == "done")
        self.assertTrue(done.get("tip_only"))
        self.assertEqual(done.get("answer"), "约翰福音第3章只有36节，没有第99节")
        self.assertEqual(llm.n_stream, 0)
        self.assertEqual(llm.n_complete, 0)
        self.assertNotIn("verse_data", [e.get("event") for e in events])


if __name__ == "__main__":
    unittest.main()
