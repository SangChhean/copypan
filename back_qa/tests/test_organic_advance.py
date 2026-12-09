# -*- coding: utf-8 -*-
"""「生机关联的进展」识别模块离线单元测试。

用假的 call_llm，不发任何网络请求、不调用真实 LLM。
运行（任选其一）：
    python -m unittest back_qa.tests.test_organic_advance -v
    python -m pytest back_qa/tests/test_organic_advance.py -v
"""
from __future__ import annotations

import asyncio
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from back_qa.qa import organic_advance as oa  # noqa: E402
from back_qa.qa.qa_service import STEP3_MODEL  # noqa: E402
from back_qa.qa.translation_service import to_simplified, to_traditional  # noqa: E402

BIBLE_TITLES = ["圣经—神的话", "圣经的结晶意义"]


def _titles(pre: dict) -> list[str]:
    return [c["title"] for c in pre["candidates"]]


class FakeLLM:
    """记录调用参数；返回预设文本，或抛出预设异常。"""

    def __init__(self, reply: str | None = None, exc: Exception | None = None, delay: float = 0):
        self.reply = reply
        self.exc = exc
        self.delay = delay
        self.calls: list[tuple] = []

    async def __call__(self, prompt, model, temperature, max_tokens):
        self.calls.append((prompt, model, temperature, max_tokens))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.exc is not None:
            raise self.exc
        return self.reply, {"fake_usage": True}


def _reply(is_prog: bool, titles: list[str], remaining: str = "") -> str:
    return json.dumps(
        {"is_progression": is_prog, "titles": titles, "remaining_question": remaining},
        ensure_ascii=False,
    )


class DataLoadingTest(unittest.TestCase):
    def test_counts(self):
        self.assertEqual(len(oa.ENTRIES), 88)
        self.assertEqual(len({e["title"] for e in oa.ENTRIES}), 83)
        self.assertEqual(len({e["name"] for e in oa.ENTRIES}), 87)
        self.assertEqual(len(oa.ALL_TITLES), 83)

    def test_bible_two_articles(self):
        self.assertEqual(oa.NAME_TITLES["圣经"], BIBLE_TITLES)

    def test_data_path_independent_of_cwd(self):
        self.assertTrue(oa.DATA_PATH.is_absolute())
        self.assertEqual(oa.DATA_PATH, ROOT / "back_qa" / "qa_data" / "organic_advance.json")


class ToSimplifiedTest(unittest.TestCase):
    def test_t2s(self):
        self.assertEqual(to_simplified("聖經在職事中的進展"), "圣经在职事中的进展")

    def test_empty(self):
        self.assertEqual(to_simplified(""), "")
        self.assertEqual(to_simplified(None), "")


class PrefilterTest(unittest.TestCase):
    def test_economy(self):
        pre = oa.prefilter("神的经纶在职事信息中如何发展？")
        self.assertEqual(pre["lang"], "zh")
        self.assertFalse(pre["traditional"])
        self.assertIn("神的经纶", _titles(pre))

    def test_economy_excludes_xin_in_xinxi(self):
        pre = oa.prefilter("神的经纶在职事信息中如何发展？")
        self.assertEqual(_titles(pre), ["神的经纶"])

    def test_yue_excluded_in_john(self):
        pre = oa.prefilter("约翰福音的进展")
        self.assertTrue(pre is None or "约" not in _titles(pre))

    def test_xin_alone_hits(self):
        pre = oa.prefilter("信的进展")
        self.assertEqual(_titles(pre), ["信"])

    def test_yue_alone_hits(self):
        pre = oa.prefilter("约在职事中的发展")
        self.assertEqual(_titles(pre), ["约"])

    def test_excluded_and_standalone_same_char(self):
        # 同一个字一处在排除词内、一处独立出现：独立那处仍命中
        pre = oa.prefilter("约翰所说的约在职事中的发展")
        self.assertIn("约", _titles(pre))

    def test_longest_match_person_of_christ(self):
        pre = oa.prefilter("基督的身位在职事中的进展")
        self.assertEqual(_titles(pre), ["基督的身位与工作"])
        self.assertNotIn("基督", _titles(pre))

    def test_traditional_bible(self):
        pre = oa.prefilter("聖經在職事中的進展")
        self.assertEqual(pre["lang"], "zh")
        self.assertTrue(pre["traditional"])
        self.assertEqual(_titles(pre), BIBLE_TITLES)

    def test_two_names_one_article(self):
        pre = oa.prefilter("帐幕和圣殿的进展")
        self.assertEqual(_titles(pre), ["帐幕与殿"])
        self.assertEqual(pre["candidates"][0]["names"], ["帐幕", "圣殿"])

    def test_order_of_appearance(self):
        pre = oa.prefilter("神的分赐和神的经纶在职事中的进展")
        t = _titles(pre)
        self.assertLess(t.index("神的分赐"), t.index("神的经纶"))

    def test_no_hit(self):
        self.assertIsNone(oa.prefilter("今天天气如何"))

    def test_english(self):
        pre = oa.prefilter("How did God's economy develop in the ministry?")
        self.assertEqual(pre["lang"], "en")
        self.assertEqual(len(pre["candidates"]), 83)
        self.assertEqual(len(set(_titles(pre))), 83)


