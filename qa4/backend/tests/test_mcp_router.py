# -*- coding: utf-8 -*-
"""MCP 模式：MCP server 工具清单、路由（脚本化假模型，不调真实 API）。"""

from __future__ import annotations

import asyncio
import json
import sys
import unittest
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from tests._helpers import LOOKUP_DIR, bible  # noqa: E402


class _ScriptLLM:
    def __init__(self, calls):
        self.calls = list(calls)
        self.n = 0
        self.seen_tools = []

    async def complete_tools(self, role, system, messages, tools, *, step, max_tokens=None, cache=None):
        from core.llm_client import LLMResult

        self.seen_tools = [t["name"] for t in tools]
        name, args = self.calls[min(self.n, len(self.calls) - 1)]
        self.n += 1
        res = LLMResult(
            text="", request_model="claude-opus-5-5", response_model="claude-opus-5-5", id="m",
            stop_reason="tool_use", usage={"input_tokens": 1000, "output_tokens": 50},
            thinking_blocks=0, elapsed_s=0.01, attempts=1, step=step, role=role,
        )
        return [{"type": "tool_use", "id": f"t{self.n}", "name": name, "input": args}], res


def _deps(llm):
    from config import load_config_json

    class D:
        pass

    d = D()
    d.cfg = load_config_json("pipeline.json")
    d.bible = bible()
    d.feasts = json.loads((LOOKUP_DIR / "feasts.json").read_text(encoding="utf-8"))
    d.life_books = json.loads((LOOKUP_DIR / "life_books.json").read_text(encoding="utf-8"))
    d.llm = llm
    return d


def _route(question, calls):
    from pipeline import mcp_router
    from pipeline.context import RequestContext

    llm = _ScriptLLM(calls)
    ctx = RequestContext(request_id="t", question_orig=question)
    ctx.mode = "mcp"
    plan = asyncio.run(mcp_router.route(ctx, _deps(llm)))
    return plan, ctx, llm


class TestMcpRouter(unittest.TestCase):
    def test_tools_listed(self):
        _, _, llm = _route("x", [("answer_general", {})])
        for name in ("get_life_study", "get_feast_outline", "get_verse", "get_verse_notes",
                     "search_topic_notes", "get_hymn", "answer_general"):
            self.assertIn(name, llm.seen_tools)

    def test_life_ok(self):
        plan, ctx, _ = _route("我想看罗马书生命读经第三篇", [("get_life_study", {"book": "罗马书", "message_number": 3})])
        self.assertEqual(plan.main_type, "生命读经")
        self.assertEqual(plan.locator.message_number, 3)
        self.assertEqual(ctx.steps["step3"]["mcp"]["decision"], "get_life_study")
        self.assertIn("mcp_route", ctx.tokens)

    def test_life_out_of_range(self):
        plan, ctx, _ = _route("罗马书生命读经第75篇", [("get_life_study", {"book": "罗马书", "message_number": 75})])
        self.assertTrue(ctx.rule_early_done)
        self.assertIn("69", ctx.answer.text)

    def test_verse_out_of_range(self):
        plan, ctx, _ = _route("约三40", [("get_verse", {"reference": "约3:40"})])
        self.assertTrue(ctx.rule_early_done)
        self.assertIn("36", ctx.answer.text)

    def test_feast_last_year(self):
        plan, _, _ = _route("2020年夏训第三篇", [("get_feast_outline", {"year": 2020, "feast": "夏季训练", "message_number": 3})])
        self.assertEqual(plan.main_type, "节期纲目")
        self.assertEqual(plan.locator.feast_month, "04")

    def test_note_by_verse_not_topic(self):
        plan, _, _ = _route("「神爱世人」那节经文的注解", [("get_verse_notes", {"reference": "约3:16"})])
        self.assertEqual(plan.main_type, "注解")
        self.assertEqual(plan.locator.scripture, "约3:16")

    def test_feast_out_of_range(self):
        from unittest import mock

        with mock.patch("retrieval.reading_json.resolve_feast_message_id", return_value=(None, "没有这一篇（只有12篇）")):
            plan, ctx, _ = _route("2020年夏季训练纲目第20篇", [("get_feast_outline", {"year": 2020, "feast": "夏季训练", "message_number": 20})])
        self.assertTrue(ctx.rule_early_done)
        self.assertIn("共 12 篇，没有第 20 篇", ctx.answer.text)

    def test_feast_missing_conference(self):
        from unittest import mock

        with mock.patch("retrieval.reading_json.resolve_feast_message_id", return_value=(None, "当前数据中没有这一场（2020 / 04）")):
            plan, ctx, _ = _route("2020年夏季训练第1篇", [("get_feast_outline", {"year": 2020, "feast": "夏季训练", "message_number": 1})])
        self.assertTrue(ctx.rule_early_done)
        self.assertIn("目前资料中没有", ctx.answer.text)

    def test_feast_ok_passes(self):
        from unittest import mock

        with mock.patch("retrieval.reading_json.resolve_feast_message_id", return_value=("feasts_2020-x_3", None)):
            plan, ctx, _ = _route("2020年夏季训练第3篇", [("get_feast_outline", {"year": 2020, "feast": "夏季训练", "message_number": 3})])
        self.assertFalse(ctx.rule_early_done)
        self.assertEqual(plan.locator.message_number, 3)

    def test_general_returns_none(self):
        plan, ctx, _ = _route("什么是神的经纶", [("answer_general", {"reason": "真理"})])
        self.assertIsNone(plan)
        self.assertEqual(ctx.steps["step3"]["mcp"]["decision"], "general")

    def test_invalid_then_retry(self):
        plan, ctx, llm = _route(
            "罗马书生命读经第3篇",
            [("get_life_study", {"book": "罗马", "message_number": 3}), ("get_life_study", {"book": "罗马书", "message_number": 3})],
        )
        self.assertEqual(llm.n, 2)
        self.assertEqual(plan.main_type, "生命读经")
        self.assertIn("mcp_route2", ctx.tokens)


