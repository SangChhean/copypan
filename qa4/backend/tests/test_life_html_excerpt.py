# -*- coding: utf-8 -*-
"""生命读经 HTML 摘录：过渡句保留、核对、模型内容来自 HTML。"""

from __future__ import annotations

import sys
import unittest
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, AsyncIterator, Optional

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from core.llm_client import LLMResult, LLMStopReasonError
from pipeline.context import RequestContext
from pipeline.schemas import Plan
from pipeline.step08_answer import extract_excerpt_body, targeted_summary
from prompts.loader import PromptRegistry


@dataclass
class ExcerptStubLLM:
    text: str = ""
    stop_reason: str = "end_turn"
    last_prompt: str = ""
    calls: list[dict[str, Any]] = field(default_factory=list)
    last_stream_result: Optional[LLMResult] = None

    async def stream(
        self,
        role: str,
        system: Any,
        messages: list[dict[str, Any]],
        *,
        step: str,
        max_tokens: Optional[int] = None,
        cache: Any = None,
    ) -> AsyncIterator[str]:
        content = (messages[0].get("content") if messages else "") or ""
        self.last_prompt = content
        self.calls.append({"op": "stream", "step": step, "content": content})
        yield self.text
        self.last_stream_result = LLMResult(
            text=self.text,
            request_model="claude-sonnet-5-5",
            response_model="claude-sonnet-5-5",
            id="stub",
            stop_reason=self.stop_reason,
            usage={},
            thinking_blocks=0,
            elapsed_s=0.01,
            attempts=1,
            step=step,
            role=role,
        )
        if self.stop_reason == "max_tokens":
            raise LLMStopReasonError("max_tokens", message="stub", meta={"stop_reason": "max_tokens"})


def _deps(llm: ExcerptStubLLM) -> SimpleNamespace:
    return SimpleNamespace(
        llm=llm,
        prompts=PromptRegistry(channel="stable"),
        cfg={"step8_excerpt_max_tokens": 4096, "unverified_quote_mark": "〔未核实〕"},
    )


def _life_blocks() -> list[dict]:
    body = "召会是基督的身体，是那在万有中充满万有者的丰满。"
    outline = "壹　总纲"
    return [
        {
            "index": "life_html",
            "id": "life_45-3",
            "book_title": "罗马书生命读经",
            "message_title": "生命之灵",
            "message_number": 3,
            "html": "<h3>生命之灵</h3>",
            "segments": [
                {"kind": "title", "text": "生命之灵", "level": 0},
                {"kind": "outline", "text": outline, "level": 1},
                {"kind": "body", "text": body, "level": 0},
            ],
        }
    ]


class TestExtractBody(unittest.TestCase):
    def test_keeps_bridges_drops_unclosed(self):
        body, quotes, unclosed = extract_excerpt_body(
            '先看：「甲乙丙」接着「丁戊」未闭合「己庚'
        )
        self.assertEqual(quotes, ["甲乙丙", "丁戊"])
        self.assertTrue(unclosed)
        self.assertIn("先看：", body)
        self.assertIn("接着", body)
        self.assertIn("「甲乙丙」", body)
        self.assertNotIn("己庚", body)


class TestHtmlExcerpt(unittest.IsolatedAsyncioTestCase):
    async def test_prompt_from_html_segments(self):
        llm = ExcerptStubLLM(text="「召会是基督的身体，是那在万有中充满万有者的丰满。」")
        ctx = RequestContext(request_id="t", question_orig="q")
        ctx.plan = Plan(main_type="生命读经", understanding="定向")
        ctx.targeted = {
            "status": "ok",
            "blocks": _life_blocks(),
            "meta": {"book_title": "罗马书生命读经", "message_number": 3, "source": "html"},
        }
        ans = await targeted_summary(ctx, _deps(llm))
        self.assertIn("壹　总纲", llm.last_prompt)
        self.assertIn("召会是基督的身体", llm.last_prompt)
        self.assertNotIn("〔未核实〕", ans.text)
        self.assertEqual(ctx.steps["step8"].get("life_source"), "html")
        self.assertEqual(ctx.steps["step8"].get("unverified_quotes"), 0)

    async def test_real_quote_ok_fabricated_marked(self):
        real = "召会是基督的身体，是那在万有中充满万有者的丰满。"
        llm = ExcerptStubLLM(text=f"可见：「{real}」另说「这话完全不在原文里」")
        ctx = RequestContext(request_id="t2", question_orig="q")
        ctx.plan = Plan(main_type="生命读经", understanding="定向")
        ctx.targeted = {
            "status": "ok",
            "blocks": _life_blocks(),
            "meta": {"book_title": "罗马书生命读经", "message_number": 3},
        }
        ans = await targeted_summary(ctx, _deps(llm))
        self.assertIn("可见：", ans.text)
        self.assertIn(f"「{real}」", ans.text)
        self.assertIn("〔未核实〕", ans.text)
        self.assertEqual(ctx.steps["step8"]["unverified_quotes"], 1)
        oks = [c.ok for c in ans.quote_checks]
        self.assertIn(True, oks)
        self.assertIn(False, oks)


if __name__ == "__main__":
    unittest.main()
