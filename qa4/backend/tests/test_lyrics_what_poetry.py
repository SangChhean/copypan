# -*- coding: utf-8 -*-
"""「…是什么诗歌」类：去提示后要命中；规则层稳定走 lyrics_rule。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from hymn.lyrics import (
    LyricsIndex,
    find_lyrics,
    lyric_intent,
    normalize_lyric_text,
    reset_lyrics_index,
)
from pipeline.step03_rules import apply_rule_plan
from tests._fast_hymn_env import attach_synth_to_deps


def _rows_real_structure():
    """结构对齐 ES full 块：首行 name 前缀 + 一　节；正文为合成字，非线上原文。"""
    return [
        {
            "series": "big",
            "hymn_number": 169,
            "name": "诗歌第169首　合成性命测试",
            "title": "合成性命测试",
            "text": (
                "诗歌第169首　合成性命测试\n"
                "一　耶稣，耶稣，我的性命，因为爱的缘故。\n"
                " 副　耶稣，耶稣，最爱救主。"
            ),
        },
        {
            "series": "sup",
            "hymn_number": 301,
            "name": "补充本诗歌第301首　合成良人测试",
            "title": "合成良人测试",
            "text": (
                "补充本诗歌第301首　合成良人测试\n"
                "一　你是我良人，哦，全然美丽可爱。\n"
                " 二　其余合成内容避免误触。"
            ),
        },
        {
            "series": "sup",
            "hymn_number": 254,
            "name": "补充本诗歌第254首　合成秘诀测试",
            "title": "合成秘诀测试",
            "text": (
                "补充本诗歌第254首　合成秘诀测试\n"
                "一　生活秘诀欢然寻得，行走在光中。"
            ),
        },
    ]


class TestLyricsWhatPoetry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        reset_lyrics_index()
        cls.index = LyricsIndex.from_rows(_rows_real_structure())
        from config import load_config_json

        class D:
            pass

        d = D()
        d.cfg = load_config_json("pipeline.json")
        d.bible = None
        d.lyrics_index = cls.index
        d.lexicon_norm_names = frozenset()
        attach_synth_to_deps(d)  # hymn catalog for parse; lyrics_index 已覆盖
        d.lyrics_index = cls.index
        cls.deps = d

    def test_strip_shi_shenme_shige(self):
        cases = [
            ("耶稣耶稣我的性命，是什么诗歌", "耶稣耶稣我的性命"),
            ("你是我良人，是什么诗歌", "你是我良人"),
            ("你是我良人，哦，全然美丽可爱，是什么诗歌", "你是我良人哦全然美丽可爱"),
            ("生活秘诀欢然寻得，什么诗歌", "生活秘诀欢然寻得"),
            ("耶穌耶穌我的性命，是什麼詩歌", "耶稣耶稣我的性命"),  # 繁体
        ]
        for q, expect in cases:
            with self.subTest(q=q):
                self.assertEqual(normalize_lyric_text(q, strip_hints=True), expect)

    def test_find_three_targets(self):
        expect = {
            "耶稣耶稣我的性命，是什么诗歌": ("big", 169),
            "你是我良人，是什么诗歌": ("sup", 301),
            "你是我良人，哦，全然美丽可爱，是什么诗歌": ("sup", 301),
            "生活秘诀欢然寻得，什么诗歌": ("sup", 254),
        }
        for q, (series, num) in expect.items():
            with self.subTest(q=q):
                r = find_lyrics(q, index=self.index)
                self.assertEqual(r["status"], "found", q)
                m0 = r["matches"][0]
                self.assertEqual(m0["series_code"], series)
                self.assertEqual(m0["hymn_number"], num)
                self.assertEqual(m0["match_type"], "exact")

    def test_not_found_still(self):
        r = find_lyrics("完全虚构绝无命中的长句甲乙丙丁，是什么诗歌", index=self.index)
        self.assertEqual(r["status"], "not_found")

    def test_rule_enumeration_stable_lyrics_path(self):
        patterns = [
            "{}，是什么诗歌",
            "{}是什么诗歌",
            "{}，什么诗歌",
            "{}什么诗歌",
            "{}，是哪首诗歌",
            "{}出自哪首诗歌",
            "哪首诗歌有这句：{}",
        ]
        frag = "耶稣耶稣我的性命"
        for pat in patterns:
            q = pat.format(frag)
            with self.subTest(q=q):
                self.assertTrue(lyric_intent(q, index=self.index), q)
                o = apply_rule_plan(q, q, self.deps, bible=None)
                self.assertTrue(o.skip_llm, q)
                self.assertEqual(o.plan.source, "lyrics_rule", q)
                self.assertEqual(o.plan.main_type, "诗歌", q)
                self.assertEqual(o.plan.locator.hymn_number, 169, q)
                self.assertIn("按歌词匹配", o.plan.understanding)


if __name__ == "__main__":
    unittest.main()
