# -*- coding: utf-8 -*-
"""life_rule：生命读经简称 + 篇号 → locator；歧义/无篇号不命中。"""

from __future__ import annotations

import csv
import json
import sys
import unittest
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from pipeline.step03_rules import (
    apply_rule_plan,
    life_ambiguous_aliases,
    match_life_locator,
    resolve_life_ambiguous,
    _load_life_aliases,
)
from tests._fast_hymn_env import attach_synth_to_deps, ensure_synth_lyrics_index

_ALIASES = _BACKEND / "config" / "life_book_aliases.json"
_DRAFT = _BACKEND / "tools" / "inputs" / "dev_questions_draft.csv"


def _deps():
    from config import load_config_json

    class D:
        pass

    d = D()
    d.cfg = load_config_json("pipeline.json")
    d.bible = None
    attach_synth_to_deps(d)
    return d


class TestLifeRule(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_synth_lyrics_index()
        cls.deps = _deps()
        from retrieval.life_alias_table import load_built_pairs

        load_built_pairs.cache_clear()
        _load_life_aliases.cache_clear()
        raw = json.loads(_ALIASES.read_text(encoding="utf-8"))
        cls.books = list(raw["books"])
        assert len(cls.books) == 63
        cls.ambiguous = set(raw.get("ambiguous") or [])

    def test_alias_table_covers_63_and_no_ambiguous_keys(self):
        pairs, amb = _load_life_aliases()
        self.assertEqual(amb, frozenset(self.ambiguous))
        canons = {c for _, c in pairs}
        self.assertEqual(len(canons), 63)
        for a, _ in pairs:
            self.assertNotIn(a, self.ambiguous)
        # 66 标准简称均在表中（合卷上下共享同一 life canon）
        from retrieval.life_alias_table import STD66_ABBR_EN

        alias_set = {a for a, _ in pairs}
        for abbr, _en in STD66_ABBR_EN:
            self.assertIn(abbr, alias_set, abbr)
        self.assertNotIn("弗所书", alias_set)

    def test_exhaustive_aliases_and_number_forms(self):
        """63 卷 × 全称/简称 × 篇号写法（13/十三/第一篇）× 语序 → locator 正确。"""
        n_ok = 0
        for row in self.books:
            canon = row["canonical"]
            aliases = list(row["aliases"])
            self.assertIn(canon, aliases)
            for alias in aliases:
                cases = [
                    (f"{alias}生命读经第13篇", 13),
                    (f"生命读经{alias}第13篇", 13),
                    (f"{alias}生命读经第十三篇", 13),
                    (f"{alias}生命读经第一篇", 1),
                ]
                # 已含「生命读经」的全称别名避免「…生命读经生命读经…」
                if alias.endswith("生命读经"):
                    cases = [
                        (f"{alias}第13篇", 13),
                        (f"{alias}第十三篇", 13),
                        (f"{alias}第一篇", 1),
                    ]
                for q, want_n in cases:
                    with self.subTest(q=q):
                        hit = match_life_locator(q)
                        self.assertIsNotNone(hit, q)
                        book, num, _als = hit
                        self.assertEqual(book, canon)
                        self.assertEqual(num, want_n)
                        n_ok += 1
        self.assertGreater(n_ok, 500)

    def test_std66_abbr_life_second_message(self):
        from retrieval.life_alias_table import STD66_ABBR_EN, life_canonical_for_std, _load_life_titles

        titles = _load_life_titles()
        for abbr, _en in STD66_ABBR_EN:
            q = f"{abbr}生命读经第2篇"
            with self.subTest(q=q):
                hit = match_life_locator(q)
                self.assertIsNotNone(hit, q)
                want = life_canonical_for_std(abbr, titles)
                self.assertEqual(hit[0], want)
                self.assertEqual(hit[1], 2)

    def test_key_abbr_samples_and_full_title(self):
        cases = [
            ("弗生命读经第2篇", "以弗所书生命读经", 2),
            ("弗生命读经第二篇", "以弗所书生命读经", 2),
            ("罗生命读经第13篇", "罗马书生命读经", 13),
            ("林前生命读经第1篇", "哥林多前书生命读经", 1),
            ("约壹生命读经第1篇", "约翰一书生命读经", 1),
            ("以弗所书生命读经第2篇", "以弗所书生命读经", 2),
        ]
        for q, canon, num in cases:
            with self.subTest(q=q):
                hit = match_life_locator(q)
                self.assertIsNotNone(hit, q)
                self.assertEqual(hit[0], canon)
                self.assertEqual(hit[1], num)

    def test_apply_rule_plan_skip_llm_samples(self):
        samples = [
            ("罗马书生命读经第13篇", "罗马书生命读经", 13),
            ("罗马生命读经第三篇", "罗马书生命读经", 3),
            ("生命读经以弗所书第1篇", "以弗所书生命读经", 1),
            ("约翰福音生命读经第一篇", "约翰福音生命读经", 1),
            ("列王记生命读经第十三篇", "列王纪生命读经", 13),
            ("弗生命读经第2篇", "以弗所书生命读经", 2),
        ]
        for q, canon, num in samples:
            with self.subTest(q=q):
                o = apply_rule_plan(q, q, self.deps, bible=None)
                self.assertTrue(o.skip_llm, q)
                self.assertEqual(o.plan.source, "life_rule")
                self.assertEqual(o.plan.main_type, "生命读经")
                self.assertEqual(o.plan.locator.book_title, canon)
                self.assertEqual(o.plan.locator.message_number, num)

    def test_ambiguous_short_names_miss_locator_but_tip(self):
        for name in ("约翰", "哥林多", "帖撒罗尼迦", "提摩太", "彼得", "耶利米", "林"):
            q = f"{name}生命读经第3篇"
            with self.subTest(q=q):
                self.assertIsNone(match_life_locator(q))
                tip = resolve_life_ambiguous(q, deps=self.deps)
                self.assertIsNotNone(tip, q)
                self.assertEqual(tip["bare"], name)
                self.assertIn("请指明", tip["message"])
                self.assertTrue(any("第3篇" in s for s in tip["suggestions"]))
                o = apply_rule_plan(q, q, self.deps, bible=None)
                self.assertTrue(o.early_done, q)
                self.assertTrue(o.skip_llm, q)
                self.assertIn("请指明", o.answer_text)
                self.assertTrue(
                    any(h.get("kind") == "life_ambiguous" for h in o.rule_hits),
                    q,
                )

    def test_ambiguous_john_with_and_without_msg(self):
        q1 = "约翰生命读经第3篇"
        tip1 = resolve_life_ambiguous(q1, deps=self.deps)
        self.assertIsNotNone(tip1)
        self.assertIn("约翰福音生命读经第3篇", tip1["message"])
        self.assertIn("约翰壹书生命读经第3篇", tip1["message"])
        q2 = "约翰生命读经"
        tip2 = resolve_life_ambiguous(q2, deps=self.deps)
        self.assertIsNotNone(tip2)
        self.assertIn("约翰福音生命读经", tip2["message"])
        self.assertTrue(all(s.endswith("生命读经") for s in tip2["suggestions"]))
        self.assertTrue(all("第" not in s for s in tip2["suggestions"]))
        o2 = apply_rule_plan(q2, q2, self.deps, bible=None)
        self.assertTrue(o2.early_done)
        self.assertIn("请指明", o2.answer_text)

    def test_volume_form_aliases_including_corinthian_yishu(self):
        """卷号异体：约翰一/壹…与哥林多一书（勿误命中约书亚）。"""
        cases = [
            ("约翰一书生命读经第1篇", "约翰一书生命读经", 1),
            ("约翰壹书生命读经第1篇", "约翰一书生命读经", 1),
            ("约翰二书生命读经第1篇", "约翰二书生命读经", 1),
            ("约翰贰书生命读经第1篇", "约翰二书生命读经", 1),
            ("约翰三书生命读经第1篇", "约翰三书生命读经", 1),
            ("约翰叁书生命读经第1篇", "约翰三书生命读经", 1),
            ("约壹生命读经第1篇", "约翰一书生命读经", 1),
            ("约一生命读经第1篇", "约翰一书生命读经", 1),
            ("哥林多前书生命读经第1篇", "哥林多前书生命读经", 1),
            ("哥林多一书生命读经第1篇", "哥林多前书生命读经", 1),
            ("林前生命读经第1篇", "哥林多前书生命读经", 1),
        ]
        for q, canon, num in cases:
            with self.subTest(q=q):
                hit = match_life_locator(q)
                self.assertIsNotNone(hit, q)
                self.assertEqual(hit[0], canon, q)
                self.assertEqual(hit[1], num, q)
                o = apply_rule_plan(q, q, self.deps, bible=None)
                self.assertTrue(o.skip_llm, q)
                self.assertEqual(o.plan.locator.book_title, canon)
                self.assertEqual(o.plan.locator.message_number, num)

    def test_no_message_number_miss(self):
        for q in (
            "罗马书生命读经里怎么讲称义",
            "以弗所生命读经讲建造",
            "生命读经罗马书怎么说",
        ):
            with self.subTest(q=q):
                self.assertIsNone(match_life_locator(q))

    def test_message_out_of_range_still_locates(self):
        q = "罗马书生命读经第99篇"
        hit = match_life_locator(q)
        self.assertEqual(hit[0], "罗马书生命读经")
        self.assertEqual(hit[1], 99)
        o = apply_rule_plan(q, q, self.deps, bible=None)
        self.assertTrue(o.skip_llm)
        self.assertEqual(o.plan.locator.message_number, 99)

    def test_substantive_question_records_hit_but_no_skip(self):
        q = "罗马书生命读经第13篇是什么意思"
        hit = match_life_locator(q)
        self.assertIsNotNone(hit)
        o = apply_rule_plan(q, q, self.deps, bible=None)
        self.assertTrue(any(h.get("kind") == "life" for h in o.rule_hits))
        self.assertFalse(o.skip_llm)

    def test_draft_questions_no_false_life_rule(self):
        """从 draft 抽 20 条一般问句：match_life_locator 命中数应为 0。"""
        if not _DRAFT.is_file():
            self.skipTest("缺 tools/inputs/dev_questions_draft.csv")
        rows: list[str] = []
        with _DRAFT.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                q = (row.get("问题") or "").strip()
                rid = (row.get("id") or "").strip()
                if not q or rid.startswith("_"):
                    continue
                rows.append(q)
                if len(rows) >= 20:
                    break
        self.assertEqual(len(rows), 20)
        hits = [q for q in rows if match_life_locator(q)]
        self.assertEqual(hits, [], msg=f"误命中: {hits}")

    def test_life_ambiguous_export(self):
        amb = life_ambiguous_aliases()
        for name in ("约翰", "哥林多", "帖撒罗尼迦", "提摩太", "彼得"):
            self.assertIn(name, amb)

    def test_expanded_number_and_connector_forms(self):
        """扩展篇号写法、的/之、请求词、3.0「章」示例。"""
        cases = [
            ("以弗所书生命读经第11篇", "以弗所书生命读经", 11),
            ("以弗所书生命读经11篇", "以弗所书生命读经", 11),
            ("以弗所书生命读经第十一篇", "以弗所书生命读经", 11),
            ("以弗所书生命读经十一篇", "以弗所书生命读经", 11),
            ("以弗所书生命读经第 11 篇", "以弗所书生命读经", 11),
            ("以弗所书生命读经第１１篇", "以弗所书生命读经", 11),
            ("以弗所书生命读经第11", "以弗所书生命读经", 11),
            ("以弗所书生命读经11", "以弗所书生命读经", 11),
            ("以弗所书的生命读经第11篇", "以弗所书生命读经", 11),
            ("以弗所书之生命读经第11篇", "以弗所书生命读经", 11),
            ("生命读经以弗所书第11篇", "以弗所书生命读经", 11),
            ("请给我以弗所书生命读经第11篇", "以弗所书生命读经", 11),
            ("调出罗马生命读经第三篇", "罗马书生命读经", 3),
            ("看一下罗马书生命读经第13篇", "罗马书生命读经", 13),
            ("打开以弗所生命读经第11篇的内容", "以弗所书生命读经", 11),
            ("出埃及生命读经第二章", "出埃及记生命读经", 2),
            ("约翰福音生命读经第一章", "约翰福音生命读经", 1),
        ]
        for q, canon, num in cases:
            with self.subTest(q=q):
                hit = match_life_locator(q)
                self.assertIsNotNone(hit, q)
                self.assertEqual(hit[0], canon)
                self.assertEqual(hit[1], num)
                o = apply_rule_plan(q, q, self.deps, bible=None)
                self.assertTrue(o.skip_llm, q)
                self.assertEqual(o.plan.locator.book_title, canon)
                self.assertEqual(o.plan.locator.message_number, num)

    def test_traditional_opencc_inside_life_rule(self):
        """life_rule 内 OpenCC 繁→简；兩种语序均命中。"""
        cases = [
            ("以弗所書生命讀經第11篇", "以弗所书生命读经", 11),
            ("生命讀經 以弗所書 第11篇", "以弗所书生命读经", 11),
            ("生命讀經以弗所書的第11篇", "以弗所书生命读经", 11),
            ("羅馬書生命讀經第十三篇", "罗马书生命读经", 13),
        ]
        for q, canon, num in cases:
            with self.subTest(q=q):
                hit = match_life_locator(q)
                self.assertIsNotNone(hit, q)
                self.assertEqual(hit[0], canon)
                self.assertEqual(hit[1], num)
                o = apply_rule_plan(q, q, self.deps, bible=None)
                self.assertTrue(o.skip_llm, q)
                self.assertEqual(o.plan.source, "life_rule")

    def test_both_orders_all_canonical_titles(self):
        """两种顺序 × 63 卷全称；空格/的 有无。"""
        n_ok = 0
        for row in self.books:
            canon = row["canonical"]
            base = row["base"]
            variants = [
                f"{base}生命读经第11篇",
                f"{base} 生命读经 第11篇",
                f"{base}的生命读经第11篇",
                f"生命读经{base}第11篇",
                f"生命读经 {base} 第11篇",
                f"生命读经{base}的第11篇",
                f"生命读经 {base}的 第11篇",
            ]
            for q in variants:
                with self.subTest(q=q):
                    hit = match_life_locator(q)
                    self.assertIsNotNone(hit, q)
                    self.assertEqual(hit[0], canon)
                    self.assertEqual(hit[1], 11)
                    n_ok += 1
        self.assertEqual(n_ok, 63 * 7)

    def test_both_orders_short_alias_sample(self):
        samples = [
            ("罗马 生命读经 第3篇", "罗马书生命读经", 3),
            ("生命读经 罗马 第3篇", "罗马书生命读经", 3),
            ("以弗所的生命读经第11篇", "以弗所书生命读经", 11),
            ("生命读经以弗所的第11篇", "以弗所书生命读经", 11),
            ("出埃及生命读经第二章", "出埃及记生命读经", 2),
            ("生命读经出埃及第二章", "出埃及记生命读经", 2),
        ]
        for q, canon, num in samples:
            with self.subTest(q=q):
                hit = match_life_locator(q)
                self.assertIsNotNone(hit, q)
                self.assertEqual(hit[0], canon)
                self.assertEqual(hit[1], num)

    def test_traditional_all_canonical_titles(self):
        """63 卷全称繁体 + 生命讀經 + 篇号（两种语序抽样：书前 / 读经前）。"""
        from pipeline.step03_rules import _life_to_simplified

        for row in self.books:
            canon = row["canonical"]
            base = row["base"]
            # 经 OpenCC 再拼繁体问句：用 s2t 生成繁体全称
            try:
                from opencc import OpenCC

                s2t = OpenCC("s2t").convert
            except Exception:
                self.skipTest("OpenCC 不可用")
            base_tw = s2t(base)
            life_tw = "生命讀經"
            for q, num in (
                (f"{base_tw}{life_tw}第11篇", 11),
                (f"{life_tw}{base_tw}第11篇", 11),
                (f"{life_tw} {base_tw} 第11篇", 11),
            ):
                with self.subTest(q=q):
                    self.assertEqual(_life_to_simplified(base_tw), base)
                    hit = match_life_locator(q)
                    self.assertIsNotNone(hit, q)
                    self.assertEqual(hit[0], canon)
                    self.assertEqual(hit[1], num)

    def test_negative_forms_miss(self):
        for q in (
            "以弗所书第11篇",  # 无「生命读经」
            "以弗所书生命读经第1-3篇",
            "以弗所书生命读经第1至3篇",
            "约翰生命读经第11篇",  # 歧义简称
            "哥林多生命读经第1篇",
        ):
            with self.subTest(q=q):
                self.assertIsNone(match_life_locator(q), q)

    def test_content_questions_hit_status_report_only(self):
        """带内容问句：只报告命中情况，不改规则。"""
        # match 层会认出 locator；是否 skip_llm 取决于纯出处/阻断词
        q1 = "以弗所生命读经第11篇讲了什么"
        q2 = "以弗所生命读经第11篇怎样讲到召会"
        self.assertIsNotNone(match_life_locator(q1))
        self.assertIsNotNone(match_life_locator(q2))
        o1 = apply_rule_plan(q1, q1, self.deps, bible=None)
        o2 = apply_rule_plan(q2, q2, self.deps, bible=None)
        # 留给报告：断言「有 life hit」即可
        self.assertTrue(any(h.get("kind") == "life" for h in o1.rule_hits))
        self.assertTrue(any(h.get("kind") == "life" for h in o2.rule_hits))
        # 记录 skip 状态供人工看（不强制改行为）
        self.assertIsInstance(o1.skip_llm, bool)
        self.assertIsInstance(o2.skip_llm, bool)


if __name__ == "__main__":
    unittest.main()
