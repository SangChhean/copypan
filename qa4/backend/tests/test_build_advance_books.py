# -*- coding: utf-8 -*-
"""build_advance_books：顿号/且、排除词、版式、BOM、仅倪李、init、docx、拼音。"""

from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
_TOOLS = _BACKEND.parent / "scripts"
for p in (_BACKEND, _TOOLS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import build_advance_books as bab  # noqa: E402
from collection.title_strip import strip_fixed_title_words  # noqa: E402

try:
    import docx as _docx_mod  # noqa: F401

    _HAS_DOCX = True
except ImportError:
    _HAS_DOCX = False

try:
    import pypinyin as _pypinyin_mod  # noqa: F401

    _HAS_PYPINYIN = True
except ImportError:
    _HAS_PYPINYIN = False


_SAMPLE_ENTRIES = [
    {
        "title": "圣经—神的话",
        "aliases": ["圣经—神的话", "圣经", "神的话"],
    },
    {
        "title": "圣经的结晶意义",
        "aliases": ["圣经的结晶意义", "圣经", "结晶意义"],
    },
    {"title": "三一神", "aliases": ["三一神"]},
    {
        "title": "在神圣历史里神的行动",
        "aliases": ["在神圣历史里神的行动", "神的行动"],
    },
]


class TestBuildAdvanceBooks(unittest.TestCase):
    def test_split_dunhao(self):
        self.assertEqual(
            bab.split_dunhao("圣经—神的话、圣经、神的话"),
            ["圣经—神的话", "圣经", "神的话"],
        )
        self.assertEqual(bab.split_dunhao(" 甲 、 乙 、甲 "), ["甲", "乙"])
        self.assertEqual(bab.split_dunhao(""), [])

    def test_strip_fixed_title_words(self):
        raw = "李常受文集一九九四至一九九七年第一册，神圣启示的高峰"
        stripped = strip_fixed_title_words(raw)
        self.assertNotIn("李常受文集", stripped)
        self.assertNotIn("第一册", stripped)
        self.assertIn("神圣启示的高峰", stripped)
        self.assertIn("的", stripped)

    def test_match_terms_recorded(self):
        bt = "倪柝声文集第二辑第十七册，福音问题"
        hits = bab.match_terms_in_book_title(bt, ["福音", "国度"])
        self.assertEqual(hits, ["福音"])
        hits2 = bab.match_terms_in_book_title(bt, ["国度", "福音问题"])
        self.assertEqual(hits2, ["福音问题"])

    def test_and_group_both_required(self):
        both = "李常受文集一九九〇年第一册，基督与那灵"
        only_christ = "李常受文集一九八〇年第一册，包罗万有的基督"
        only_spirit = "倪柝声文集第一辑第二册，圣灵与我"
        self.assertEqual(
            bab.match_terms_in_book_title(both, ["基督+那灵"]),
            ["基督+那灵"],
        )
        self.assertEqual(bab.match_terms_in_book_title(only_christ, ["基督+那灵"]), [])
        self.assertEqual(bab.match_terms_in_book_title(only_spirit, ["基督+那灵"]), [])
        rev = "李常受文集一九九一年第一册，那灵与基督的关系"
        self.assertEqual(
            bab.match_terms_in_book_title(rev, ["基督+那灵"]),
            ["基督+那灵"],
        )
        self.assertEqual(
            bab.match_terms_in_book_title(both, ["基督＋那灵"]),
            ["基督＋那灵"],
        )
        self.assertEqual(
            bab.match_terms_in_book_title(only_christ, ["基督+"]),
            ["基督+"],
        )
        self.assertEqual(
            bab.match_terms_in_book_title(only_spirit, ["基督+"]),
            [],
        )

    def test_and_or_mix_dedupe_book(self):
        catalog = [
            {
                "author": "李常受",
                "book_title": "李常受文集一九九〇年第一册，基督与那灵",
                "group": 5,
                "id": "cwwl_a#1",
                "kind": "cwwl",
                "message_number": 1,
                "message_title": "篇一",
                "sort": "5|a",
            },
            {
                "author": "李常受",
                "book_title": "李常受文集一九八〇年第一册，包罗万有的基督",
                "group": 4,
                "id": "cwwl_b#1",
                "kind": "cwwl",
                "message_number": 1,
                "message_title": "篇二",
                "sort": "4|a",
            },
        ]
        title_row = {
            "title": "基督是那灵",
            "对应name": "基督是那灵",
            "关键词": ["基督+那灵", "基督"],
            "同义词": [],
            "排除词": [],
            "关键词_raw": "基督+那灵、基督",
            "同义词_raw": "",
            "排除词_raw": "",
        }
        res = bab.query_title(title_row, catalog, seq=1)
        self.assertEqual(res.n_books, 2)
        by_bt = {b.book_title: b for b in res.books}
        self.assertEqual(len(res.books), len(by_bt))
        self.assertEqual(
            by_bt["李常受文集一九九〇年第一册，基督与那灵"].match_terms,
            ["基督+那灵", "基督"],
        )
        self.assertEqual(
            by_bt["李常受文集一九八〇年第一册，包罗万有的基督"].match_terms,
            ["基督"],
        )
        plain = bab.match_terms_in_book_title(
            "李常受文集一九八〇年第一册，包罗万有的基督",
            ["基督", "那灵"],
        )
        self.assertEqual(plain, ["基督"])
        self.assertEqual(res.terms_display, "基督+那灵、基督")

    def test_exclude_blocks_into_audit(self):
        """抹掉后不再命中的书进入审计段；仍命中的不算挡掉。"""
        catalog = [
            {
                "book_title": "李常受文集一九八〇年第一册，召会生活的实行",
                "group": 4,
                "id": "cwwl_a#1",
                "kind": "cwwl",
                "message_number": 1,
                "message_title": "篇一",
                "sort": "4|a",
            },
            {
                "book_title": "李常受文集一九八一年第一册，信心的信息",
                "group": 4,
                "id": "cwwl_b#1",
                "kind": "cwwl",
                "message_number": 1,
                "message_title": "篇二",
                "sort": "4|b",
            },
        ]
        # 关键词「召会」：第一本抹「召会生活」后不再含「召会」→ 挡掉
        row_a = {
            "title": "召会",
            "对应name": "召会",
            "关键词": ["召会"],
            "同义词": [],
            "排除词": ["召会生活"],
            "关键词_raw": "召会",
            "同义词_raw": "",
            "排除词_raw": "召会生活",
        }
        res_a = bab.query_title(row_a, catalog, seq=1)
        self.assertEqual(res_a.n_books, 0)
        self.assertEqual(res_a.n_blocked, 1)
        self.assertEqual(
            res_a.blocked[0].book_title,
            "李常受文集一九八〇年第一册，召会生活的实行",
        )
        self.assertEqual(res_a.blocked[0].erased_words, ["召会生活"])
        text_a = bab.format_candidate_text(res_a)
        self.assertIn("【被排除词挡掉的书】", text_a)
        self.assertIn(
            "■ 李常受文集一九八〇年第一册，召会生活的实行｜召会生活",
            text_a,
        )
        self.assertIn("排除词：召会生活", text_a)

        # 关键词「信」、排除「信息」：「信心的信息」抹掉「信息」后仍含「信」→ 仍命中
        row_b = {
            "title": "信",
            "对应name": "信",
            "关键词": ["信"],
            "同义词": [],
            "排除词": ["信息"],
            "关键词_raw": "信",
            "同义词_raw": "",
            "排除词_raw": "信息",
        }
        res_b = bab.query_title(row_b, catalog, seq=2)
        titles = {b.book_title for b in res_b.books}
        self.assertIn("李常受文集一九八一年第一册，信心的信息", titles)
        self.assertEqual(res_b.n_blocked, 0)

    def test_exclude_only_affects_own_title(self):
        catalog = [
            {
                "book_title": "李常受文集一九八〇年第一册，召会生活的实行",
                "group": 4,
                "id": "cwwl_a#1",
                "kind": "cwwl",
                "message_number": 1,
                "message_title": "篇一",
                "sort": "4|a",
            },
        ]
        with_excl = {
            "title": "召会",
            "对应name": "召会",
            "关键词": ["召会"],
            "同义词": [],
            "排除词": ["召会生活"],
            "关键词_raw": "召会",
            "同义词_raw": "",
            "排除词_raw": "召会生活",
        }
        without = {
            "title": "召会生活",
            "对应name": "召会生活",
            "关键词": ["召会"],
            "同义词": [],
            "排除词": [],
            "关键词_raw": "召会",
            "同义词_raw": "",
            "排除词_raw": "",
        }
        self.assertEqual(bab.query_title(with_excl, catalog, seq=1).n_books, 0)
        self.assertEqual(bab.query_title(without, catalog, seq=2).n_books, 1)

    def test_exclude_longest_first(self):
        stripped = "召会生活的实行与召会"
        # 若短词「召会」先抹，会破坏「召会生活」；长词先抹后剩余「｜的实行与召会」
        text, erased = bab.erase_exclude_words(stripped, ["召会", "召会生活"])
        self.assertEqual(erased[0], "召会生活")
        self.assertIn("召会生活", erased)
        self.assertEqual(text, "｜的实行与｜")

    def test_old_csv_without_exclude_column(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "keywords_by_title.csv"
            path.write_text(
                "title,对应name,关键词,同义词\n"
                "神的经纶,神的经纶,神的经纶,\n",
                encoding="utf-8-sig",
            )
            rows = bab.load_keywords_by_title(path)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["排除词"], [])
            self.assertEqual(rows[0]["排除词_raw"], "")
            catalog = [
                {
                    "book_title": "李常受文集一九五九年第一册，神的经纶",
                    "group": 2,
                    "id": "cwwl_x#1",
                    "kind": "cwwl",
                    "message_number": 1,
                    "message_title": "篇乙",
                    "sort": "2|a",
                },
            ]
            res = bab.query_title(rows[0], catalog, seq=1)
            self.assertEqual(res.n_books, 1)
            self.assertEqual(res.n_blocked, 0)

    def test_candidate_format_blank_before_book(self):
        res = bab.TitleResult(
            seq=1,
            title="神的经纶",
            names_raw="神的经纶",
            keyword_raw="神的经纶",
            synonym_raw="",
            exclude_raw="",
            books=[
                bab.BookHit(
                    book_title="李常受文集一九六四年第三册，神的经纶",
                    kind="cwwl",
                    group=3,
                    match_terms=["神的经纶"],
                    messages=[
                        {"id": "a#1", "message_title": "序言"},
                        {"id": "a#2", "message_title": "第一章"},
                    ],
                ),
                bab.BookHit(
                    book_title="李常受文集一九六四年第四册，其它",
                    kind="cwwl",
                    group=3,
                    match_terms=["神的经纶"],
                    messages=[{"id": "b#1", "message_title": "附录"}],
                ),
            ],
        )
        text = bab.format_candidate_text(res)
        self.assertNotIn("## ", text)
        self.assertNotIn("### ", text)
        lines = text.splitlines()
        for i, line in enumerate(lines):
            if line.startswith("■ ") and "被排除词挡掉的书" not in "\n".join(lines[max(0, i - 3) : i]):
                # 命中段的 ■ 须前有空行；审计段的 ■ 不要求
                # 更精确：审计段标题之后的 ■ 跳过
                pass
        # 命中段：审计标题之前的所有 ■
        audit_i = next(i for i, ln in enumerate(lines) if ln == "【被排除词挡掉的书】")
        for i, line in enumerate(lines[:audit_i]):
            if line.startswith("■ "):
                self.assertGreater(i, 0, line)
                self.assertEqual(lines[i - 1], "", msg=f"■ 前须空行：{line}")
        self.assertIn("【李常受弟兄职事第二阶段（1961-1973）】（2 本，3 篇）", text)
        self.assertIn("    · 序言", text)
        self.assertIn("排除词：（无）", text)
        self.assertIn("【被排除词挡掉的书】", text)
        self.assertIn("（无）", text.split("【被排除词挡掉的书】", 1)[1])

    def test_candidate_format_zero_hit(self):
        res = bab.TitleResult(
            seq=2,
            title="无此书",
            names_raw="",
            keyword_raw="",
            synonym_raw="",
            exclude_raw="",
            books=[],
            blocked=[],
        )
        text = bab.format_candidate_text(res)
        lines = text.split("\n")
        self.assertEqual(lines[0], bab._RULE_DOUBLE)
        self.assertEqual(lines[1], "题目：无此书")
        self.assertEqual(lines[2], "对应资料：（无）")
        self.assertEqual(lines[3], "关键词：（无）")
        self.assertEqual(lines[4], "同义词：（无）")
        self.assertEqual(lines[5], "排除词：（无）")
        self.assertEqual(lines[6], "没有命中")
        self.assertEqual(lines[7], bab._RULE_DOUBLE)
        self.assertEqual(lines[8], "")
        self.assertIn("【被排除词挡掉的书】", text)
        self.assertNotIn("## ", text)

    def test_candidate_file_has_bom(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "001_试.txt"
            res = bab.TitleResult(
                seq=1,
                title="试",
                names_raw="试",
                keyword_raw="试",
                synonym_raw="",
                exclude_raw="",
                books=[],
            )
            path.write_text(bab.format_candidate_text(res), encoding="utf-8-sig")
            raw = path.read_bytes()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), raw[:8])

    def test_title_name_mapping_bible(self):
        title_rows = bab.build_title_rows(_SAMPLE_ENTRIES)
        self.assertEqual(len(title_rows), 4)
        self.assertEqual(title_rows[0]["排除词"], "")
        self.assertEqual(
            title_rows[0]["关键词"],
            "圣经—神的话、圣经、神的话",
        )
        name_rows = bab.build_name_to_title(_SAMPLE_ENTRIES)
        by_name = {r["name"]: r for r in name_rows}
        self.assertEqual(by_name["圣经"]["title数"], 2)
        self.assertEqual(
            by_name["圣经"]["title"],
            "圣经—神的话、圣经的结晶意义",
        )

    def test_only_cwwn_cwwl_sources(self):
        rows = [
            {
                "author": "倪柝声",
                "book_title": "倪柝声文集第一辑第一册，神的经纶试",
                "group": 1,
                "id": "cwwn_x#1",
                "kind": "cwwn",
                "message_number": 1,
                "message_title": "篇甲",
                "sort": "1|a",
            },
            {
                "author": "李常受",
                "book_title": "李常受文集一九五九年第一册，神的经纶",
                "group": 2,
                "id": "cwwl_x#1",
                "kind": "cwwl",
                "message_number": 1,
                "message_title": "篇乙",
                "sort": "2|a",
            },
            {
                "author": "李常受",
                "book_title": "罗马书生命读经",
                "group": 2,
                "id": "life_x#1",
                "kind": "life",
                "message_number": 1,
                "message_title": "不应出现",
                "sort": "9|a",
            },
            {
                "author": "",
                "book_title": "神的经纶结晶读经",
                "group": 7,
                "id": "feast_x#1",
                "kind": "feasts",
                "message_number": 1,
                "message_title": "也不应出现",
                "sort": "9|b",
            },
        ]
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "catalog.jsonl"
            path.write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                encoding="utf-8",
            )
            loaded = bab.load_ni_li_rows(path)
            self.assertEqual({r["kind"] for r in loaded}, {"cwwn", "cwwl"})
            title_row = {
                "title": "神的经纶",
                "对应name": "神的经纶",
                "关键词": ["神的经纶"],
                "同义词": [],
                "排除词": [],
            }
            res = bab.query_title(title_row, loaded, seq=1)
            self.assertEqual(res.n_books, 2)
            self.assertTrue(all(b.kind in {"cwwn", "cwwl"} for b in res.books))

    def test_init_refuses_existing_without_force(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            entries = root / "advance_entries.json"
            entries.write_text(
                json.dumps(_SAMPLE_ENTRIES, ensure_ascii=False),
                encoding="utf-8",
            )
            kw = root / "keywords_by_title.csv"
            nt = root / "name_to_title.csv"
            rc = bab.cmd_init(
                entries_path=entries,
                keywords_path=kw,
                name_map_path=nt,
                force=False,
            )
            self.assertEqual(rc, 0)
            with kw.open(encoding="utf-8-sig", newline="") as f:
                n0 = list(csv.DictReader(f))
            self.assertEqual(len(n0), 4)
            self.assertIn("排除词", n0[0])
            self.assertEqual(n0[0].get("排除词") or "", "")
            rc2 = bab.cmd_init(
                entries_path=entries,
                keywords_path=kw,
                name_map_path=nt,
                force=False,
            )
            self.assertEqual(rc2, 2)
            rc3 = bab.cmd_init(
                entries_path=entries,
                keywords_path=kw,
                name_map_path=nt,
                force=True,
            )
            self.assertEqual(rc3, 0)


def _run_font_names(run) -> dict[str, str]:
    from docx.oxml.ns import qn

    rFonts = run._element.rPr.rFonts
    return {
        "ascii": rFonts.get(qn("w:ascii")) or "",
        "hAnsi": rFonts.get(qn("w:hAnsi")) or "",
        "eastAsia": rFonts.get(qn("w:eastAsia")) or "",
        "cs": rFonts.get(qn("w:cs")) or "",
    }


def _para_left_twips(paragraph) -> int:
    ind = paragraph.paragraph_format.left_indent
    return int(ind.twips) if ind is not None else 0


def _has_page_break(paragraph) -> bool:
    from docx.oxml.ns import qn

    for br in paragraph._element.findall(".//" + qn("w:br")):
        if br.get(qn("w:type")) == "page":
            return True
    return False


def _sample_hit_result() -> bab.TitleResult:
    """两组阶段（缺中间阶段），两本书共三篇。"""
    return bab.TitleResult(
        seq=1,
        title="成全圣徒",
        names_raw="成全圣徒",
        keyword_raw="成全圣徒",
        synonym_raw="",
        exclude_raw="成全训练",
        books=[
            bab.BookHit(
                book_title="李常受文集一九五八年第一册，成全圣徒与神家的建造",
                kind="cwwl",
                group=2,
                match_terms=["成全圣徒"],
                messages=[
                    {"id": "a#1", "message_title": "成全圣徒的路"},
                    {"id": "a#2", "message_title": "神家的建造"},
                ],
            ),
            bab.BookHit(
                book_title="李常受文集一九九四年第一册，成全圣徒",
                kind="cwwl",
                group=6,
                match_terms=["成全圣徒"],
                messages=[{"id": "b#1", "message_title": "高峰里的成全"}],
            ),
        ],
        blocked=[
            bab.BlockedBook(
                book_title="李常受文集一九八〇年第一册，成全训练",
                erased_words=["成全训练"],
            )
        ],
    )


@unittest.skipUnless(_HAS_DOCX, "python-docx 未安装")
class TestWriteCandidateDocx(unittest.TestCase):
    def test_docx_layout_fonts_indents_stages(self):
        from docx import Document
        from docx.enum.text import WD_LINE_SPACING

        res = _sample_hit_result()
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "1. 成全圣徒.docx"
            bab.write_candidate_docx(res, path)
            doc = Document(str(path))

            sec = doc.sections[0]
            self.assertEqual(sec.page_width.twips, 12240)
            self.assertEqual(sec.page_height.twips, 15840)
            self.assertEqual(sec.top_margin.twips, 1247)
            self.assertEqual(sec.right_margin.twips, 1247)
            self.assertEqual(sec.bottom_margin.twips, 1134)
            self.assertEqual(sec.left_margin.twips, 1247)

            for p in doc.paragraphs:
                pf = p.paragraph_format
                self.assertEqual(pf.line_spacing_rule, WD_LINE_SPACING.EXACTLY)
                self.assertIsNotNone(pf.line_spacing)
                self.assertAlmostEqual(pf.line_spacing.pt, 18.0, places=1)

            title_p = doc.paragraphs[0]
            self.assertEqual(title_p.text, "成全圣徒")
            self.assertNotIn("1.", title_p.text)
            tr = title_p.runs[0]
            self.assertTrue(tr.bold)
            self.assertAlmostEqual(tr.font.size.pt, 15.0, places=1)
            fonts = _run_font_names(tr)
            self.assertEqual(fonts["eastAsia"], bab.FONT_KAI)
            self.assertEqual(fonts["ascii"], bab.FONT_KAI)
            self.assertEqual(fonts["hAnsi"], bab.FONT_KAI)
            self.assertEqual(fonts["cs"], bab.FONT_KAI)

            stage_paras = [
                p
                for p in doc.paragraphs
                if p.runs and "\t" in p.text and p.runs[0].bold and p.runs[0].font.size
                and abs(p.runs[0].font.size.pt - 14.0) < 0.1
            ]
            self.assertEqual(len(stage_paras), 2)
            self.assertTrue(stage_paras[0].text.startswith("壹\t"))
            self.assertTrue(stage_paras[1].text.startswith("贰\t"))
            self.assertIn("李常受弟兄职事第一阶段（1932-1960）", stage_paras[0].text)
            self.assertIn("高峰阶段（1991-1997）", stage_paras[1].text)
            for sp in stage_paras:
                self.assertEqual(_para_left_twips(sp), 567)
                self.assertEqual(_run_font_names(sp.runs[0])["eastAsia"], bab.FONT_KAI)

            book_paras = [
                p
                for p in doc.paragraphs
                if p.runs
                and p.runs[0].bold
                and p.runs[0].font.size
                and abs(p.runs[0].font.size.pt - 12.0) < 0.1
                and _para_left_twips(p) == 851
            ]
            self.assertEqual(len(book_paras), res.n_books)
            for bp in book_paras:
                fonts = _run_font_names(bp.runs[0])
                self.assertEqual(fonts["eastAsia"], bab.FONT_SONG)
                self.assertEqual(fonts["ascii"], bab.FONT_SONG)

            msg_paras = [
                p
                for p in doc.paragraphs
                if p.runs
                and not p.runs[0].bold
                and p.runs[0].font.size
                and abs(p.runs[0].font.size.pt - 12.0) < 0.1
                and _para_left_twips(p) == 1134
            ]
            self.assertEqual(len(msg_paras), res.n_msgs)
            self.assertEqual(
                [p.text for p in msg_paras],
                ["成全圣徒的路", "神家的建造", "高峰里的成全"],
            )

            page_break_i = next(
                i for i, p in enumerate(doc.paragraphs) if _has_page_break(p)
            )
            review_i = next(
                i
                for i, p in enumerate(doc.paragraphs)
                if p.text == "审阅信息（不要复制）"
            )
            self.assertGreater(review_i, page_break_i)
            review_texts = [p.text for p in doc.paragraphs[review_i:]]
            self.assertIn("关键词：成全圣徒", review_texts)
            self.assertIn("同义词：（无）", review_texts)
            self.assertIn("排除词：成全训练", review_texts)
            self.assertIn("命中 2 本书，3 篇", review_texts)
            self.assertIn("被排除词挡掉的书", review_texts)
            self.assertTrue(
                any("成全训练｜成全训练" in t for t in review_texts)
            )
            self.assertEqual(len(doc.tables), 1)
            tbl = doc.tables[0]
            self.assertEqual(
                [c.text for c in tbl.rows[0].cells],
                ["书名", "篇数", "命中词", "说明"],
            )
            self.assertEqual(len(tbl.rows), 1 + res.n_books)
            # 样例无说明 → 「无」
            for row in tbl.rows[1:]:
                self.assertEqual(row.cells[3].text, "无")

    def test_docx_zero_hit(self):
        from docx import Document

        res = bab.TitleResult(
            seq=3,
            title="无此书",
            names_raw="",
            keyword_raw="",
            synonym_raw="",
            exclude_raw="",
            books=[],
            blocked=[],
        )
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "3. 无此书.docx"
            bab.write_candidate_docx(res, path)
            doc = Document(str(path))
            self.assertEqual(doc.paragraphs[0].text, "无此书")
            self.assertEqual(doc.paragraphs[1].text, "没有命中")
            r = doc.paragraphs[1].runs[0]
            self.assertFalse(bool(r.bold))
            self.assertAlmostEqual(r.font.size.pt, 12.0, places=1)
            self.assertEqual(_run_font_names(r)["eastAsia"], bab.FONT_SONG)
            self.assertTrue(any(_has_page_break(p) for p in doc.paragraphs))
            review_texts = [
                p.text for p in doc.paragraphs if p.text.startswith("命中 ")
            ]
            self.assertEqual(review_texts, ["命中 0 本书，0 篇"])


class TestBookNotes(unittest.TestCase):
    def test_is_note_message_title(self):
        self.assertTrue(bab.is_note_message_title("序言"))
        self.assertTrue(bab.is_note_message_title("介言"))
        self.assertTrue(bab.is_note_message_title("出版说明"))
        self.assertTrue(bab.is_note_message_title("编者说明"))
        self.assertTrue(bab.is_note_message_title("序--聚会的生活"))
        self.assertTrue(bab.is_note_message_title("引言"))
        self.assertFalse(bab.is_note_message_title("第一章　教会中的权柄"))
        self.assertFalse(bab.is_note_message_title("怀念简介"))
        self.assertFalse(bab.is_note_message_title(""))

    def test_leading_notes_stop_at_first_non_note(self):
        msgs = [
            {"message_title": "说明", "path": "a.json", "id": "1"},
            {"message_title": "序言", "path": "b.json", "id": "2"},
            {"message_title": "第一章", "path": "c.json", "id": "3"},
            {"message_title": "前言", "path": "d.json", "id": "4"},
        ]
        got = bab.leading_note_rows(msgs)
        self.assertEqual([m["id"] for m in got], ["1", "2"])

    def test_leading_notes_empty_when_first_not_note(self):
        msgs = [
            {"message_title": "本书总题", "path": "a.json", "id": "0"},
            {"message_title": "序", "path": "b.json", "id": "1"},
        ]
        self.assertEqual(bab.leading_note_rows(msgs), [])

    def test_load_note_paragraphs_text_only(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            rel = Path("reading_json") / "x.json"
            path = root / rel
            path.parent.mkdir(parents=True)
            path.write_text(
                json.dumps(
                    {
                        "blocks": [
                            {"type": "title", "zh": "说明", "en": "NOTE"},
                            {"type": "text", "zh": "第一段中文", "en": "EN1"},
                            {"type": "heading", "zh": "小标题", "en": "H"},
                            {"type": "b_read", "zh": "读经经文", "en": "verse"},
                            {"type": "text", "zh": "第二段中文", "en": "EN2"},
                            {"type": "text", "zh": "   ", "en": "skip"},
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            paras = bab.load_note_paragraphs(path)
            self.assertEqual(paras, ["第一段中文", "第二段中文"])
            notes = bab.build_book_notes(
                [{"message_title": "说明", "path": str(rel).replace("\\", "/")}],
                data_dir=root,
            )
            self.assertEqual(len(notes), 1)
            self.assertEqual(notes[0].paragraphs, ["第一段中文", "第二段中文"])
            self.assertEqual(notes[0].txt_body, "第一段中文 第二段中文")

    def test_format_txt_note_lines_and_keep_message_list(self):
        res = bab.TitleResult(
            seq=1,
            title="测试",
            names_raw="测试",
            keyword_raw="测试",
            synonym_raw="",
            exclude_raw="",
            books=[
                bab.BookHit(
                    book_title="某书",
                    kind="cwwl",
                    group=2,
                    match_terms=["测试"],
                    messages=[
                        {"id": "a#0", "message_title": "说明"},
                        {"id": "a#1", "message_title": "第一章"},
                    ],
                    notes=[
                        bab.BookNote(
                            message_title="说明",
                            paragraphs=["甲段", "乙段"],
                        )
                    ],
                )
            ],
        )
        text = bab.format_candidate_text(res)
        self.assertIn("    〔说明〕说明：甲段 乙段", text)
        # 说明类篇题行仍保留
        self.assertIn("    · 说明", text)
        self.assertIn("    · 第一章", text)
        # 〔说明〕在书名行与篇题行之间
        lines = text.splitlines()
        bi = next(i for i, ln in enumerate(lines) if ln.startswith("■ 某书"))
        ni = next(i for i, ln in enumerate(lines) if ln.startswith("    〔说明〕"))
        mi = next(i for i, ln in enumerate(lines) if ln == "    · 说明")
        self.assertLess(bi, ni)
        self.assertLess(ni, mi)

    def test_format_txt_no_note_line_when_absent(self):
        res = bab.TitleResult(
            seq=1,
            title="测试",
            names_raw="",
            keyword_raw="测试",
            synonym_raw="",
            books=[
                bab.BookHit(
                    book_title="无说明之书",
                    kind="cwwl",
                    group=2,
                    match_terms=["测试"],
                    messages=[{"id": "a#1", "message_title": "第一章"}],
                    notes=[],
                )
            ],
        )
        text = bab.format_candidate_text(res)
        self.assertNotIn("〔说明〕", text)

    def test_notes_summary_dedupe_by_book_title(self):
        """同一书名出现在多个 title 结果里，汇总按书名只算一次。"""
        shared = bab.BookHit(
            book_title="共享书",
            kind="cwwl",
            group=2,
            match_terms=["甲"],
            messages=[{"id": "a#1", "message_title": "第一章"}],
            notes=[],
        )
        with_note = bab.BookHit(
            book_title="有说明书",
            kind="cwwl",
            group=2,
            match_terms=["乙"],
            messages=[{"id": "b#0", "message_title": "说明"}],
            notes=[
                bab.BookNote(
                    message_title="说明",
                    paragraphs=["短"],
                )
            ],
        )
        long_note = bab.BookHit(
            book_title="长说明书",
            kind="cwwl",
            group=3,
            match_terms=["丙"],
            messages=[{"id": "c#0", "message_title": "序言"}],
            notes=[
                bab.BookNote(
                    message_title="序言",
                    paragraphs=["字" * 801],
                )
            ],
        )
        results = [
            bab.TitleResult(
                seq=1,
                title="题一",
                names_raw="",
                keyword_raw="",
                synonym_raw="",
                books=[shared, with_note],
            ),
            bab.TitleResult(
                seq=2,
                title="题二",
                names_raw="",
                keyword_raw="",
                synonym_raw="",
                # 共享书再出现一次；另加长说明
                books=[
                    bab.BookHit(
                        book_title="共享书",
                        kind="cwwl",
                        group=2,
                        match_terms=["甲"],
                        messages=[{"id": "a#1", "message_title": "第一章"}],
                        notes=[],
                    ),
                    long_note,
                ],
            ),
        ]
        raw = bab.iter_hit_books(results)
        self.assertEqual(len(raw), 4)
        uniq = bab.dedupe_books_by_title(raw)
        self.assertEqual(len(uniq), 3)
        self.assertEqual(
            [b.book_title for b in uniq],
            ["共享书", "有说明书", "长说明书"],
        )
        with_notes = [b for b in uniq if b.has_notes]
        without = [b for b in uniq if not b.has_notes]
        self.assertEqual(len(with_notes), 2)
        self.assertEqual(len(without), 1)
        self.assertEqual(len([b for b in with_notes if b.notes_char_count > 800]), 1)

        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with redirect_stdout(buf):
            bab.print_notes_summary(results)
        out = buf.getvalue()
        self.assertIn("有说明的书数=2（按书名去重）", out)
        self.assertIn("没有说明的书数=1（按书名去重）", out)
        self.assertIn("说明正文超过800字的书数=1（按书名去重）", out)
        self.assertIn("按书名去重", out)
        # 共享书只列一次
        self.assertEqual(out.count("共享书"), 1)


@unittest.skipUnless(_HAS_DOCX, "python-docx 未安装")
class TestBookNotesDocx(unittest.TestCase):
    def test_docx_note_style_and_review_column(self):
        from docx import Document

        res = bab.TitleResult(
            seq=1,
            title="有说明题",
            names_raw="",
            keyword_raw="x",
            synonym_raw="",
            books=[
                bab.BookHit(
                    book_title="有说明的书",
                    kind="cwwl",
                    group=2,
                    match_terms=["x"],
                    messages=[
                        {"id": "a#0", "message_title": "说明"},
                        {"id": "a#1", "message_title": "正文章"},
                    ],
                    notes=[
                        bab.BookNote(
                            message_title="说明",
                            paragraphs=["说明正文甲", "说明正文乙"],
                        )
                    ],
                ),
                bab.BookHit(
                    book_title="无说明的书",
                    kind="cwwl",
                    group=2,
                    match_terms=["x"],
                    messages=[{"id": "b#1", "message_title": "第一章"}],
                    notes=[],
                ),
            ],
        )
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "1. 有说明题.docx"
            bab.write_candidate_docx(res, path)
            doc = Document(str(path))
            note_paras = [
                p
                for p in doc.paragraphs
                if p.runs
                and p.runs[0].font.size
                and abs(p.runs[0].font.size.pt - 10.5) < 0.1
                and _para_left_twips(p) == bab.NOTE_LEFT_TWIPS
            ]
            # 【说明：…】 + 两段正文；审阅页也有 10.5pt，但左缩进不为 1418
            self.assertEqual(len(note_paras), 3)
            self.assertEqual(note_paras[0].text, "【说明：说明】")
            self.assertEqual(note_paras[1].text, "说明正文甲")
            self.assertEqual(note_paras[2].text, "说明正文乙")
            for p in note_paras:
                r = p.runs[0]
                self.assertFalse(bool(r.bold))
                fonts = _run_font_names(r)
                self.assertEqual(fonts["eastAsia"], bab.FONT_SONG)
                self.assertEqual(str(r.font.color.rgb), bab.NOTE_FONT_COLOR)
                self.assertEqual(_para_left_twips(p), 1418)

            # 书名下、篇题上
            texts = [p.text for p in doc.paragraphs]
            bi = texts.index("有说明的书")
            ni = texts.index("【说明：说明】")
            mi = texts.index("说明")  # 篇题列表里保留的「说明」
            self.assertLess(bi, ni)
            self.assertLess(ni, mi)
            self.assertNotIn("【说明：", "\n".join(texts[texts.index("无说明的书") :]))

            tbl = doc.tables[0]
            self.assertEqual(
                [c.text for c in tbl.rows[0].cells],
                ["书名", "篇数", "命中词", "说明"],
            )
            by_title = {row.cells[0].text: row.cells[3].text for row in tbl.rows[1:]}
            self.assertEqual(by_title["有说明的书"], "有")
            self.assertEqual(by_title["无说明的书"], "无")


@unittest.skipUnless(_HAS_PYPINYIN, "pypinyin 未安装")
class TestPinyinSortAndNames(unittest.TestCase):
    def test_sort_known_titles(self):
        titles = ["从天上来的异象", "成全圣徒", "传扬福音"]
        ordered = bab.sort_titles_by_pinyin(titles)
        self.assertEqual(ordered, ["成全圣徒", "传扬福音", "从天上来的异象"])

    def test_output_basename_format(self):
        self.assertEqual(bab.output_basename(1, "成全圣徒"), "1. 成全圣徒")
        self.assertEqual(bab.output_basename(12, "a/b"), "12. a_b")


@unittest.skipUnless(_HAS_DOCX and _HAS_PYPINYIN, "python-docx 或 pypinyin 未安装")
class TestCmdRunDocxPinyin(unittest.TestCase):
    def test_run_pinyin_names_clear_old_and_summary(self):
        catalog_rows = [
            {
                "author": "李常受",
                "book_title": "李常受文集一九五八年第一册，成全圣徒与神家的建造",
                "group": 2,
                "id": "cwwl_a#1",
                "kind": "cwwl",
                "message_number": 1,
                "message_title": "篇一",
                "sort": "2|a",
            },
            {
                "author": "李常受",
                "book_title": "李常受文集一九八三年第一册，成全圣徒传扬福音",
                "group": 4,
                "id": "cwwl_b#1",
                "kind": "cwwl",
                "message_number": 1,
                "message_title": "篇二",
                "sort": "4|a",
            },
        ]
        # keywords 故意用非拼音顺序；run 后应按拼音重编号
        kw_rows = [
            {
                "title": "从天上来的异象",
                "对应name": "从天上来的异象",
                "关键词": "异象",
                "同义词": "",
                "排除词": "",
            },
            {
                "title": "成全圣徒",
                "对应name": "成全圣徒",
                "关键词": "成全圣徒",
                "同义词": "",
                "排除词": "",
            },
            {
                "title": "传扬福音",
                "对应name": "传扬福音",
                "关键词": "传扬福音",
                "同义词": "",
                "排除词": "",
            },
        ]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kw = root / "keywords_by_title.csv"
            catalog = root / "catalog.jsonl"
            cand = root / "candidates"
            cand_txt = root / "candidates_txt"
            summary = root / "summary.csv"
            cand.mkdir()
            cand_txt.mkdir()
            (cand / "999_旧.docx").write_bytes(b"old")
            (cand / "001_旧.txt").write_text("old", encoding="utf-8")
            (cand_txt / "旧.txt").write_text("old", encoding="utf-8")

            with kw.open("w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(
                    f, fieldnames=["title", "对应name", "关键词", "同义词", "排除词"]
                )
                w.writeheader()
                w.writerows(kw_rows)
            catalog.write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in catalog_rows)
                + "\n",
                encoding="utf-8",
            )

            rc = bab.cmd_run(
                keywords_path=kw,
                catalog_path=catalog,
                candidates_dir=cand,
                candidates_txt_dir=cand_txt,
                summary_path=summary,
            )
            self.assertEqual(rc, 0)

            docx_names = sorted(p.name for p in cand.glob("*.docx"))
            txt_names = sorted(p.name for p in cand_txt.glob("*.txt"))
            self.assertEqual(
                docx_names,
                ["1. 成全圣徒.docx", "2. 传扬福音.docx", "3. 从天上来的异象.docx"],
            )
            self.assertEqual(
                txt_names,
                ["1. 成全圣徒.txt", "2. 传扬福音.txt", "3. 从天上来的异象.txt"],
            )
            self.assertFalse((cand / "999_旧.docx").exists())
            self.assertFalse((cand / "001_旧.txt").exists())
            self.assertFalse((cand_txt / "旧.txt").exists())

            with summary.open(encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual([r["序号"] for r in rows], ["1", "2", "3"])
            self.assertEqual(len({r["序号"] for r in rows}), 3)
            self.assertEqual(
                [r["title"] for r in rows],
                ["成全圣徒", "传扬福音", "从天上来的异象"],
            )
            self.assertEqual(
                [r["文件名"] for r in rows],
                ["1. 成全圣徒.docx", "2. 传扬福音.docx", "3. 从天上来的异象.docx"],
            )
            # keywords 行序未被 run 改动
            with kw.open(encoding="utf-8-sig", newline="") as f:
                kw_after = [r["title"] for r in csv.DictReader(f)]
            self.assertEqual(
                kw_after,
                ["从天上来的异象", "成全圣徒", "传扬福音"],
            )


if __name__ == "__main__":
    unittest.main()
