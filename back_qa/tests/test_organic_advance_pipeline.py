# -*- coding: utf-8 -*-
"""「生机关联的进展」接入 qa_service 的离线测试。

替换 judge / _detect_targeted / v2.3 流程（理解、检索、把关、提纲、写作）/ 经文流水线 / Redis，不发任何网络请求。
运行：
    python -m unittest back_qa.tests.test_organic_advance_pipeline -v
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from back_qa.qa import answer_v2, bible_service, dependencies, pipeline_v2  # noqa: E402
from back_qa.qa import organic_advance as oa  # noqa: E402
from back_qa.qa import qa_service as qs  # noqa: E402
from back_qa.qa.prompts import NOT_FOUND_ANSWER  # noqa: E402

MIXED_Q = "神的经纶在职事中如何发展？它和神的分赐有什么关系？"
REMAINING = "神的经纶和神的分赐有什么关系？"
PURE_Q = "神的经纶在职事中如何发展？"
AI_ANSWER = "## 总标题\n\n【核心要点】「AI 答案原文」1\n\n【引用书目】\n1 某书"
AI_TOKENS = ["## 总标题\n\n", "【核心要点】「AI 答案原文」1", "\n\n【引用书目】\n1 某书"]
BIBLE_TOKENS = ["经文", "职事信息"]
USAGE = SimpleNamespace(input_tokens=1000, output_tokens=100)  # Haiku: 0.001 + 0.0005
OA_COST = qs._calc_cost(qs.STEP3_MODEL, USAGE)


class FakeRedis:
    def __init__(self):
        self.store: dict[str, str] = {}
        self.lists: dict[str, list[str]] = {}

    def get(self, key):
        return self.store.get(key)

    def setex(self, key, ttl, value):
        self.store[key] = value

    def lpush(self, key, value):
        self.lists.setdefault(key, []).insert(0, value)

    def ltrim(self, key, start, end):
        self.lists[key] = self.lists.get(key, [])[start:end + 1]

    def lrange(self, key, start, end):
        lst = self.lists.get(key, [])
        return lst[start:] if end == -1 else lst[start:end + 1]

    def monitor(self) -> list[dict]:
        return [json.loads(x) for x in reversed(self.lists.get(qs._MONITOR_KEY, []))]


def _oa_result(titles=("神的经纶",), remaining="", truncated=False, lang="zh", traditional=False):
    return {
        "titles": list(titles),
        "remaining": remaining,
        "truncated": truncated,
        "evidence": "在职事中如何发展",
        "usage": USAGE,
        "lang": lang,
        "traditional": traditional,
    }


class FakeRewriter:
    """不改写引文，只在最后给出书目。"""

    def __init__(self, passages):
        self.stats = {}

    def feed(self, text):
        return text

    def finish(self):
        return ""

    def bibliography(self):
        return ["1 某书"]


class Harness:
    """统一打桩；记录各函数的调用。"""

    def __init__(self, *, judge_result=None, targeted=None, relevant=True, judge_exc=None):
        self.redis = FakeRedis()
        self.judge_result = judge_result
        self.judge_exc = judge_exc
        self.targeted = targeted or {}  # question → _detect_targeted 返回值
        self.relevant = relevant
        self.judge_calls: list[str] = []
        self.prefilter_calls: list[str] = []
        self.detect_calls: list[str] = []
        self.detect_cancelled = False
        self.detect_delay = 0.0
        self.step1_calls: list[str] = []
        self.step4_prompts: list[str] = []
        self.app = SimpleNamespace(state=SimpleNamespace(neo4j_client=None))
        self._stack = ExitStack()

    # ---- 假实现 ----
    async def judge(self, question, pre, call_llm):
        self.judge_calls.append(question)
        assert call_llm is qs._call_llm
        await asyncio.sleep(0.01)  # 真实 judge 会等网络；让并发的 _detect_targeted 先跑起来
        if self.judge_exc:
            raise self.judge_exc
        return self.judge_result

    def prefilter(self, question):
        self.prefilter_calls.append(question)
        return self._real_prefilter(question)

    async def detect(self, question):
        self.detect_calls.append(question)
        try:
            if self.detect_delay:
                await asyncio.sleep(self.detect_delay)
        except asyncio.CancelledError:
            self.detect_cancelled = True
            raise
        return self.targeted.get(question)

    async def step1(self, question, neo4j_client, history=None):
        self.step1_calls.append(question)
        return {
            "surface": [], "deep": [], "concepts": ["概念"], "targeted": None, "reasoning": "",
            "greek_terms_context": "", "key_verses_context": "", "graph_context": "",
            "rewritten_query": question, "cost_usd": 0.01,
        }

    async def firewall(self, question):
        return None

    async def retrieve(self, und, es_client, params=None):
        return [{"chunk_id": "c1", "text": "段落", "book_title": "书", "source_zh": "某书"}], []

    async def retrieve_retry(self, *a, **kw):
        return [], []

    async def passage_judge(self, und, passages):
        return {"keep": list(passages) if self.relevant else [],
                "verdict": "够" if self.relevant else "不够", "cost_usd": 0.002}

    async def expand_neighbors(self, passages, es_client):
        return passages, {}

    async def prepare_write(self, ctx):
        return {"prompt": ctx["question"], "kwargs": {}, "plan": None, "plan_cost": 0.0, "plan_ms": 0}

    async def write(self, prompt, model, **kw):
        self.step4_prompts.append(prompt)
        return AI_ANSWER, SimpleNamespace(input_tokens=0, output_tokens=5000)  # Sonnet: 0.05

    async def step4_stream(self, prompt, extra_kwargs=None):
        self.step4_prompts.append(prompt)
        for t in AI_TOKENS[:-1]:  # 引用书目由程序补在最后
            yield ("token", t)
        yield ("usage", SimpleNamespace(input_tokens=0, output_tokens=0))

    async def bible_pipeline(self, verse_obj, question, history):
        for t in BIBLE_TOKENS:
            yield {"event": "token", "data": t}
        yield {"event": "done", "data": {"bibliography": ["恢复本圣经"], "passages": [{"x": 1}], "cost": 0.03}}

    # ---- 上下文 ----
    def __enter__(self):
        s = self._stack
        self._real_prefilter = oa.prefilter
        self.call_llm = self.write  # 固定成同一个对象，供 judge 用 is 比较
        s.enter_context(mock.patch.object(oa, "judge", self.judge))
        s.enter_context(mock.patch.object(oa, "prefilter", self.prefilter))
        s.enter_context(mock.patch.object(qs, "_detect_targeted", self.detect))
        s.enter_context(mock.patch.object(qs, "_call_llm", self.call_llm))
        s.enter_context(mock.patch.object(pipeline_v2, "understand", self.step1))
        s.enter_context(mock.patch.object(pipeline_v2, "retrieve", self.retrieve))
        s.enter_context(mock.patch.object(pipeline_v2, "retrieve_retry", self.retrieve_retry))
        s.enter_context(mock.patch.object(pipeline_v2, "judge", self.passage_judge))
        s.enter_context(mock.patch.object(pipeline_v2, "expand_neighbors", self.expand_neighbors))
        s.enter_context(mock.patch.object(qs, "_v2_prepare_write", self.prepare_write))
        s.enter_context(mock.patch.object(answer_v2, "CitationRewriter", FakeRewriter))
        s.enter_context(mock.patch.object(answer_v2, "rewrite_full", lambda raw, p: (raw, ["1 某书"], {})))
        s.enter_context(mock.patch.object(qs, "_run_firewall", self.firewall))
        s.enter_context(mock.patch.object(qs, "_iter_step4_stream_tokens", self.step4_stream))
        s.enter_context(mock.patch.object(qs, "_get_bible_pipeline_funcs",
                                          lambda: (None, self.bible_pipeline)))
        s.enter_context(mock.patch.object(bible_service, "run_bible_pipeline", self.bible_pipeline))
        s.enter_context(mock.patch.object(qs, "_resolve_bible_verse_for_pipeline",
                                          lambda ctx: {"verse": "v"}))
        s.enter_context(mock.patch.object(qs, "_bible_verse_sse_data", lambda ctx: {"sid": "约1:1"}))
        s.enter_context(mock.patch.object(dependencies, "get_redis_client", lambda: self.redis))
        s.enter_context(mock.patch.object(dependencies, "get_es_client", lambda: None))
        s.enter_context(mock.patch.object(qs, "get_redis_client", lambda: self.redis))
        s.enter_context(mock.patch.dict(os.environ, {"QA_ORGANIC_ENABLED": "1"}))
        os.environ.pop("QA_SKIP_TARGETED", None)
        return self

    def __exit__(self, *exc):
        self._stack.close()

    # ---- 运行 ----
    def run_pipeline(self, question, history=None):
        return asyncio.run(qs.run_pipeline(question, False, "rid", self.app, history=history or []))

    def stream(self, question, history=None):
        async def collect():
            return [ev async for ev in qs.stream_query(question, False, "rid", self.app, history=history or [])]
        return asyncio.run(collect())

    def cache_key(self, question, history=None):
        return qs._make_cache_key(question, history or [])


def _prefix(titles=("神的经纶",)):
    return oa.format_articles(list(titles))


def _sep(remaining=REMAINING):
    return f"\n\n---\n\n**关于“{remaining}”：**\n\n"


class SwitchAndPrefilterTest(unittest.TestCase):
    def test_1_disabled_skips_prefilter_and_judge(self):
        with Harness(judge_result=_oa_result()) as h:
            with mock.patch.dict(os.environ, {"QA_ORGANIC_ENABLED": "0"}):
                res = h.run_pipeline(PURE_Q)
                events = h.stream(PURE_Q + "？")  # 换个问题避开缓存
        self.assertEqual(h.prefilter_calls, [])
        self.assertEqual(h.judge_calls, [])
        self.assertEqual(res["answer"], AI_ANSWER)
        self.assertNotIn("intent", res)
        self.assertNotIn("organic_advance", [e["type"] for e in events])
        self.assertNotIn("intent", events[-1])

    def test_2_prefilter_none_no_judge(self):
        with Harness(judge_result=_oa_result()) as h:
            res = h.run_pipeline("今天天气如何")
        self.assertEqual(h.prefilter_calls, ["今天天气如何"])
        self.assertEqual(h.judge_calls, [])
        self.assertEqual(h.detect_calls, ["今天天气如何"])
        self.assertEqual(res["answer"], AI_ANSWER)
        self.assertNotIn("intent", res)


class PureTest(unittest.TestCase):
    def test_3_run_pipeline(self):
        with Harness(judge_result=_oa_result()) as h:
            h.detect_delay = 5  # 命中后应被取消，不拖慢
            res = h.run_pipeline(PURE_Q)
        self.assertEqual(res["answer"], _prefix())
        self.assertEqual(res["intent"], "organic_advance")
        self.assertEqual(res["oa_titles"], ["神的经纶"])
        self.assertEqual(res["sources"], [])
        self.assertEqual(res["passages"], [])
        self.assertTrue(res["found"])
        self.assertAlmostEqual(res["total_cost_usd"], round(OA_COST, 4))
        self.assertEqual(h.redis.store, {}, "纯直接输出不写缓存")
        self.assertEqual(h.step1_calls, [])
        self.assertTrue(h.detect_cancelled, "_detect_targeted 并发任务应被取消")
        mon = h.redis.monitor()
        self.assertEqual(len(mon), 1)
        self.assertEqual(mon[0]["intent"], "organic_advance")
        self.assertEqual(mon[0]["oa_titles"], ["神的经纶"])
        self.assertEqual(mon[0]["oa_evidence"], "在职事中如何发展")
        self.assertAlmostEqual(mon[0]["oa_cost"], OA_COST)

    def test_3_stream_only_one_done(self):
        with Harness(judge_result=_oa_result()) as h:
            events = h.stream(PURE_Q)
        self.assertEqual(len(events), 1)
        done = events[0]
        self.assertEqual(done["type"], "done")
        self.assertEqual(done["answer"], _prefix())
        self.assertEqual(done["intent"], "organic_advance")
        self.assertEqual(done["oa_titles"], ["神的经纶"])
        self.assertEqual(done["cache_key"], h.cache_key(PURE_Q))
        # 与缓存命中 done 的字段一致（另加 intent / oa_titles）
        self.assertEqual(
            set(done) - {"intent", "oa_titles"},
            {"type", "answer", "sources", "found", "cache_hit", "concepts",
             "elapsed_ms", "cost", "request_id", "cache_key"},
        )
        self.assertEqual(h.redis.store, {})

    def test_traditional_prefix(self):
        with Harness(judge_result=_oa_result(traditional=True)) as h:
            res = h.run_pipeline("神的經綸在職事中如何發展？")
        self.assertEqual(res["answer"], oa.format_articles(["神的经纶"], traditional=True))
        self.assertIn("經綸", res["answer"])


class MixedTest(unittest.TestCase):
    def _assert_mixed_done(self, done, h, inner_answer, *, cost_extra):
        self.assertEqual(done["type"], "done")
        self.assertEqual(done["answer"], _prefix() + _sep() + inner_answer)
        self.assertEqual(done["intent"], "organic_advance_mixed")
        self.assertEqual(done["oa_titles"], ["神的经纶"])
        self.assertTrue(done["found"])
        self.assertEqual(done["cache_key"], h.cache_key(MIXED_Q))
        self.assertAlmostEqual(done["cost"], round(cost_extra + OA_COST, 6), places=4)

    def test_4_normal_path_stream(self):
        with Harness(judge_result=_oa_result(remaining=REMAINING)) as h:
            events = h.stream(MIXED_Q)
        types = [e["type"] for e in events]
        self.assertEqual(types[0], "organic_advance")
        self.assertEqual(events[0]["text"], _prefix() + _sep())
        self.assertEqual(events[0]["titles"], ["神的经纶"])
        self.assertEqual(types[1:5], ["step"] * 4)
        self.assertEqual(types[5:-1], ["token"] * len(AI_TOKENS))
        self._assert_mixed_done(events[-1], h, AI_ANSWER.strip(), cost_extra=0.012)
        self.assertEqual(events[-1]["sources"], ["1 某书"])
        # 剩余问题按自己的问题文字走流程、写缓存；组合答案不写缓存
        self.assertEqual(h.step1_calls, [REMAINING])
        self.assertIn(h.cache_key(REMAINING), h.redis.store)
        self.assertNotIn(h.cache_key(MIXED_Q), h.redis.store)
        cached = json.loads(h.redis.store[h.cache_key(REMAINING)])
        self.assertEqual(cached["answer"], AI_ANSWER.strip())
        # 8. 递归不再识别
        self.assertEqual(h.judge_calls, [MIXED_Q])
        self.assertEqual(h.prefilter_calls, [MIXED_Q])
        # 监控：一条，带 intent / oa_titles / oa_cost，费用相加
        mon = h.redis.monitor()
        self.assertEqual(len(mon), 1)
        self.assertEqual(mon[0]["intent"], "organic_advance_mixed")
        self.assertEqual(mon[0]["question"], REMAINING)
        self.assertEqual(mon[0]["oa_question"], MIXED_Q)
        self.assertAlmostEqual(mon[0]["total_cost_usd"], round(0.012 + OA_COST, 4))

    def test_4_normal_path_run_pipeline(self):
        with Harness(judge_result=_oa_result(remaining=REMAINING)) as h:
            res = h.run_pipeline(MIXED_Q)
        self.assertEqual(res["answer"], _prefix() + _sep() + AI_ANSWER)
        self.assertEqual(res["intent"], "organic_advance_mixed")
        self.assertEqual(res["sources"], ["1 某书"])
        self.assertEqual(res["concepts"], ["概念"])
        self.assertAlmostEqual(res["total_cost_usd"], round(0.062 + OA_COST, 4))
        self.assertEqual(res["oa_titles"], ["神的经纶"])
        for k in set(qs._OA_KEYS) - {"oa_titles"}:
            self.assertNotIn(k, res)
        cached = json.loads(h.redis.store[h.cache_key(REMAINING)])
        self.assertEqual(cached["answer"], AI_ANSWER)
        self.assertNotIn(h.cache_key(MIXED_Q), h.redis.store)
        self.assertEqual(h.judge_calls, [MIXED_Q])

    def test_5_bible_path(self):
        bible = {"intent": "bible", "type": "verse", "book": 43, "chapter": 3, "verse": 16}
        remaining = "约翰福音三章十六节说什么？"
        with Harness(judge_result=_oa_result(remaining=remaining), targeted={remaining: bible}) as h:
            events = h.stream(MIXED_Q)
        types = [e["type"] for e in events]
        self.assertEqual(types, ["organic_advance", "verse_data", "token", "token", "done"])
        done = events[-1]
        self.assertEqual(done["answer"], _prefix() + _sep(remaining) + "".join(BIBLE_TOKENS))
        self.assertEqual(done["intent"], "organic_advance_mixed")
        self.assertEqual(done["sources"], ["恢复本圣经"])
        self.assertAlmostEqual(done["cost"], round(0.03 + OA_COST, 6), places=4)
        # 经文缓存写在剩余问题的键下，不写原问题的键
        self.assertIn(h.cache_key(remaining), h.redis.store)
        self.assertNotIn(h.cache_key(MIXED_Q), h.redis.store)
        mon = h.redis.monitor()
        self.assertEqual(len(mon), 1)
        self.assertEqual(mon[0]["intent"], "organic_advance_mixed")

    def test_5_bible_path_run_pipeline(self):
        bible = {"intent": "bible", "type": "verse", "book": 43, "chapter": 3, "verse": 16}
        remaining = "约翰福音三章十六节说什么？"
        with Harness(judge_result=_oa_result(remaining=remaining), targeted={remaining: bible}) as h:
            res = h.run_pipeline(MIXED_Q)
        self.assertEqual(res["answer"], _prefix() + _sep(remaining) + "".join(BIBLE_TOKENS))
        self.assertEqual(res["intent"], "organic_advance_mixed")
        self.assertEqual(res["verse"], {"verse": "v"})

    def test_6_remaining_cache_hit(self):
        with Harness(judge_result=_oa_result(remaining=REMAINING)) as h:
            h.redis.store[h.cache_key(REMAINING)] = json.dumps(
                {"answer": "缓存答案", "sources": ["2 缓存书"], "concepts": [], "found": True,
                 "total_elapsed_ms": 10, "total_cost_usd": 0.5}, ensure_ascii=False)
            events = h.stream(MIXED_Q)
            res = h.run_pipeline(MIXED_Q)
        self.assertEqual([e["type"] for e in events], ["organic_advance", "done"])
        done = events[-1]
        self.assertTrue(done["cache_hit"])
        self.assertEqual(done["sources"], ["2 缓存书"])
        self._assert_mixed_done(done, h, "缓存答案", cost_extra=0.5)
        self.assertEqual(res["answer"], _prefix() + _sep() + "缓存答案")
        self.assertTrue(res["cache_hit"])
        self.assertEqual(h.step1_calls, [])
        mon = h.redis.monitor()
        self.assertTrue(all(m["intent"] == "organic_advance_mixed" and m["cache_hit"] for m in mon))

    def test_6_remaining_step3_irrelevant(self):
        with Harness(judge_result=_oa_result(remaining=REMAINING), relevant=False) as h:
            events = h.stream(MIXED_Q)
        self.assertEqual([e["type"] for e in events], ["organic_advance", "done"])
        done = events[-1]
        # found 置为 True：纲目已找到，前端不能显示成「未找到」把纲目藏起来
        # v2.3 再检索、再把关一次；没有新材料时不再调用
        self._assert_mixed_done(done, h, NOT_FOUND_ANSWER, cost_extra=0.012)
        cached = json.loads(h.redis.store[h.cache_key(REMAINING)])
        self.assertFalse(cached["found"])
        for k in qs._OA_KEYS:
            self.assertNotIn(k, cached)
        mon = h.redis.monitor()
        self.assertEqual(mon[0]["step_fail_stage"], "judge")
        self.assertEqual(mon[0]["intent"], "organic_advance_mixed")

    def test_english_separator(self):
        with Harness(judge_result=_oa_result(remaining="What is grace?", lang="en")) as h:
            events = h.stream("How did God's economy develop? What is grace?")
        self.assertEqual(events[0]["text"], _prefix() + "\n\n---\n\n**Regarding: What is grace?**\n\n")

    def test_traditional_separator(self):
        r = "神的經綸和神的分賜有什麼關係？"
        with Harness(judge_result=_oa_result(remaining=r, traditional=True)) as h:
            events = h.stream("神的經綸在職事中如何發展？它和神的分賜有什麼關係？")
        self.assertTrue(events[0]["text"].endswith(f"\n\n---\n\n**關於“{r}”：**\n\n"))


class FallbackTest(unittest.TestCase):
    def test_7_judge_none(self):
        with Harness(judge_result=None) as h:
            events = h.stream(PURE_Q)
        self.assertEqual(h.judge_calls, [PURE_Q])
        self.assertEqual(h.detect_calls, [PURE_Q])
        self.assertFalse(h.detect_cancelled)
        self.assertNotIn("organic_advance", [e["type"] for e in events])
        self.assertEqual(events[-1]["answer"], AI_ANSWER.strip())
        self.assertNotIn("intent", events[-1])
        self.assertNotIn("intent", h.redis.monitor()[0])

    def test_7_judge_none_keeps_targeted_result(self):
        bible = {"intent": "bible", "type": "verse", "book": 43, "chapter": 3, "verse": 16}
        q = "神的经纶在约三16"
        with Harness(judge_result=None, targeted={q: bible}) as h:
            events = h.stream(q)
        self.assertEqual([e["type"] for e in events], ["verse_data", "token", "token", "done"])

    def test_judge_exception_cancels_targeted_task(self):
        # judge 按约定不抛异常；若外部取消（如客户端断开）也不留悬空任务
        with Harness(judge_exc=asyncio.CancelledError()) as h:
            h.detect_delay = 5
            with self.assertRaises(asyncio.CancelledError):
                h.run_pipeline(PURE_Q)
        self.assertTrue(h.detect_cancelled)

    def test_8_skip_organic_direct(self):
        with Harness(judge_result=_oa_result()) as h:
            early, ctx = asyncio.run(qs._run_pipeline_until_step4(
                PURE_Q, False, "rid", h.app, [], False, None, skip_organic=True))
        self.assertEqual(h.prefilter_calls, [])
        self.assertEqual(h.judge_calls, [])
        self.assertIsNone(early)
        self.assertNotIn("oa_prefix", ctx)


class StatsTest(unittest.TestCase):
    RECORDS = [
        {"cache_hit": False, "found": True, "total_elapsed_ms": 1000, "total_cost_usd": 0.1},
        {"cache_hit": False, "found": True, "total_elapsed_ms": 3000, "total_cost_usd": 0.1,
         "intent": "organic_advance_mixed"},
        {"cache_hit": False, "found": True, "total_elapsed_ms": 1, "total_cost_usd": 0.001,
         "intent": "organic_advance"},
        {"cache_hit": True, "found": True, "intent": "organic_advance_mixed"},
    ]

    def _redis(self):
        r = FakeRedis()
        for rec in self.RECORDS:
            r.lpush(qs._MONITOR_KEY, json.dumps(rec))
        return r

    def _check(self, out):
        self.assertEqual(out["avg_elapsed_ms"], 2000)  # (1000+3000)/2，不计纯直接输出
        self.assertEqual(out["organic_advance_count"], 3)
        self.assertEqual(out["total_requests"], 4)
        self.assertAlmostEqual(out["total_cost_usd"], 0.201)

    def test_back_qa_stats(self):
        with mock.patch.dict(os.environ, {"QA_JWT_SECRET": os.environ.get("QA_JWT_SECRET", "test")}):
            from back_qa.qa import qa_router
        r = self._redis()
        with mock.patch.object(qa_router, "_check_admin", lambda req: None), \
                mock.patch.object(dependencies, "get_redis_client", lambda: r):
            self._check(asyncio.run(qa_router.stats(None)))

    def test_back_cn_stats(self):
        with mock.patch.dict(os.environ, {"CN_JWT_SECRET": os.environ.get("CN_JWT_SECRET", "test")}):
            from back_cn.routers import qa_router
        r = self._redis()
        with mock.patch.object(dependencies, "get_redis_client", lambda: r):
            self._check(asyncio.run(qa_router.stats(True)))


if __name__ == "__main__":
    unittest.main()
