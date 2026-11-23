# -*- coding: utf-8 -*-
"""追问改写：定向直出不入上下文、守卫否决凭空出处、通用指代仍可改写。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from pipeline.step02_rewrite import (
    filter_history_for_rewrite,
    has_deixis,
    is_targeted_history_turn,
    rewrite_guard_reason,
)
from pipeline.step03_rules import match_topic_notes

_BIBLE = _BACKEND.parent / "data" / "bible_data"


def _bible():
    if not _BIBLE.is_dir():
        return None
    from scripture.bible_text import BibleText

    return BibleText(_BIBLE)


class TestRewriteGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bible = _bible()

    def test_guard_rejects_injected_scripture(self):
        reason = rewrite_guard_reason(
            "生命，注解有什么",
            "约三16注5的生命，有什么注解？",
            bible=self.bible,
        )
        self.assertIsNotNone(reason)
        self.assertIn("经文", reason)

    def test_guard_allows_with_deixis(self):
        reason = rewrite_guard_reason(
            "那和召会有什么关系？",
            "神的经纶和召会有什么关系？",
            bible=self.bible,
        )
        self.assertIsNone(reason)
        self.assertTrue(has_deixis("那和召会有什么关系？"))

    def test_guard_allows_same_or_no_locator(self):
        self.assertIsNone(rewrite_guard_reason("生命是什么", "什么是生命", bible=self.bible))
        self.assertIsNone(
            rewrite_guard_reason("约三16的注解", "约三16的注解有哪些", bible=self.bible)
        )


@unittest.skipUnless(_BIBLE.is_dir(), "bible_data 未就绪")
class TestRewriteHistoryFilter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from config import load_config_json
        from tests._fast_hymn_env import attach_synth_to_deps, ensure_synth_lyrics_index

        ensure_synth_lyrics_index()

        class D:
            pass

        d = D()
        d.cfg = load_config_json("pipeline.json")
        d.bible = _bible()
        d.life_books = []
        d.feasts = []
        attach_synth_to_deps(d)
        cls.deps = d

    def test_targeted_turn_detected_by_rules(self):
        turn = {"question": "约三16注5", "answer": "注5正文…"}
        self.assertTrue(is_targeted_history_turn(turn, self.deps))

    def test_targeted_turn_by_main_type(self):
        turn = {"question": "什么是爱", "answer": "…", "main_type": "注解"}
        self.assertTrue(is_targeted_history_turn(turn, self.deps))

    def test_general_turn_kept(self):
        turn = {"question": "什么是神的经纶？", "answer": "经纶是…", "main_type": "定义"}
        self.assertFalse(is_targeted_history_turn(turn, self.deps))
        kept = filter_history_for_rewrite(
            [
                {"question": "约三16注5", "answer": "注"},
                {"question": "什么是神的经纶？", "answer": "经纶是…", "main_type": "定义"},
            ],
            self.deps,
        )
        self.assertEqual(len(kept), 1)
        self.assertIn("经纶", kept[0]["question"])

    def test_short_general_not_lyrics_too_short_filter(self):
        """短通用问句虽会命中 lyrics_too_short，但不得当定向历史滤掉。"""
        for q in ("旧问1", "上文问", "再问"):
            with self.subTest(q=q):
                self.assertFalse(is_targeted_history_turn({"question": q, "answer": "答" * 10}, self.deps))
        kept = filter_history_for_rewrite(
            [{"question": f"旧问{i}", "answer": "答" * 50} for i in range(3)],
            self.deps,
        )
        self.assertEqual(len(kept), 3)

    def test_comma_topic_hits_rule(self):
        hit = match_topic_notes("生命，注解有什么", bible=self.deps.bible)
        self.assertIsNotNone(hit)
        self.assertEqual(hit["topic"], "生命")


@unittest.skipUnless(_BIBLE.is_dir(), "bible_data 未就绪")
class TestRewriteFollowupPipeline(unittest.IsolatedAsyncioTestCase):
    async def asyncTearDown(self):
        # 勿把 draft 残留到同进程其他用例（如 stage3 stable 占位断言）
        for k in (
            "QA4_LLM_MODE",
            "QA4_RETRIEVAL_MODE",
            "QA4_PROMPT_CHANNEL",
            "QA4_JWT_SECRET",
        ):
            os.environ.pop(k, None)
        try:
            from config import reset_settings_cache

            reset_settings_cache()
        except Exception:
            pass

    async def _deps(self, llm=None):
        os.environ["QA4_LLM_MODE"] = "fake"
        os.environ["QA4_RETRIEVAL_MODE"] = "fake"
        os.environ["QA4_PROMPT_CHANNEL"] = "draft"
        os.environ.setdefault("QA4_JWT_SECRET", "dev-fake-jwt-not-a-real-secret")

        from config import get_settings, reset_settings_cache
        from core.llm_fake import PipelineFakeLLM
        from core.neo4j_client import FakeNeo4jClient
        from core.redis_store import MemoryStore
        from pipeline.deps import build_deps
        from tools.dev_server_fake import SeededFakeEs
        from tests._fast_hymn_env import ensure_synth_lyrics_index

        ensure_synth_lyrics_index()
        reset_settings_cache()
        settings = get_settings(require_runtime=False)
        tmp = Path(tempfile.mkdtemp(prefix="qa4_rw_"))
        settings.traces_db_path = tmp / "t.db"
        deps = build_deps(
            settings,
            store=MemoryStore(prefix="rw:"),
            es=SeededFakeEs(reachable=True),
            neo4j=FakeNeo4jClient(reachable=True),
            traces_db=tmp / "t.db",
        )
        deps.llm = llm or PipelineFakeLLM()
        return deps

    async def test_round2_topic_not_polluted_by_notes(self):
        """第1轮约三16注5，第2轮「生命，注解有什么」：不改写、不指向约三16。"""
        from pipeline.orchestrator import run_pipeline

        deps = await self._deps()
        # 第1轮
        done1 = None
        async for ev in run_pipeline(deps, question="约三16注5", history=[]):
            if ev.get("event") == "done":
                done1 = ev
        self.assertIsNotNone(done1)

        class _ProbeLLM:
            def __init__(self, inner):
                self.inner = inner
                self.step2_prompts: list[str] = []

            async def complete(self, *args, **kwargs):
                step = kwargs.get("step") or ""
                messages = args[2] if len(args) > 2 else kwargs.get("messages") or []
                content = ""
                if messages:
                    content = str((messages[0] or {}).get("content") or "")
                if step == "step2":
                    self.step2_prompts.append(content)
                return await self.inner.complete(*args, **kwargs)

            def __getattr__(self, name: str) -> Any:
                return getattr(self.inner, name)

        probe = _ProbeLLM(deps.llm)
        deps.llm = probe

        history = [
            {
                "question": "约三16注5",
                "answer": (done1.get("answer") or "注5")[:300],
                "main_type": done1.get("main_type") or "注解",
                "plan_source": done1.get("plan_source") or "notes_rule",
            }
        ]
        done2 = None
        plan2 = None
        async for ev in run_pipeline(deps, question="生命，注解有什么", history=history):
            if ev.get("event") == "plan":
                plan2 = ev
            if ev.get("event") == "done":
                done2 = ev
        self.assertIsNotNone(done2)
        # 原句规则命中 → 不调改写
        self.assertEqual(probe.step2_prompts, [])
        self.assertEqual((plan2 or {}).get("source"), "topic_notes_rule")
        ans = str(done2.get("answer") or "")
        self.assertNotIn("约三16", ans)
        self.assertNotIn("约三１６", ans)

    async def test_guard_veto_in_pipeline(self):
        """改写凭空加出处 → 守卫否决，最终用原句。"""
        from core.llm_fake import PipelineFakeLLM
        from pipeline.orchestrator import run_pipeline
        from pipeline.context import RequestContext
        from pipeline import step02_rewrite

        class _Pollute(PipelineFakeLLM):
            def _step2(self, content: str) -> str:
                return "约三16注5的生命，有什么注解？"

        deps = await self._deps(llm=_Pollute())
        # 通用历史，迫使走改写；原句无规则完整命中
        history = [
            {
                "question": "什么是召会？",
                "answer": "召会是基督的身体。",
                "main_type": "定义",
            }
        ]
        ctx = RequestContext(
            request_id="guard-test",
            question_orig="生命这块有什么注解吗",
            history=history,
        )
        out = await step02_rewrite.run(ctx, deps)
        self.assertEqual(out, "生命这块有什么注解吗")
        self.assertTrue((ctx.steps.get("step2") or {}).get("guard_veto"))

        # 整流水线：改写否决后不应按约三16定向
        done = None
        async for ev in run_pipeline(
            deps, question="生命这块有什么注解吗", history=history
        ):
            if ev.get("event") == "done":
                done = ev
        self.assertIsNotNone(done)
        self.assertNotIn("约三16", str(done.get("answer") or ""))

    async def test_general_deixis_still_rewrites(self):
        """通用流程 + 指代词追问：仍可改写并保留上文。"""
        from core.llm_fake import PipelineFakeLLM
        from pipeline import step02_rewrite
        from pipeline.context import RequestContext

        class _Rewrite(PipelineFakeLLM):
            def _step2(self, content: str) -> str:
                if "那和召会" in content:
                    return "神的经纶和召会有什么关系？"
                return super()._step2(content)

        deps = await self._deps(llm=_Rewrite())
        history = [
            {
                "question": "什么是神的经纶？",
                "answer": "神的经纶是神的计划。",
                "main_type": "定义",
            }
        ]
        ctx = RequestContext(
            request_id="deixis",
            question_orig="那和召会有什么关系？",
            history=history,
        )
        out = await step02_rewrite.run(ctx, deps)
        self.assertEqual(out, "神的经纶和召会有什么关系？")
        self.assertEqual(len(ctx.history_for_rewrite), 1)
        self.assertIn("经纶", ctx.history_for_rewrite[0]["question"])
        self.assertFalse((ctx.steps.get("step2") or {}).get("guard_veto"))


class TestPricingCacheExplainsCostGap(unittest.TestCase):
    """同模型相近 in/out，cache_write 会使费用高一个数量级——非计算错误。"""

    def test_cache_write_vs_read_gap(self):
        from core.pricing import clear_prices_cache, est_usd_for_usage, load_prices

        clear_prices_cache()
        prices = load_prices()
        model = "claude-haiku-5-5"
        base = {"input_tokens": 286, "output_tokens": 163}
        usd_plain, *_ = est_usd_for_usage(base, model=model, prices=prices)
        usd_write, *_ = est_usd_for_usage(
            {**base, "cache_creation_input_tokens": 8000},
            model=model,
            prices=prices,
        )
        usd_read, *_ = est_usd_for_usage(
            {
                "input_tokens": 186,
                "output_tokens": 134,
                "cache_read_input_tokens": 8000,
            },
            model=model,
            prices=prices,
        )
        self.assertIsNotNone(usd_plain)
        self.assertIsNotNone(usd_write)
        self.assertIsNotNone(usd_read)
        # 写入远高于纯 in/out；读缓存接近用户看到的 $0.0008 量级
        self.assertGreater(usd_write, usd_plain * 5)
        self.assertAlmostEqual(usd_write, 0.0056, places=4)
        self.assertAlmostEqual(usd_read, 0.0008, places=4)
        clear_prices_cache()


if __name__ == "__main__":
    unittest.main()
