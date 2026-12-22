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
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from back_qa.qa import organic_advance as oa  # noqa: E402
from back_qa.qa.qa_service import STEP3_MODEL  # noqa: E402
from back_qa.qa.translation_service import to_simplified, to_traditional  # noqa: E402

BIBLE_TITLES = ["圣经—神的话", "圣经的结晶意义"]


def _titles(pre: dict) -> list[str]:
    return [c["title"] for c in pre["candidates"]]


def _defaults(pre: dict) -> list[str]:
    """各组默认文章（按组的先后）。"""
    return [t for g in pre["groups"] for t in g["default"]]


def _group(pre: dict, term: str) -> dict:
    for g in pre["groups"]:
        if g["term"] == term:
            return g
    raise AssertionError(f"没有词条组「{term}」：{[g['term'] for g in pre['groups']]}")


class FakeLLM:
    """记录调用参数；返回预设文本，或抛出预设异常。"""

    def __init__(self, reply: str | None = None, exc: Exception | None = None, delay: float = 0):
        self.reply = reply
        self.exc = exc
        self.delay = delay
        self.calls: list[tuple] = []

    async def __call__(self, prompt, model, temperature, max_tokens, extra_kwargs=None):
        self.calls.append((prompt, model, temperature, max_tokens))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.exc is not None:
            raise self.exc
        return self.reply, {"fake_usage": True}


def _reply(is_prog: bool, titles: list[str], remaining: str = "", evidence: str = "如何发展",
           subject: str | None = "职事中的看见") -> str:
    return json.dumps(
        {
            "progression_subject": subject, "is_progression": is_prog, "titles": titles,
            "progression_evidence": evidence, "remaining_question": remaining,
        },
        ensure_ascii=False,
    )


class DataLoadingTest(unittest.TestCase):
    def test_counts(self):
        self.assertEqual(len(oa.ENTRIES), 146)
        self.assertEqual(len({e["title"] for e in oa.ENTRIES}), 83)
        self.assertEqual(len({e["name"] for e in oa.ENTRIES}), 146)
        self.assertEqual(len(oa.ALL_TITLES), 83)

    def test_each_name_one_title(self):
        for name, titles in oa.NAME_TITLES.items():
            self.assertEqual(len(titles), 1, name)

    def test_bible_one_article(self):
        self.assertEqual(oa.NAME_TITLES["圣经"], ["圣经—神的话"])
        self.assertEqual(oa.TITLE_NAMES["圣经的结晶意义"], ["结晶意义", "圣经的结晶"])

    def test_normalized_names_no_collision(self):
        # 写法统一后，不同 title 的词条不撞车：任一 normalized name 只对应 1 个 title
        for norm, titles in oa.NORM_NAME_TITLES.items():
            self.assertEqual(len(titles), 1, f"{norm} → {titles}")
        self.assertEqual(sum(len(v) for v in oa.NORM_NAME_TITLES.values()), len(oa.NORM_NAME_TITLES))

    def test_data_path_independent_of_cwd(self):
        self.assertTrue(oa.DATA_PATH.is_absolute())
        self.assertEqual(oa.DATA_PATH, ROOT / "back_qa" / "qa_data" / "organic_advance.json")


class ToSimplifiedTest(unittest.TestCase):
    def test_t2s(self):
        self.assertEqual(to_simplified("聖經在職事中的進展"), "圣经在职事中的进展")

    def test_empty(self):
        self.assertEqual(to_simplified(""), "")
        self.assertEqual(to_simplified(None), "")


class NormalizeTest(unittest.TestCase):
    def test_rules(self):
        self.assertEqual(oa._normalize("基督的身体"), "基督身体")
        self.assertEqual(oa._normalize("基督之身体"), "基督身体")
        self.assertEqual(oa._normalize("《神之经纶》"), "神经纶")
        self.assertEqual(oa._normalize("「神人调和」"), "神人调和")
        self.assertEqual(oa._normalize("神 的\u3000经纶"), "神经纶")
        self.assertEqual(oa._normalize("圣经—神的话"), "圣经神话")
        self.assertEqual(oa._normalize("藉着祂，惟独"), "借着他，唯独")
        self.assertEqual(oa._normalize("聖經的結晶意義"), "圣经结晶意义")
        # 句读标点保留
        self.assertEqual(oa._normalize("生命？经纶！"), "生命？经纶！")


