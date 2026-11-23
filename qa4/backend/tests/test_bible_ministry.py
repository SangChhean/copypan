# -*- coding: utf-8 -*-
"""经文相关职事信息：检索 + step8_bible_ministry；verse_data 先于 token。"""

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

from core.llm_fake import PipelineFakeLLM
from pipeline.schemas import Answer, Locator, Passage, Plan, SubQuestion
from pipeline.step08_answer import bible_ministry, build_bible_ministry_prompt
from prompts.loader import PromptRegistry
from retrieval.types import Passage as RetPassage
from retrieval.types import RetrievalResult


def _plan(q: str = "约3:16") -> Plan:
    return Plan(
        main_type="经文",
        source="scripture_rule",
        complex=False,
        subquestions=[SubQuestion(text=q, qtype="经文")],
        understanding="规则识别经文",
        locator=Locator(scripture="约3:16"),
    )


def _ctx(q: str = "约3:16") -> Any:
    ctx = SimpleNamespace(
        question=q,
        plan=_plan(q),
        targeted={"status": "ok", "blocks": [{"text": "神爱世人", "text_gb_plain": "神爱世人"}]},
        passages=[],
        passages_by_subq={},
        answer=Answer(text=""),
        request_id="test-bm",
        tokens={},
        models={},
        retrieval_cov={},
        definitions={},
        devine=[],
        verdicts=[],
        layers=[],
    )
    ctx.record = lambda *a, **k: None
    ctx.note_llm = lambda *a, **k: None
    ctx.degrade = lambda *a, **k: None
    return ctx


class _FakeRet:
    def __init__(self, passages: list[RetPassage]):
        self.passages = passages
        self.calls = []

    async def retrieve(self, spec):
        self.calls.append(spec)
        return RetrievalResult(passages=list(self.passages))


def _deps(*, passages: Optional[list[RetPassage]] = None, llm: Any = None):
    reg = PromptRegistry(channel="draft")
    ret_ps = passages if passages is not None else [
        RetPassage(
            id="fx1",
            index="text_cwwl",
            book_title="示例文集一九八七年第一册",
            message_title="第一章　占位",
            text="占位段落三：在召会生活中经历神的爱，这是一段占位文字。",
        )
    ]
    return SimpleNamespace(
        prompts=reg,
        llm=llm or PipelineFakeLLM(),
        retrieval=_FakeRet(ret_ps),
        bible=None,
        cfg={"step8_max_tokens": 4096, "unverified_quote_mark": "〔未核实〕"},
    )


class TestBibleMinistry(unittest.IsolatedAsyncioTestCase):
    async def test_has_ministry_streams_tokens_and_answer(self):
        ctx = _ctx()
        deps = _deps()
        evs = []
        async for ev in bible_ministry(ctx, deps):
            evs.append(ev)
        self.assertTrue(any(e.get("event") == "token" for e in evs))
        self.assertTrue(ctx.answer.text)
        self.assertIn("「", ctx.answer.text)
        self.assertTrue(deps.retrieval.calls)

    async def test_no_passages_says_none(self):
        ctx = _ctx()
        deps = _deps(passages=[])
        evs = []
        async for ev in bible_ministry(ctx, deps):
            evs.append(ev)
        self.assertEqual(evs, [])
        self.assertTrue(ctx.answer.not_found)
        self.assertIn("没有找到", ctx.answer.text)

    async def test_unverified_quote_marked(self):
        ctx = _ctx("【错引】约3:16")
        deps = _deps()
        async for _ in bible_ministry(ctx, deps):
            pass
        self.assertIn("〔未核实〕", ctx.answer.text)
        self.assertTrue(any(not c.ok for c in (ctx.answer.quote_checks or [])))

    async def test_prompt_uses_registry_key(self):
        deps = _deps()
        ps = [
            Passage(
                number=1,
                id="a",
                index="text_cwwl",
                book_title="示例书",
                message_title="第一篇",
                text="神的爱临到我们。",
            )
        ]
        prompt = build_bible_ministry_prompt(
            deps,
            ref_gb="约3:16",
            text_gb_plain="神爱世人",
            question="约3:16",
            passages=ps,
        )
        self.assertIn("约3:16", prompt)
        self.assertIn("神爱世人", prompt)
        self.assertIn("[1]", prompt)
        self.assertIn("【核心要点】", prompt)

    async def test_pipeline_scripture_skips_ministry(self):
        """编排：经文只推 verse_data；不调 step8_bible_ministry；无 token。"""
        import os
        import tempfile
        from typing import AsyncIterator

        os.environ.setdefault("QA4_LLM_MODE", "fake")
        os.environ.setdefault("QA4_RETRIEVAL_MODE", "fake")
        os.environ.setdefault("QA4_PROMPT_CHANNEL", "draft")
        os.environ.setdefault("QA4_JWT_SECRET", "dev-fake-jwt-not-a-real-secret")

        from config import get_settings, reset_settings_cache
        from core.neo4j_client import FakeNeo4jClient
        from core.redis_store import MemoryStore
        from pipeline.deps import build_deps
        from pipeline.orchestrator import run_pipeline
        from tools.dev_server_fake import SeededFakeEs, _targeted_with_seeds

        class _FailMinistryLLM(PipelineFakeLLM):
            def __init__(self):
                super().__init__()
                self.steps: list[str] = []

            async def stream(self, role, system, messages, *, step, max_tokens=None, cache=None) -> AsyncIterator[str]:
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
