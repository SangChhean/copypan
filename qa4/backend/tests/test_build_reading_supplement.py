# -*- coding: utf-8 -*-
"""build_reading_supplement：folder 篇号、冲突跳过、与加载合并。"""
from __future__ import annotations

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


class TestFolderNumbering(unittest.TestCase):
    def test_collision_two_msgs_same_message_number_different_folders(self):
        """2000 春长老真实撞车形态：folder 1 与 folder 4 的 message_number 都是 1。"""
        from build_reading_supplement import (
            folder_num_from_key,
            group_docs_by_folder,
            title_for_folder,
        )

        docs = [
            {
                "message_key": "gmfeasts/2000-02 春季长老训练/01/msg. 1 神的行政",
                "message_number": 1,
                "message_title": "神的行政",
                "chunk_index": 0,
                "text": "壹　神的行政",
            },
            {
                "message_key": "gmfeasts/2000-02 春季长老训练/01/msg. 1 神的行政",
                "message_number": 1,
                "message_title": "神的行政",
                "chunk_index": 1,
                "text": "一　细则",
            },
            {
                "message_key": "gmfeasts/2000-02 春季长老训练/04/msg. 1 钉死肉体，凭调和的灵而行",
                "message_number": 1,
                "message_title": "钉死肉体，凭调和的灵而行",
                "chunk_index": 0,
                "text": "壹　钉死肉体",
            },
            {
                "message_key": "gmfeasts/2000-02 春季长老训练/04/msg. 1 钉死肉体，凭调和的灵而行",
                "message_number": 1,
                "message_title": "钉死肉体，凭调和的灵而行",
                "chunk_index": 1,
                "text": "一　凭灵而行",
            },
        ]
        self.assertEqual(folder_num_from_key(docs[0]["message_key"]), 1)
        self.assertEqual(folder_num_from_key(docs[2]["message_key"]), 4)
        by_f = group_docs_by_folder(docs)
        self.assertEqual(sorted(by_f.keys()), [1, 4])
        self.assertEqual(title_for_folder(by_f[1], 1), "神的行政")
        self.assertEqual(title_for_folder(by_f[4], 4), "钉死肉体，凭调和的灵而行")
        self.assertNotEqual(title_for_folder(by_f[1], 1), title_for_folder(by_f[4], 4))
        # 若按 message_number 会合成 1 组——此处断言两组独立
        self.assertEqual(len(by_f[1]), 2)
        self.assertEqual(len(by_f[4]), 2)

    def test_orphan_path_keeps_all_chunks_in_chunk_order(self):
        """message_key 无 /NN/msg 时：按 message_number 收齐全部 chunk，不丢块。

        合成夹具（非真实篇文）：三块含壹/贰/叁，去重后仍三块；篇题取第一块。
        """
        from build_reading_supplement import (
            build_message_doc,
            group_docs_by_folder,
            title_for_folder,
        )
        from retrieval.life_html import outline_level

        # 故意乱序 + 一块重复，路径形如 2026：…/msg. N 题（无 folder）
        docs = [
            {
                "message_key": "gmfeasts/fixture-conf/msg. 3 合成篇题丙",
                "message_number": 3,
                "message_title": "合成篇题丙",
                "chunk_index": 1,
                "text": "贰　合成大点贰\n一　细则乙",
            },
            {
                "message_key": "gmfeasts/fixture-conf/msg. 3 合成篇题丙",
                "message_number": 3,
                "message_title": "合成篇题丙",
                "chunk_index": 0,
                "text": "壹　合成大点壹\n一　细则甲",
            },
            {
                "message_key": "gmfeasts/fixture-conf/msg. 3 合成篇题丙",
                "message_number": 3,
                "message_title": "合成篇题丙",
                "chunk_index": 2,
                "text": "叁　合成大点叁\n一　细则丙",
            },
            # 重复块（同 key + chunk_index）应去重
            {
                "message_key": "gmfeasts/fixture-conf/msg. 3 合成篇题丙",
                "message_number": 3,
                "message_title": "合成篇题丙",
                "chunk_index": 1,
                "text": "贰　合成大点贰\n一　细则乙",
            },
        ]
        by_f = group_docs_by_folder(docs)
        self.assertEqual(list(by_f.keys()), [3])
        group = by_f[3]
        self.assertEqual(len(group), 3)
        self.assertEqual([int(d["chunk_index"]) for d in group], [0, 1, 2])
        self.assertEqual(title_for_folder(group, 3), "合成篇题丙")

        built = build_message_doc(
            year=2099,
            code="fx",
            conference_name="合成场次",
            message_number=3,
            message_title=title_for_folder(group, 3),
            docs=group,
        )
        tops = [
            str(b.get("zh") or "")
            for b in built["blocks"]
            if outline_level(str(b.get("zh") or "")) == 1
        ]
        self.assertEqual(len(tops), 3, msg=tops)
        self.assertTrue(tops[0].startswith("壹"))
        self.assertTrue(tops[1].startswith("贰"))
        self.assertTrue(tops[2].startswith("叁"))
        # 全部块正文进了 blocks（title + 各行）
        body = "\n".join(str(b.get("zh") or "") for b in built["blocks"])
        self.assertIn("合成大点壹", body)
        self.assertIn("合成大点贰", body)
        self.assertIn("合成大点叁", body)
        self.assertIn("细则甲", body)
        self.assertIn("细则乙", body)
        self.assertIn("细则丙", body)


