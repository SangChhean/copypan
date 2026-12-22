# -*- coding: utf-8 -*-
"""
全备供应的费用记录、历史导入、每日限额离线测试。

走真实的 FastAPI 路由和生成流程，只把服务商客户端、ES、Redis 换成假的；数据库都在临时目录。
运行：
    python -m unittest back_cn.tests.test_usage -v
"""
from __future__ import annotations

import asyncio
import contextlib
import csv
import io
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import httpx
import redis

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "back_mic" / "backend"
sys.path[:0] = [str(BACKEND)]
# back_mic 导入时会读 .env（不覆盖已有的值）：先放假的密钥，漏换客户端也连不上真的服务
_FAKE_ENV = {k: "unit-test-only-not-a-real-key" for k in (
    "CLAUDE_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY", "JINA_API_KEY",
    "DEEPSEEK_API_KEY", "PERPLEXITY_API_KEY", "XAI_API_KEY", "CN_JWT_SECRET", "QA_JWT_SECRET")}
_FAKE_ENV |= {"REDIS_HOST": "127.0.0.1", "REDIS_PORT": "1", "GEMINI_MODEL": "gemini-3.1-pro-preview",
              "GEMINI_TRANSLATION_FALLBACK_MODEL": "gemini-2.5-pro"}
with mock.patch.dict(os.environ, _FAKE_ENV), mock.patch(
        "redis.connection.AbstractConnection.connect",  # 立刻失败，不必等超时
        side_effect=redis.ConnectionError("offline test")):
    from back_cn import auth, usage_site
    from back_cn.panai import burden_service  # noqa: F401
    from back_cn.roundtable import claude_service, pricing, task_manager
    from back_cn.routers import (
        auth_router, bible_router, ministry_router, panai_router, qa_router, roundtable_router, tools_router,
    )
    from back_qa.tests import test_usage as base
    import ai_search.ai_service as mic_ai
    import ai_search.reranker_service as mic_rerank
    import kg_rag.embedding_adapter as mic_embedding
    import kg_rag.firewall as mic_firewall
    import kg_rag.kg_rag_service as mic_kg

from fastapi import FastAPI
from fastapi.testclient import TestClient

from back_qa.qa import qa_service as qs, usage_pricing, usage_site as qa_site, usage_store
from back_shared import usage_context

UTC = timezone.utc
SECRET = "独特纲目暗号庚辛壬"
NEW_FEATURES = ("tts", "translate_en", "outline_en")


class SyncClaude:
    """anthropic.Anthropic 的替身（back_mic 与小排材料都用同步客户端）。"""

    def __init__(self):
        self.messages = self
        self.calls: list[str] = []
        self.error = None
        self.delay = 0.0
        self.break_stream = False

    def _reply(self, model):
        return NS(model=model, stop_reason="end_turn", content=[NS(type="text", text=SECRET)],
                  usage=NS(input_tokens=1000, output_tokens=100, cache_creation_input_tokens=400,
                           cache_read_input_tokens=2000))

    def create(self, **kw):
        self.calls.append(kw["model"])
        time.sleep(self.delay)
        if self.error:
            raise self.error
        return self._reply(kw["model"])

    @contextlib.contextmanager
    def stream(self, **kw):
        self.calls.append(kw["model"])

        def final():
            if self.break_stream:
                raise RuntimeError("connection reset")
            return self._reply(kw["model"])
        partial = NS(model=kw["model"], usage=NS(input_tokens=1000, output_tokens=1),
                     content=[NS(type="text", text="已收到的一段文字" * 10)])
        yield NS(get_final_message=final, current_message_snapshot=partial)


CLAUDE5 = (1000 * 2 + 100 * 10 + 400 * 2.5 + 2000 * 0.2) / 1e6  # Sonnet 5 一次调用
CLAUDE46 = (1000 * 3 + 100 * 15 + 400 * 3.75 + 2000 * 0.3) / 1e6
OPUS46 = (1000 * 5 + 100 * 25 + 400 * 6.25 + 2000 * 0.5) / 1e6


def gemini_reply(text="English outline", model="gemini-3.1-pro-preview", prompt=1000):
    return NS(text=text, model_version=model, candidates=[NS(
        finish_reason="STOP", content=NS(parts=[NS(text=text, thought=False)]))], usage_metadata=NS(
        prompt_token_count=prompt, candidates_token_count=200, thoughts_token_count=300, cached_content_token_count=0))


GEMINI31 = (1000 * 2 + 500 * 12) / 1e6


