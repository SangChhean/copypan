# -*- coding: utf-8 -*-
"""话题注解：篇题匹配整篇纲目（规则 / 规范化 / 拼回 / tip_only / 假 ES）。"""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from pipeline.step03_rules import apply_rule_plan, match_topic_notes
from retrieval.topic_notes import (
    AssembleError,
    assemble_message_text,
    base_title,
    build_catalog_from_docs,
    catalog_ready,
    catalog_status,
    clean_topic,
    core_title,
    ensure_catalog,
    match_topic_to_messages,
    message_to_direct_block,
    normalize_topic,
    reset_catalog_for_tests,
    search_topic_notes,
    series_ord,
    set_catalog_for_tests,
    topic_notes_params,
)
from retrieval.fake import FakeSearchES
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


def _chunk(cid, book, title, mno, text, *, header=True):
    head = f"圣经真理题库，某系列　第{mno}篇　{title}\n\n" if header else ""
    return {
        "chunk_id": cid,
        "book_title": book,
        "message_title": title if title.startswith("第") else f"第{mno}篇　{title}",
        "message_number": mno,
        "text": head + text,
        "source_zh": "（恢复本圣经，约三16，注1）",
    }


def _sample_catalog():
    book_love = "圣经真理题库，第七系列　三一神，三一神的属性，爱"
    book_life = "圣经真理题库，第八系列　基督，祂的身位，对信徒"
    docs = [
        _chunk(
            "map_note_75-7-1_c1",
            book_love,
            "第五篇　神的爱（一）",
            5,
            "壹　神就是爱—【约壹四8注1】：\n一　神的爱是祂的素质。\n1　这爱是永远的。",
        ),
        _chunk(
            "map_note_75-7-1_c2",
            book_love,
            "第五篇　神的爱（一）",
            5,
            "二　信徒享受神的爱。",
        ),
        _chunk(
            "map_note_75-7-2_c1",
            book_love,
            "第六篇　神的爱（二）",
            6,
            "壹　神的爱显于差遣祂的儿子。",
        ),
        _chunk(
            "map_note_75-8-1_c1",
            book_life,
            "第九篇　生命（一）",
            9,
            "壹　生命就是神自己。",
        ),
        _chunk(
            "map_note_75-8-2_c1",
            book_life,
            "第十篇　生命（二）",
            10,
            "壹　生命的长大。",
        ),
        _chunk(
            "map_note_75-8-3_c1",
            "圣经真理题库，第八系列　基督，享受基督",
            "第十七篇　基督的爱",
            17,
            "壹　基督的爱激励我们。",
        ),
        # 称义：contains；另塞「生命的启示」不应排在称义相关前面
        _chunk(
            "map_note_j-1_c1",
            "圣经真理题库，第九系列　称义",
            "第二十二篇　蒙神称义",
            22,
            "壹　蒙神称义。",
        ),
        _chunk(
            "map_note_j-2_c1",
            "圣经真理题库，第十一系列　称义续",
            "第三篇　因信得称义（一）",
            3,
            "壹　因信。",
        ),
        _chunk(
            "map_note_j-3_c1",
            "圣经真理题库，第十一系列　称义续",
            "第四篇　因信得称义（二）",
            4,
            "壹　得称义。",
        ),
        _chunk(
            "map_note_j-4_c1",
            "圣经真理题库，第九系列　称义",
            "第二十三篇　称义的结果",
            23,
            "壹　结果。",
        ),
        _chunk(
            "map_note_j-5_c1",
            "圣经真理题库，第九系列　称义",
            "第二十四篇　借基督的救赎得称义",
            24,
            "壹　救赎。",
        ),
        _chunk(
            "map_note_j-6_c1",
            "圣经真理题库，第九系列　称义",
            "第二十五篇　称义与圣别",
            25,
            "壹　圣别。",
        ),
        _chunk(
            "map_note_life-rev_c1",
            "圣经真理题库，第十二系列　生命",
            "第一篇　生命的启示",
            1,
            "壹　启示。",
        ),
    ]
    # 造 12 篇同 base「试验题」测 10 篇上限
    book_t = "圣经真理题库，测试系列　试验"
    cn = "一二三四五六七八九十百千"
    for i in range(1, 13):
        docs.append(
            _chunk(
                f"map_note_test-{i}_c1",
                book_t,
                f"第{i}篇　试验题（{cn[i - 1]}）",
                i,
                f"壹　试验题第{i}篇。",
            )
        )
    return build_catalog_from_docs(docs)