class JudgeTest(unittest.TestCase):
    def setUp(self):
        self.q = "神的经纶在职事中如何发展？"
        self.pre = oa.prefilter(self.q)

    def _run(self, llm, q=None, pre=None):
        return asyncio.run(oa.judge(q or self.q, pre or self.pre, llm))

    def test_normal(self):
        llm = FakeLLM(_reply(True, ["神的经纶"]))
        res = self._run(llm)
        self.assertEqual(res["titles"], ["神的经纶"])
        self.assertEqual(res["remaining"], "")
        self.assertFalse(res["truncated"])
        self.assertEqual(res["usage"], {"fake_usage": True})
        self.assertEqual(res["lang"], "zh")
        self.assertFalse(res["traditional"])
        # 调用参数：Haiku 常量、temperature 0；prompt 含问题与候选
        prompt, model, temperature, _ = llm.calls[0]
        self.assertEqual(model, STEP3_MODEL)
        self.assertEqual(temperature, 0)
        self.assertIn(self.q, prompt)
        self.assertIn("- 神的经纶（神的经纶）", prompt)

    def test_mixed_remaining(self):
        q = "神的经纶在职事中如何发展？它和神的分赐有什么关系？"
        llm = FakeLLM(_reply(True, ["神的经纶"], "神的经纶和神的分赐有什么关系？"))
        res = self._run(llm, q, oa.prefilter(q))
        self.assertEqual(res["titles"], ["神的经纶"])
        self.assertEqual(res["remaining"], "神的经纶和神的分赐有什么关系？")

    def test_traditional_flag_passthrough(self):
        q = "聖經在職事中的進展"
        llm = FakeLLM(_reply(True, BIBLE_TITLES))
        res = self._run(llm, q, oa.prefilter(q))
        self.assertTrue(res["traditional"])
        self.assertEqual(res["titles"], BIBLE_TITLES)

    def test_not_progression(self):
        self.assertIsNone(self._run(FakeLLM(_reply(False, []))))
        # is_progression=false 但给了 titles，仍视为否
        self.assertIsNone(self._run(FakeLLM(_reply(False, ["神的经纶"]))))

    def test_out_of_candidate_titles_dropped(self):
        res = self._run(FakeLLM(_reply(True, ["不存在的文章", "神的经纶", "神的经纶"])))
        self.assertEqual(res["titles"], ["神的经纶"])
        # 全部在候选外 → None
        self.assertIsNone(self._run(FakeLLM(_reply(True, ["圣殿以外的东西"]))))

    def test_truncated_over_three(self):
        q = "神的经纶、神的分赐、神的行政、神人调和在职事中的进展"
        pre = oa.prefilter(q)
        titles = ["神的经纶", "神的分赐", "神的行政", "神人调和"]
        res = self._run(FakeLLM(_reply(True, titles)), q, pre)
        self.assertEqual(res["titles"], titles[:3])
        self.assertTrue(res["truncated"])

    def test_non_json(self):
        self.assertIsNone(self._run(FakeLLM("我认为这是在问进展。")))

    def test_json_in_code_fence(self):
        res = self._run(FakeLLM("```json\n" + _reply(True, ["神的经纶"]) + "\n```"))
        self.assertEqual(res["titles"], ["神的经纶"])

    def test_exception(self):
        self.assertIsNone(self._run(FakeLLM(exc=RuntimeError("boom"))))

    def test_timeout(self):
        old = oa.JUDGE_TIMEOUT_S
        oa.JUDGE_TIMEOUT_S = 0.05
        try:
            self.assertIsNone(self._run(FakeLLM(_reply(True, ["神的经纶"]), delay=1)))
        finally:
            oa.JUDGE_TIMEOUT_S = old

    def test_empty_candidates(self):
        llm = FakeLLM(_reply(True, ["神的经纶"]))
        self.assertIsNone(self._run(llm, pre={"lang": "zh", "candidates": []}))
        self.assertEqual(llm.calls, [])


class FormatArticlesTest(unittest.TestCase):
    def test_single(self):
        text = oa.format_articles(["神的经纶"])
        self.assertTrue(text.startswith("### 【生机关联的进展】神的经纶\n\n"))
        content_lines = [ln.rstrip() for ln in oa.TITLE_CONTENT["神的经纶"].splitlines() if ln.strip()]
        body = text.split("\n\n", 1)[1]
        self.assertEqual(body.split("\n\n"), content_lines)
        # 不存在单换行分隔的段落
        self.assertNotRegex(text, r"[^\n]\n[^\n]")
        self.assertNotIn("---", text)

    def test_multiple(self):
        text = oa.format_articles(BIBLE_TITLES)
        parts = text.split("\n\n---\n\n")
        self.assertEqual(len(parts), 2)
        self.assertTrue(parts[0].startswith("### 【生机关联的进展】圣经—神的话"))
        self.assertTrue(parts[1].startswith("### 【生机关联的进展】圣经的结晶意义"))

    def test_traditional(self):
        simp = oa.format_articles(["神的经纶"])
        trad = oa.format_articles(["神的经纶"], traditional=True)
        self.assertEqual(trad, to_traditional(simp))
        self.assertIn("經綸", trad)
        self.assertNotIn("经纶", trad)

    def test_truncated_note(self):
        text = oa.format_articles(["神的经纶"], truncated=True)
        self.assertTrue(text.endswith("\n\n" + oa.TRUNCATED_NOTE))
        trad = oa.format_articles(["神的经纶"], traditional=True, truncated=True)
        self.assertTrue(trad.endswith(to_traditional(oa.TRUNCATED_NOTE)))
        self.assertNotIn(oa.TRUNCATED_NOTE, trad)

    def test_unknown_title_skipped(self):
        self.assertEqual(oa.format_articles(["不存在"]), "")


if __name__ == "__main__":
    unittest.main()