class PrefilterTest(unittest.TestCase):
    def test_economy(self):
        pre = oa.prefilter("神的经纶在职事信息中如何发展？")
        self.assertEqual(pre["lang"], "zh")
        self.assertFalse(pre["traditional"])
        self.assertIn("神的经纶", _titles(pre))

    def test_economy_excludes_xin_in_xinxi(self):
        pre = oa.prefilter("神的经纶在职事信息中如何发展？")
        self.assertEqual(_defaults(pre)[0], "神的经纶")
        self.assertNotIn("信", _titles(pre))

    def test_yue_excluded_in_john(self):
        pre = oa.prefilter("约翰福音的进展")
        self.assertTrue(pre is None or "约" not in _titles(pre))

    def test_xin_alone_hits(self):
        pre = oa.prefilter("信的进展")
        self.assertEqual(_titles(pre), ["信"])

    def test_yue_alone_hits(self):
        pre = oa.prefilter("约在职事中的发展")
        self.assertEqual(pre["groups"][0], {"term": "约", "default": ["约"], "related": []})

    def test_single_char_exclude_still_works(self):
        self.assertIsNone(oa.prefilter("信息的进展"))
        self.assertIsNone(oa.prefilter("约翰的进展"))
        pre = oa.prefilter("神的经纶在职事信息中如何发展？")
        self.assertNotIn("信", [g["term"] for g in pre["groups"]])

    def test_excluded_and_standalone_same_char(self):
        # 同一个字一处在排除词内、一处独立出现：独立那处仍命中
        pre = oa.prefilter("约翰所说的约在职事中的发展")
        self.assertIn("约", _titles(pre))

    def test_longest_match_person_of_christ(self):
        pre = oa.prefilter("基督的身位在职事中的进展")
        self.assertEqual(pre["groups"][0]["default"], ["基督的身位与工作"])
        self.assertNotIn("基督", _titles(pre))

    def test_traditional_bible(self):
        pre = oa.prefilter("聖經在職事中的進展")
        self.assertEqual(pre["lang"], "zh")
        self.assertTrue(pre["traditional"])
        g = pre["groups"][0]
        self.assertEqual(g["term"], "圣经")
        self.assertEqual(g["default"], ["圣经—神的话"])
        self.assertIn("圣经的结晶意义", g["related"])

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
        self.assertNotIn("groups", pre)

    def test_candidates_union_of_groups(self):
        pre = oa.prefilter("生命和神的经纶在职事中的进展")
        union: list[str] = []
        for g in pre["groups"]:
            for t in g["default"] + g["related"]:
                if t not in union:
                    union.append(t)
        self.assertEqual(_titles(pre), union)
        self.assertEqual([g["term"] for g in pre["groups"]][:2], ["生命", "神的经纶"])

    def test_ling_alone_no_hit(self):
        # 不加单字「灵」
        self.assertIsNone(oa.prefilter("灵的进展"))


class PrefilterTermExcludeTest(unittest.TestCase):
    """「在职事中」「职事信息中」不算命中「职事」；问职事本身照样命中。"""

    def test_in_ministry_not_hit(self):
        for q in ("神的经纶在职事中如何发展？", "神的经纶在职事信息中如何发展？"):
            with self.subTest(q=q):
                pre = oa.prefilter(q)
                self.assertEqual([g["term"] for g in pre["groups"]], ["神的经纶"])
                self.assertNotIn("新约的职事", _titles(pre))

    def test_ministry_itself_hits(self):
        for q in ("职事的进展", "新约职事的进展"):
            with self.subTest(q=q):
                pre = oa.prefilter(q)
                self.assertIsNotNone(pre)
                self.assertEqual(pre["groups"][0]["default"], ["新约的职事"])

    def test_exclude_words_normalized(self):
        self.assertIn("职事", oa._TERM_EXCLUDE_NORM)
        self.assertIn("信", oa._TERM_EXCLUDE_NORM)
        self.assertIn("约", oa._TERM_EXCLUDE_NORM)


class PrefilterRecoveryTest(unittest.TestCase):
    """「在主恢复中」只是说范围，不算命中「主的恢复」；问主的恢复本身照样命中。"""

    def test_in_recovery_not_hit(self):
        for q in ("神的经纶在主恢复中的进展", "神的经纶在主的恢复中如何发展？", "神的经纶在恢复中的进展"):
            with self.subTest(q=q):
                pre = oa.prefilter(q)
                self.assertEqual([g["term"] for g in pre["groups"]], ["神的经纶"])

    def test_recovery_itself_hits(self):
        for q in ("主恢复的进展", "主的恢复的进展", "恢复的进展"):
            with self.subTest(q=q):
                pre = oa.prefilter(q)
                self.assertIsNotNone(pre)
                self.assertEqual(pre["groups"][0]["default"], ["主的恢复"])

    def test_way_of_recovery_longer_term(self):
        pre = oa.prefilter("主恢复的道路的进展")
        self.assertEqual(pre["groups"][0]["default"], ["主恢复的道路"])
        self.assertEqual(len(pre["groups"]), 1)


class PrefilterNewTermsTest(unittest.TestCase):
    def test_new_terms(self):
        for q, title in (
            ("时代的异象的进展", "时代的职事"),
            ("信心的进展", "信"),
            ("信仰在职事中的进展", "信"),
        ):
            with self.subTest(q=q):
                pre = oa.prefilter(q)
                self.assertIsNotNone(pre)
                self.assertEqual([g["default"] for g in pre["groups"]], [[title]])

    def test_xin_exclusions_unchanged(self):
        for q in ("信息的进展", "相信的进展", "信徒的进展"):
            with self.subTest(q=q):
                pre = oa.prefilter(q)
                self.assertTrue(pre is None or "信" not in _titles(pre), pre)


class PrefilterNormalizeTest(unittest.TestCase):
    """写法统一：问题里的写法与词条不同，仍命中默认文章。"""

    CASES = [
        ("神命定之路的进展", "神命定的路"),
        ("基督身体的进展", "基督生机的身体"),
        ("《神之经纶》的进展", "神的经纶"),
        ("「神人调和」的脉络", "神人调和"),
        ("神 的 经纶 的进展", "神的经纶"),
        ("聖經的結晶意義的進展", "圣经的结晶意义"),
        ("传福音的进展", "传扬福音"),
        ("经纶的进展", "神的经纶"),
        ("神人的生活的进展", "团体神人生活"),
    ]

    def test_cases(self):
        for q, title in self.CASES:
            with self.subTest(q=q):
                pre = oa.prefilter(q)
                self.assertIsNotNone(pre)
                self.assertEqual(pre["groups"][0]["default"], [title])

    def test_eternal_economy(self):
        pre = oa.prefilter("神永远的经纶的进展")
        self.assertIn("神的经纶", _titles(pre))
        self.assertEqual(pre["groups"][0]["default"], ["神的经纶"])

    def test_traditional_crystal_one_group(self):
        # 同长度词条从左到右占位：「圣经的结晶」先于「结晶意义」，只成一组
        pre = oa.prefilter("聖經的結晶意義的進展")
        self.assertTrue(pre["traditional"])
        self.assertEqual(len(pre["groups"]), 1)
        self.assertEqual(pre["groups"][0]["term"], "圣经的结晶")


