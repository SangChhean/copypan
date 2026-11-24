# -*- coding: utf-8 -*-
"""进展：合并与别名、A/B/C 匹配、去「的」归一、C 收紧、触发、自检。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

_BACKEND = Path(__file__).resolve().parents[1]
_QA4 = _BACKEND.parent
_TOOLS = _QA4 / "tools"
for p in (_BACKEND, str(_TOOLS)):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from advance.catalog import get_entries, reset_catalog
from advance.parse import (
    extract_advance_topic,
    match_advance_question,
    strip_advance_modifiers,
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


if __name__ == "__main__":
    unittest.main()
