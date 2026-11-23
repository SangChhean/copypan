# -*- coding: utf-8 -*-
"""feast_rule：年 + 特会别名 + 篇号。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from pipeline.step03_rules import (
    apply_rule_plan,
    match_feast_locator,
    resolve_ftta_ambiguous,
)
from tests._fast_hymn_env import attach_synth_to_deps, ensure_synth_lyrics_index

_ALIASES = _BACKEND / "config" / "feast_aliases.json"
_FEASTS = _BACKEND.parent / "data" / "lookups" / "feasts.json"


def _deps():
    from config import load_config_json

    class D:
        pass

    d = D()
    d.cfg = load_config_json("pipeline.json")
    d.bible = None
    if _FEASTS.is_file():
        d.feasts = json.loads(_FEASTS.read_text(encoding="utf-8"))
    else:
        d.feasts = [
            {"year": 2020, "month_code": "04", "name": "2020年夏季训练"},
            {"year": 2020, "month_code": "07", "name": "2020年冬季训练"},
            {"year": 2019, "month_code": "08", "name": "2019年安那翰春季全时间训练"},
            {"year": 2019, "month_code": "09", "name": "2019年安那翰秋季全时间训练"},
        ]
    attach_synth_to_deps(d)
    return d


class TestFeastRule(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_synth_lyrics_index()
        cls.deps = _deps()
        raw = json.loads(_ALIASES.read_text(encoding="utf-8"))
        cls.aliases = dict(raw.get("aliases") or {})
        cls.ambiguous = set(raw.get("ambiguous") or [])

    def test_alias_year_number_forms(self):
        cases = [
            ("2020年夏季训练第1篇", 2020, "04", 1),
            ("2020年夏训第1篇", 2020, "04", 1),
            ("二零二零年夏训第一篇", 2020, "04", 1),
            ("二〇二〇年冬季训练第3篇", 2020, "07", 3),
            ("请打开2020年夏季训练的纲目第1篇", 2020, "04", 1),
            ("调出2020年夏训第1篇", 2020, "04", 1),
        ]
        for q, y, mc, n in cases:
            with self.subTest(q=q):
                hit = match_feast_locator(q, deps=self.deps)
                self.assertIsNotNone(hit, q)
                self.assertEqual(hit[0], y)
                self.assertEqual(hit[1], mc)
                self.assertEqual(hit[3], n)
                o = apply_rule_plan(q, q, self.deps, bible=None)
                self.assertTrue(o.skip_llm, q)
                self.assertEqual(o.plan.source, "feast_rule")
                self.assertEqual(o.plan.locator.feast_year, y)
                self.assertEqual(o.plan.locator.feast_month, mc)
                self.assertEqual(o.plan.locator.message_number, n)

    def test_all_unique_aliases_hit_2020_summer_or_winter(self):
        """别名表中唯一后缀 × 年写法抽样。"""
        for alias, suffix in self.aliases.items():
            if "全时间" in suffix and "春" not in suffix and "秋" not in suffix:
                # 安那翰全时间训练：2020 无此场，用 1999 若表中有
                continue
            if suffix == "夏季训练":
                q = f"2020年{alias}第1篇"
                hit = match_feast_locator(q, deps=self.deps)
                self.assertIsNotNone(hit, q)
                self.assertEqual(hit[1], "04")
            elif suffix == "冬季训练":
                q = f"2020年{alias}第2篇"
                hit = match_feast_locator(q, deps=self.deps)
                self.assertIsNotNone(hit, q)
                self.assertEqual(hit[1], "07")

    def test_ambiguous_miss_except_ftta(self):
        """其它歧义别名仍不命中；全时间训练改走数据判断（见下）。"""
        for q in (
            "2020年感恩节第1篇",
            "2020年训练第1篇",
            "2020年安那翰训练第1篇",
        ):
            with self.subTest(q=q):
                self.assertIsNone(match_feast_locator(q, deps=self.deps), q)
                self.assertIsNone(resolve_ftta_ambiguous(q, deps=self.deps), q)

    def test_ftta_ambiguous_one_field(self):
        # 真实数据：2020 仅春季一场（08）
        q = "2020年全时间训练第1篇"
        self.assertIsNone(match_feast_locator(q, deps=self.deps))
        r = resolve_ftta_ambiguous(q, deps=self.deps)
        self.assertIsNotNone(r)
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["month_code"], "08")
        self.assertIn("春季", r.get("scope_note") or "")
        o = apply_rule_plan(q, q, self.deps, bible=None)
        self.assertTrue(o.skip_llm)
        self.assertFalse(o.early_done)
        self.assertEqual(o.plan.source, "feast_rule")
        self.assertEqual(o.plan.locator.feast_month, "08")
        self.assertIn("只有春季一场", o.plan.understanding)

    def test_ftta_ambiguous_two_fields(self):
        # 真实数据：2019 春+秋两场；文案点名场名
        q = "2019年全时间训练第1篇"
        r = resolve_ftta_ambiguous(q, deps=self.deps)
        self.assertEqual(r["status"], "ask")
        self.assertIn("安那翰春季全时间训练", r["message"])
        self.assertIn("安那翰秋季全时间训练", r["message"])
        o = apply_rule_plan(q, q, self.deps, bible=None)
        self.assertTrue(o.skip_llm)
        self.assertTrue(o.early_done)
        self.assertIn("「安那翰春季全时间训练」", o.answer_text)
        self.assertIn("「安那翰秋季全时间训练」", o.answer_text)
        self.assertIn("请指明", o.answer_text)

    def test_ftta_ambiguous_two_fields_1998_names_from_data(self):
        # 1998：场名春/秋与月码对调，文案以数据场名为准
        q = "1998年全时间训练第1篇"
        r = resolve_ftta_ambiguous(q, deps=self.deps)
        self.assertEqual(r["status"], "ask")
        self.assertIn("安那翰春季全时间训练", r["message"])
        self.assertIn("安那翰秋季全时间训练", r["message"])
        # 不应只写笼统「春季、秋季两场」而不点名
        self.assertNotEqual(r["message"], "1998 年有春季、秋季两场全时间训练，请指明")
        o = apply_rule_plan(q, q, self.deps, bible=None)
        self.assertTrue(o.early_done)
        self.assertIn("安那翰", o.answer_text)

    def test_ftta_ambiguous_none(self):
        # 表中无此年
        q = "2030年全时间训练第1篇"
        r = resolve_ftta_ambiguous(q, deps=self.deps)
        self.assertEqual(r["status"], "none")
        o = apply_rule_plan(q, q, self.deps, bible=None)
        self.assertTrue(o.early_done)
        self.assertIn("没有 2030 年的全时间训练", o.answer_text)

    def test_ftta_exception_year_no_season_word(self):
        # 1999：不分春秋，仅 08 一场
        q = "1999年全时间训练第1篇"
        r = resolve_ftta_ambiguous(q, deps=self.deps)
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["month_code"], "08")
        self.assertEqual(r["feast_name"], "1999年安那翰全时间训练")
        o = apply_rule_plan(q, q, self.deps, bible=None)
        self.assertTrue(o.skip_llm)
        self.assertEqual(o.plan.locator.feast_month, "08")

    def test_explicit_ftta_alias_still_works(self):
        q = "2019年安那翰春季全时间训练第1篇"
        hit = match_feast_locator(q, deps=self.deps)
        self.assertIsNotNone(hit)
        self.assertEqual(hit[1], "08")
        self.assertIsNone(resolve_ftta_ambiguous(q, deps=self.deps))

    def test_no_message_number_miss(self):
        for q in (
            "2020年夏季训练纲目",
            "请打开2020年夏训",
            "二零二零年冬训怎样讲",
        ):
            with self.subTest(q=q):
                self.assertIsNone(match_feast_locator(q, deps=self.deps), q)

    def test_traditional_year_feast(self):
        q = "二零二零年夏季訓練第1篇"
        hit = match_feast_locator(q, deps=self.deps)
        self.assertIsNotNone(hit)
        self.assertEqual(hit[0], 2020)
        self.assertEqual(hit[1], "04")


if __name__ == "__main__":
    unittest.main()