class TestConflictSkip(unittest.TestCase):
    def test_gap_skipped_when_title_conflicts(self):
        from build_reading_supplement import select_folders_for_target, group_docs_by_folder

        docs = [
            {
                "message_key": "gmfeasts/2006-04 夏季训练/01/msg. 1 基督的身体—神圣经纶的目标",
                "message_number": 1,
                "message_title": "基督的身体—神圣经纶的目标",
                "chunk_index": 0,
                "text": "壹",
            },
            {
                "message_key": "gmfeasts/2006-04 夏季训练/02/msg. 2 基督身体的实际",
                "message_number": 2,
                "message_title": "基督身体的实际",
                "chunk_index": 0,
                "text": "壹",
            },
        ]
        by_f = group_docs_by_folder(docs)
        # 主站已有同题（不同篇号）→ 冲突不补
        main_titles = {6: "以弗所书中基督的身体（一）基督身体的启示", 9: "基督身体的实际"}
        keep, skipped = select_folders_for_target(
            by_f,
            {"mode": "gaps", "only_folders": [1, 2]},
            main_titles,
        )
        self.assertIn(1, keep)
        self.assertNotIn(2, keep)
        self.assertTrue(any(s["folder"] == 2 and "title_conflicts" in s["reason"] for s in skipped))

    def test_gap_skipped_when_same_number_on_main(self):
        from build_reading_supplement import select_folders_for_target, group_docs_by_folder

        docs = [
            {
                "message_key": "gmfeasts/x/01/msg. 1 A",
                "message_number": 1,
                "message_title": "篇题甲",
                "chunk_index": 0,
                "text": "壹",
            }
        ]
        by_f = group_docs_by_folder(docs)
        keep, skipped = select_folders_for_target(
            by_f,
            {"mode": "gaps", "only_folders": [1]},
            {1: "主站已有第1篇"},
        )
        self.assertEqual(keep, [])
        self.assertEqual(skipped[0]["reason"], "same_message_number_exists_on_main")


class TestMergeSupplement(unittest.TestCase):
    def tearDown(self):
        from retrieval.reading_json import clear_reading_json_caches

        clear_reading_json_caches()

    def test_main_missing_msg_filled_by_supplement_index_union(self):
        """主站有 #1，补充有 #4（撞车场景不同篇号）；并集可解析两篇且内容不同。"""
        from retrieval.reading_json import build_feast_index, load_message, resolve_feast_message_id

        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        main = Path(td.name) / "main"
        supp = Path(td.name) / "supp"
        (main / "feasts").mkdir(parents=True)
        (supp / "feasts").mkdir(parents=True)

        def write(root: Path, mid: str, year: int, code: str, n: int, title: str, body: str):
            doc = {
                "id": mid,
                "kind": "feasts",
                "year": year,
                "conference_code": code,
                "conference_name": "2000年春季长老训练",
                "message_number": n,
                "blocks": [
                    {"i": 0, "type": "title", "zh": title, "en": ""},
                    {"i": 1, "type": "ot1", "zh": body, "en": ""},
                ],
            }
            if "supp" in str(root):
                doc["supplement"] = True
                doc["en_status"] = "missing"
            (root / "feasts" / f"{mid}.json").write_text(
                json.dumps(doc, ensure_ascii=False), encoding="utf-8"
            )

        write(main, "feasts_2000-is_1", 2000, "is", 1, "神的行政", "壹　主站篇1")
        write(supp, "feasts_2000-is_4", 2000, "is", 4, "钉死肉体，凭调和的灵而行", "壹　补充篇4")

        idx = build_feast_index(main, supplement_dir=supp)
        self.assertEqual(idx[(2000, "is")].message_numbers, {1, 4})

        mid1, err1 = resolve_feast_message_id(
            2000, "02", 1, root=main, supplement_dir=supp, feast_name="2000年春季长老训练"
        )
        mid4, err4 = resolve_feast_message_id(
            2000, "02", 4, root=main, supplement_dir=supp, feast_name="2000年春季长老训练"
        )
        self.assertEqual(mid1, "feasts_2000-is_1")
        self.assertIsNone(err1)
        self.assertEqual(mid4, "feasts_2000-is_4")
        self.assertIsNone(err4)

        d1 = load_message(mid1, root=main, supplement_dir=supp, use_cache=False)
        d4 = load_message(mid4, root=main, supplement_dir=supp, use_cache=False)
        self.assertEqual(d1["blocks"][0]["zh"], "神的行政")
        self.assertEqual(d4["blocks"][0]["zh"], "钉死肉体，凭调和的灵而行")
        self.assertNotEqual(d1["blocks"][1]["zh"], d4["blocks"][1]["zh"])
        self.assertTrue(d4.get("supplement"))


if __name__ == "__main__":
    unittest.main()