@unittest.skipUnless(_BIBLE.is_dir(), "bible_data 未就绪")
class TestTopicNotesRule(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_synth_lyrics_index()
        cls.deps = _deps()
        cls.bible = cls.deps.bible

    def test_positive_patterns(self):
        cases = (
            ("神的爱相关的注解", "神的爱"),
            ("关于生命的注解", "生命"),
            ("有关称义的注解", "称义"),
            ("讲到十字架的注解", "十字架"),
            ("论到神的经纶的注解", "神的经纶"),
            ("提到召会的注解", "召会"),
            ("基督的爱的注解有哪些", "基督的爱"),
        )
        for q, topic in cases:
            with self.subTest(q=q):
                hit = match_topic_notes(q, bible=self.bible)
                self.assertIsNotNone(hit, q)
                self.assertEqual(hit["topic"], topic, q)
                o = apply_rule_plan(q, q, self.deps, bible=self.bible)
                self.assertTrue(o.skip_llm, q)
                self.assertEqual(o.plan.source, "topic_notes_rule", q)
                self.assertEqual(o.plan.locator.note_topic, topic, q)
                self.assertIsNone(o.plan.locator.note_book_no, q)

    def test_book_qualified_not_topic_notes(self):
        for q in (
            "约翰福音里关于神的爱的注解",
            "罗马书的注解里讲称义",
        ):
            with self.subTest(q=q):
                self.assertIsNone(match_topic_notes(q, bible=self.bible), q)
                o = apply_rule_plan(q, q, self.deps, bible=self.bible)
                self.assertNotEqual(getattr(o.plan, "source", None), "topic_notes_rule", q)

    def test_verse_notes_unchanged(self):
        for q in ("约三16的注解", "约三16注1"):
            with self.subTest(q=q):
                self.assertIsNone(match_topic_notes(q, bible=self.bible), q)
                o = apply_rule_plan(q, q, self.deps, bible=self.bible)
                self.assertEqual(o.plan.source, "notes_rule", q)

    def test_negatives(self):
        for q in ("神的爱是什么", "注解是什么"):
            with self.subTest(q=q):
                self.assertIsNone(match_topic_notes(q, bible=self.bible), q)
                o = apply_rule_plan(q, q, self.deps, bible=self.bible)
                self.assertNotEqual(getattr(o.plan, "source", None), "topic_notes_rule", q)


class TestCleanTopic(unittest.TestCase):
    def test_ten_examples(self):
        cases = (
            ("圣经里关于称义的注解有什么", "称义"),
            ("生命，注解有什么", "生命"),
            ("圣经中讲到神的爱的注解", "神的爱"),
            ("圣经上有关十字架的注解", "十字架"),
            ("在圣经里论到召会的注解有哪些", "召会"),
            ("关于神的经纶的注解", "神的经纶"),
            ("讲到圣灵的浇灌的注解有吗", "圣灵的浇灌"),
            ("称义相关的注解资料", "称义"),
            ("提到生命的注解内容", "生命"),
            ("圣经里面说到救恩的注释是什么", "救恩"),
            ("与基督相关的注解", "基督"),
            ("和十字架有关的注解", "十字架"),
            ("跟召会有关的注解", "召会"),
            ("同生命相关的注解", "生命"),
            ("对于神的爱的注解", "神的爱"),
            ("称义方面的注解", "称义"),
        )
        for raw, want in cases:
            with self.subTest(raw=raw):
                self.assertEqual(clean_topic(raw), want, raw)

    def test_rule_extract_cleaned(self):
        hit = match_topic_notes("圣经里关于称义的注解有什么")
        self.assertIsNotNone(hit)
        self.assertEqual(hit["topic"], "称义")
        hit2 = match_topic_notes("生命，注解有什么")
        self.assertEqual(hit2["topic"], "生命")
        hit3 = match_topic_notes("与基督相关的注解")
        self.assertIsNotNone(hit3)
        self.assertEqual(hit3["topic"], "基督")


class TestNormalizeAndAssemble(unittest.TestCase):
    def test_core_base_traditional(self):
        self.assertEqual(core_title("第五篇　神的爱（一）"), "神的爱（一）")
        self.assertEqual(base_title("第五篇　神的爱（一）"), "神的爱")
        self.assertEqual(base_title("第六篇　神的爱（二）"), "神的爱")
        self.assertEqual(normalize_topic("神的愛"), normalize_topic("神的爱"))
        self.assertEqual(normalize_topic("神的爱！"), normalize_topic("神的爱"))
        self.assertEqual(series_ord("圣经真理题库，第九系列　x"), 9)
        self.assertEqual(series_ord("圣经真理题库，第十一系列　y"), 11)
        self.assertLess(series_ord("…第九系列…"), series_ord("…第十一系列…"))

    def test_assemble_all_chunks_and_assert(self):
        chunks = [
            {
                "chunk_id": "d1_c2",
                "text": "圣经真理题库，x\n\n二　第二段。",
            },
            {
                "chunk_id": "d1_c1",
                "text": "圣经真理题库，x\n\n壹　第一段。\n一　子点。",
            },
        ]
        body = assemble_message_text(chunks, expected_n=2)
        self.assertIn("壹　第一段", body)
        self.assertIn("二　第二段", body)
        self.assertNotIn("圣经真理题库", body)
        with self.assertRaises(AssembleError):
            assemble_message_text(chunks[:1], expected_n=2)

    def test_message_to_block_uses_all_chunks(self):
        cat = _sample_catalog()
        msg = next(m for m in cat.messages if m.message_title.endswith("神的爱（一）"))
        self.assertEqual(msg.n_chunks, 2)
        block = message_to_direct_block(msg)
        self.assertEqual(block["index"], "map_note_html")
        self.assertIn("feast-level1", block["html_zh"])
        self.assertIn("神的爱（一）", block["html_zh"])
        self.assertNotIn("第5篇", block["html_zh"].replace("第五篇", ""))
        self.assertNotIn("圣经真理题库", block["html_zh"])
        self.assertNotIn("第七系列", block["html_zh"])
        self.assertEqual(block["display_title"], "神的爱（一）")
        self.assertIn("English 暂无", block["html_en"])
        # 故意少一块
        broken_chunks = list(msg.chunks)[:1]
        from retrieval.topic_notes import MapNoteMessage

        bad = MapNoteMessage(
            book_title=msg.book_title,
            message_title=msg.message_title,
            message_number=msg.message_number,
            n_chunks=msg.n_chunks,
            chunks=broken_chunks,
            core=msg.core,
            base=msg.base,
            norm_base=msg.norm_base,
        )
        with self.assertRaises(AssembleError):
            message_to_direct_block(bad)


class TestMatchModes(unittest.TestCase):
    def setUp(self):
        reset_catalog_for_tests()
        self.cat = _sample_catalog()
        set_catalog_for_tests(self.cat)

    def tearDown(self):
        reset_catalog_for_tests()

    def test_exact_and_contains_sorted_by_relevance(self):
        r = match_topic_to_messages(self.cat, "神的爱")
        self.assertEqual(r["mode"], "hit")
        cores = [m.core for m in r["messages"]]
        # 全同档；（一）（二）相邻
        self.assertEqual(cores, ["神的爱（一）", "神的爱（二）"])

        r2 = match_topic_to_messages(self.cat, "称义")
        self.assertEqual(r2["mode"], "hit")
        cores2 = [m.core for m in r2["messages"]]
        self.assertLessEqual(len(cores2), 10)
        # 「称义的…」档应排在仅「含称义」之前
        if "称义的结果" in cores2 and "蒙神称义" in cores2:
            self.assertLess(cores2.index("称义的结果"), cores2.index("蒙神称义"))
        self.assertNotIn("生命的启示", cores2)

    def test_max_ten_keeps_first_group_intact(self):
        """同 base 12 篇为一组：第 1 组整组保留（可超过 10），不列另有相关。"""
        r = match_topic_to_messages(self.cat, "试验题")
        self.assertEqual(r["mode"], "hit")
        self.assertEqual(len(r["messages"]), 12)
        self.assertEqual(r["extra_titles"], [])
        self.assertGreaterEqual(r["meta"].get("hit_total", 0), 12)

    def test_search_no_extra_footer_block(self):
        out = asyncio.run(search_topic_notes(None, "试验题"))
        self.assertEqual(out["mode"], "hit")
        self.assertEqual(len(out["blocks"]), 12)
        joined = "\n".join(str(b.get("html_zh") or "") for b in out["blocks"])
        self.assertNotIn("另有相关篇目", joined)
        self.assertNotIn("map-note-extra", joined)

    def test_none_tip_no_near_list(self):
        r = match_topic_to_messages(self.cat, "量子纠缠泡沫μν")
        self.assertEqual(r["mode"], "none")
        self.assertTrue(r["meta"].get("tip_only"))
        self.assertIn("没有找到与「量子纠缠泡沫", r["tip"])
        self.assertNotIn("最接近", r["tip"])
        self.assertNotIn("系列", r["tip"])

    def test_params(self):
        from retrieval.config import reset_cache

        reset_cache()
        p = topic_notes_params()
        # ≤0 表示不设上限（retrieval.json 默认 0）
        self.assertEqual(p["max_exact"], 0)
        self.assertEqual(p["near_k"], 5)

    def test_search_blocks_no_series_in_html(self):
        out = asyncio.run(search_topic_notes(None, "神的爱"))
        self.assertEqual(out["mode"], "hit")
        html = out["blocks"][0]["html_zh"]
        self.assertNotIn("map-note-series", html)
        self.assertNotIn("第七系列", html)
        self.assertIn(">神的爱（一）<", html)


class TestChristSortFixture(unittest.TestCase):
    """合成篇题：基督 四档排序 +（一）（二）相邻。"""

    def setUp(self):
        reset_catalog_for_tests()
        docs = [
            _chunk("c-exact-1_c1", "圣经真理题库，第一系列　测", "第一篇　基督（一）", 1, "壹　甲。"),
            _chunk("c-exact-2_c1", "圣经真理题库，第一系列　测", "第二篇　基督（二）", 2, "壹　乙。"),
            _chunk("c-de-1_c1", "圣经真理题库，第二系列　测", "第三篇　基督的身体", 3, "壹　丙。"),
            _chunk("c-de-2_c1", "圣经真理题库，第二系列　测", "第四篇　基督的死", 4, "壹　丁。"),
            _chunk("c-prefix_c1", "圣经真理题库，第三系列　测", "第五篇　基督教", 5, "壹　戊。"),
            _chunk("c-mid_c1", "圣经真理题库，第四系列　测", "第六篇　认识基督", 6, "壹　己。"),
            _chunk("c-noise_c1", "圣经真理题库，第五系列　测", "第七篇　生命", 7, "壹　庚。"),
        ]
        self.cat = build_catalog_from_docs(docs)
        set_catalog_for_tests(self.cat)

    def tearDown(self):
        reset_catalog_for_tests()

    def test_christ_tier_order_and_parts_adjacent(self):
        r = match_topic_to_messages(self.cat, "基督")
        cores = [m.core for m in r["messages"]]
        self.assertEqual(
            cores,
            ["基督（一）", "基督（二）", "基督的死", "基督的身体", "基督教", "认识基督"],
        )
        # 「基督的死」短于「基督的身体」→ 同档较短在前
        self.assertEqual(cores.index("基督（二）"), cores.index("基督（一）") + 1)


class TestBaseTitleGrouping(unittest.TestCase):
    """同篇题归组：跨系列（一）（二）（三）相邻；不拆组截取；跨系列同名。"""

    def setUp(self):
        reset_catalog_for_tests()

    def tearDown(self):
        reset_catalog_for_tests()

    def test_parts_across_series_stay_adjacent_in_order(self):
        """生命的表征（一）（二）与（三）分属两系列，中间夹「生命的麦子」→ 三篇相邻且（一）（二）（三）。"""
        docs = [
            _chunk(
                "life-sym-1_c1",
                "圣经真理题库，第八系列　生命",
                "第十篇　生命的表征（一）",
                10,
                "壹　表征一。",
            ),
            _chunk(
                "life-sym-2_c1",
                "圣经真理题库，第八系列　生命",
                "第十一篇　生命的表征（二）",
                11,
                "壹　表征二。",
            ),
            _chunk(
                "life-wheat_c1",
                "圣经真理题库，第八系列　生命",
                "第十二篇　生命的麦子",
                12,
                "壹　麦子。",
            ),
            _chunk(
                "life-sym-3_c1",
                "圣经真理题库，第十二系列　生命续",
                "第三篇　生命的表征（三）",
                3,
                "壹　表征三。",
            ),
        ]
        cat = build_catalog_from_docs(docs)
        r = match_topic_to_messages(cat, "生命")
        cores = [m.core for m in r["messages"]]
        self.assertEqual(
            cores,
            ["生命的表征（一）", "生命的表征（二）", "生命的表征（三）", "生命的麦子"],
        )
        i1, i2, i3 = (
            cores.index("生命的表征（一）"),
            cores.index("生命的表征（二）"),
            cores.index("生命的表征（三）"),
        )
        self.assertEqual(i2, i1 + 1)
        self.assertEqual(i3, i2 + 1)

    def test_group_cap_does_not_split_group(self):
        """下一组会超过 10 则整组丢弃并停止；第 1 组超过 10 仍完整保留。"""
        from retrieval import topic_notes as tn_mod

        docs = []
        # 组 A：3 篇（系列更前 → 第 1 组）
        for i, part in enumerate(("一", "二", "三"), start=1):
            docs.append(
                _chunk(
                    f"cap-a-{i}_c1",
                    "圣经真理题库，第一系列　甲",
                    f"第{i}篇　试验甲（{part}）",
                    i,
                    f"壹　甲{i}。",
                )
            )
        # 组 B：8 篇 — 3+8=11>10，整组丢弃并停止
        for i in range(1, 9):
            docs.append(
                _chunk(
                    f"cap-b-{i}_c1",
                    "圣经真理题库，第二系列　乙",
                    f"第{i}篇　试验乙（{'一二三四五六七八'[i - 1]}）",
                    i,
                    f"壹　乙{i}。",
                )
            )
        # 组 C：即使能塞进剩余名额，因已停止也不应出现
        docs.append(
            _chunk(
                "cap-c-1_c1",
                "圣经真理题库，第三系列　丙",
                "第一篇　试验丙",
                1,
                "壹　丙。",
            )
        )
        cat = build_catalog_from_docs(docs)
        with patch.object(
            tn_mod,
            "topic_notes_params",
            return_value={"max_exact": 10, "near_k": 5, "scroll_size": 1000},
        ):
            r = match_topic_to_messages(cat, "试验")
        cores = [m.core for m in r["messages"]]
        self.assertEqual(
            cores,
            ["试验甲（一）", "试验甲（二）", "试验甲（三）"],
        )

        # 第 1 组单独超过 10：整组保留，后面组不进
        docs2 = [
            _chunk(
                f"big-{i}_c1",
                "圣经真理题库，第九系列　大",
                f"第{i}篇　超大组（{'一二三四五六七八九十百千'[i - 1]}）",
                i,
                f"壹　大{i}。",
            )
            for i in range(1, 13)
        ]
        docs2.append(
            _chunk(
                "big-other_c1",
                "圣经真理题库，第十系列　旁",
                "第一篇　超大旁",
                1,
                "壹　旁。",
            )
        )
        cat2 = build_catalog_from_docs(docs2)
        with patch.object(
            tn_mod,
            "topic_notes_params",
            return_value={"max_exact": 10, "near_k": 5, "scroll_size": 1000},
        ):
            r2 = match_topic_to_messages(cat2, "超大")
        cores2 = [m.core for m in r2["messages"]]
        self.assertEqual(len(cores2), 12)
        self.assertTrue(all(c.startswith("超大组") for c in cores2))
        self.assertNotIn("超大旁", cores2)

        # max_exact≤0：不设上限，后续组也进入
        with patch.object(
            tn_mod,
            "topic_notes_params",
            return_value={"max_exact": 0, "near_k": 5, "scroll_size": 1000},
        ):
            r3 = match_topic_to_messages(cat, "试验")
        cores3 = [m.core for m in r3["messages"]]
        self.assertEqual(len(cores3), 3 + 8 + 1)
        self.assertIn("试验丙", cores3)

    def test_cross_series_same_base_title_grouped(self):
        """两个系列各一篇「生命的话」→ 相邻成组。"""
        docs = [
            _chunk(
                "word-a_c1",
                "圣经真理题库，第五系列　甲",
                "第八篇　生命的话",
                8,
                "壹　甲话。",
            ),
            _chunk(
                "mid_c1",
                "圣经真理题库，第六系列　中",
                "第一篇　生命的光",
                1,
                "壹　光。",
            ),
            _chunk(
                "word-b_c1",
                "圣经真理题库，第九系列　乙",
                "第二篇　生命的话",
                2,
                "壹　乙话。",
            ),
        ]
        cat = build_catalog_from_docs(docs)
        r = match_topic_to_messages(cat, "生命")
        cores = [m.core for m in r["messages"]]
        idxs = [i for i, c in enumerate(cores) if c == "生命的话"]
        self.assertEqual(len(idxs), 2)
        self.assertEqual(idxs[1], idxs[0] + 1)
        # 系列号小的在前
        words = [m for m in r["messages"] if m.core == "生命的话"]
        self.assertEqual(words[0].series_ord, 5)
        self.assertEqual(words[1].series_ord, 9)


class TestMapNoteJsonCatalog(unittest.TestCase):
    def tearDown(self):
        reset_catalog_for_tests()

    def test_ensure_catalog_from_fixture_dir(self):
        reset_catalog_for_tests()
        fixture = Path(__file__).resolve().parent / "fixtures" / "map_note_json"

        async def _run():
            return await ensure_catalog(None, map_note_json_dir=fixture)

        cat = asyncio.run(_run())
        self.assertEqual(len(cat.messages), 3)
        self.assertTrue(catalog_ready())
        self.assertIn("map_note_json", cat.source_index.replace("\\", "/"))
        # 不再依赖 ES：假 ES 不应被查询
        es = FakeSearchES({"map_note": []})
        asyncio.run(ensure_catalog(es, map_note_json_dir=fixture))
        self.assertEqual(es.bodies, [])

    def test_search_topic_notes_hit_no_embedder(self):
        reset_catalog_for_tests()
        cat = _sample_catalog()
        set_catalog_for_tests(cat)

        async def _run():
            return await search_topic_notes(None, "神的爱")

        out = asyncio.run(_run())
        self.assertEqual(out["mode"], "hit")
        self.assertEqual(len(out["blocks"]), 2)
        self.assertEqual(out["meta"].get("cost_usd"), 0.0)
        self.assertTrue(out["meta"].get("catalog_ready"))
        self.assertIn("feast-level", out["blocks"][0]["html_zh"])

    def test_prebuild_status_and_wait(self):
        reset_catalog_for_tests()
        self.assertFalse(catalog_ready())
        fixture = Path(__file__).resolve().parent / "fixtures" / "map_note_json"
        cat = asyncio.run(ensure_catalog(None, map_note_json_dir=fixture))
        self.assertTrue(catalog_ready())
        self.assertEqual(len(cat.messages), 3)
        self.assertTrue(catalog_status()["ready"])


class TestTopicNotesPipelineTip(unittest.TestCase):
    def test_none_tip_only_no_llm(self):
        from pipeline.orchestrator import _done_payload
        from pipeline.context import RequestContext
        from pipeline.schemas import Answer, Locator, Plan, SubQuestion

        ctx2 = RequestContext(
            request_id="t-topic-none",
            question="量子相关的注解",
            question_orig="量子相关的注解",
        )
        ctx2.plan = Plan(
            main_type="注解",
            source="topic_notes_rule",
            subquestions=[SubQuestion(text="量子相关的注解", qtype="注解")],
            locator=Locator(note_topic="量子"),
        )
        ctx2.not_found = True
        ctx2.tip_only = True
        ctx2.skip_llm = True
        ctx2.answer = Answer(text="没有找到与「量子」相关的纲目", not_found=True)
        done2 = _done_payload(ctx2)
        self.assertTrue(done2["tip_only"])
        self.assertTrue(done2["not_found"])

    def test_pipeline_zero_llm_calls_hit(self):
        from retrieval.targeted import TargetedFetcher

        reset_catalog_for_tests()
        cat = _sample_catalog()
        set_catalog_for_tests(cat)

        class FakeLLM:
            def __init__(self):
                self.calls = 0

            async def chat(self, *a, **k):
                self.calls += 1
                raise AssertionError("不应调用模型")

        llm = FakeLLM()
        deps = _deps()
        deps.llm = llm
        deps.targeted = TargetedFetcher(es=None, bible=deps.bible, cfg=deps.cfg)

        async def _tn():
            return await deps.targeted.notes_by_topic("神的爱")

        r = asyncio.run(_tn())
        self.assertEqual(r.status, "ok")
        self.assertEqual(r.meta.get("match_mode"), "hit")
        self.assertGreaterEqual(len(r.blocks), 1)
        self.assertEqual(llm.calls, 0)
        self.assertIn("feast-level", r.blocks[0].get("html_zh") or "")


if __name__ == "__main__":
    unittest.main()
