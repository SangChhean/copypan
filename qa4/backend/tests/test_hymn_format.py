# -*- coding: utf-8 -*-
"""诗歌歌词：去重标题、节解析、繁体字段。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from hymn.format import parse_hymn_stanzas, strip_duplicate_title_line, stanzas_to_text
from hymn.payload import build_hymn_data


class TestStripDuplicateTitle(unittest.TestCase):
    def test_strips_first_line_matching_name(self):
        name = "诗歌第1首　颂赞三一神─祂的计划"
        text = f"{name}\n一　但愿荣耀归于圣父\n 二　当我观赏广大创造"
        out = strip_duplicate_title_line(text, name=name, title="颂赞三一神─祂的计划")
        self.assertFalse(out.startswith("诗歌第1首"))
        self.assertTrue(out.startswith("一　但愿"))
        self.assertEqual(out.count(name), 0)

    def test_keeps_when_different(self):
        text = "一　若无流血\n二　第二句"
        out = strip_duplicate_title_line(text, name="诗歌第15首　敬拜父", title="敬拜父")
        self.assertEqual(out, text)


class TestParseStanzas(unittest.TestCase):
    def test_six_stanzas(self):
        text = (
            "一　但愿荣耀归于圣父，并圣子基督。\n"
            " 二　当我观赏广大创造─神智所制订。\n"
            " 三　但是我神，你是深愿。\n"
            " 四　你话已向我们启示。\n"
            " 五　因此藉着基督救赎。\n"
            " 六　但愿荣耀归于圣父。"
        )
        st = parse_hymn_stanzas(text)
        self.assertEqual(len(st), 6)
        self.assertEqual([s["label"] for s in st], list("一二三四五六"))
        self.assertTrue(st[0]["lines"][0].startswith("但愿荣耀"))
        self.assertTrue(st[1]["lines"][0].startswith("当我观赏"))

    def test_supplement_quote_line_kept(self):
        text = (
            "一　第一句正文。\n"
            "「这是引文单独一行」\n"
            "续写本句。\n"
            " 二　第二节。"
        )
        st = parse_hymn_stanzas(text)
        self.assertEqual(len(st), 2)
        self.assertEqual(st[0]["label"], "一")
        self.assertEqual(len(st[0]["lines"]), 3)
        self.assertIn("引文", st[0]["lines"][1])
        self.assertEqual(st[1]["label"], "二")

    def test_no_stanza_number_single_block(self):
        text = "整首没有节号的诗歌\n第二行仍属同一段"
        st = parse_hymn_stanzas(text)
        self.assertEqual(len(st), 1)
        self.assertEqual(st[0]["label"], "")
        self.assertEqual(len(st[0]["lines"]), 2)

    def test_unknown_marker_passthrough(self):
        text = "（插入）特殊标记原样\n一　正规第一节"
        st = parse_hymn_stanzas(text)
        self.assertEqual(st[0]["label"], "")
        self.assertIn("（插入）", st[0]["lines"][0])
        self.assertEqual(st[1]["label"], "一")


class TestBuildHymnDataFormat(unittest.TestCase):
    def test_payload_strips_title_and_has_tw(self):
        name = "诗歌第1首　颂赞三一神─祂的计划"
        data = build_hymn_data(
            {
                "blocks": [
                    {
                        "series": "诗歌",
                        "hymn_number": 1,
                        "name": name,
                        "title": "颂赞三一神─祂的计划",
                        "text": f"{name}\n一　但愿荣耀归于圣父\n 二　当我观赏",
                        "reference": "（英 1　西 1）",
                    }
                ]
            }
        )
        h = data["hymns"][0]
        self.assertNotIn(name, h["text"])
        self.assertTrue(h["text"].startswith("一　"))
        self.assertEqual(h["text"].count("颂赞三一神"), 0)
        self.assertEqual(len(h["stanzas"]), 2)
        self.assertEqual(h["stanzas"][0]["label"], "一")
        self.assertIn("願", h["text_zh_tw"] + h["name_zh_tw"])  # 繁体愿/願
        self.assertEqual(h["langs"], ["zh", "zh_tw"])
        self.assertNotIn("en", h["langs"])
        # 复制还原仍无重复标题
        plain = stanzas_to_text(h["stanzas"])
        self.assertEqual(plain.count(name), 0)
        self.assertIn("但愿荣耀", plain)


if __name__ == "__main__":
    unittest.main()