class PrefilterGroupsTest(unittest.TestCase):
    def test_life_default_and_four_related(self):
        g = _group(oa.prefilter("生命在职事中的进展"), "生命")
        self.assertEqual(g["default"], ["生命的认识"])
        self.assertEqual(len(g["related"]), 4)
        self.assertNotIn("生命的认识", g["related"])

    def test_body_seven_related(self):
        g = _group(oa.prefilter("身体的进展"), "身体")
        self.assertEqual(g["default"], ["基督生机的身体"])
        self.assertEqual(len(g["related"]), oa.MAX_RELATED)
        self.assertEqual(len(g["related"]), 7)

    def test_christ_too_broad_no_related(self):
        g = _group(oa.prefilter("基督的进展"), "基督")
        self.assertEqual(g["default"], ["基督"])
        self.assertEqual(g["related"], [])
        # 不加限制时相关文章超过 MAX_RELATED
        norm = oa._normalize("基督")
        raw = [t for t in oa.ALL_TITLES if t != "基督" and any(norm in k for k in oa._TITLE_NORM_KEYS[t])]
        self.assertGreater(len(raw), oa.MAX_RELATED)

    def test_single_char_no_related(self):
        for q, term in (("信的进展", "信"), ("约在职事中的发展", "约")):
            with self.subTest(q=q):
                self.assertEqual(_group(oa.prefilter(q), term)["related"], [])

    def test_groups_in_order_of_appearance(self):
        pre = oa.prefilter("神的分赐和神的经纶在职事中的进展")
        terms = [g["term"] for g in pre["groups"]]
        self.assertLess(terms.index("神的分赐"), terms.index("神的经纶"))


class FormatCandidatesTest(unittest.TestCase):
    def test_grouped(self):
        pre = oa.prefilter("生命和神的经纶在职事中的进展")
        self.assertEqual([g["term"] for g in pre["groups"]], ["生命", "神的经纶"])
        text = oa._format_candidates(pre["candidates"], pre["groups"])
        g = _group(pre, "生命")
        expected = "\n".join(
            ["词条「生命」：", "- 生命的认识（默认）"] + [f"- {t}" for t in g["related"]]
            + ["", "词条「神的经纶」：", "- 神的经纶（默认）"]
        )
        self.assertEqual(text, expected)
        self.assertEqual(text.count("（默认）"), len(pre["groups"]))

    def test_english_flat(self):
        pre = oa.prefilter("How did God's economy develop in the ministry?")
        text = oa._format_candidates(pre["candidates"], pre.get("groups"))
        self.assertNotIn("词条「", text)
        self.assertNotIn("（默认）", text)
        self.assertIn("- 神的经纶（", text)
        self.assertEqual(len(text.splitlines()), 83)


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
        self.assertEqual(res["evidence"], "如何发展")
        self.assertEqual(res["usage"], {"fake_usage": True})
        self.assertEqual(res["lang"], "zh")
        self.assertFalse(res["traditional"])
        # 调用参数：Haiku 常量、temperature 0；prompt 含问题与候选
        prompt, model, temperature, _ = llm.calls[0]
        self.assertEqual(model, STEP3_MODEL)
        self.assertEqual(temperature, 0)
        self.assertIn(self.q, prompt)
        self.assertIn("词条「神的经纶」：\n- 神的经纶（默认）", prompt)

    def test_mixed_remaining(self):
        q = "神的经纶在职事中如何发展？它和神的分赐有什么关系？"
        llm = FakeLLM(_reply(True, ["神的经纶"], "神的经纶和神的分赐有什么关系？"))
        res = self._run(llm, q, oa.prefilter(q))
        self.assertEqual(res["titles"], ["神的经纶"])
        self.assertEqual(res["remaining"], "神的经纶和神的分赐有什么关系？")

    def test_traditional_flag_passthrough(self):
        q = "聖經在職事中的進展"
        llm = FakeLLM(_reply(True, ["圣经—神的话"], evidence="的進展"))
        res = self._run(llm, q, oa.prefilter(q))
        self.assertTrue(res["traditional"])
        self.assertEqual(res["titles"], ["圣经—神的话"])

    def test_not_progression(self):
        self.assertIsNone(self._run(FakeLLM(_reply(False, []))))
        # is_progression=false 但给了 titles，仍视为否
        self.assertIsNone(self._run(FakeLLM(_reply(False, ["神的经纶"]))))

    def test_out_of_candidate_titles_dropped(self):
        res = self._run(FakeLLM(_reply(True, ["不存在的文章", "神的经纶", "神的经纶"])))
        self.assertEqual(res["titles"], ["神的经纶"])

    def test_all_outside_candidates_use_default(self):
        with self.assertLogs("qa", level="INFO") as logs:
            res = self._run(FakeLLM(_reply(True, ["圣殿以外的东西"])))
        self.assertEqual(res["titles"], ["神的经纶"])
        self.assertTrue(any("改用默认篇" in line for line in logs.output))
        # 没有选篇、或有两个词条组：照旧不输出
        self.assertIsNone(self._run(FakeLLM(_reply(True, []))))
        q = "神的经纶和神的分赐在职事中各有什么进展？"
        self.assertIsNone(self._run(FakeLLM(_reply(True, ["别的"], evidence="各有什么进展")), q, oa.prefilter(q)))
        # 英文没有词条组
        q = "How did God's economy develop in the ministry?"
        self.assertIsNone(self._run(FakeLLM(_reply(True, ["别的"], evidence="develop")), q, oa.prefilter(q)))

    def test_thinking_switch(self):
        seen = {}

        async def llm(prompt, model, temperature, max_tokens, **kw):
            seen.update(kw, max_tokens=max_tokens)
            return _reply(True, ["神的经纶"]), None
        for on, tokens in ((False, oa.JUDGE_MAX_TOKENS), (True, oa.JUDGE_THINKING_MAX_TOKENS)):
            seen.clear()
            with mock.patch.object(oa, "JUDGE_THINKING", on):
                self.assertIsNotNone(self._run(llm))
            self.assertEqual((seen["max_tokens"], "extra_kwargs" in seen), (tokens, on))

    def test_truncated_over_three(self):
        q = "神的经纶、神的分赐、神的行政、神人调和在职事中的进展"
        pre = oa.prefilter(q)
        titles = ["神的经纶", "神的分赐", "神的行政", "神人调和"]
        res = self._run(FakeLLM(_reply(True, titles, evidence="的进展")), q, pre)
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


