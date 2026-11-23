# -*- coding: utf-8 -*-
"""定向重点摘录：只摘原文「」＋ verify_quotes；生命读经/节期纲目共用。"""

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
from pipeline.step08_answer import (
    SUMMARY_TYPES,
    _ZERO_EXCERPT_NOTE,
    extract_excerpt_quotes,
    targeted_summary,
)
from prompts.loader import PromptRegistry


@dataclass
class ExcerptStubLLM:
    """测试用：按脚本返回摘录流；可模拟 max_tokens。"""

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
        self.calls.append(
            {"op": "stream", "step": step, "max_tokens": max_tokens, "content": content}
        )
        yield self.text
        self.last_stream_result = LLMResult(
            text=self.text,
            request_model="claude-sonnet-5-5",
            response_model="claude-sonnet-5-5",
            id="stub-excerpt",
            stop_reason=self.stop_reason,
            usage={"input_tokens": 1, "output_tokens": 1},
            thinking_blocks=0,
            elapsed_s=0.01,
            attempts=1,
            step=step,
            role=role,
        )
        if self.stop_reason == "max_tokens":
            raise LLMStopReasonError(
                "max_tokens",
                message="stub max_tokens",
                meta={"stop_reason": "max_tokens", "usage": {}},
            )


def _deps(llm: ExcerptStubLLM, *, cfg: dict | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        llm=llm,
        prompts=PromptRegistry(channel="stable"),
        cfg={
            "step8_excerpt_max_tokens": 4096,
            "unverified_quote_mark": "〔未核实〕",
            **(cfg or {}),
        },
    )


def _ctx(main_type: str, blocks: list[dict], meta: dict | None = None) -> RequestContext:
    ctx = RequestContext(request_id="t-excerpt", question_orig="取重点摘录")
    ctx.plan = Plan(main_type=main_type, understanding="定向取篇")
    ctx.targeted = {"status": "ok", "blocks": blocks, "meta": meta or {}}
    return ctx


class TestExtractQuotes(unittest.TestCase):
    def test_keeps_outside_drops_unclosed(self):
        from pipeline.step08_answer import extract_excerpt_body

        body, quotes, unclosed = extract_excerpt_body(
            '前言「甲乙丙」中间话「丁戊」未闭合「己庚'
        )
        self.assertEqual(quotes, ["甲乙丙", "丁戊"])
        self.assertTrue(unclosed)
        self.assertIn("前言", body)
        self.assertIn("中间话", body)
        self.assertNotIn("己庚", body)
        quotes2, unclosed2 = extract_excerpt_quotes(
            '前言「甲乙丙」中间话「丁戊」未闭合「己庚'
        )
        self.assertEqual(quotes2, ["甲乙丙", "丁戊"])
        self.assertTrue(unclosed2)