class Env(base.Env):
    """在问答站的假服务之上，换成全备供应的路由、用户库和费用库。"""

    def setUp(self):
        super().setUp()
        self.claude = SyncClaude()
        root = Path(self.tmp.name)
        w = self.world

        async def embed(**kw):
            return NS(model="qwen/qwen3-embedding-8b", usage=NS(prompt_tokens=50, cost=0.0000005),
                      data=[NS(index=i, embedding=[0.1]) for i in range(len(kw["input"]))])

        def generate(**kw):
            item = w.gemini.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        for target, name, value in [
            (usage_store, "DB_PATH", root / "cn_usage.db"),
            (usage_store, "FEATURES", usage_site.FEATURES),
            (auth, "DB_PATH", root / "cn_users.db"),
            (auth, "_hash_password", lambda p: "x"),
            (mic_kg, "claude_client", self.claude),
            (mic_embedding, "_get_kg_rag_client", lambda: NS(embeddings=NS(create=embed))),
            (mic_firewall, "_firewall_titles", ["某标题"]),
            (mic_ai, "gemini_client", NS(models=NS(generate_content=generate))),
            (mic_ai, "GEMINI_MODEL", "gemini-3.1-pro-preview"),
            (mic_ai, "GEMINI_TRANSLATION_FALLBACK_MODEL", "gemini-2.5-pro"),
            (mic_ai.time, "sleep", lambda s: None),
            (mic_ai.ai_service, "redis", w.redis),
            (claude_service, "_get_client", lambda: self.claude),
        ]:
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(os.environ, {"JINA_API_KEY": "f", "OUTLINE_ENABLED": "true", "CN_ADMIN_TOKEN": "admin-test"})
        p.start()
        self.addCleanup(p.stop)

        auth.init_db()
        app = self.app = FastAPI()
        app.include_router(auth_router.router)
        app.include_router(qa_router.router, prefix="/api/qa")
        app.include_router(bible_router.router, prefix="/api/qa")
        for r in (tools_router, panai_router, roundtable_router, ministry_router):
            app.include_router(r.router)
        app.state.neo4j_client = base.NEO4J
        app.state.es_client = base.FakeES()
        kg = mic_kg.KgRagService(base.FakeES(), base.NEO4J)
        kg.redis = w.redis
        app.state.kg_rag_service = kg
        # 用 with 保持同一个事件循环，后台任务才能在请求结束后继续
        client = TestClient(app)
        self.http = client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        for name in ("alice", "bob"):
            auth.create_user(name, "p")
            for f in auth.FEATURES:
                auth.set_user_daily_limit(name, f, 100 if f not in NEW_FEATURES else -1)

    def token(self, name="alice"):
        return {"Authorization": f"Bearer {auth.create_token(name)}"}

    def post(self, path, body=None, name="alice", **kw):
        return self.http.post(path, json=body, headers=self.token(name), **kw)

    def used(self, feature, name="alice"):
        return auth.get_daily_usage(name)[feature]["used"]

    def assertOwned(self, rows, feature, name="alice"):
        self.assertTrue(rows)
        self.assertEqual({(r["username"], r["feature"]) for r in rows}, {(name, feature)})

    def wait(self, path, done, name="alice"):
        for _ in range(200):
            task = self.http.get(path, headers=self.token(name)).json()
            if done(task):
                return task
            time.sleep(0.02)
        self.fail("后台任务没有结束")


# ---------------------------------------------------------------------------
# 每个调用点
# ---------------------------------------------------------------------------

