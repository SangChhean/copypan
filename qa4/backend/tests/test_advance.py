# -*- coding: utf-8 -*-
"""进展：合并与别名、A/B/C 匹配、去「的」归一、C 收紧、触发、自检。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

_BACKEND = Path(__file__).resolve().parents[1]
_QA4 = _BACKEND.parent
_TOOLS = _QA4 / "scripts"
for p in (_BACKEND, str(_TOOLS)):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from advance.catalog import get_entries, reset_catalog
from advance.co_bring import CoBringError, load_co_bring
from advance.parse import (
    extract_advance_topic,
    iter_modifier_stages,
    match_advance_question,
    strip_advance_modifiers,
    strip_question_frame,
    strip_question_tail,
)
from advance.query import (
    c_key_accepted,
    c_key_rejected_by_covering,
    longest_covering_lexicon,
    query_advance,
    query_advance_reverse,
    resolve_advance,
    strip_de_particle,
)

# 覆盖拒绝单测用：含易误导的长词条 + 短篇题
_LEX_COVER = (
    "基督",
    "基督教",
    "敌基督",
    "活基督",
    "吃基督",
    "基督的死",
    "基督的灵",
    "聚会",
    "大聚会",
    "家聚会",
    "召会",
    "国度",
    "倪柝声",
    "李常受",
    "帐幕与殿",
    "圣经—神的话",
    "圣经",
)
from build_advance_data import merge_rows
from pipeline.orchestrator import RequestContext
from pipeline.schemas import Answer, Locator, Plan, QType, SubQuestion
from pipeline.step03_rules import apply_rule_plan
from pipeline.step09_record import should_cache


_SAMPLE_ENTRIES = [
    {
        "id": "adv_guodu",
        "title": "国度",
        "aliases": ["国度"],
        "content": "壹　国度纲目",
    },
    {
        "id": "adv_bible_word",
        "title": "圣经—神的话",
        "aliases": ["圣经—神的话", "圣经", "神的话"],
        "content": "圣经—神的话 内容",
    },
    {
        "id": "adv_bible_crystal",
        "title": "圣经的结晶意义",
        "aliases": ["圣经的结晶意义", "圣经", "结晶意义"],
        "content": "圣经的结晶意义 内容",
    },
    {
        "id": "adv_tabernacle",
        "title": "帐幕与殿",
        "aliases": ["帐幕与殿", "帐幕", "圣殿"],
        "content": "帐幕与殿 内容",
    },
    {
        "id": "adv_body",
        "title": "基督身体的异象",
        "aliases": ["基督身体的异象"],
        "content": "身体纲目",
    },
    {
        "id": "adv_christ",
        "title": "基督",
        "aliases": ["基督"],
        "content": "基督纲目",
    },
    {
        "id": "adv_economy",
        "title": "神的经纶",
        "aliases": ["神的经纶"],
        "content": "经纶纲目",
    },
    {
        "id": "adv_church",
        "title": "召会",
        "aliases": ["召会"],
        "content": "召会纲目",
    },
    {
        "id": "adv_meeting",
        "title": "聚会",
        "aliases": ["聚会"],
        "content": "聚会纲目",
    },
]


class _Deps:
    cfg = {"rule_preplan_enabled": True}
    bible = None
    lyrics_index = None


class TestMergeRows(unittest.TestCase):
    def test_merge_and_bible_separate(self):
        rows = [
            {"name": "圣经", "title": "圣经—神的话", "content": "A"},
            {"name": "神的话", "title": "圣经—神的话", "content": "A"},
            {"name": "圣经", "title": "圣经的结晶意义", "content": "B"},
            {"name": "结晶意义", "title": "圣经的结晶意义", "content": "B"},
            {"name": "国度", "title": "国度", "content": "C"},
        ]
        out = merge_rows(rows)
        by_title = {e["title"]: e for e in out}
        self.assertEqual(len(out), 3)
        self.assertEqual(
            by_title["圣经—神的话"]["aliases"],
            ["圣经—神的话", "圣经", "神的话"],
        )
        self.assertIn("圣经的结晶意义", by_title)
        self.assertEqual(by_title["国度"]["content"], "C")

    def test_merge_content_mismatch_stops(self):
        rows = [
            {"name": "甲", "title": "同题", "content": "一"},
            {"name": "乙", "title": "同题", "content": "二"},
        ]
        with self.assertRaises(SystemExit) as cm:
            merge_rows(rows)
        self.assertIn("content 不同", str(cm.exception))


class TestAdvanceParse(unittest.TestCase):
    def test_extract_and_match(self):
        self.assertEqual(extract_advance_topic("国度的进展"), "国度")
        self.assertEqual(extract_advance_topic("请问国度的进展如何"), "国度")
        self.assertEqual(match_advance_question("国度的进展"), "国度")
        self.assertIsNone(match_advance_question("进展"))
        self.assertIsNone(match_advance_question("什么是圣经的进展"))
        self.assertIsNone(match_advance_question("汇集国度的进展"))

    def test_fazhan_trigger_parity(self):
        """「发展」与「进展」同等触发；主题一致；汇集仍排除。"""
        self.assertEqual(match_advance_question("关于召会生活的发展"), "召会生活")
        self.assertEqual(match_advance_question("关于召会生活的进展"), "召会生活")
        self.assertEqual(extract_advance_topic("关于召会生活的发展"), "召会生活")
        self.assertEqual(extract_advance_topic("召会生活的发展"), "召会生活")
        self.assertEqual(
            extract_advance_topic("关于召会生活的发展"),
            extract_advance_topic("关于召会生活的进展"),
        )
        self.assertIsNone(match_advance_question("汇集召会生活的发展"))
        self.assertIsNone(match_advance_question("汇集国度的发展"))
        self.assertIsNone(match_advance_question("发展"))
        self.assertIsNone(match_advance_question("什么是圣经的发展"))
        # 命中篇与「进展」句式完全一致
        reset_catalog()
        r_f = resolve_advance(
            "关于召会生活的发展",
            match_advance_question("关于召会生活的发展"),
        )
        r_j = resolve_advance(
            "关于召会生活的进展",
            match_advance_question("关于召会生活的进展"),
        )
        self.assertEqual([h.title for h in r_f.hits], [h.title for h in r_j.hits])
        self.assertEqual([h.title for h in r_f.hits], ["召会生活"])
        r_f2 = resolve_advance(
            "关于基督的身体的发展",
            match_advance_question("关于基督的身体的发展"),
        )
        r_j2 = resolve_advance(
            "关于基督的身体的进展",
            match_advance_question("关于基督的身体的进展"),
        )
        self.assertEqual([h.title for h in r_f2.hits], [h.title for h in r_j2.hits])
        self.assertEqual(len(r_f2.hits), 7)

    def test_fazhan_terminal_and_revelation_b(self):
        """发展收尾触发；的启示仅 B 剥；教育不短路；汇集/方向不触发。"""
        # 触发且主题正确
        self.assertEqual(match_advance_question("关于召会生活的发展"), "召会生活")
        self.assertEqual(match_advance_question("召会生活的发展"), "召会生活")
        self.assertEqual(match_advance_question("召会生活的发展情况"), "召会生活")
        self.assertEqual(match_advance_question("召会的发展历史"), "召会")
        self.assertEqual(
            match_advance_question("国度这个真理是怎么发展的？"), "国度"
        )
        self.assertEqual(match_advance_question("国度是怎么发展的？"), "国度")
        # 抽取不剥的启示；B 后再成「新约职事」
        self.assertEqual(
            match_advance_question("新约职事的启示怎样发展？"), "新约职事的启示"
        )
        self.assertEqual(
            match_advance_question("神圣的启示怎样发展？"), "神圣的启示"
        )
        self.assertEqual(
            match_advance_question("关于神圣的启示的发展"), "神圣的启示"
        )
        self.assertEqual(extract_advance_topic("国度的进展"), "国度")

        # 不触发
        self.assertIsNone(match_advance_question("召会的发展方向是什么？"))
        self.assertIsNone(match_advance_question("教育的发展趋势如何？"))
        self.assertIsNone(match_advance_question("召会发展的前景怎样？"))
        self.assertIsNone(match_advance_question("汇集国度的发展"))
        self.assertIsNone(match_advance_question("汇集召会生活的发展"))

        # 触发（收尾）但不一定有篇
        self.assertEqual(match_advance_question("教育怎么发展？"), "教育")

        reset_catalog()
        r_sh = resolve_advance(
            "神圣的启示怎样发展？",
            match_advance_question("神圣的启示怎样发展？"),
        )
        self.assertEqual([h.title for h in r_sh.hits], ["神圣的启示"])
        self.assertEqual(r_sh.match_path, "A")
        self.assertEqual(r_sh.topic, "神圣的启示")

        r_sh2 = resolve_advance(
            "关于神圣的启示的发展",
            match_advance_question("关于神圣的启示的发展"),
        )
        self.assertEqual([h.title for h in r_sh2.hits], ["神圣的启示"])
        self.assertEqual(r_sh2.match_path, "A")

        r_n = resolve_advance(
            "新约职事的启示怎样发展？",
            match_advance_question("新约职事的启示怎样发展？"),
        )
        self.assertEqual([h.title for h in r_n.hits], ["新约的职事"])
        self.assertEqual(r_n.match_path, "B")
        self.assertEqual(r_n.topic, "新约职事")  # B 剥的启示后的主题

        r_g = resolve_advance(
            "国度这个真理是怎么发展的？",
            match_advance_question("国度这个真理是怎么发展的？"),
        )
        self.assertEqual([h.title for h in r_g.hits], ["国度"])
        self.assertEqual(r_g.match_path, "A")

        r_edu = resolve_advance(
            "教育怎么发展？",
            match_advance_question("教育怎么发展？"),
        )
        self.assertEqual(r_edu.hits, [])

        from pipeline.step03_rules import apply_rule_plan

        class _Deps:
            pass

        out = apply_rule_plan("教育怎么发展？", "教育怎么发展？", _Deps())
        self.assertFalse(out.skip_llm)
        self.assertTrue(
            out.plan is None or getattr(out.plan, "source", None) != "advance_rule"
        )

        out_dir = apply_rule_plan(
            "召会的发展方向是什么？", "召会的发展方向是什么？", _Deps()
        )
        self.assertFalse(out_dir.skip_llm)
        kinds_dir = [h.get("kind") for h in (out_dir.rule_hits or [])]
        self.assertNotIn("advance", kinds_dir)

        out_hui = apply_rule_plan("汇集国度的发展", "汇集国度的发展", _Deps())
        kinds = [h.get("kind") for h in (out_hui.rule_hits or [])]
        self.assertNotIn("advance", kinds)

    def test_strip_modifiers_b(self):
        self.assertEqual(strip_advance_modifiers("圣经在职事信息中"), "圣经")
        self.assertEqual(strip_advance_modifiers("圣经有什么"), "圣经")
        self.assertEqual(strip_advance_modifiers("圣经在各个时期"), "圣经")
        self.assertEqual(
            strip_advance_modifiers("国度在倪柝声和李常受的职事中是"),
            "国度",
        )
        self.assertEqual(strip_advance_modifiers("神的经纶一路"), "神的经纶")
        self.assertEqual(strip_advance_modifiers("召会怎么样"), "召会")
        self.assertEqual(strip_advance_modifiers("新约职事的启示"), "新约职事")
        self.assertEqual(strip_advance_modifiers("这个启示"), "")


class TestCoBring(unittest.TestCase):
    """同时带出对应表：并集、同名第一、单向、约/信、加载校验。"""

    def setUp(self):
        reset_catalog()

    def _titles(self, q: str) -> list[str]:
        topic = match_advance_question(q)
        self.assertIsNotNone(topic)
        r = resolve_advance(q, topic)
        return [h.title for h in r.hits]

    def test_christ_eight_first_is_christ(self):
        titles = self._titles("关于基督的发展")
        self.assertEqual(len(titles), 8)
        self.assertEqual(titles[0], "基督")

    def test_body_seven(self):
        t1 = self._titles("关于基督的身体的发展")
        t2 = self._titles("关于身体的发展")
        self.assertEqual(len(t1), 7)
        self.assertEqual(len(t2), 7)
        self.assertIn("基督生机的身体", t1)
        self.assertEqual(t1, t2)

    def test_church_seven_first_is_jiaohui(self):
        titles = self._titles("关于教会的发展")
        self.assertEqual(len(titles), 7)
        self.assertEqual(titles[0], "教会")

    def test_local_church_three(self):
        self.assertEqual(len(self._titles("关于地方召会的发展")), 3)

    def test_recovery_three(self):
        self.assertEqual(len(self._titles("关于恢复的发展")), 3)

    def test_work_three(self):
        self.assertEqual(len(self._titles("关于工作的发展")), 3)

    def test_work_titles_single_each(self):
        for q in (
            "关于主恢复的工作的发展",
            "关于神中心的工作的发展",
            "关于基督的身位与工作的发展",
        ):
            titles = self._titles(q)
            self.assertEqual(len(titles), 1, q)

    def test_covenant_and_faith_alone(self):
        self.assertEqual(self._titles("关于约的发展"), ["约"])
        self.assertEqual(self._titles("关于信的发展"), ["信"])

    def test_church_life_still_one(self):
        self.assertEqual(self._titles("关于召会生活的发展"), ["召会生活"])

    def test_no_chain_that_spirit_not_pull_christ_row(self):
        """问那灵带出「基督是那灵」，但不连锁带出「基督」行的其它成员。"""
        titles = self._titles("关于那灵的发展")
        self.assertEqual(titles, ["那灵", "基督是那灵"])
        self.assertNotIn("基督的十字架", titles)
        self.assertNotIn("基督的复活", titles)
        # 问基督不带「那灵」行
        christ = self._titles("关于基督的发展")
        self.assertNotIn("那灵", christ)
        self.assertNotIn("基督是那灵", christ)

    def test_load_rejects_unknown_title(self):
        entries = [{"id": "1", "title": "甲", "aliases": ["甲"], "content": "x"}]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "co_bring.csv"
            p.write_text(
                "提问词,同时带出\n甲,甲、不存在的题目\n", encoding="utf-8-sig"
            )
            with self.assertRaises(CoBringError) as cm:
                load_co_bring(p, entries=entries)
            self.assertIn("不存在的题目", str(cm.exception))
            self.assertIn("第 2 行", str(cm.exception))

    def test_load_rejects_duplicate_query_word(self):
        entries = [
            {"id": "1", "title": "甲", "aliases": ["甲"], "content": "x"},
            {"id": "2", "title": "乙", "aliases": ["乙"], "content": "y"},
        ]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "co_bring.csv"
            p.write_text(
                "提问词,同时带出\n甲,甲、乙\n甲、丙,乙\n", encoding="utf-8-sig"
            )
            with self.assertRaises(CoBringError) as cm:
                load_co_bring(p, entries=entries)
            self.assertIn("重复", str(cm.exception))

    def test_missing_file_returns_empty_and_warns(self):
        """表文件不存在：空映射、警告日志；检索不报错，退回无表行为。"""
        missing = Path(tempfile.mkdtemp()) / "no_such_co_bring.csv"
        with self.assertLogs("advance.co_bring", level="WARNING") as cm:
            mapping = load_co_bring(missing, entries=_SAMPLE_ENTRIES)
        self.assertEqual(mapping, {})
        self.assertTrue(any("不存在" in m for m in cm.output))

        r = resolve_advance(
            "关于基督的发展",
            "基督",
            entries=_SAMPLE_ENTRIES,
            co_bring={},
        )
        self.assertEqual([h.title for h in r.hits], ["基督"])
        self.assertEqual(r.match_path, "A")


class TestAdvanceQuery(unittest.TestCase):
    def setUp(self):
        reset_catalog()

    def test_exact_prefers_over_partial(self):
        res = query_advance("圣经", entries=_SAMPLE_ENTRIES)
        self.assertEqual(res.mode, "list")
        titles = {h.title for h in res.hits}
        self.assertEqual(titles, {"圣经—神的话", "圣经的结晶意义"})

    def test_zero_hit(self):
        res = query_advance("火星人", entries=_SAMPLE_ENTRIES)
        self.assertEqual(res.mode, "none")

    def test_same_entry_not_duplicated(self):
        res = query_advance("国度", entries=_SAMPLE_ENTRIES)
        self.assertEqual(len(res.hits), 1)

    def test_de_norm_body_topic_hits_title_without_de(self):
        """基督的身体 ↔ 基督身体的异象：去「的」后正向命中；提示用原话主题。"""
        r = resolve_advance(
            "基督的身体的进展",
            "基督的身体",
            entries=_SAMPLE_ENTRIES,
        )
        self.assertEqual(r.match_path, "A")
        self.assertTrue(r.used_de_norm)
        self.assertEqual(r.tip, "按篇题匹配：基督的身体")
        self.assertEqual(r.topic, "基督的身体")
        self.assertIn("基督身体的异象", [h.title for h in r.hits])
        # 不应仅因短词「基督」走 C
        self.assertFalse(r.tip.startswith("问题中出现的篇题"))

    def test_de_norm_exact(self):
        self.assertEqual(strip_de_particle("神的经纶"), "神经纶")
        r = query_advance("神经纶", entries=_SAMPLE_ENTRIES)
        self.assertEqual(r.match_path, "A")
        self.assertTrue(r.used_de_norm)
        self.assertEqual(r.hits[0].title, "神的经纶")
        self.assertEqual(r.tip, "按篇题匹配：神经纶")

    def test_resolve_a_forward(self):
        r = resolve_advance("国度的进展", "国度", entries=_SAMPLE_ENTRIES)
        self.assertEqual(r.match_path, "A")
        self.assertEqual(r.tip, "按篇题匹配：国度")
        self.assertEqual(r.hits[0].title, "国度")
        self.assertFalse(r.used_de_norm)

    def test_resolve_b_strip_then_forward(self):
        r = resolve_advance(
            "关于圣经在职事信息中的进展",
            "圣经在职事信息中",
            entries=_SAMPLE_ENTRIES,
        )
        self.assertEqual(r.match_path, "B")
        self.assertEqual(r.topic, "圣经")
        self.assertEqual(r.tip, "按篇题匹配：圣经")
        self.assertGreaterEqual(len(r.hits), 1)

    def test_resolve_c_only_when_forward_zero(self):
        # 正向「火星人」零命中；问题里出现长篇题「帐幕与殿」≥3 → C 接受
        r = resolve_advance(
            "火星人请对照帐幕与殿的进展",
            "火星人",
            entries=_SAMPLE_ENTRIES,
            lexicon_names=_LEX_COVER,
        )
        self.assertEqual(r.match_path, "C")
        self.assertTrue(r.tip.startswith("问题中出现的篇题："))
        self.assertIn("帐幕与殿", [h.title for h in r.hits])

    def test_c_covering_rejects_misleading_shorts(self):
        """敌基督/基督教/…→基督，大聚会/家聚会→聚会：覆盖拒绝后零命中。"""
        cases = [
            "敌基督的进展",
            "基督教的进展",
            "吃基督的进展",
            "活基督的进展",
            "基督的死的进展",
            "基督的灵的进展",
            "大聚会的进展",
            "家聚会的进展",
        ]
        for q in cases:
            topic = match_advance_question(q)
            self.assertIsNotNone(topic, q)
            r = resolve_advance(
                q, topic, entries=_SAMPLE_ENTRIES, lexicon_names=_LEX_COVER
            )
            self.assertEqual(r.hits, [], msg=f"{q} topic={topic} path={r.match_path}")
            self.assertEqual(r.match_path, "", msg=q)

    def test_c_covering_allows_maximal_church_in_long_sentence(self):
        q = "请问从倪柝声到李常受召会的进展大概怎样"
        topic = match_advance_question(q)
        self.assertIsNotNone(topic)
        self.assertEqual(longest_covering_lexicon(q, "召会", _LEX_COVER), "召会")
        adv_keys = {k for e in _SAMPLE_ENTRIES for k in (e["title"], *e.get("aliases", []))}
        self.assertFalse(
            c_key_rejected_by_covering(q, "召会", _LEX_COVER, adv_keys)
        )
        r = resolve_advance(
            q, topic, entries=_SAMPLE_ENTRIES, lexicon_names=_LEX_COVER
        )
        self.assertEqual(r.match_path, "C")
        self.assertIn("召会", [h.title for h in r.hits])

    def test_unchanged_paths_a_b_norm(self):
        r1 = resolve_advance(
            "召会的进展", "召会", entries=_SAMPLE_ENTRIES, lexicon_names=_LEX_COVER
        )
        self.assertEqual(r1.match_path, "A")
        self.assertEqual([h.title for h in r1.hits], ["召会"])
        r2 = resolve_advance(
            "国度的进展", "国度", entries=_SAMPLE_ENTRIES, lexicon_names=_LEX_COVER
        )
        self.assertEqual(r2.match_path, "A")
        r3 = resolve_advance(
            "关于圣经在职事信息中的进展",
            "圣经在职事信息中",
            entries=_SAMPLE_ENTRIES,
            lexicon_names=_LEX_COVER,
        )
        self.assertEqual(r3.match_path, "B")
        r4 = resolve_advance(
            "基督的身体的进展",
            "基督的身体",
            entries=_SAMPLE_ENTRIES,
            lexicon_names=_LEX_COVER,
        )
        self.assertEqual(r4.match_path, "A")
        self.assertTrue(r4.used_de_norm)

    def test_c_rejects_short_key_when_topic_long(self):
        self.assertFalse(c_key_accepted("基督", "外星人想到基督"))
        self.assertTrue(c_key_accepted("基督", "基督"))
        self.assertTrue(c_key_accepted("帐幕与殿", "火星人"))
        # 问句无篇题/别名出现 → 零命中
        r = resolve_advance(
            "外星人的进展",
            "外星人",
            entries=_SAMPLE_ENTRIES,
            lexicon_names=_LEX_COVER,
        )
        self.assertEqual(r.match_path, "")
        self.assertEqual(r.hits, [])

    def test_c_longest_wins_and_dedupe(self):
        r = query_advance_reverse(
            "请看圣经—神的话的进展",
            topic="请看圣经—神的话",
            entries=_SAMPLE_ENTRIES,
            lexicon_names=_LEX_COVER,
        )
        self.assertEqual(r.match_path, "C")
        titles = [h.title for h in r.hits]
        self.assertIn("圣经—神的话", titles)
        self.assertNotIn("圣经的结晶意义", titles)
        self.assertEqual(titles.count("圣经—神的话"), 1)

    def test_c_not_when_a_hits(self):
        r = resolve_advance(
            "国度的进展", "国度", entries=_SAMPLE_ENTRIES, lexicon_names=_LEX_COVER
        )
        self.assertEqual(r.match_path, "A")
        self.assertFalse(r.tip.startswith("问题中出现的篇题"))

    def test_payload_tip_paths(self):
        a = resolve_advance(
            "国度的进展", "国度", entries=_SAMPLE_ENTRIES, lexicon_names=_LEX_COVER
        )
        self.assertEqual(a.as_event_payload()["tip"], "按篇题匹配：国度")
        c = query_advance_reverse(
            "请对照帐幕与殿看火星人",
            topic="火星人",
            entries=_SAMPLE_ENTRIES,
            lexicon_names=_LEX_COVER,
        )
        tip = c.as_event_payload()["tip"]
        self.assertTrue(tip.startswith("问题中出现的篇题："))
        self.assertIn("帐幕与殿", tip)


class TestAdvanceSelfCheck83(unittest.TestCase):
    """对 83 条每个 title/别名，「X的进展」「X进展」须命中本条。不过的如实列出。"""

    @classmethod
    def setUpClass(cls):
        reset_catalog()
        cls.entries = get_entries()
        cls.failures: list[str] = []
        for e in cls.entries:
            eid = str(e.get("id") or "")
            title = str(e.get("title") or "")
            keys = []
            if title:
                keys.append(("title", title))
            for a in e.get("aliases") or []:
                a = str(a).strip()
                if a and a not in {k for _, k in keys}:
                    keys.append(("alias", a))
            for kind, key in keys:
                for suffix in ("的进展", "进展"):
                    q = f"{key}{suffix}"
                    topic = match_advance_question(q)
                    if topic is None:
                        cls.failures.append(
                            f"未触发 | {kind}={key!r} | q={q!r} | id={eid} title={title!r}"
                        )
                        continue
                    r = resolve_advance(q, topic, entries=cls.entries)
                    hit_ids = {h.id for h in r.hits}
                    if eid not in hit_ids:
                        cls.failures.append(
                            f"未命中本条 | {kind}={key!r} | q={q!r} | topic={topic!r} "
                            f"| path={r.match_path!r} | hits={[h.title for h in r.hits]} "
                            f"| id={eid} title={title!r}"
                        )

    def test_all_titles_and_aliases_self_hit(self):
        self.assertGreaterEqual(len(self.entries), 83)
        if self.failures:
            msg = f"自检失败 {len(self.failures)} 条：\n" + "\n".join(self.failures[:80])
            if len(self.failures) > 80:
                msg += f"\n…共 {len(self.failures)} 条"
            # 如实列出；不断言必须 0——若有失败则测试失败并打印清单
            self.fail(msg)


class TestAdvanceRules(unittest.TestCase):
    def test_collection_beats_advance(self):
        out = apply_rule_plan("汇集国度的进展", "汇集国度的进展", _Deps())
        self.assertEqual(out.plan.source, "collection_rule")

    def test_advance_triggers_with_hits(self):
        with patch("advance.query.get_entries", return_value=_SAMPLE_ENTRIES):
            out = apply_rule_plan("国度的进展", "国度的进展", _Deps())
        self.assertEqual(out.plan.source, "advance_rule")
        self.assertEqual(out.plan.locator.advance_topic, "国度")

    def test_b_path_via_rules(self):
        with patch("advance.query.get_entries", return_value=_SAMPLE_ENTRIES):
            out = apply_rule_plan(
                "关于圣经在职事信息中的进展",
                "关于圣经在职事信息中的进展",
                _Deps(),
            )
        self.assertEqual(out.plan.source, "advance_rule")
        hit = [h for h in out.rule_hits if h.get("kind") == "advance"][0]
        self.assertEqual(hit.get("match_path"), "B")

    def test_body_de_norm_via_rules(self):
        with patch("advance.query.get_entries", return_value=_SAMPLE_ENTRIES):
            out = apply_rule_plan("基督的身体的进展", "基督的身体的进展", _Deps())
        self.assertEqual(out.plan.source, "advance_rule")
        hit = [h for h in out.rule_hits if h.get("kind") == "advance"][0]
        self.assertEqual(hit.get("match_path"), "A")

    def test_zero_hit_falls_through(self):
        with patch("advance.query.get_entries", return_value=_SAMPLE_ENTRIES):
            out = apply_rule_plan("火星人的进展", "火星人的进展", _Deps())
        if out.plan:
            self.assertNotEqual(getattr(out.plan, "source", None), "advance_rule")

    def test_should_not_cache(self):
        ctx = RequestContext(request_id="t", question_orig="国度的进展")
        ctx.plan = Plan(
            main_type=QType.发展.value,
            source="advance_rule",
            complex=False,
            subquestions=[SubQuestion(text="国度的进展", qtype=QType.发展.value)],
            understanding="按篇题匹配：国度",
            locator=Locator(advance_topic="国度"),
        )
        ctx.answer = Answer(text="")
        self.assertFalse(should_cache(ctx))


class TestAdvanceColloquialFrame(unittest.TestCase):
    """口语长问句：框架/收尾不影响命中，也不丢「同时带出」。

    对照基准：同一个说法直接问「X怎么进展？」的结果。
    """

    TEMPLATES = (
        "在职事信息里，{X}是怎么进展的？",
        "已过所有的信息当中，{X}怎么进展？",
        "关于{X}的真理，在职事信息和节期纲目里，是怎么进展的？",
        "我想了解一下，在已过的信息里，{X}是怎么发展的？",
        "请问在主恢复的信息里，{X}的亮光一路是怎么进展的？",
        "从倪弟兄到李弟兄，{X}是怎样一步步进展的？",
        "{X}这个启示，在职事信息里怎么发展？",
        "能不能说说{X}在各个阶段的进展？",
        "{X}在不同时期的信息里有什么进展？",
    )

    def setUp(self):
        reset_catalog()

    def _titles(self, q: str) -> list[str]:
        topic = match_advance_question(q)
        self.assertIsNotNone(topic, q)
        r = resolve_advance(q, topic)
        return [h.title for h in r.hits]

    def _assert_same_as_bare(self, word: str, *, skip=()):
        base = sorted(self._titles(f"{word}怎么进展？"))
        self.assertTrue(base, word)
        for i, tpl in enumerate(self.TEMPLATES, start=1):
            if i in skip:
                continue
            q = tpl.replace("{X}", word)
            self.assertEqual(sorted(self._titles(q)), base, q)

    def test_frame_and_tail_units(self):
        self.assertEqual(strip_question_frame("已过的信息当中，新约的职事"), "新约的职事")
        self.assertEqual(
            strip_question_frame("了解一下，在已过的信息里，新约的职事"), "新约的职事"
        )
        self.assertEqual(strip_question_frame("在职事信息里，职事"), "职事")
        self.assertEqual(strip_question_frame("已过的信息当中，主恢复"), "主恢复")
        self.assertEqual(strip_question_tail("新约的职事的亮光一路"), "新约的职事")
        self.assertEqual(strip_question_tail("新约的职事是怎样一步步"), "新约的职事")
        self.assertEqual(strip_question_tail("新约的职事在各个阶段"), "新约的职事")
        self.assertEqual(strip_question_tail("新约的职事的真理"), "新约的职事")
        # 单独的「真理」是篇题，不剥
        self.assertEqual(strip_question_tail("真理"), "真理")

    def test_modifier_stages_do_not_overstrip(self):
        stages = list(iter_modifier_stages("神圣的启示有什么"))
        self.assertEqual(stages[0], "神圣的启示")
        self.assertEqual(strip_advance_modifiers("神圣的启示有什么"), "神圣")

    def test_multi_groups_survive_all_templates(self):
        for word, n in (("基督", 8), ("召会", 7), ("教会", 7), ("身体", 7), ("生命", 5)):
            base = self._titles(f"{word}怎么进展？")
            self.assertEqual(len(base), n, word)
            self._assert_same_as_bare(word)

    def test_single_titles_stay_single_all_templates(self):
        for word in ("新约的职事", "神圣的启示", "神的经纶", "读经之路", "召会生活"):
            self.assertEqual(len(self._titles(f"{word}怎么进展？")), 1, word)
            self._assert_same_as_bare(word, skip=(7,) if word == "神圣的启示" else ())

    def test_short_forms_all_templates(self):
        for word in ("新约职事", "身位与工作", "人灵", "经纶", "丰满"):
            self._assert_same_as_bare(word)

    def test_generic_words_that_are_also_frame_words(self):
        # 「职事」「主恢复」「真理」既可能是主题也出现在框架里
        for word in ("职事", "主恢复", "真理"):
            self._assert_same_as_bare(word)

    def test_full_title_containing_frame_char(self):
        # 篇题本身含「在…里」，A 先行不被框架/修饰语破坏
        self._assert_same_as_bare("在神圣历史里神的行动")

    # ---- 口语长句：关键词锚定（K，路径记 C）与门闩 ----
    def test_scope_words_are_not_topics(self):
        """召会/主恢复/职事是「范围」时不当主题。"""
        work3 = {"主恢复的工作", "神中心的工作", "基督的身位与工作"}
        self.assertEqual(
            set(self._titles("在召会历史中，工作的亮光怎么一点一点往前进展？")), work3
        )
        church7 = {"召会", "教会", "地方召会", "召会是新人", "召会生活", "金灯台", "耶稣的见证"}
        self.assertEqual(
            set(self._titles("你能告诉我主恢复在召会上的进展吗？")), church7
        )
        self.assertEqual(set(self._titles("如何看召会在主恢复里的进展")), church7)
        self.assertEqual(
            set(self._titles("说到建造，主恢复的进展如何？")),
            {"基督身体的建造", "生命与建造", "神的建造"},
        )

    def test_modifier_nouns_are_not_topics(self):
        # 「这一项真理」的真理、「聚会讲到」的聚会、「我是新人」的新人都不是主题
        self.assertEqual(
            self._titles("国度这一项真理，主的恢复里有什么进展没有？"), ["国度"]
        )
        self.assertEqual(
            self._titles("最近聚会讲到末世论，想知道已过信息中它的发展"), ["末世论"]
        )
        self.assertEqual(
            self._titles("我是新人，信在已过的信息里怎么进展的，能简单说说吗"), ["信"]
        )
        self.assertEqual(
            set(self._titles("我最近在读事奉，想知道这方面的进展")),
            {"事奉主", "祭司体系的事奉"},
        )

    def test_peida_modifier_keeps_shiqu_title(self):
        """「配搭事奉」问的仍是事奉：不被「配搭事奉」词条挡掉，也不被范围词「职事（信息）」抢走。"""
        want = {"事奉主", "祭司体系的事奉"}
        for q in (
            "已过的职事信息里，是怎么讲配搭事奉的发展",
            "已过的职事信息里，配搭事奉是怎么进展的",
            "职事信息里怎么讲配搭事奉的进展",
            "配搭事奉的进展",
            "配搭事奉怎么进展",
        ):
            self.assertEqual(set(self._titles(q)), want, q)

    def test_everyday_words_do_not_hit(self):
        """短词在日常用语里（我的工作/建造工程/信仰生活…）不能命中篇题。"""
        for q in (
            "我的工作进展不太顺利，怎么办？",
            "这座建造工程的进展如何？",
            "他的信仰生活有进展吗？",
            "最近身体恢复得怎么样，有进展吗？",
            "弟兄的生命成长有进展了吗？",
        ):
            topic = match_advance_question(q)
            if topic is None:
                continue
            self.assertEqual(self._titles(q), [], q)

    def test_gate_soft_fazhan_tails_and_how_to_view(self):
        for q in (
            "想了解召会的发展过程，从倪弟兄那时到现在",
            "说说召会的发展脉络吧",
            "我很好奇召会是怎么一步一步发展过来的",
            "如何看召会在主恢复里的进展",
            "怎么看召会的进展",
        ):
            self.assertIsNotNone(match_advance_question(q), q)
        for q in (
            "召会的发展方向是什么？",
            "怎么才能在生命上有进展？",
            "如何实行才有进展？",
        ):
            self.assertIsNone(match_advance_question(q), q)

    def test_long_colloquial_topic_not_dropped_by_length(self):
        q = "想请教一下，复兴与基督的来临在倪柝声和李常受的职事里是怎么一步步发展的？"
        self.assertIsNotNone(match_advance_question(q))
        self.assertEqual(self._titles(q), ["新的复兴与基督的来临"])

    def test_noise_strip_keeps_every_title(self):
        """噪声词不能含任何篇题/别名字面（框架处理不改篇题本身；A 先行兜底）。"""
        from advance.parse import strip_noise

        allowed = {"在神圣历史里神的行动": "神圣历史里神的行动", "生命的认识": "生命的认识"}
        for e in get_entries():
            for k in (e["title"], *(e.get("aliases") or [])):
                self.assertEqual(strip_noise(k), allowed.get(k, k), k)


if __name__ == "__main__":
    unittest.main()