class PrefilterTermOnlyTest(unittest.TestCase):
    """只输入词条、没有问什么 → prefilter 直接返回 None，不调用 Haiku。"""

    def test_term_only(self):
        for q in ("得胜者", "得胜者？", "「神的经纶」", "生命", "基督的身体", "聖經", "神的经纶、神的分赐",
                  "得胜者?!", " 神的经纶 。"):
            with self.subTest(q=q):
                self.assertIsNone(oa.prefilter(q))

    def test_term_with_question_still_hits(self):
        for q in ("得胜者的进展", "什么是得胜者？", "神的经纶、神的分赐的进展"):
            with self.subTest(q=q):
                self.assertIsNotNone(oa.prefilter(q))


class EvidenceTest(unittest.TestCase):
    """Haiku 回 true 时，摘出的证据须通过程序核查。"""

    def _judge(self, q, titles, evidence):
        pre = oa.prefilter(q)
        self.assertIsNotNone(pre, q)
        return asyncio.run(oa.judge(q, pre, FakeLLM(_reply(True, titles, evidence=evidence))))

    def test_invalid(self):
        for q, title, ev in (
            ("如何作得胜者？", "得胜者", "如何作"),
            ("如何做得胜者？", "得胜者", "如何做"),
            ("职事信息里哪里说到神的经纶？", "神的经纶", "哪里说到"),
            ("倪文集和李文集中如何讲基督的身体？", "基督生机的身体", "倪文集和李文集中如何讲"),
            ("得胜者的进展", "得胜者", "得胜者"),
            ("李弟兄晚年怎样讲得胜者？", "得胜者", "晚年怎样讲"),
            ("李弟兄1984年讲了什么得胜者的信息？", "得胜者", "1984年讲了什么"),
            ("得胜者是什么意思？", "得胜者", "是什么意思"),
            ("神的经纶有什么重要性？", "神的经纶", "有什么重要性"),
            ("哪本书讲到基督的身体？", "基督生机的身体", "哪本书讲到"),
            ("神的经纶在职事中如何发展？", "神的经纶", ""),
            ("神的经纶在职事中如何发展？", "神的经纶", "？"),
            ("神的经纶在职事中如何发展？", "神的经纶", None),
            ("神的经纶在职事中如何发展？", "神的经纶", "前后有什么不同"),
        ):
            with self.subTest(q=q, ev=ev):
                with self.assertLogs("qa", level="INFO") as logs:
                    self.assertIsNone(self._judge(q, [title], ev))
                self.assertTrue(any("证据无效：" in line for line in logs.output))

    def test_missing_field(self):
        q = "神的经纶在职事中如何发展？"
        llm = FakeLLM(json.dumps(
            {"progression_subject": "职事中的看见", "is_progression": True, "titles": ["神的经纶"]}, ensure_ascii=False
        ))
        self.assertIsNone(asyncio.run(oa.judge(q, oa.prefilter(q), llm)))

    def test_valid(self):
        for q, title, ev in (
            ("神的经纶在职事中如何发展？", "神的经纶", "在职事中如何发展"),
            ("神的经纶前后有什么不同？", "神的经纶", "前后有什么不同"),
            ("对得胜者，李弟兄晚年比早期加深了什么？", "得胜者", "李弟兄晚年比早期加深了什么"),
            ("倪文集和李文集对基督的身体的讲法有什么不同？", "基督生机的身体", "讲法有什么不同"),
            # 繁体问题配简体证据
            ("聖經在職事中的進展", "圣经—神的话", "在职事中的进展"),
            # 英文：大小写、空白不同
            ("How did God's economy  develop in the ministry?", "神的经纶", "Develop in the Ministry"),
        ):
            with self.subTest(q=q, ev=ev):
                res = self._judge(q, [title], ev)
                self.assertIsNotNone(res)
                self.assertEqual(res["titles"], [title])
                self.assertEqual(res["evidence"], ev)

    def test_english_evidence_not_in_question(self):
        self.assertIsNone(self._judge("What is God's economy?", ["神的经纶"], "develop in the ministry"))


    def test_english_scope_only_invalid(self):
        q = "How did the truth of God's economy develop in the ministry of Brother Lee's?"
        for ev in ("in the ministry", "The Ministry", "the truth of", "of Brother Lee's"):
            with self.subTest(ev=ev):
                self.assertEqual(oa.check_evidence(q, ev, "en"), "证据没有问进展的意思")
                self.assertIsNone(self._judge(q, ["神的经纶"], ev))
        self.assertIsNotNone(self._judge(q, ["神的经纶"], "develop in the ministry"))

    def test_english_non_progression_invalid(self):
        for q, ev in (
            ("What is God's economy?", "What is"),
            ("How can I be an overcomer?", "How can I be"),
            ("Where does Witness Lee talk about the Body of Christ?", "Where does Witness Lee talk about"),
        ):
            with self.subTest(ev=ev):
                self.assertEqual(oa.check_evidence(q, ev, "en"), "证据没有问进展的意思")

    def test_english_progression_valid(self):
        q = "How did Brother Lee's understanding of the overcomers deepen from his early to late ministry?"
        self.assertEqual(oa.check_evidence(q, "deepen from his early to late ministry", "en"), "")
        q = "How did God's economy develop in the ministry?"
        self.assertEqual(oa.check_evidence(q, "develop in the ministry", "en"), "")

    def test_english_word_order_relaxed(self):
        q = "How did the truth of God's economy develop in the ministry?"
        for ev, want in (
            ("in the ministry develop", ""),
            ("Develop, in the ministry.", ""),
            ("in the ministry", "证据没有问进展的意思"),
            ("deepen in the ministry", "证据不在问题里"),
            ("developed in the ministry", "证据不在问题里"),
            ("?", "没有证据"),
        ):
            with self.subTest(ev=ev):
                self.assertEqual(oa.check_evidence(q, ev, "en"), want)
        self.assertIsNotNone(self._judge(q, ["神的经纶"], "in the ministry develop"))

    def test_chinese_still_contiguous(self):
        # 中文可以漏字，但不放宽词序
        self.assertEqual(
            oa.check_evidence("神的经纶在职事中如何发展？", "如何发展在职事中"), "证据不在问题里"
        )

    def test_english_whole_word_only(self):
        # 「a」「in」「on」等只按整词去掉，不拆开别的词
        self.assertEqual(oa.check_evidence("What gains and changes?", "gains", "en"), "")