class TestTargetedExcerpt(unittest.IsolatedAsyncioTestCase):
    async def test_a_all_verbatim_no_unverified(self):
        body = "召会是基督的身体，是那在万有中充满万有者的丰满。"
        blocks = [
            {
                "index": "life_html",
                "id": "1",
                "book_title": "罗马书生命读经",
                "message_title": "生命之灵",
                "message_number": 3,
                "text": body,
                "segments": [{"kind": "body", "text": body, "level": 0}],
            }
        ]
        llm = ExcerptStubLLM(text=f"「{body}」")
        ctx = _ctx("生命读经", blocks, {"book_title": "罗马书生命读经", "message_number": 3})
        ans = await targeted_summary(ctx, _deps(llm))
        self.assertNotIn("〔未核实〕", ans.text)
        self.assertTrue(ans.quote_checks)
        self.assertTrue(all(c.ok for c in ans.quote_checks))
        self.assertEqual(ctx.steps.get("step8", {}).get("unverified_quotes"), 0)
        self.assertEqual(llm.calls[0]["step"], "step8_excerpt")
        self.assertEqual(llm.calls[0]["max_tokens"], 4096)

    async def test_b_fabricated_marked_and_recorded(self):
        blocks = [
            {
                "index": "life_html",
                "id": "1",
                "book_title": "罗马书生命读经",
                "message_title": "生命之灵",
                "message_number": 3,
                "text": "召会是基督的身体。",
                "segments": [{"kind": "body", "text": "召会是基督的身体。", "level": 0}],
            }
        ]
        llm = ExcerptStubLLM(text="「这话完全不在原文里」")
        ctx = _ctx("生命读经", blocks, {"book_title": "罗马书生命读经", "message_number": 3})
        ans = await targeted_summary(ctx, _deps(llm))
        self.assertIn("〔未核实〕", ans.text)
        self.assertEqual(ctx.steps["step8"]["unverified_quotes"], 1)
        self.assertTrue(ans.quote_checks)
        self.assertFalse(ans.quote_checks[0].ok)

    async def test_c_text_outside_quotes_kept(self):
        body = "我们需要经历基督作生命。"
        llm = ExcerptStubLLM(text=f"以下是重点：\n「{body}」\n以上为摘录。")
        blocks = [
            {
                "index": "life_html",
                "id": "1",
                "book_title": "罗马书生命读经",
                "message_title": "经历",
                "message_number": 1,
                "text": body,
                "segments": [{"kind": "body", "text": body, "level": 0}],
            }
        ]
        ctx = _ctx("生命读经", blocks, {"book_title": "罗马书生命读经", "message_number": 1})
        ans = await targeted_summary(ctx, _deps(llm))
        self.assertIn("以下是重点", ans.text)
        self.assertIn("以上为摘录", ans.text)
        self.assertIn(f"「{body}」", ans.text)

    async def test_d_truncated_unclosed_discarded(self):
        ok = "第一句完整重点在此。"
        llm = ExcerptStubLLM(
            text=f"「{ok}」「这是被截断的半",
            stop_reason="max_tokens",
        )
        blocks = [
            {
                "index": "life_html",
                "id": "1",
                "book_title": "罗马书生命读经",
                "message_title": "篇题甲",
                "message_number": 2,
                "text": ok + "后面还有别的。",
                "segments": [{"kind": "body", "text": ok + "后面还有别的。", "level": 0}],
            }
        ]
        ctx = _ctx("生命读经", blocks, {"book_title": "罗马书生命读经", "message_number": 2})
        ans = await targeted_summary(ctx, _deps(llm))
        self.assertIn(f"「{ok}」", ans.text)
        self.assertNotIn("这是被截断的半", ans.text)
        self.assertTrue(ctx.steps["step8"].get("truncated"))

    async def test_e_prompt_content_life_vs_feast(self):
        life_text = "生命读经正文独有句甲乙丙。"
        feast_text = "节期纲目独有句丁戊己。"
        noise = "不该发给模型的噪声块。"

        life_blocks = [
            {
                "index": "life_html",
                "id": "l1",
                "book_title": "罗马书生命读经",
                "message_title": "生命篇题",
                "message_number": 5,
                "text": life_text,
                "segments": [{"kind": "body", "text": life_text, "level": 0}],
            },
            {
                "index": "outline_12490",
                "id": "bad",
                "book_title": "罗马书生命读经",
                "message_title": "生命篇题",
                "message_number": 5,
                "text": noise,
            },
        ]
        llm_life = ExcerptStubLLM(text=f"「{life_text}」")
        ctx_life = _ctx(
            "生命读经",
            life_blocks,
            {"book_title": "罗马书生命读经", "message_number": 5},
        )
        await targeted_summary(ctx_life, _deps(llm_life))
        self.assertIn(life_text, llm_life.last_prompt)
        self.assertNotIn(noise, llm_life.last_prompt)
        self.assertIn("生命篇题", llm_life.last_prompt)

        feast_blocks = [
            {
                "index": "outline_feasts",
                "id": "f1",
                "book_title": "二零二四年国殇节特会",
                "message_title": "节期篇题",
                "message_number": 1,
                "text": feast_text,
            },
            {
                "index": "life_html",
                "id": "bad2",
                "book_title": "旁路",
                "message_title": "旁",
                "text": noise,
            },
        ]
        llm_feast = ExcerptStubLLM(text=f"「{feast_text}」")
        ctx_feast = _ctx(
            "节期纲目",
            feast_blocks,
            {"feast_name": "二零二四年国殇节特会", "year": 2024, "month_code": "05"},
        )
        await targeted_summary(ctx_feast, _deps(llm_feast))
        self.assertIn(feast_text, llm_feast.last_prompt)
        self.assertNotIn(noise, llm_feast.last_prompt)
        self.assertIn("节期篇题", llm_feast.last_prompt)
        self.assertEqual(SUMMARY_TYPES, {"生命读经", "节期纲目"})

    async def test_f_zero_quotes_message(self):
        llm = ExcerptStubLLM(text="（没有可用摘录）")
        blocks = [
            {
                "index": "life_html",
                "id": "1",
                "book_title": "罗马书生命读经",
                "message_title": "空摘",
                "message_number": 1,
                "text": "有正文但模型未摘。",
                "segments": [{"kind": "body", "text": "有正文但模型未摘。", "level": 0}],
            }
        ]
        ctx = _ctx("生命读经", blocks, {"book_title": "罗马书生命读经", "message_number": 1})
        ans = await targeted_summary(ctx, _deps(llm))
        self.assertIn(_ZERO_EXCERPT_NOTE, ans.text)
        self.assertTrue(ans.text.startswith("## 重点原文摘录\n"))
        self.assertNotIn("重点原文摘录：", ans.text)
        lines = ans.text.splitlines()
        self.assertEqual(lines[0], "## 重点原文摘录")
        self.assertIn("罗马书生命读经第1篇", lines[1])
        self.assertEqual(ans.quote_checks, [])

    async def test_g_scope_line_has_no_corner_quotes(self):
        body = "一句可核对的原文。"
        llm = ExcerptStubLLM(text=f"「{body}」")
        blocks = [
            {
                "index": "life_html",
                "id": "1",
                "book_title": "罗马书生命读经",
                "message_title": "范围句篇题",
                "message_number": 7,
                "text": body,
                "segments": [{"kind": "body", "text": body, "level": 0}],
            }
        ]
        ctx = _ctx("生命读经", blocks, {"book_title": "罗马书生命读经", "message_number": 7})
        ans = await targeted_summary(ctx, _deps(llm))
        self.assertNotIn("重点原文摘录：", ans.text)
        lines = ans.text.splitlines()
        self.assertEqual(lines[0], "## 重点原文摘录")
        scope = lines[1]
        self.assertNotIn("重点摘录范围：", ans.text)
        self.assertNotIn("「", scope)
        self.assertNotIn("」", scope)
        self.assertIn("罗马书生命读经", scope)
        self.assertIn("第7篇", scope)
        self.assertIn("范围句篇题", scope)
        # 标题行内的「」不进 verify_quotes；范围行/正文另计
        from pipeline.citations import verify_quotes
        from pipeline.schemas import Passage

        headed = f"## 重点原文摘录「仅在标题」\n{scope}\n「{body}」"
        checks = verify_quotes(
            headed,
            [Passage(number=1, id="1", index="life_html", text=body)],
        )
        self.assertEqual(len(checks), 1)
        self.assertEqual(checks[0].quote, body)
        self.assertTrue(checks[0].ok)


if __name__ == "__main__":
    unittest.main()
