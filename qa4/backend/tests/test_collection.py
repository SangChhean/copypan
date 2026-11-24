# -*- coding: utf-8 -*-
"""汇集：匹配、剥除、阶段、排序、触发、#0、无篇题、load_message、零命中。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from collection.catalog import GROUP_LABELS, get_catalog, reset_catalog
from collection.parse import (
    COLLECTION_GENERIC_WORDS,
    extract_collection_topic,
    filter_collection_topics,
    match_collection_list_question,
    match_collection_question,
)
from collection.query import (
    TIP_MODEL_NEED_TOPIC,
    TIP_NEED_TOPIC,
    TIP_ZERO,
    books_summary_counts,
    query_collection,
    query_collection_topics,
)
from collection.title_strip import strip_fixed_title_words
from retrieval.reading_json import load_message, message_path, resolve_reading_json_dir


_QA4 = Path(__file__).resolve().parents[2]


class TestCollectionParse(unittest.TestCase):
    def test_triggers_positive(self):
        cases = [
            ("基督的身体，汇集相关的真理", "基督的身体"),
            ("请把关于国度的真理汇集一下", "国度"),
            ("汇集一下国度所有的内容", "国度"),
            ("国度相关的内容，帮我汇集", "国度"),
            ('汇集“国度”的真理', "国度"),
            ("汇集神的经纶", "神的经纶"),
            ("汇集国度相关的真理", "国度"),
            ("汇集关于国度的篇章", "国度"),
            ("汇集国度", "国度"),
            ("国度的汇集", "国度"),
            ("请帮我汇集一下国度相关的资料", "国度"),
            ("汇集一下基督的身体的篇章", "基督的身体"),
            ("汇集倪柝声论十字架的话", "倪柝声论十字架"),
            ("汇集", ""),  # 空主题仍触发
        ]
        for q, want in cases:
            self.assertEqual(match_collection_question(q), want, q)

    def test_triggers_negative(self):
        self.assertIsNone(match_collection_question("什么是国度"))
        self.assertIsNone(match_collection_question(""))
        self.assertIsNone(match_collection_question("国度是什么"))
        self.assertIsNone(match_collection_question("什么是汇集"))
        self.assertIsNone(match_collection_question("什么是国度的福音"))
        # 含「经文」：不当作汇集
        self.assertIsNone(match_collection_question("汇集经文"))
        self.assertIsNone(match_collection_question("汇集创世记一章的经文"))
        self.assertIsNone(match_collection_question("汇集罗马书一章16节相关经文"))
        # 主题过长（>30）
        long_q = "汇集" + ("甲" * 31)
        self.assertIsNone(match_collection_question(long_q))

    def test_extract(self):
        self.assertEqual(extract_collection_topic("关于国度"), "国度")
        self.assertEqual(extract_collection_topic("国度的篇章"), "国度")
        self.assertEqual(extract_collection_topic("国度相关的真理"), "国度")
        self.assertEqual(extract_collection_topic("汇集一下国度相关的资料"), "国度")

    def test_list_request_positive(self):
        cases = [
            ("把国度的所有篇章列出来", "国度"),
            ("国度的内容都在哪些书里", "国度"),
            ("基督的身体在哪些书里", "基督的身体"),
            ("列出关于召会的篇章", "召会"),
            ("有哪些关于新人的篇章", "新人"),
            ("请把国度全部篇章列出来", "国度"),
            ("召会所有篇目有哪些", "召会"),
            ("新人的篇章有哪些", "新人"),
            ("国度都在哪些书", "国度"),
            ("神的经纶在哪些信息里", "神的经纶"),
            ("三一神在哪些篇里", "三一神"),
            ("列出基督的身体的篇目", "基督的身体"),
            ("哪些篇讲到召会", "召会"),
            ("帮我把新人的所有篇章列出来", "新人"),
        ]
        for q, want in cases:
            self.assertEqual(match_collection_list_question(q), want, q)
            self.assertEqual(match_collection_question(q), want, q)

    def test_list_request_negative(self):
        for q in (
            "国度是什么",
            "国度与召会的关系",
            "罗马书八章说了什么",
            "关于国度的真理有哪些",
            "为什么要有国度",
            "请解释新人的篇章",
            "什么是新人",
            "怎么认识国度",
            "如何进入召会生活",
            "国度方面的信息",
            "神的经纶的资料有哪些",
            "列出篇章",  # 无主题
            "有哪些篇章",
        ):
            self.assertIsNone(match_collection_list_question(q), q)
            if "汇集" not in q:
                self.assertIsNone(match_collection_question(q), q)

    def test_list_and_huiji_once(self):
        """同一句两边都命中时只算一次（走汇集分支主题）。"""
        q = "汇集国度的所有篇章"
        self.assertEqual(match_collection_question(q), "国度")
        self.assertEqual(match_collection_list_question(q), "国度")


class TestTitleStrip(unittest.TestCase):
    def test_strip_cwwl(self):
        bt = "李常受文集一九七二年第二册，国度"
        stripped = strip_fixed_title_words(bt, enabled=True)
        self.assertNotIn("李常受文集", stripped)
        self.assertNotIn("册", stripped)
        self.assertIn("国度", stripped)

    def test_strip_off(self):
        bt = "李常受文集一九七二年第二册，国度"
        self.assertEqual(strip_fixed_title_words(bt, enabled=False), bt)

    def test_life_fixed(self):
        bt = "罗马书生命读经"
        self.assertEqual(strip_fixed_title_words(bt, enabled=True), "罗马书")


class TestCollectionQuery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        reset_catalog()
        cat = _QA4 / "data" / "collection" / "collection_catalog.jsonl"
        if not cat.is_file():
            raise unittest.SkipTest("collection_catalog.jsonl 不存在")
        cls.rows = get_catalog()

    def test_book_hit_includes_whole_book(self):
        res = query_collection("国度", strip_fixed=True, catalog=self.rows)
        self.assertGreater(res.total, 0)
        book_hit = next((i for g in res.groups for i in g.items if i.match_book), None)
        self.assertIsNotNone(book_hit)
        same = [
            i
            for g in res.groups
            for i in g.items
            if i.kind == book_hit.kind and i.book_title == book_hit.book_title
        ]
        all_in_book = [
            r
            for r in self.rows
            if r["kind"] == book_hit.kind and r["book_title"] == book_hit.book_title
        ]
        self.assertEqual(len(same), len(all_in_book))

    def test_title_hit_only_one(self):
        res = query_collection("千年国度以后", strip_fixed=True, catalog=self.rows)
        self.assertGreaterEqual(res.total, 1)
        for g in res.groups:
            for it in g.items:
                if it.match_title and not it.match_book:
                    self.assertIn("千年国度以后", it.message_title)

    def test_dedup(self):
        res = query_collection("国度", strip_fixed=True, catalog=self.rows)
        ids = [i.id for g in res.groups for i in g.items]
        self.assertEqual(len(ids), len(set(ids)))

    def test_strip_on_off_differs_for_life_word(self):
        on = query_collection("生命", strip_fixed=True, catalog=self.rows)
        off = query_collection("生命", strip_fixed=False, catalog=self.rows)
        self.assertGreater(off.total, on.total)

    def test_groups_and_life_in_g4(self):
        res = query_collection("国度", strip_fixed=True, catalog=self.rows)
        labels = {g.group: g.label for g in res.groups}
        for g, lab in labels.items():
            self.assertEqual(lab, GROUP_LABELS[g])
        life_items = [i for g in res.groups for i in g.items if i.kind == "life"]
        for it in life_items:
            self.assertEqual(it.group, 4)

    def test_sort_stable_within_group(self):
        res = query_collection("基督的身体", strip_fixed=True, catalog=self.rows)
        for g in res.groups:
            sorts = []
            for it in g.items:
                row = next(r for r in self.rows if r["id"] == it.id)
                sorts.append(row["sort"])
            self.assertEqual(sorts, sorted(sorts))

    def test_zero_message_number_included_on_book_hit(self):
        res = query_collection("国度", strip_fixed=True, catalog=self.rows)
        zeros = [
            i
            for g in res.groups
            for i in g.items
            if i.match_book and i.message_number == 0
        ]
        books = {(i.kind, i.book_title) for i in zeros}
        for kind, bt in books:
            cat_zeros = [
                r
                for r in self.rows
                if r["kind"] == kind and r["book_title"] == bt and int(r["message_number"]) == 0
            ]
            got = [i for i in zeros if i.kind == kind and i.book_title == bt]
            self.assertEqual(len(got), len(cat_zeros))

    def test_zero_hit_tip(self):
        res = query_collection("完全不存在的主题词XYZ", strip_fixed=True, catalog=self.rows)
        self.assertEqual(res.total, 0)
        self.assertEqual(res.groups, [])
        self.assertFalse(res.need_topic)
        self.assertEqual(res.tip, TIP_ZERO.format(topic="完全不存在的主题词XYZ"))

    def test_need_topic_when_fixed_words_only(self):
        for topic in ("生命读经", "李常受文集", "倪柝声文集"):
            res = query_collection(topic, strip_fixed=True, catalog=self.rows)
            self.assertEqual(res.total, 0, topic)
            self.assertTrue(res.need_topic, topic)
            self.assertEqual(res.tip, TIP_NEED_TOPIC, topic)
            self.assertEqual(res.groups, [])

    def test_books_summary_counts(self):
        res = query_collection("国度", strip_fixed=True, catalog=self.rows)
        by_g, total = books_summary_counts(res)
        self.assertEqual(sum(by_g.values()), total)
        self.assertGreater(total, 0)
        # 每组书本数 ≤ 该组篇数
        for g in res.groups:
            self.assertLessEqual(by_g.get(g.group, 0), g.count)
        # 同书多篇只计一本
        for g in res.groups:
            keys = {(it.kind, it.book_title) for it in g.items}
            self.assertEqual(len(keys), by_g.get(g.group, 0))


class TestCollectionLoadMessage(unittest.TestCase):
    def test_load_cwwl_cwwn(self):
        root = resolve_reading_json_dir()
        cwwl = root / "cwwl"
        cwwn = root / "cwwn"
        if not cwwl.is_dir() or not cwwn.is_dir():
            raise unittest.SkipTest("reading_json cwwl/cwwn 不存在")
        cwwl_file = next(cwwl.glob("*.json"))
        import json

        doc0 = json.loads(cwwl_file.read_text(encoding="utf-8"))
        mid = doc0["id"]
        doc = load_message(mid, root=root, use_cache=False, apply_corrections=False)
        self.assertEqual(doc["id"], mid)
        self.assertEqual(doc["kind"], "cwwl")
        self.assertTrue(doc.get("blocks"))
        p = message_path(root, mid)
        self.assertTrue(p.is_file())

        cwwn_file = next(cwwn.glob("*.json"))
        doc1 = json.loads(cwwn_file.read_text(encoding="utf-8"))
        mid2 = doc1["id"]
        doc2 = load_message(mid2, root=root, use_cache=False, apply_corrections=False)
        self.assertEqual(doc2["kind"], "cwwn")

    def test_src_level_preferred(self):
        root = resolve_reading_json_dir()
        cwwl = root / "cwwl"
        if not cwwl.is_dir():
            raise unittest.SkipTest("reading_json cwwl 不存在")
        import json

        found = None
        for p in cwwl.glob("*.json"):
            raw = json.loads(p.read_text(encoding="utf-8"))
            for b in raw.get("blocks") or []:
                if isinstance(b, dict) and b.get("src_level") is not None:
                    found = (raw["id"], int(b["src_level"]), b.get("i"))
                    break
            if found:
                break
        if not found:
            raise unittest.SkipTest("尚无 src_level（需重跑 build）")
        mid, src_lv, bi = found
        doc = load_message(mid, root=root, use_cache=False, apply_corrections=False)
        block = next(b for b in doc["blocks"] if b.get("i") == bi)
        self.assertEqual(int(block["level"]), src_lv)


class _RuleDeps:
    cfg = {"rule_preplan_enabled": True}
    bible = None
    lyrics_index = None


class TestCollectionRule(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from scripture.bible_text import get_bible

            _RuleDeps.bible = get_bible()
        except Exception:
            _RuleDeps.bible = None

    def test_rule_plan(self):
        from pipeline.step03_rules import apply_rule_plan

        out = apply_rule_plan("汇集国度", "汇集国度", _RuleDeps(), bible=_RuleDeps.bible)
        self.assertTrue(out.skip_llm)
        self.assertIsNotNone(out.plan)
        self.assertEqual(out.plan.main_type, "汇集")
        self.assertEqual(out.plan.source, "collection_rule")
        self.assertEqual(out.plan.locator.collection_topic, "国度")

    def test_rule_full_questions_positive(self):
        """必须用完整问句原文走 step3 规则层。"""
        from pipeline.step03_rules import apply_rule_plan

        cases = [
            ("基督的身体，汇集相关的真理", "基督的身体"),
            ("请把关于国度的真理汇集一下", "国度"),
            ("汇集一下国度所有的内容", "国度"),
            ("国度相关的内容，帮我汇集", "国度"),
            ('汇集“国度”的真理', "国度"),
            ("汇集神的经纶", "神的经纶"),
            ("汇集国度相关的真理", "国度"),
            ("汇集关于国度的篇章", "国度"),
            ("汇集", ""),
        ]
        for q, want in cases:
            out = apply_rule_plan(q, q, _RuleDeps(), bible=_RuleDeps.bible)
            self.assertTrue(out.skip_llm, q)
            self.assertIsNotNone(out.plan, q)
            self.assertEqual(out.plan.source, "collection_rule", q)
            self.assertEqual(out.plan.locator.collection_topic, want, q)

    def test_bare_huiji_need_topic(self):
        res = query_collection("", strip_fixed=True, catalog=[])
        self.assertTrue(res.need_topic)
        self.assertEqual(res.tip, TIP_NEED_TOPIC)

    def test_should_not_cache_collection(self):
        from pipeline.context import RequestContext
        from pipeline.schemas import Answer, Locator, Plan, SubQuestion
        from pipeline.step09_record import should_cache

        ctx = RequestContext(request_id="t", question_orig="汇集国度")
        ctx.plan = Plan(
            main_type="汇集",
            source="collection_rule",
            complex=False,
            subquestions=[SubQuestion(text="汇集国度", qtype="汇集")],
            locator=Locator(collection_topic="国度"),
        )
        ctx.answer = Answer(text="")
        self.assertFalse(should_cache(ctx))

    def test_rule_not_collection_when_jingwen_or_plain_qa(self):
        from pipeline.step03_rules import apply_rule_plan

        for q in (
            "什么是汇集",
            "汇集经文",
            "汇集创世记一章的经文",
            "汇集罗马书一章16节相关经文",
            "国度是什么",
        ):
            out = apply_rule_plan(q, q, _RuleDeps(), bible=_RuleDeps.bible)
            src = getattr(out.plan, "source", None) if out.plan else None
            self.assertNotEqual(src, "collection_rule", q)

        # 经文类应保持题型=经文（有 bible 时）
        q = "汇集罗马书一章16节相关经文"
        out = apply_rule_plan(q, q, _RuleDeps(), bible=_RuleDeps.bible)
        if _RuleDeps.bible is not None and out.plan is not None:
            self.assertEqual(out.plan.main_type, "经文", q)
            self.assertEqual(out.plan.source, "scripture_rule", q)

    def test_author_limited_still_collection_rule(self):
        from pipeline.step03_rules import apply_rule_plan

        q = "汇集倪柝声论十字架的话"
        out = apply_rule_plan(q, q, _RuleDeps(), bible=_RuleDeps.bible)
        self.assertEqual(out.plan.source, "collection_rule", q)
        self.assertEqual(out.plan.locator.collection_topic, "倪柝声论十字架", q)

    def test_list_request_rule_plan(self):
        from pipeline.step03_rules import apply_rule_plan

        cases = [
            ("把国度的所有篇章列出来", "国度"),
            ("国度的内容都在哪些书里", "国度"),
            ("基督的身体在哪些书里", "基督的身体"),
            ("列出关于召会的篇章", "召会"),
            ("有哪些关于新人的篇章", "新人"),
        ]
        for q, want in cases:
            out = apply_rule_plan(q, q, _RuleDeps(), bible=_RuleDeps.bible)
            self.assertTrue(out.skip_llm, q)
            self.assertIsNotNone(out.plan, q)
            self.assertEqual(out.plan.main_type, "汇集", q)
            self.assertEqual(out.plan.source, "collection_rule", q)
            self.assertEqual(out.plan.locator.collection_topic, want, q)
            self.assertEqual(out.plan.understanding, f"规则识别汇集主题：{want}", q)

    def test_list_request_negatives_not_collection_rule(self):
        from pipeline.step03_rules import apply_rule_plan

        for q in (
            "国度是什么",
            "国度与召会的关系",
            "关于国度的真理有哪些",
            "为什么要有国度",
            "请解释新人的篇章",
            "神的经纶的资料有哪些",
            "国度方面的信息",
        ):
            out = apply_rule_plan(q, q, _RuleDeps(), bible=_RuleDeps.bible)
            src = getattr(out.plan, "source", None) if out.plan else None
            self.assertNotEqual(src, "collection_rule", q)

    def test_list_request_priority_below_life_feast_scripture(self):
        from pipeline.step03_rules import apply_rule_plan

        # 生命读经优先（含「生命读经」+书+篇）
        q_life = "罗马书生命读经第一篇有哪些篇章"
        out = apply_rule_plan(q_life, q_life, _RuleDeps(), bible=_RuleDeps.bible)
        if out.plan is not None and out.skip_llm:
            self.assertNotEqual(out.plan.source, "collection_rule", q_life)
            self.assertIn(out.plan.source, {"life_rule", "scripture_rule"}, q_life)

        # 经文优先
        q_ref = "罗马书八章说了什么"
        out = apply_rule_plan(q_ref, q_ref, _RuleDeps(), bible=_RuleDeps.bible)
        src = getattr(out.plan, "source", None) if out.plan else None
        self.assertNotEqual(src, "collection_rule", q_ref)

    def test_list_request_zero_hit_tip(self):
        topic = match_collection_question("把完全不存在的主题词XYZ的所有篇章列出来")
        self.assertEqual(topic, "完全不存在的主题词XYZ")
        res = query_collection(topic, strip_fixed=True, catalog=[])
        self.assertEqual(res.total, 0)
        self.assertIn("完全不存在的主题词XYZ", res.tip)

    def test_list_request_should_not_cache(self):
        from pipeline.context import RequestContext
        from pipeline.schemas import Answer, Locator, Plan, SubQuestion
        from pipeline.step09_record import should_cache

        ctx = RequestContext(request_id="t", question_orig="列出关于召会的篇章")
        ctx.plan = Plan(
            main_type="汇集",
            source="collection_rule",
            complex=False,
            subquestions=[SubQuestion(text="列出关于召会的篇章", qtype="汇集")],
            locator=Locator(collection_topic="召会"),
            understanding="规则识别汇集主题：召会",
        )
        ctx.answer = Answer(text="")
        self.assertFalse(should_cache(ctx))


class TestModelCollectionTopics(unittest.TestCase):
    """模型判汇集：假 step3/第1层结果，不真调模型。"""

    def test_filter_generic_words(self):
        self.assertIn("真理", COLLECTION_GENERIC_WORDS)
        got = filter_collection_topics(["国度", "真理", "内容", "召会", "信息"])
        self.assertEqual(got, ["国度", "召会"])

    def test_filter_strips_tail_like_rule_extract(self):
        """第1层带「的真理/的资料」等尾巴时，复用 extract_collection_topic 去尾。"""
        cases = [
            ("国度的真理", "国度"),
            ("神的经纶的资料", "神的经纶"),
            ("三一神的真理", "三一神"),
        ]
        for raw, want in cases:
            got = filter_collection_topics([raw])
            self.assertEqual(got, [want], raw)
            self.assertEqual(extract_collection_topic(raw), want, raw)

    def test_filter_max_three(self):
        got = filter_collection_topics(["甲", "乙", "丙", "丁", "戊"])
        self.assertEqual(got, ["甲", "乙", "丙"])

    def test_filter_dedupe_preserve_order(self):
        got = filter_collection_topics(["国度", "召会", "国度", "新人"])
        self.assertEqual(got, ["国度", "召会", "新人"])

    def test_merge_topics_dedupe_by_id(self):
        cat = [
            {
                "id": "a1",
                "kind": "cwwn",
                "group": 1,
                "book_title": "甲书国度",
                "message_title": "一",
                "message_number": 1,
                "path": "",
            },
            {
                "id": "a2",
                "kind": "cwwn",
                "group": 1,
                "book_title": "乙书",
                "message_title": "召会建造",
                "message_number": 2,
                "path": "",
            },
            {
                "id": "a1",  # same id should not duplicate if catalog had dup; query uses id key
                "kind": "cwwn",
                "group": 1,
                "book_title": "甲书国度",
                "message_title": "一",
                "message_number": 1,
                "path": "",
            },
        ]
        # unique catalog rows
        cat = cat[:2]
        res = query_collection_topics(["国度", "召会"], catalog=cat)
        ids = [it.id for g in res.groups for it in g.items]
        self.assertEqual(sorted(ids), ["a1", "a2"])
        self.assertEqual(res.topic, "国度」「召会")
        self.assertEqual(res.total, 2)

    def test_no_usable_topic_tip(self):
        empty = filter_collection_topics(["真理", "内容", "信息"])
        self.assertEqual(empty, [])
        res = query_collection_topics([], catalog=[])
        self.assertTrue(res.need_topic)
        self.assertEqual(res.tip, TIP_MODEL_NEED_TOPIC)

    def test_should_not_cache_model_collection(self):
        from pipeline.context import RequestContext
        from pipeline.schemas import Answer, Plan, SubQuestion
        from pipeline.step09_record import should_cache

        ctx = RequestContext(request_id="t", question_orig="关于国度的真理有哪些")
        ctx.plan = Plan(
            main_type="汇集",
            source="model",
            complex=False,
            subquestions=[SubQuestion(text="关于国度的真理有哪些", qtype="汇集")],
        )
        ctx.answer = Answer(text="")
        self.assertFalse(should_cache(ctx))

    def test_general_path_not_for_collection_main_type(self):
        """汇集 main_type 走清单分支，不进通用 step5–8（编排结构断言）。"""
        import inspect

        from pipeline import orchestrator as orch

        src = inspect.getsource(orch.run_pipeline)
        # 模型汇集分支须在通用 else（step05_layers）之前
        i_model = src.find('== "汇集"')
        i_layers = src.find("step05_layers.run")
        self.assertGreater(i_model, 0)
        self.assertGreater(i_layers, 0)
        self.assertLess(i_model, i_layers)


if __name__ == "__main__":
    unittest.main()