class EvidenceLeadingTest(unittest.TestCase):
    """Haiku 在证据开头多加一个虚词（如「在」）时仍算在问题里；其他多出来的字不放宽。"""

    def test_leading_particle(self):
        q = "职事中关于神的建造的看见是怎样逐步发展的？"
        ev = "在职事中关于神的建造的看见是怎样逐步发展的"
        self.assertEqual(oa.check_evidence(q, ev), "")
        res = asyncio.run(oa.judge(q, oa.prefilter(q), FakeLLM(_reply(True, ["神的建造"], evidence=ev))))
        self.assertEqual(res["titles"], ["神的建造"])

    def test_others_not_relaxed(self):
        q = "职事中关于神的建造的看见是怎样逐步发展的？"
        for ev in ("李弟兄看见是怎样逐步发展的", "在看见有什么不同", "是怎样逐步发展的呢"):
            with self.subTest(ev=ev):
                self.assertEqual(oa.check_evidence(q, ev), "证据不在问题里")
        self.assertEqual(oa.check_evidence(q, "在"), "证据不在问题里")
        # 去掉虚词后仍要有问进展的意思
        self.assertEqual(oa.check_evidence(q, "在职事中"), "证据没有问进展的意思")


class EvidenceLooseTest(unittest.TestCase):
    """中文证据漏了中间的字，或把「怎样、怎么、如何」互换，仍算在问题里。"""

    def test_missing_chars(self):
        for q, ev in (
            ("神的分赐在职事信息中如何推进？", "在职事中如何推进"),
            ("职事中关于神的国的看见是怎样逐步加深的？", "职事中的看见如何逐步加深？"),
            ("神的分賜在職事信息中怎麼推進？", "在职事中怎样推进"),
        ):
            with self.subTest(ev=ev):
                self.assertEqual(oa.check_evidence(q, ev), "")

    def test_other_checks_kept(self):
        q = "神的分赐在职事信息的历史中如何推进的呢？"
        for ev, want in (
            ("在历史如何推进", "证据含「历史」"),
            ("在职事中", "证据没有问进展的意思"),
            ("在职事中进", "证据没有问进展的意思"),  # 靠漏字通过的，只剩一个字不够
            ("推进如何", "证据不在问题里"),
            ("在职事中如何加深", "证据不在问题里"),
        ):
            with self.subTest(ev=ev):
                self.assertEqual(oa.check_evidence(q, ev), want)
        # 连续出现的，剩一个字照旧
        self.assertEqual(oa.check_evidence("神的分赐变", "变"), "")


