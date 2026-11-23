# -*- coding: utf-8 -*-
"""notes_rule：注解/注释/脚注 + 经节 → main_type=注解；不走 map_note。"""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from pipeline.step03_rules import apply_rule_plan, match_notes_refs, match_single_note
from scripture.normalize import parse_refs
from scripture.verse_payload import (
    apply_note_num_filter,
    build_verse_data,
    strip_crossrefs_for_notes,
)
from tests._fast_hymn_env import attach_synth_to_deps, ensure_synth_lyrics_index

_BIBLE = _BACKEND.parent / "data" / "bible_data"


def _deps(*, with_bible: bool = True):
    from config import load_config_json

    class D:
        pass

    d = D()
    d.cfg = load_config_json("pipeline.json")
    d.bible = None
    if with_bible and _BIBLE.is_dir():
        from scripture.bible_text import BibleText

        d.bible = BibleText(_BIBLE)
    attach_synth_to_deps(d)
    return d


@unittest.skipUnless(_BIBLE.is_dir(), "bible_data 未就绪")
class TestNotesRule(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_synth_lyrics_index()
        cls.deps = _deps()
        cls.bible = cls.deps.bible

    def test_trigger_notes_markers(self):
        for q in (
            "约三16注解",
            "约翰三章十六节的注释",
            "请给出约三16脚注",
            "约三16的注解",
        ):
            with self.subTest(q=q):
                refs = match_notes_refs(q, bible=self.bible)
                self.assertIsNotNone(refs, q)
                o = apply_rule_plan(q, q, self.deps, bible=self.bible)
                self.assertTrue(o.skip_llm, q)
                self.assertEqual(o.plan.main_type, "注解", q)
                self.assertEqual(o.plan.source, "notes_rule", q)

    def test_pure_verse_stays_scripture(self):
        for q in ("约三16", "约翰福音三章十六节", "罗八28～30"):
            with self.subTest(q=q):
                self.assertIsNone(match_notes_refs(q, bible=self.bible), q)
                o = apply_rule_plan(q, q, self.deps, bible=self.bible)
                self.assertTrue(o.skip_llm, q)
                self.assertEqual(o.plan.main_type, "经文", q)

    def test_notes_with_extra_question_does_not_skip_llm(self):
        q = "约三16的注解和神的爱有什么关系"
        refs = match_notes_refs(q, bible=self.bible)
        self.assertIsNotNone(refs)
        o = apply_rule_plan(q, q, self.deps, bible=self.bible)
        # 有实质问句 → 不 skip；若仍被其他规则吞掉则至少不是 notes_rule skip
        if o.skip_llm and o.plan and o.plan.source == "notes_rule":
            self.fail("带实质问句不应由 notes_rule skip_llm")

    def test_no_map_note_access_on_notes_retrieve(self):
        from pipeline import step06_retrieve
        from pipeline.schemas import Locator, Plan, SubQuestion
        from retrieval.targeted import TargetedFetcher

        plan = Plan(
            main_type="注解",
            source="notes_rule",
            complex=False,
            subquestions=[SubQuestion(text="约三16注解", qtype="注解")],
            understanding="规则识别注解",
            locator=Locator(scripture="约三16"),
        )
        ctx = SimpleNamespace(plan=plan, question="约三16注解", lyrics_status=None)
        ctx.record = lambda *a, **k: None

        fetcher = TargetedFetcher(es=MagicMock(), bible=self.bible)
        search_mock = MagicMock(side_effect=AssertionError("注解路径不应访问 ES/map_note"))
        fetcher.es.search = search_mock
        fetcher._search = MagicMock(side_effect=AssertionError("注解路径不应 _search"))

        class Deps:
            pass

        deps = Deps()
        deps.bible = self.bible
        deps.cfg = self.deps.cfg
        deps.targeted = fetcher

        out = asyncio.run(step06_retrieve.run_targeted(ctx, deps))
        self.assertEqual(out.get("status"), "ok")
        self.assertTrue(out.get("blocks"))
        self.assertEqual((out.get("meta") or {}).get("mode"), "by_verse")
        search_mock.assert_not_called()

    def test_english_footnote_field_present(self):
        from retrieval.targeted import TargetedFetcher

        f = TargetedFetcher(None, bible=self.bible)
        r = f.footnotes_for(parse_refs("创三1", bible=self.bible)[0])
        self.assertEqual(r.status, "ok")
        self.assertTrue(any((b.get("text_en") or "").strip() for b in r.blocks))
        # verse_data 行内 footnotes[].en 供前端英视图直用
        row = self.bible.get_verse(1, 3, 1)
        self.assertTrue(row)
        ens = [fn.get("en") for fn in (row.get("footnotes") or []) if fn.get("en")]
        self.assertTrue(ens)

    def test_verse_payload_carries_multilang_book_names(self):
        """卷级 name_big5/name_en 带到 verse 行，供标题随语言切换。"""
        john = self.bible.get_verse(43, 3, 16)
        self.assertEqual(john.get("name_gb"), "约翰福音")
        self.assertEqual(john.get("name_big5"), "約翰福音")
        self.assertEqual(john.get("name_en"), "John")
        gen = self.bible.get_verse(1, 1, 1)
        self.assertEqual(gen.get("name_en"), "Genesis")
        refs = parse_refs("约三16-17", bible=self.bible)
        vd = build_verse_data(bible=self.bible, refs=refs)
        self.assertIn("verses", vd)
        self.assertEqual(vd["verses"][0].get("name_en"), "John")

    def test_scripture_caps_on_large_notes(self):
        from retrieval.targeted import TargetedFetcher, scripture_caps

        _, max_v = scripture_caps()
        refs = parse_refs("诗篇一百十九篇", bible=self.bible)
        self.assertTrue(refs)
        f = TargetedFetcher(None, bible=self.bible)
        # 强制小上限以验证截断
        with patch("retrieval.targeted.scripture_caps", return_value=(10, 5)):
            r2 = f.footnotes_for(refs[0])
            self.assertTrue(r2.meta.get("truncated"))
            self.assertEqual(r2.meta.get("returned_verses"), 5)
            self.assertGreater(r2.meta.get("requested_verses") or 0, 5)
            verses = {b.get("verse") for b in r2.blocks}
            self.assertTrue(verses)
            self.assertLessEqual(max(verses), 5)

        vd = build_verse_data(bible=self.bible, refs=refs, max_verses=5)
        self.assertIsNotNone(vd)
        self.assertIn("verses", vd)
        self.assertLessEqual(len(vd["verses"]), 5)
        self.assertTrue(vd.get("truncated"))
        _ = max_v  # 文档：默认上限来自 scripture_caps

    def test_display_flags_shape_for_notes(self):
        """注解：显示经文原文，隐藏串珠/原文对照/职事。"""
        refs = parse_refs("约三16", bible=self.bible)
        vd = build_verse_data(bible=self.bible, refs=refs)
        self.assertIsNotNone(vd)

        disp = {
            "notes_only": True,
            "hide_verse_text": False,
            "hide_biblehub": True,
            "hide_ministry": True,
            "hide_crossrefs": True,
        }
        payload = dict(vd) if isinstance(vd, dict) else {"verse": vd}
        payload["display"] = disp
        payload = strip_crossrefs_for_notes(payload)
        self.assertFalse(payload["display"]["hide_verse_text"])
        self.assertTrue(payload["display"]["hide_ministry"])
        self.assertTrue(payload["display"]["hide_crossrefs"])
        self.assertEqual(payload.get("crossrefs") or [], [])
        self.assertTrue(
            (payload.get("text_gb") or "").strip() or (payload.get("text") or "").strip()
        )
        self.assertIn("footnotes", payload)

    def test_strip_crossrefs_keeps_verse_and_notes(self):
        refs = parse_refs("约三16", bible=self.bible)
        vd = build_verse_data(bible=self.bible, refs=refs)
        self.assertIsNotNone(vd)
        out = strip_crossrefs_for_notes(dict(vd))
        self.assertTrue((out.get("text_gb") or "").strip() or (out.get("text") or "").strip())
        self.assertTrue(out.get("footnotes"))
        self.assertEqual(out.get("crossrefs") or [], [])

    def test_single_note_num_triggers(self):
        cases = (
            "约三16注1",
            "约3:16注一",
            "约翰福音3:16的注释2",
            "约三16 注1",
        )
        for q in cases:
            with self.subTest(q=q):
                hit = match_single_note(q, bible=self.bible)
                self.assertIsNotNone(hit, q)
                o = apply_rule_plan(q, q, self.deps, bible=self.bible)
                self.assertTrue(o.skip_llm, q)
                self.assertFalse(o.early_done, q)
                self.assertEqual(o.plan.main_type, "注解", q)
                self.assertEqual(o.plan.source, "notes_rule", q)
                self.assertIsNotNone(o.plan.locator.note_num, q)
                self.assertGreaterEqual(o.plan.locator.note_num, 1, q)

    def test_single_note_out_of_range(self):
        q = "约三16注99"
        o = apply_rule_plan(q, q, self.deps, bible=self.bible)
        self.assertTrue(o.skip_llm)
        self.assertTrue(o.early_done)
        self.assertIn("只有", o.answer_text)
        self.assertIn("没有第99条", o.answer_text)
        self.assertNotIn("交给模型", o.answer_text)

    def test_range_plus_note_num_does_not_hit_single(self):
        q = "约三16-17注1"
        self.assertIsNone(match_single_note(q, bible=self.bible))
        # 无「注解」整词 → 不走全部注解规则；也不应被 notes_rule skip
        o = apply_rule_plan(q, q, self.deps, bible=self.bible)
        if o.skip_llm and o.plan and o.plan.source == "notes_rule":
            self.fail("范围+注N 不应命中单条 notes_rule")

    def test_all_notes_and_pure_verse_unchanged(self):
        o_all = apply_rule_plan("约三16注解", "约三16注解", self.deps, bible=self.bible)
        self.assertEqual(o_all.plan.main_type, "注解")
        self.assertIsNone(o_all.plan.locator.note_num)
        o_v = apply_rule_plan("约三16", "约三16", self.deps, bible=self.bible)
        self.assertEqual(o_v.plan.main_type, "经文")

    def test_note_num_filter_strips_other_notes_and_crossrefs(self):
        refs = parse_refs("约三16", bible=self.bible)
        vd = build_verse_data(bible=self.bible, refs=refs)
        self.assertIsNotNone(vd)
        filtered = apply_note_num_filter(dict(vd), 1)
        fns = filtered.get("footnotes") or []
        self.assertEqual(len(fns), 1)
        self.assertEqual(int(fns[0].get("num")), 1)
        self.assertEqual(filtered.get("crossrefs") or [], [])
        self.assertTrue((filtered.get("display") or {}).get("hide_crossrefs"))
        # 单条注N 仍保留经文原文
        self.assertTrue(
            (filtered.get("text_gb") or "").strip() or (filtered.get("text") or "").strip()
        )

    def test_oob_note_tip_only_no_verse_payload(self):
        """越界提示：early_done 提示文案；orchestrator 早退不发 verse_data。"""
        q = "约三16注99"
        o = apply_rule_plan(q, q, self.deps, bible=self.bible)
        self.assertTrue(o.early_done)
        self.assertTrue(o.skip_llm)
        self.assertIn("只有", o.answer_text)
        self.assertIn("没有第99条", o.answer_text)


if __name__ == "__main__":
    unittest.main()