if __name__ == "__main__":
    unittest.main()


from tests.test_stage3_pipeline import Stage3Base  # noqa: E402
from pipeline.orchestrator import collect_ask  # noqa: E402


class TestMcpModeE2E(Stage3Base):
    async def test_mcp_scripture_direct_and_payload(self):
        self.deps.llm.complete_tools = _ScriptLLM([("get_verse", {"reference": "约3:16"})]).complete_tools
        done = await collect_ask(self.deps, question="约翰福音哪节讲到神爱世人", mode="mcp", no_cache=True)
        self.assertEqual(done.get("mode"), "mcp")
        self.assertEqual(done.get("main_type"), "经文")
        self.assertEqual((done.get("mcp") or {}).get("decision"), "get_verse")
        self.assertGreater(done.get("cost") or 0, 0)
        self.assertNotIn("token", done["events"])

    async def test_mcp_general_falls_back(self):
        self.deps.llm.complete_tools = _ScriptLLM([("answer_general", {"reason": "真理"})]).complete_tools
        done = await collect_ask(self.deps, question="什么是神的爱", mode="mcp", no_cache=True)
        self.assertEqual((done.get("mcp") or {}).get("decision"), "general")
        self.assertIn("token", done["events"])

    async def test_rules_mode_has_no_mcp(self):
        done = await collect_ask(self.deps, question="约3:16", mode="rules", no_cache=True)
        self.assertEqual(done.get("mode"), "rules")
        self.assertIsNone(done.get("mcp"))


class TestConcurrentNoBlocking(Stage3Base):
    async def test_slow_rules_do_not_block_other_request(self):
        """一个请求的同步查表很慢（1 秒），另一个同时进行的请求不应被拖住。"""
        import time as _time
        from unittest import mock

        from pipeline import step03_plan
        from pipeline.orchestrator import run_pipeline

        real = step03_plan.try_rule_short_circuit

        def slow(ctx, deps):
            if "慢" in (ctx.question_orig or ""):
                _time.sleep(1.0)
            return real(ctx, deps)

        self.deps.llm.complete_tools = _ScriptLLM([("get_verse", {"reference": "约3:16"})]).complete_tools

        async def first_content(q, mode):
            t0 = _time.perf_counter()
            async for ev in run_pipeline(self.deps, question=q, history=[], mode=mode, no_cache=True):
                if ev.get("event") in {"direct", "verse_data", "token", "done"}:
                    return _time.perf_counter() - t0
            return _time.perf_counter() - t0

        with mock.patch.object(step03_plan, "try_rule_short_circuit", slow):
            slow_t, fast_t = await asyncio.gather(first_content("慢 约3:16", "rules"), first_content("神爱世人那节", "mcp"))
        self.assertGreaterEqual(slow_t, 1.0)
        self.assertLess(fast_t, 0.8, msg=f"fast={fast_t:.2f}s 被慢请求拖住")