class BookContentTest(unittest.TestCase):
    """「〈书卷〉的结晶意义」问的是那一卷书，不算命中。"""

    def test_book_not_hit(self):
        for q in (
            "罗马书的结晶意义如何推进？", "《羅馬書》的結晶意義如何推進？", "约翰福音结晶意义的进展",
            "启示录的结晶意义在职事中的进展", "希伯来书之结晶意义有什么发展", "以弗所的结晶意义如何推进",
            "林前的结晶意义如何推进", "弗的结晶意义如何推进", "李弟兄对弗的结晶意义如何推进",
            "撒母耳记的结晶意义如何推进", "雅歌和诗篇的结晶意义如何推进",
        ):
            with self.subTest(q=q):
                self.assertIsNone(oa.prefilter(q))

    def test_still_hit(self):
        for q in ("圣经的结晶意义在职事中的进展", "圣经结晶意义的进展", "结晶意义的进展", "職事中聖經的結晶意義如何發展"):
            with self.subTest(q=q):
                self.assertEqual(_defaults(oa.prefilter(q)), ["圣经的结晶意义"])
        # 单字简称若是别的词的一部分，不当成书卷
        self.assertEqual(oa._book_before("亮光出来", 4), 0)

    def test_other_terms_still_hit(self):
        self.assertEqual(_defaults(oa.prefilter("罗马书的结晶意义和神的经纶在职事中的进展")), ["神的经纶"])
        # 书卷名后面不是「结晶意义」时不受影响
        self.assertEqual(_defaults(oa.prefilter("约翰福音里神的经纶如何发展")), _defaults(oa.prefilter("福音，神的经纶如何发展")))


class MixedTitlesTest(unittest.TestCase):
    """混合题：只出现在其他问题里的词条不选篇。"""

    def _titles(self, q, titles, remaining, evidence):
        res = asyncio.run(oa.judge(q, oa.prefilter(q), FakeLLM(_reply(True, titles, remaining, evidence))))
        return res and res["titles"]

    def test_extra_title_dropped(self):
        for q, titles, remaining, ev, want in (
            ("神的经纶在职事中如何发展？它和神的分赐有什么关系？", ["神的经纶", "神的分赐"],
             "神的经纶和神的分赐有什么关系？", "在职事中如何发展", ["神的经纶"]),
            # 「身体的一」那篇同时是「基督的身体」的相关篇，照样去掉
            ("基督的身体有何进展；身体的一是什么意思", ["基督生机的身体", "基督身体的一"],
             "身体的一是什么意思？", "有何进展", ["基督生机的身体"]),
            ("基督的身体在职事中如何发展？身体的一又是什么意思？", ["基督生机的身体", "基督身体的一"],
             "基督身体的一是什么意思？", "在职事中如何发展", ["基督生机的身体"]),
            # 次序相反、换行分句、证据有漏字
            ("什么是神的分赐\n神的经纶在职事信息中怎样发展", ["神的分赐", "神的经纶"],
             "什么是神的分赐？", "在职事中如何发展", ["神的经纶"]),
        ):
            with self.subTest(q=q):
                self.assertEqual(self._titles(q, titles, remaining, ev), want)

    def test_all_dropped(self):
        q = "神的经纶在职事中如何发展？它和神的分赐有什么关系？"
        self.assertIsNone(self._titles(q, ["神的分赐"], "神的经纶和神的分赐有什么关系？", "在职事中如何发展"))

    def test_not_affected(self):
        q = "神的经纶和神的分赐在职事中各有什么进展？"
        both = ["神的经纶", "神的分赐"]
        self.assertEqual(self._titles(q, both, "", "各有什么进展"), both)
        # 两个主题都在问进展的那一句里
        q += "神的分赐是什么意思？"
        self.assertEqual(self._titles(q, both, "神的分赐是什么意思？", "各有什么进展"), both)
        # 各句都在问进展：词条没有进入其他问题
        q = "神的经纶如何发展？神的分赐如何加深？什么是得胜者？"
        self.assertEqual(self._titles(q, both, "什么是得胜者？", "如何发展"), both)

    def test_pronoun_sentence_keeps_titles(self):
        # 问进展的那一句只用代词，没有词条 → 照 Haiku 选的篇，remaining 保留
        for q, ev in (("基督的身体是什么？它在职事中如何发展？", "在职事中如何发展"),
                      ("什么是基督的身体？这项真理在职事信息中怎样推进？", "在职事中如何推进")):
            with self.subTest(q=q):
                res = asyncio.run(oa.judge(q, oa.prefilter(q), FakeLLM(
                    _reply(True, ["基督生机的身体"], "基督的身体是什么？", ev))))
                self.assertEqual(res["titles"], ["基督生机的身体"])
                self.assertEqual(res["remaining"], "基督的身体是什么？")

    def test_evidence_sentence_unknown(self):
        # 证据跨了两句，定位不到 → 不做这一步
        q = "神的经纶在职事中如何？发展了吗？什么是神的分赐？"
        both = ["神的经纶", "神的分赐"]
        self.assertEqual(self._titles(q, both, "什么是神的分赐？", "在职事中如何发展"), both)


class FollowerTermsTest(unittest.TestCase):
    """「那灵的启示」问的是那灵，不另立「启示」一组。"""

    def _terms(self, q):
        return [g["term"] for g in oa.prefilter(q)["groups"]]

    def test_follower_dropped(self):
        self.assertEqual(self._terms("关于那灵的启示，倪弟兄之后李弟兄又往前推进了哪些？"), ["那灵"])
        self.assertEqual(self._terms("復活的真理在職事中有何進展？"), ["复活"])

    def test_standalone_still_hits(self):
        self.assertEqual(self._terms("启示在职事中的进展"), ["启示"])
        self.assertEqual(self._terms("真理在职事中的进展"), ["真理"])
        self.assertEqual(self._terms("神圣的启示在职事中的进展"), ["神圣的启示"])
        self.assertEqual(self._terms("那灵、启示在职事中的进展"), ["那灵", "启示"])
        self.assertEqual(self._terms("那灵和真理在职事中的进展"), ["那灵", "真理"])

    def test_term_only_still_blocked(self):
        self.assertIsNone(oa.prefilter("那灵的启示"))


