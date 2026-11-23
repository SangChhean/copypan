# -*- coding: utf-8 -*-
"""话题注解：口语规则放宽 + step3 模型兜底 + 规则命中不调模型。"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import AsyncIterator

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from pipeline.step03_plan import postprocess
from pipeline.step03_rules import apply_rule_plan, match_topic_notes
from tests._fast_hymn_env import attach_synth_to_deps, ensure_synth_lyrics_index

_BIBLE = _BACKEND.parent / "data" / "bible_data"

# 15 种口语：均应规则命中
_ORAL_15 = (
    ("神的爱相关的注解", "神的爱"),
    ("关于生命的注解", "生命"),
    ("生命的注解有哪些", "生命"),
    ("生命的注解有什么", "生命"),
    ("生命，注解有什么", "生命"),  # 逗号式口语
    ("称义的注解有没有", "称义"),
    ("十字架的注解有吗", "十字架"),
    ("神的经纶的注解有多少", "神的经纶"),
    ("召会的注解都有什么", "召会"),
    ("生命的注解讲了什么", "生命"),
    ("神的爱的注解怎么说", "神的爱"),
    ("注解里关于称义", "称义"),
    ("生命方面的注解", "生命"),
    ("给我神的爱的注解", "神的爱"),
    ("圣经注解中神的经纶", "神的经纶"),
    ("关于十字架有什么注解", "十字架"),
)

# 规则覆盖不到、靠模型兜底
_MODEL_FALLBACK = (
    "生命这块有什么注解吗",
    "想了解一下关于召会的注解资料",
    "【话题注解】生命在注解里怎么讲",
)

_NEGATIVES = (
    "注解是什么",
    "约三16的注解",
    "神的爱是什么",
    "约翰福音里关于神的爱的注解",
)


def _deps(*, with_bible: bool = True):
    from config import load_config_json

    class D:
        pass

    d = D()
    d.cfg = load_config_json("pipeline.json")
    d.bible = None
    d.life_books = []
    d.feasts = []
    if with_bible and _BIBLE.is_dir():
        from scripture.bible_text import BibleText

        d.bible = BibleText(_BIBLE)
    attach_synth_to_deps(d)
    return d


@unittest.skipUnless(_BIBLE.is_dir(), "bible_data 未就绪")
class TestTopicNotesOralRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_synth_lyrics_index()
        cls.deps = _deps()
        cls.bible = cls.deps.bible

    def test_fifteen_oral_hit_rules(self):
        for q, topic in _ORAL_15:
            with self.subTest(q=q):
                hit = match_topic_notes(q, bible=self.bible)
                self.assertIsNotNone(hit, q)
                self.assertEqual(hit["topic"], topic, q)
                o = apply_rule_plan(q, q, self.deps, bible=self.bible)
                self.assertTrue(o.skip_llm, q)
                self.assertEqual(o.plan.source, "topic_notes_rule", q)
                self.assertEqual(o.plan.locator.note_topic, topic, q)

    def test_model_fallback_queries_miss_rules(self):
        for q in _MODEL_FALLBACK:
            with self.subTest(q=q):
                self.assertIsNone(match_topic_notes(q, bible=self.bible), q)

    def test_negatives(self):
        for q in _NEGATIVES:
            with self.subTest(q=q):
                self.assertIsNone(match_topic_notes(q, bible=self.bible), q)
                o = apply_rule_plan(q, q, self.deps, bible=self.bible)
                self.assertNotEqual(getattr(o.plan, "source", None), "topic_notes_rule", q)


class TestTopicNotesModelFallback(unittest.TestCase):
    def test_postprocess_topic_notes_to_注解(self):
        deps = _deps(with_bible=False)
        plan = postprocess(
            {
                "main_type": "话题注解",
                "complex": False,
                "subquestions": [{"text": "生命这块有什么注解吗", "qtype": "话题注解"}],
                "understanding": "问生命相关的注解内容",
                "locator": {"note_topic": "生命"},
                "source": "model",
                "hymn_refs": [],
                "restrictions": [],
                "sensitive": False,
            },
            "生命这块有什么注解吗",
            deps,
        )
        self.assertEqual(plan.main_type, "注解")
        self.assertEqual(plan.locator.note_topic, "生命")
        self.assertEqual(plan.source, "topic_notes_model")

    def test_fake_llm_returns_topic_notes(self):
        from core.llm_fake import PipelineFakeLLM

        async def _run():
            llm = PipelineFakeLLM()
            data, _ = await llm.complete_json(
                "haiku",
                "",
                [{"role": "user", "content": "问题（改写后）：生命这块有什么注解吗"}],
                step="step3",
            )
            return data

        data = asyncio.run(_run())
        self.assertEqual(data.get("main_type"), "话题注解")
        self.assertEqual((data.get("locator") or {}).get("note_topic"), "生命")


@unittest.skipUnless(_BIBLE.is_dir(), "bible_data 未就绪")
class TestRuleHitSkipsAllLlm(unittest.IsolatedAsyncioTestCase):
    async def test_note_oob_with_history_zero_llm(self):
        """有历史时规则越界提示也不再白调 step2/step3。"""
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
                self.n_complete = 0
                self.n_stream = 0

            async def stream(self, role, system, messages, *, step, max_tokens=None, cache=None) -> AsyncIterator[str]:
                self.n_stream += 1
                raise AssertionError(f"不应 stream step={step}")
                yield ""  # pragma: no cover

            async def complete(self, role, system, messages, *, step, max_tokens=None, cache=None):
                self.n_complete += 1
                raise AssertionError(f"不应 complete step={step}")

        reset_settings_cache()
        settings = get_settings(require_runtime=False)
        tmp = Path(tempfile.mkdtemp(prefix="qa4_tn_oob_"))
        settings.traces_db_path = tmp / "t.db"
        deps = build_deps(
            settings,
            store=MemoryStore(prefix="tn:"),
            es=SeededFakeEs(reachable=True),
            neo4j=FakeNeo4jClient(reachable=True),
            traces_db=tmp / "t.db",
        )
        llm = _CountLLM()
        deps.llm = llm
        history = [{"question": "你好", "answer": "你好，有什么可以帮忙？"}]
        events = []
        async for ev in run_pipeline(deps, question="约三16注5", history=history):
            events.append(ev)
        done = next(e for e in events if e.get("event") == "done")
        self.assertTrue(done.get("tip_only"))
        self.assertIn("只有", done.get("answer") or "")
        self.assertIn("没有第5条", done.get("answer") or "")
        self.assertEqual(llm.n_complete, 0)
        self.assertEqual(llm.n_stream, 0)
        cost = done.get("cost")
        if isinstance(cost, dict):
            cost = cost.get("total_usd") or cost.get("usd") or 0
        self.assertAlmostEqual(float(cost or 0), 0.0)

    async def test_model_fallback_path_sets_note_topic(self):
        """规则未命中时，假模型返回话题注解 → 收成 note_topic。"""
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
        from retrieval.topic_notes import (
            build_catalog_from_docs,
            reset_catalog_for_tests,
            set_catalog_for_tests,
        )
        from tools.dev_server_fake import SeededFakeEs

        reset_catalog_for_tests()
        set_catalog_for_tests(
            build_catalog_from_docs(
                [
                    {
                        "chunk_id": "m1_c1",
                        "book_title": "圣经真理题库，测试",
                        "message_title": "第九篇　生命（一）",
                        "message_number": 9,
                        "text": "圣经真理题库\n\n壹　生命。",
                        "source_zh": "",
                    }
                ]
            )
        )

        reset_settings_cache()
        settings = get_settings(require_runtime=False)
        tmp = Path(tempfile.mkdtemp(prefix="qa4_tn_fb_"))
        settings.traces_db_path = tmp / "t.db"
        deps = build_deps(
            settings,
            store=MemoryStore(prefix="tnfb:"),
            es=SeededFakeEs(reachable=True),
            neo4j=FakeNeo4jClient(reachable=True),
            traces_db=tmp / "t.db",
        )
        deps.llm = PipelineFakeLLM()
        # 无 ES 时 notes_by_topic 用进程内 catalog
        from retrieval.targeted import TargetedFetcher

        deps.targeted = TargetedFetcher(es=None, bible=deps.bible, cfg=deps.cfg)

        events = []
        async for ev in run_pipeline(deps, question="生命这块有什么注解吗", history=[]):
            events.append(ev)
        plan_ev = next(e for e in events if e.get("event") == "plan")
        self.assertEqual(plan_ev.get("main_type"), "注解")
        loc = plan_ev.get("locator") or {}
        self.assertEqual(loc.get("note_topic"), "生命")
        self.assertEqual(plan_ev.get("source"), "topic_notes_model")
        reset_catalog_for_tests()


class TestStableVersionKeyStillV1(unittest.TestCase):
    def test_stable_step3_still_v1(self):
        os.environ.pop("QA4_PROMPT_CHANNEL", None)
        from prompts.loader import PromptRegistry

        reg = PromptRegistry(channel="stable")
        self.assertEqual(reg.versions()["step3"], "v1.0")
        draft = PromptRegistry(channel="draft")
        self.assertEqual(draft.get("step3").version, "v0.2")


if __name__ == "__main__":
    unittest.main()