class CallPointTest(Env):
    def test_qa_stream_and_cache(self):
        self.assertIn(base.SECRET_A, self.ask().text)
        calls = self.rows("usage_calls")
        self.assertOwned(calls, "qa")
        self.assertEqual({r["step"] for r in calls}, {
            "organic_advance", "detect_targeted", "understand", "firewall", "passage_judge", "plan", "answer",
            "embedding", "rerank"})
        self.assertEqual(sum(r["provider"] == "claude" for r in calls), len(self.world.calls))
        self.ask()
        self.assertEqual(len(self.rows("usage_calls")), len(calls))
        self.assertEqual([r["cache_hit"] for r in self.rows("usage_requests")], [0, 1])

    def test_qa_query_endpoint(self):
        self.assertEqual(self.ask(path="/api/qa/query").status_code, 403)
        auth.set_admin("alice", True)
        self.assertEqual(self.ask(path="/api/qa/query").status_code, 200)
        self.assertOwned(self.rows("usage_calls", "step = 'answer'"), "qa")

    def test_bible(self):
        verse = {"ref_gb": "约1:1", "text_gb_plain": "太初有话"}
        with mock.patch.object(base.bible_service, "_bible", {43: {}}), \
                mock.patch.object(base.bible_service, "get_verse", lambda *a: verse):
            res = self.post("/api/qa/bible/query", {"book": 43, "chapter": 1, "verse": 1, "question": base.SECRET_Q})
        self.assertIn(base.SECRET_A, res.text)
        self.assertEqual({"bible_rewrite", "step1", "embedding", "rerank", "bible_answer"}, set(self.steps()))
        self.assertOwned(self.rows("usage_calls"), "qa")

    def test_stream_interrupted(self):
        self.world.stream_error_at = 1
        self.ask()
        (r,) = self.rows("usage_calls", "step = 'answer'")
        self.assertEqual((r["status"], r["estimated"], r["username"]), ("interrupted", 1, "alice"))
        self.assertGreater(r["cost_usd"], 0)

    def test_tts(self):
        audio = {"data": {"audio": "00ff"}, "extra_info": {"usage_characters": 9}}
        self.world.http = [
            httpx.Response(200, json=audio),
            httpx.Response(200, json={
                "candidates": [{"content": {"parts": [{"inlineData": {"data": "AAAA"}}]}}],
                "modelVersion": "gemini-3.1-flash-tts-preview",
                "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 100}}),
            httpx.Response(200, content=b"mp3")]
        body = {"text": "你好，ab"}
        self.assertEqual(self.post("/api/qa/tts/minimax", body).content, b"\x00\xff")
        self.assertTrue(self.post("/api/qa/tts", body).content.startswith(b"RIFF"))
        self.assertEqual(self.post("/api/qa/tts/elevenlabs", body).content, b"mp3")
        rows = self.rows("usage_calls")
        self.assertOwned(rows, "tts")
        for r, usd in zip(rows, (9 * 100 / 1e6, (10 + 100 * 20) / 1e6, 5 * 80 / 1e6)):
            self.assertAlmostEqual(r["cost_usd"], usd)
        self.assertEqual(self.used("tts"), 3)
        self.assertEqual(self.post("/api/qa/tts/minimax", {"text": "** **"}).status_code, 400)
        self.assertEqual(self.used("tts"), 3, "没有调用就不扣")

    def test_asr(self):
        async def create(**kw):
            return NS(text="神的爱", usage=NS(input_tokens=1100, output_tokens=20,
                                             input_token_details=NS(audio_tokens=1000, text_tokens=100)))
        with mock.patch.object(base.asr_service, "_get_client",
                               lambda: NS(audio=NS(transcriptions=NS(create=create)))), \
                mock.patch("anthropic.AsyncAnthropic", lambda **kw: self.world):
            res = self.http.post("/api/qa/asr", files={"file": ("a.webm", b"x", "audio/webm")}, headers=self.token())
        self.assertEqual(res.status_code, 200)
        a, c = self.rows("usage_calls")
        self.assertAlmostEqual(a["cost_usd"], (100 * 2.5 + 1000 * 6 + 20 * 10) / 1e6)
        self.assertAlmostEqual(c["cost_usd"], (1000 + 100 * 5) / 1e6)
        self.assertOwned([a, c], "asr")

    def test_translate_en(self):
        body = {"text": SECRET, "target_lang": "en", "cache_key": "cn:cache:k"}
        self.world.gemini = [RuntimeError("503 UNAVAILABLE"), gemini_reply("English", "gemini-3.6-flash")]
        self.assertEqual(self.post("/api/qa/translate", body).json()["answer"], "English")
        self.assertEqual([r["status"] for r in self.rows("usage_calls")], ["failed", "ok"])
        self.assertOwned(self.rows("usage_calls"), "translate_en")
        self.post("/api/qa/translate", body)  # 命中缓存
        self.post("/api/qa/translate", {**body, "target_lang": "zh_tw", "cache_key": ""})
        self.assertEqual([r["cache_hit"] for r in self.rows("usage_requests")], [0, 1])
        self.assertEqual(self.used("translate_en"), 1, "缓存命中与繁体都不扣")

    def test_burden(self):
        res = self.post("/api/cn/panai/generate_burden", {"query": SECRET, "burden_points": ["甲", "乙"]})
        self.assertEqual(res.status_code, 200, res.text)
        rows = self.rows("usage_calls")
        self.assertOwned(rows, "burden")
        claude = [r for r in rows if r["provider"] == "claude"]
        self.assertEqual((len(claude), len(claude)), (3, len(self.claude.calls)))  # 两点各改写一次 + 生成
        for r in claude:
            self.assertAlmostEqual(r["cost_usd"], CLAUDE46)
        self.assertEqual(sorted(r["step"] for r in rows if r["provider"] != "claude"),
                         ["embedding", "embedding", "rerank", "rerank"])
        self.assertEqual(len(self.rows("usage_requests")), 1)

    def test_outline_full_query(self):
        body = {"query": SECRET, "burden_description": "负担"}
        res = self.post("/api/kg_rag/query", body)
        self.assertEqual(res.json()["answer"], SECRET, res.text[:300])
        rows = self.rows("usage_calls")
        self.assertOwned(rows, "outline")
        claude = [r for r in rows if r["provider"] == "claude"]
        self.assertEqual(sorted(r["model"] for r in claude), sorted(self.claude.calls))
        self.assertEqual({r["model"] for r in claude}, {"claude-sonnet-4-6", "claude-opus-4-6"})
        for r in claude:
            self.assertAlmostEqual(r["cost_usd"], OPUS46 if "opus" in r["model"] else CLAUDE46)
        self.assertEqual({r["step"] for r in rows if r["provider"] != "claude"}, {"embedding", "rerank"})
        self.assertIn("step5", {r["step"] for r in claude})
        # 第二次命中缓存：算一次操作，没有新的调用
        self.assertTrue(self.post("/api/kg_rag/query", body).json()["cached"])
        self.assertEqual(len(self.rows("usage_calls")), len(rows))
        self.assertEqual([r["cache_hit"] for r in self.rows("usage_requests")], [0, 1])

    def test_outline_failure_keeps_cost(self):
        self.claude.error = RuntimeError("529")
        self.post("/api/kg_rag/query", {"query": SECRET})
        rows = self.rows("usage_calls", "provider = 'claude'")
        self.assertEqual({(r["status"], r["cost_usd"]) for r in rows}, {("failed", None)})
        self.assertTrue(self.rows("usage_calls", "step = 'embedding' AND cost_usd > 0"), "检索的费用照样保留")

    def test_kg_openai_and_deepseek_models(self):
        """页面不会传这些模型，但接口接受；有用量、没有单价，不当作 0。"""
        chat = NS(model="m", choices=[NS(message=NS(content="x"))], usage=NS(
            prompt_tokens=100, completion_tokens=20, prompt_tokens_details=NS(cached_tokens=40)))
        response = NS(model="gpt-5.4", output_text="x", usage=NS(
            input_tokens=100, output_tokens=20, input_tokens_details=NS(cached_tokens=40)))
        client = NS(chat=NS(completions=NS(create=lambda **kw: chat)), responses=NS(create=lambda **kw: response))

        async def run():
            for model in ("gpt-5.4", "gpt-5.4-thinking", "deepseek-v4-pro"):
                await mic_kg._call_kg_rag_llm("p", model)
        with mock.patch("openai.OpenAI", lambda **kw: client), \
                mock.patch.dict(os.environ, {"OPENAI_API_KEY": "f", "DEEPSEEK_API_KEY": "f"}), \
                usage_store.track("alice", "outline", "r"):
            asyncio.run(run())
        rows = self.rows("usage_calls")
        self.assertEqual([r["provider"] for r in rows], ["openai", "openai", "deepseek"])
        for r in rows:
            self.assertEqual((r["input_tokens"], r["output_tokens"], r["no_price"], r["cost_usd"], r["estimated"]),
                             (100, 20, 1, None, 0))
            self.assertEqual(json.loads(r["usage_detail"]), {"input": 60, "cache_read": 40, "output": 20})

    def test_outline_translate_tool(self):
        url = "/api/ai_search/outline_translate"
        self.world.gemini = [gemini_reply(), gemini_reply("Title")]
        res = self.post(url, {"direction": "zh2en", "content": SECRET, "outline_topic": "题目"}).json()
        self.assertEqual((res["result"], res["title_en"]), ("English outline", "Title"))
        self.assertEqual(self.steps(), ["outline_zh2en", "outline_title"])
        for r in self.rows("usage_calls"):
            self.assertAlmostEqual(r["cost_usd"], GEMINI31)  # 含思考 token
        # 英翻中：空响应也收费；备用模型已转到别的模型时按返回的模型计价
        self.world.gemini = [gemini_reply(""), RuntimeError("503 UNAVAILABLE"),
                             gemini_reply("中文", "gemini-3.8-flash")]
        with mock.patch.object(mic_ai, "_gemini_system_instruction_en2zh", "x"):
            self.assertEqual(self.post(url, {"direction": "en2zh", "content": "outline"}).json()["result"], "中文")
        a, b, c = self.rows("usage_calls")[2:]
        self.assertAlmostEqual(a["cost_usd"], GEMINI31)
        self.assertEqual(b["status"], "failed")
        self.assertEqual((c["model"], c["no_price"]), ("gemini-3.8-flash", 0))
        self.assertOwned(self.rows("usage_calls"), "translate")
        self.assertEqual((len(self.rows("usage_requests")), self.used("translate")), (2, 2))
        # 没有转走、仍返回 2.5-pro：标没有单价
        self.world.gemini = [RuntimeError("404 NOT_FOUND")] * 2 + [gemini_reply("x", "gemini-2.5-pro")]
        self.post(url, {"direction": "zh2en", "content": "另一篇"})
        self.assertEqual((self.rows("usage_calls")[-1]["no_price"], self.rows("usage_calls")[-1]["cost_usd"]), (1, None))

    def test_outline_en(self):
        url = "/api/ai_search/translate_outline"
        self.world.gemini = [gemini_reply()]
        self.assertEqual(self.post(url, {"chinese_outline": SECRET}).json()["answer_en"], "English outline")
        self.assertEqual((self.used("outline_en"), self.steps()), (1, ["outline_zh2en"]))
        # 命中缓存：不调用、不扣
        self.assertEqual(self.post(url, {"chinese_outline": SECRET}).json()["answer_en"], "English outline")
        self.assertEqual((self.used("outline_en"), len(self.steps())), (1, 1))
        # 缓存里缺标题：补译标题要收费，扣一次
        self.world.gemini = [gemini_reply("Title")]
        res = self.post(url, {"chinese_outline": SECRET, "outline_topic": "题目"}).json()
        self.assertEqual((res["title_en"], self.used("outline_en")), ("Title", 2))
        self.assertEqual(self.steps()[1:], ["outline_title"])
        self.assertOwned(self.rows("usage_calls"), "outline_en")
        self.assertEqual([r["cache_hit"] for r in self.rows("usage_requests")], [0, 1, 1])
        # 没有配置 Gemini：不会调用，也不扣
        with mock.patch.object(mic_ai, "gemini_client", None):
            for outline in (SECRET, "没有缓存的纲目"):
                self.post(url, {"chinese_outline": outline, "outline_topic": "另一题"})
        self.assertEqual(self.used("outline_en"), 2)
        # 次数用完：缓存照样能看，新的译文被拒
        auth.set_user_daily_limit("alice", "outline_en", 2)
        res = self.post(url, {"chinese_outline": SECRET, "outline_topic": "题目"})
        self.assertEqual((res.status_code, res.json()["title_en"]), (200, None))
        n = len(self.rows("usage_requests"))
        res = self.post(url, {"chinese_outline": "新的纲目"})
        self.assertEqual((res.status_code, res.json()["detail"]), (429, "今日纲目英译次数已达上限（2次），请明天再来"))
        self.assertEqual((len(self.rows("usage_requests")), len(self.steps())), (n, 2))

    def test_claude_service_stream_interrupted(self):
        self.claude.break_stream = True

        async def run():
            with usage_store.track("alice", "roundtable", "r"):
                with self.assertRaises(RuntimeError):
                    await claude_service.call_sonnet5_high("p", "s", use_streaming=True)
                self.claude.break_stream = False
                await claude_service.call_sonnet5_high("p", "s", use_streaming=True)
        asyncio.run(run())
        a, b = self.rows("usage_calls")
        self.assertEqual((a["status"], a["estimated"], a["input_tokens"]), ("interrupted", 1, 1000))
        self.assertGreater(a["output_tokens"], 80)
        self.assertAlmostEqual(b["cost_usd"], CLAUDE5)

    def test_cancelled_waiter_still_records(self):
        """等待方被取消时线程里的调用仍会完成并收费，费用照样记下。"""
        self.claude.delay = 0.2

        async def run():
            with usage_store.track("alice", "burden", "r"):
                for coro in (claude_service.call_sonnet5_high("p", "s"), mic_kg._call_claude("p", "claude-sonnet-4-6")):
                    task = asyncio.create_task(coro)
                    await asyncio.sleep(0.05)
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
        asyncio.run(run())
        self.assertEqual([(r["status"], r["username"]) for r in self.rows("usage_calls")], [("ok", "alice")] * 2)


# ---------------------------------------------------------------------------
# 后台任务（小排材料、职事书报）
# ---------------------------------------------------------------------------

class BackgroundTest(Env):
    def setUp(self):
        super().setUp()
        self.fail_versions = set()

        async def unified(texts, **kw):
            await claude_service.call_sonnet5_high("p", "s")
            return {"title": "t"}

        async def version(key, texts, fields, **kw):
            await claude_service.call_sonnet5_high("p", "s", use_streaming=True)
            if key in self.fail_versions:
                raise RuntimeError("内容不合格")
            return {"label": key, "word_count": 1, "data": {"x": 1}}

        def build(*a):  # 在线程里执行；假设以后排版也有付费调用
            usage_context.begin_call("claude", "claude-sonnet-5", "finalize").done(
                NS(input_tokens=1_000_000, output_tokens=0))
            return Path(self.tmp.name) / "a.docx"

        targets = [(roundtable_router, "resolve_cross_book_selection", lambda *a: [(1, 1)]),
                   (roundtable_router, "get_messages_by_selection", lambda s: [{"text": SECRET}]),
                   (roundtable_router, "build_version_file", build), (ministry_router, "build_ministry_file", build),
                   (ministry_router, "apply_unified_field_overrides", lambda *a, **k: None),
                   (ministry_router, "patch_source_lines", lambda *a: None)]
        for m in (roundtable_router, ministry_router):
            targets += [(m, "generate_unified_fields", unified), (m, "generate_version", version),
                        (m, "format_version_preview", lambda *a: ""), (m, "format_version_preview_html", lambda *a: "")]
        for t, n, v in targets:
            p = mock.patch.object(t, n, v)
            p.start()
            self.addCleanup(p.stop)

    def _roundtable(self, name, versions):
        res = self.post("/api/cn/roundtable/generate",
                        {"book": 1, "start_issue": 1, "count": 1, "versions": versions}, name)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["task_id"]

    def _finish(self, kind, task_id, name="alice"):
        task = self.wait(f"/api/cn/{kind}/task/{task_id}",
                         lambda t: all(v["status"] in ("done", "error") for v in t["versions"].values()), name)
        for _ in range(100):  # track 收尾在任务最后
            if self.rows("usage_requests", f"request_id = '{task_id}'"):
                return task
            time.sleep(0.02)
        self.fail("没有记下这次操作")

    def test_roundtable_users_do_not_mix_and_failure_keeps_cost(self):
        keys = list(roundtable_router.VERSION_CONFIG)[:3]
        self.fail_versions = {keys[0]}
        self.claude.delay = 0.03
        a = self._roundtable("alice", keys)
        b = self._roundtable("bob", keys[1:2])
        task = self._finish("roundtable", a)
        self._finish("roundtable", b, "bob")
        self.assertNotIn("alice", json.dumps(task), "接口不带出发起人")
        self.assertEqual(self.used("roundtable"), 2, "3 个版本扣 3 次，失败的退还 1 次")
        for tid, name, n in ((a, "alice", 4), (b, "bob", 2)):
            rows = self.rows("usage_calls", f"request_id = '{tid}'")
            self.assertEqual(len(rows), n)
            self.assertOwned(rows, "roundtable", name)
            for r in rows:
                self.assertAlmostEqual(r["cost_usd"], CLAUDE5)
        self.assertEqual(len(self.rows("usage_requests")), 2)

        # 另一位用户点「生成 Word」，后续费用仍归发起的人，且不另算一次
        self.assertEqual(self.post("/api/cn/roundtable/finalize_one", {
            "task_id": a, "version_key": keys[1]}, "bob").status_code, 200)
        self.wait(f"/api/cn/roundtable/task/{a}", lambda t: t["versions"][keys[1]]["finalize"]["status"] == "done")
        (r,) = self.rows("usage_calls", "step = 'finalize'")
        self.assertEqual((r["username"], r["feature"], r["request_id"], r["cost_usd"]), ("alice", "roundtable", a, 2.0))
        self.assertEqual(len(self.rows("usage_requests")), 2)

    def test_ministry_failure_and_finalize(self):
        body = {"text": SECRET, "outline_title": "题"}
        self.fail_versions = {"truth"}
        t1 = self.post("/api/cn/ministry/generate", body).json()["task_id"]
        self._finish("ministry", t1)
        self.assertEqual((self.used("ministry_pursuit"), len(self.rows("usage_calls"))), (0, 2), "退还次数，费用保留")
        self.fail_versions = set()
        t2 = self.post("/api/cn/ministry/generate", body).json()["task_id"]
        self._finish("ministry", t2)
        self.post("/api/cn/ministry/finalize", {"task_id": t2})
        self.wait(f"/api/cn/ministry/task/{t2}", lambda t: t["versions"]["truth"]["finalize"]["status"] == "done")
        self.assertOwned(self.rows("usage_calls"), "ministry_pursuit")
        self.assertEqual(self.steps()[-1], "finalize")

    def test_owner_is_cleaned_with_the_task(self):
        tid = task_manager.create_task(["truth"], owner="alice")
        self.assertEqual(task_manager.get_owner(tid), "alice")
        task_manager._tasks[tid]["created_at"] = 0
        self.assertIn(tid, task_manager.cleanup_old_tasks())
        self.assertEqual(task_manager.get_owner(tid), "")


# ---------------------------------------------------------------------------
# 隔离
# ---------------------------------------------------------------------------

class IsolationTest(Env):
    def test_no_context_records_nothing(self):
        """aipansearch 直接调用同样的函数：照常工作，什么都不写。"""
        self.world.gemini = [gemini_reply(), gemini_reply("T"), gemini_reply("中文")]

        async def run():
            self.assertTrue((await self.app.state.kg_rag_service.full_query(SECRET, {}, mode="2.0"))["answer"])
            await claude_service.call_sonnet5_high("p", "s")
        asyncio.run(run())
        self.assertEqual(mic_ai.ai_service.translate_outline(SECRET, "题")["title_en"], "T")
        self.assertEqual(mic_ai.ai_service.translate_outline(SECRET, "题")["answer_en"], "English outline")
        with mock.patch.object(mic_ai, "_gemini_system_instruction_en2zh", "x"):
            self.assertEqual(mic_ai.ai_service.translate_outline_en2zh("x")["answer_zh"], "中文")
        self.assertGreater(len(self.claude.calls), 2)
        self.assertEqual(self.rows("usage_calls") + self.rows("usage_requests"), [])

    def test_back_mic_without_back_shared(self):
        """找不到 back_shared 时安全退回：模块能导入，调用不记录。"""
        code = (
            "import sys\n"
            "class Block:\n"
            "    def find_spec(self, name, path=None, target=None):\n"
            "        if name.split('.')[0] == 'back_shared': raise ModuleNotFoundError(name)\n"
            "sys.meta_path.insert(0, Block())\n"
            "import redis.connection\n"  # 连不上就立刻失败，不必等超时
            "def refuse(self, *a, **kw): raise redis.ConnectionError('offline test')\n"
            "redis.connection.AbstractConnection.connect = refuse\n"
            "import usage_hook\n"
            "c = usage_hook.begin_call('claude', 'm', 's'); c.done(None, model='m'); c.fail(); usage_hook.mark_cache_hit()\n"
            "assert c.active is False and 'back_shared' not in sys.modules\n"
            "import ai_search.reranker_service, kg_rag.embedding_adapter\n"
            "print('ok')\n")
        env = {**os.environ, **_FAKE_ENV, "PYTHONIOENCODING": "utf-8"}
        res = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env, capture_output=True, timeout=120)
        self.assertEqual(res.stdout.decode("utf-8", "replace").strip().splitlines()[-1:], ["ok"],
                         res.stderr.decode("utf-8", "replace")[-1500:])

    def test_concurrent_threads_do_not_mix(self):
        self.claude.delay = 0.01

        async def one(name):
            with usage_store.track(name, "burden", f"rid-{name}"):
                await asyncio.gather(*(mic_kg._call_claude("p", "claude-sonnet-4-6") for _ in range(8)))

        async def both():
            await asyncio.gather(one("alice"), one("bob"))
        asyncio.run(both())
        rows = self.rows("usage_calls")
        self.assertEqual(len(rows), 16)
        self.assertTrue(all(r["request_id"] == f"rid-{r['username']}" for r in rows))

    def test_clear_endpoints_and_privacy(self):
        self.ask()
        self.post("/api/kg_rag/query", {"query": SECRET})
        self.world.gemini = [gemini_reply("独特英文暗号")]
        self.post("/api/ai_search/translate_outline", {"chinese_outline": SECRET})
        before = (self.rows("usage_calls"), self.rows("usage_requests"))
        for path in ("stats/clear", "cache/clear"):
            self.assertEqual(self.http.post(f"/api/qa/{path}", headers=base.ADMIN).status_code, 200)
        self.assertEqual((self.rows("usage_calls"), self.rows("usage_requests")), before)
        with contextlib.closing(sqlite3.connect(usage_store.DB_PATH)) as conn:
            dump = "\n".join(conn.iterdump())
        self.assertIn("alice", dump)
        for text in (base.SECRET_Q, base.SECRET_A, SECRET, "暗号", "段原文"):
            self.assertNotIn(text, dump)

    def test_sites_have_their_own_database(self):
        self.assertEqual((usage_site.DB_PATH.parent.name, usage_site.DB_PATH.name), ("back_cn", "cn_usage.db"))
        self.assertNotEqual(usage_site.DB_PATH, qa_site.DB_PATH)
        ignored = subprocess.run(["git", "check-ignore", *(f"back_cn/cn_usage.db{s}" for s in ("", "-wal", "-shm"))],
                                 cwd=ROOT, capture_output=True, text=True).stdout.split()
        self.assertEqual(len(ignored), 3)


# ---------------------------------------------------------------------------
# 价格、费用页、导入
# ---------------------------------------------------------------------------

class PriceAndPageTest(Env):
    def test_models_used_here_are_priced(self):
        now = datetime(2026, 12, 22, tzinfo=UTC)
        for provider, model in [
            ("claude", pricing.MODEL), ("claude", mic_firewall.FIREWALL_MATCH_MODEL),
            ("claude", mic_kg.FULL_QUERY_OPUS_MODEL), ("claude", mic_kg.FULL_QUERY_STEP1_MODEL),
            ("claude", mic_kg.FULL_QUERY_STEP5_MODEL), ("claude", burden_service._MODEL),
            ("gemini", "gemini-3.1-pro-preview"), ("openrouter", mic_embedding.EMBEDDING_KG_MODEL),
            ("jina", mic_rerank.RERANK_MODEL),
        ]:
            self.assertIsNotNone(usage_pricing.find_price(provider, model, now), model)
        p = usage_pricing.find_price("claude", "claude-sonnet-5", now)
        self.assertEqual([p[k] for k in ("input", "output", "cache_write_5m", "cache_read")], [2, 10, 2.5, 0.20])
        long = usage_pricing.find_price("gemini", "gemini-3.1-pro-preview", now)
        self.assertAlmostEqual(usage_pricing.compute_cost(long, {"input": 200_000, "output": 0}), 0.4)
        self.assertAlmostEqual(usage_pricing.compute_cost(long, {"input": 200_001, "output": 1000}),
                               (200_001 * 4 + 1000 * 18) / 1e6)

    def test_roundtable_cost_uses_the_same_table(self):
        self.assertAlmostEqual(pricing.calc_cost_usd({
            "input_tokens": 1000, "output_tokens": 100, "cache_creation_input_tokens": 400,
            "cache_read_input_tokens": 2000}), CLAUDE5)
        self.assertEqual(pricing.calc_cost_usd({"input_tokens": None}), 0)

    def test_page_and_csv(self):
        with usage_store.track("alice", "roundtable", "r"):
            usage_context.begin_call("claude", "claude-sonnet-5", "s").done(NS(input_tokens=1_000_000, output_tokens=0))
        with usage_store.track("走了的人", "outline", "r2"):
            usage_context.begin_call("deepseek", "x", "s").done(NS(prompt_tokens=5, completion_tokens=1))
        url = "/api/qa/usage/monthly"
        for u in (url, url + ".csv"):
            self.assertEqual(self.http.get(u).status_code, 401)
            self.assertEqual(self.http.get(u, headers=self.token()).status_code, 403)
        auth.set_admin("alice", True)
        self.assertEqual(self.http.get(url + "?month=x", headers=self.token()).status_code, 400)
        s = self.http.get(url, headers=self.token()).json()
        self.assertEqual({f["key"]: f["label"] for f in s["features"]}, usage_site.FEATURES)
        self.assertEqual([(u["username"], u["deleted"], u["total_usd"]) for u in s["users"]],
                         [("alice", False, 2.0), ("走了的人", True, 0)])
        self.assertEqual((s["no_price_calls"], s["no_price_models"]), (1, ["deepseek / x"]))
        raw = self.http.get(url + ".csv", headers=self.token()).content
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
        self.assertEqual(len(rows[0]), 3 + 2 * len(usage_site.FEATURES) + 3)
        self.assertIn("小排材料制作费用(美元)", rows[0])
        self.assertEqual(rows[1][rows[0].index("小排材料制作费用(美元)")], "2.000000")

    def test_import_once(self):
        records = [("2026-11-30T23:59:59Z", "a", 0.05), ("2026-12-02T00:00:00Z", "b", 0.07)]
        for ts, rid, usd in records:
            self.world.redis.lpush("cn:monitor:records", json.dumps(
                {"ts": ts, "request_id": rid, "cache_hit": False, "total_cost_usd": usd, "question": SECRET}))
        feedback = Path(self.tmp.name) / "fb.db"
        with contextlib.closing(sqlite3.connect(feedback)) as conn, conn:
            conn.execute("CREATE TABLE feedback(id INTEGER PRIMARY KEY, request_id TEXT, username TEXT)")
            conn.execute("INSERT INTO feedback(request_id, username) VALUES('b', 'bob')")
        content = feedback.read_bytes()
        path = Path(self.tmp.name) / "start.db"
        with mock.patch.object(usage_site, "DB_PATH", path), mock.patch.object(usage_site, "_FEEDBACK_DB", feedback):
            with mock.patch.object(qs, "_MONITOR_KEY", "qa:monitor:records"):
                usage_site.start()  # 没有设置本站的键：不导入，也不标记完成
            self.assertEqual(self.rows("usage_history"), [])
            with mock.patch.object(qs, "_MONITOR_KEY", "cn:monitor:records"):
                usage_site.start()
                usage_site.start()
                with contextlib.closing(sqlite3.connect(path)) as conn, conn:
                    conn.execute("DELETE FROM usage_meta WHERE key = 'history_imported_at'")
                usage_site.start()
            self.assertEqual(usage_store.DB_PATH, path)
            self.assertEqual([(r["request_id"], r["total_cost_usd"], r["username"])
                              for r in sorted(self.rows("usage_history"), key=lambda r: r["ts"])],
                             [("a", 0.05, None), ("b", 0.07, "bob")])
            self.assertEqual(feedback.read_bytes(), content, "只读反馈，不改动")
        with mock.patch.object(usage_site, "_FEEDBACK_DB", Path(self.tmp.name) / "none.db"):
            self.assertEqual(usage_site.feedback_usernames(), {})
        self.assertFalse((Path(self.tmp.name) / "none.db").exists())


# ---------------------------------------------------------------------------
# 每日限额
# ---------------------------------------------------------------------------

class LimitTest(Env):
    def test_unlimited_disabled_and_exhausted(self):
        check = auth.check_and_increment_daily_usage
        for f in NEW_FEATURES:
            self.assertEqual([check("alice", f)["used"] for _ in range(3)], [1, 2, 3], "-1 不限")
            auth.set_user_daily_limit("alice", f, 4)
            self.assertEqual([check("alice", f)["allowed"] for _ in range(2)], [True, False])
            auth.set_user_daily_limit("alice", f, 0)
            self.assertFalse(check("alice", f)["allowed"])
        for path, kw, word in [
            ("/api/qa/tts", {"text": "x"}, "朗读"), ("/api/qa/tts/minimax", {"text": "x"}, "朗读"),
            ("/api/qa/tts/elevenlabs", {"text": "x"}, "朗读"),
            ("/api/qa/translate", {"text": "x", "target_lang": "en"}, "问答英文翻译"),
            ("/api/ai_search/translate_outline", {"chinese_outline": "x"}, "纲目英译"),
        ]:
            res = self.post(path, kw)
            self.assertEqual((res.status_code, res.json()["detail"]), (429, f"您的账号未开通{word}功能，请联系管理员"))
        self.assertEqual(self.rows("usage_requests") + self.rows("usage_calls"), [], "被拒的不算次数")
        self.assertEqual(self.post("/api/qa/translate", {"text": "经纶", "target_lang": "zh_tw"}).status_code, 200)

    def test_new_day_resets(self):
        check = auth.check_and_increment_daily_usage
        for f in NEW_FEATURES:
            auth.set_user_daily_limit("alice", f, 1)
        with mock.patch.object(auth, "_today", lambda: "2026-12-31"):
            self.assertEqual([check("alice", "tts")["allowed"] for _ in range(2)], [True, False])
        with mock.patch.object(auth, "_today", lambda: "2027-01-01"):
            self.assertEqual({v["used"] for v in auth.get_daily_usage("alice").values()}, {0})
            self.assertTrue(check("alice", "qa")["allowed"])
            self.assertTrue(check("alice", "tts")["allowed"])

    def test_concurrent_never_exceeds(self):
        auth.set_user_daily_limit("alice", "tts", 7)
        with ThreadPoolExecutor(12) as pool:
            got = list(pool.map(lambda _: auth.check_and_increment_daily_usage("alice", "tts")["allowed"], range(30)))
        self.assertEqual((sum(got), self.used("tts")), (7, 7))

    def test_usage_stats_and_limits_modal(self):
        self.world.http = [httpx.Response(200, json={"data": {"audio": "00"}})]
        self.post("/api/qa/tts/minimax", {"text": "x"})
        s = self.http.get("/api/cn/auth/usage_stats", headers=base.ADMIN).json()
        self.assertEqual([f["label"] for f in s["features"]][-3:], ["朗读", "问答英文翻译", "纲目英译"])
        self.assertEqual(s["totals"]["tts"], 1)
        for f in NEW_FEATURES:
            self.assertEqual(self.http.post("/api/cn/auth/users/alice/limit", headers=base.ADMIN,
                                            json={"feature": f, "daily_limit": 5}).status_code, 200)
        limits = self.http.get("/api/cn/auth/users/alice/limits", headers=base.ADMIN).json()["limits"]
        self.assertEqual([limits[f] for f in NEW_FEATURES], [5, 5, 5])

    def test_migrate_old_database(self):
        old = [f for f in auth.FEATURES if f not in NEW_FEATURES]
        path = Path(self.tmp.name) / "old.db"
        today = auth._today()
        cols = ", ".join(f"count_{f} INTEGER NOT NULL DEFAULT 0, limit_{f} INTEGER NOT NULL DEFAULT 3" for f in old)
        with contextlib.closing(sqlite3.connect(path)) as conn, conn:
            conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE,"
                         " hashed_password TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (datetime('now')),"
                         f" daily_date TEXT NOT NULL DEFAULT '2000-01-01', {cols}, is_admin INTEGER NOT NULL DEFAULT 0)")
            names = ["username", "hashed_password", "daily_date", "is_admin",
                     *(f"{k}_{f}" for f in old for k in ("count", "limit"))]
            values = ["old", "h", today, 1, *(v for i in range(len(old)) for v in (i + 1, 10 + i))]
            conn.execute(f"INSERT INTO users({', '.join(names)}) VALUES({', '.join('?' * len(values))})", values)
        with mock.patch.object(auth, "DB_PATH", path), contextlib.redirect_stdout(io.StringIO()):
            auth.init_db()
            auth.init_db()
            usage = auth.get_daily_usage("old")
            self.assertEqual([usage[f] for f in old], [{"used": i + 1, "limit": 10 + i} for i in range(len(old))])
            self.assertEqual([usage[f] for f in NEW_FEATURES], [{"used": 0, "limit": -1}] * 3)
            self.assertTrue(auth.get_user("old")["is_admin"])
            auth.create_user("new", "p")
            self.assertEqual([auth.get_daily_usage("new")[f]["limit"] for f in NEW_FEATURES], [-1] * 3)
            self.assertEqual({f: auth.get_daily_usage("new")[f]["limit"] for f in old},
                             {f: auth._default_limits()[f] for f in old})


if __name__ == "__main__":
    unittest.main()