class SubjectTest(unittest.TestCase):
    """is_progression=true 时，发展的主体必须正好是「职事中的看见」。"""

    def test_subject(self):
        q = "神的经纶在职事中如何发展？"
        pre = oa.prefilter(q)
        for subject in ("事物本身", "人物经历", "实际情况", "圣经启示", "其他", "职事", "", None):
            with self.subTest(subject=subject):
                with self.assertLogs("qa", level="INFO") as logs:
                    self.assertIsNone(
                        asyncio.run(oa.judge(q, pre, FakeLLM(_reply(True, ["神的经纶"], subject=subject))))
                    )
                self.assertTrue(any("发展的主体不是" in line for line in logs.output))
        res = asyncio.run(oa.judge(q, pre, FakeLLM(_reply(True, ["神的经纶"]))))
        self.assertEqual(res["titles"], ["神的经纶"])


class EvidenceBlockTest(unittest.TestCase):
    """证据含历史、生平、近况的词 → 无效（即使 Haiku 说主体是职事中的看见）。"""

    def test_block(self):
        for q, ev, word in (
            ("召会的历史是怎样发展过来的？", "历史是怎样发展过来的", "历史"),
            ("召會的歷史是怎樣發展過來的？", "歷史是怎樣發展過來的", "历史"),
            ("倪弟兄一生的事奉经历了哪些阶段？", "一生的事奉经历了哪些阶段", "一生"),
            ("倪弟兄的生平和事奉有哪些阶段？", "生平和事奉有哪些阶段", "生平"),
            ("召会近几年如何发展？", "近几年如何发展", "近几年"),
            ("召会最近有什么进展？", "最近有什么进展", "最近"),
            ("召会这几年有什么进展？", "这几年有什么进展", "这几年"),
            ("How did the history of the church develop?", "history of the church develop", "history"),
            ("How has the church developed recently?", "developed recently", "recently"),
            ("How has the church grown in recent years?", "grown in recent years", "in recent years"),
            ("How did his life story develop?", "life story develop", "life story"),
            ("How does the biography of Watchman Nee develop?", "biography of Watchman Nee develop", "biography"),
        ):
            with self.subTest(q=q):
                pre = oa.prefilter(q)
                self.assertEqual(oa.check_evidence(q, ev, pre["lang"]), f"证据含「{word}」")
                self.assertIsNone(asyncio.run(oa.judge(q, pre, FakeLLM(_reply(True, ["召会"], evidence=ev)))))


class QuotesTest(unittest.TestCase):
    """问题里的引号先换成「」『』再交给 Haiku，免得照抄时损坏 JSON。"""

    def test_unify_quotes(self):
        for src, want in (
            ("“神人”的进展", "「神人」的进展"),
            ('"神人"和"神人调和"', "「神人」和「神人调和」"),
            ("‘神人’的进展", "『神人』的进展"),
            ("“神人的进展", "「神人的进展"),
            ("神人”的进展", "神人」的进展"),
            ("神人’的进展", "神人』的进展"),
            ("God’s economy", "God’s economy"),
            ("the overcomers’ growth", "the overcomers’ growth"),
            ("‘God’s economy’", "『God’s economy』"),
        ):
            with self.subTest(src=src):
                self.assertEqual(oa._unify_quotes(src), want)

    def test_question_sent_with_unified_quotes(self):
        for quoted, want in (("“神人”", "「神人」"), ('"神人"', "「神人」"), ("‘神人’", "『神人』")):
            q = f"李弟兄晚年对{quoted}的讲法比早期加深了什么？"
            # Haiku 可能照抄换过的引号、也可能不带引号
            for ev in (f"晚年对{want}的讲法比早期加深了什么", "晚年对神人的讲法比早期加深了什么", f"晚年对{quoted}的讲法"):
                with self.subTest(q=q, ev=ev):
                    llm = FakeLLM(_reply(True, ["神人"], evidence=ev))
                    res = asyncio.run(oa.judge(q, oa.prefilter(q), llm))
                    self.assertEqual(res["titles"], ["神人"])
                    prompt = llm.calls[0][0]
                    self.assertIn(f"李弟兄晚年对{want}的讲法比早期加深了什么？", prompt)
                    self.assertNotIn(q, prompt)

    def test_english_quotes_and_apostrophe(self):
        q = "How did “God’s economy” develop in the ministry?"
        for ev in ("God's economy develop in the ministry", "「God’s economy」 develop"):
            with self.subTest(ev=ev):
                self.assertEqual(oa.check_evidence(q, ev, "en"), "")


class LiveCasesFileTest(unittest.TestCase):
    """固定测试集文件本身有效（不调用 API）。"""

    def test_cases_file(self):
        cases = json.loads(
            (ROOT / "back_qa" / "scripts" / "organic_advance_cases.json").read_text(encoding="utf-8")
        )
        self.assertEqual(set(cases), {"应命中", "不应命中", "混合", "观察"})
        questions = [c["question"] for items in cases.values() for c in items]
        self.assertEqual(len(questions), len(set(questions)))
        for group, items in cases.items():
            for c in items:
                with self.subTest(q=c["question"]):
                    pre = oa.prefilter(c["question"])
                    if group in ("应命中", "混合"):
                        self.assertTrue(set(c["titles"]) <= set(_titles(pre)))
                    else:
                        self.assertNotIn("titles", c)
                    if c.get("prefilter_none"):
                        self.assertIsNone(pre)


class FormatArticlesTest(unittest.TestCase):
    def test_single(self):
        text = oa.format_articles(["神的经纶"])
        self.assertTrue(text.startswith("### 【生机关联的进展】神的经纶\n\n"))
        content_lines = [ln.rstrip() for ln in oa.TITLE_CONTENT["神的经纶"].splitlines() if ln.strip()]
        body = text.split("\n\n", 1)[1]
        paras = [p for p in body.split("\n\n") if p not in (oa.OA_MORE_MARK, oa.OA_END_MARK)]
        self.assertEqual(paras, content_lines)
        # 不存在单换行分隔的段落
        self.assertNotRegex(text, r"[^\n]\n[^\n]")
        self.assertNotIn("\n---\n", text)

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

    def test_multiple_each_has_one_pair(self):
        for traditional in (False, True):
            parts = oa.format_articles(["神的经纶", "召会", "金灯台"], traditional, True).split("\n\n---\n\n")
            self.assertEqual(len(parts), 3)
            for part in parts:
                self.assertEqual((part.count(oa.OA_MORE_MARK), part.count(oa.OA_END_MARK)), (1, 1))
                self.assertLess(part.index(oa.OA_MORE_MARK), part.index(oa.OA_END_MARK))

    def test_unknown_title_skipped(self):
        self.assertEqual(oa.format_articles(["不存在"]), "")


class BriefCutTest(unittest.TestCase):
    """先显示约 1500 字简要：截断位置。"""

    P = "一\u3000"

    def _point(self, n):
        return self.P + "字" * (n - 3)  # 连换行共 n 字

    def test_cut_at_line_end(self):
        lines = [self._point(500)] * 5
        self.assertEqual(oa._brief_line_count(lines), 3)  # 正好 1500 不算超过
        lines = [self._point(501)] * 5
        self.assertEqual(oa._brief_line_count(lines), 2)

    def test_back_to_point_line(self):
        for tail in ("贰\u3000李常受弟兄职事第一阶段（1932-1960）", "神的建造（1964年，台北）", "第一篇\u3000教会祷告的职事"):
            with self.subTest(tail=tail):
                lines = [self._point(700), self._point(700), tail, tail, self._point(900)]
                self.assertEqual(oa._brief_line_count(lines), 2)
        self.assertEqual(oa._brief_line_count(["二十三\u3000" + "字" * 1000, "出处", self._point(900)]), 1)

    def test_no_point_line(self):
        lines = ["壹\u3000倪柝声弟兄职事", "出处" * 300, "出处" * 300, "出处" * 300]
        self.assertEqual(oa._brief_line_count(lines), 3)

    def test_first_line_too_long(self):
        self.assertEqual(oa._brief_line_count([self._point(2000), self._point(900)]), 1)

    def test_short_rest_not_cut(self):
        self.assertEqual(oa._brief_line_count([self._point(1400), self._point(299)]), 0)
        self.assertEqual(oa._brief_line_count([self._point(1400), self._point(300)]), 1)
        self.assertEqual(oa._brief_line_count([self._point(1000)]), 0)
        title = oa.ALL_TITLES[0]
        with mock.patch.dict(oa.TITLE_CONTENT, {title: self._point(1400) + "\n" + self._point(299)}):
            self.assertNotIn("<!--", oa.format_articles([title]))

    def test_all_articles(self):
        self.assertEqual(len(oa.ALL_TITLES), 83)
        for title in oa.ALL_TITLES:
            with self.subTest(title=title):
                text = oa.format_articles([title])
                self.assertEqual((text.count(oa.OA_MORE_MARK), text.count(oa.OA_END_MARK)), (1, 1))
                self.assertTrue(text.endswith("\n\n" + oa.OA_END_MARK))
                body = text.split("\n\n", 1)[1]
                brief, rest = body[: -len(oa.OA_END_MARK)].split(oa.OA_MORE_MARK)
                brief_lines = brief.strip("\n").split("\n\n")
                rest_lines = rest.strip("\n").split("\n\n")
                self.assertLessEqual(sum(len(ln) + 1 for ln in brief_lines), oa.BRIEF_CHARS)
                self.assertRegex(brief_lines[-1], r"^[一二三四五六七八九十百]+\u3000")
                original = [ln.rstrip() for ln in oa.TITLE_CONTENT[title].splitlines() if ln.strip()]
                self.assertEqual(brief_lines + rest_lines, original)
                trad = oa.format_articles([title], traditional=True)
                self.assertEqual((trad.count(oa.OA_MORE_MARK), trad.count(oa.OA_END_MARK)), (1, 1))


class NewTermsTest(unittest.TestCase):
    """6 页版资料新增的 3 个触发词。"""

    def test_new_terms(self):
        for q, title in (
            ("诸天的国的进展", "国度"),
            ("新路的进展", "神命定的路"),
            ("主的回来在职事中的进展", "基督的来临"),
        ):
            with self.subTest(q=q):
                groups = oa.prefilter(q)["groups"]
                self.assertEqual([g["default"] for g in groups], [[title]])


if __name__ == "__main__":
    unittest.main()
