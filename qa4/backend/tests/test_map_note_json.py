# -*- coding: utf-8 -*-
"""map_note_json 加载器 / 展示读经 / manifest 校验（合成夹具，不含真实篇文）。"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "map_note_json"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


class TestMapNoteJsonLoader(unittest.TestCase):
    def test_load_all_and_catalog(self):
        from retrieval.map_note_json import build_catalog_from_map_note_json, load_all_messages

        docs = load_all_messages(_FIXTURES)
        self.assertEqual(len(docs), 3)
        ids = {d["id"] for d in docs}
        self.assertEqual(ids, {"map_note_fx-1", "map_note_fx-2", "map_note_fx-3"})
        cat = build_catalog_from_map_note_json(_FIXTURES)
        self.assertEqual(len(cat.messages), 3)
        with_bread = sum(1 for m in cat.messages if any(b[1] == "b_read" for b in m.blocks))
        self.assertEqual(with_bread, 2)

    def test_missing_dir(self):
        from retrieval.map_note_json import MapNoteJsonError, load_all_messages

        missing = Path(tempfile.mkdtemp()) / "no_map_note_json"
        with self.assertRaises(MapNoteJsonError) as ctx:
            load_all_messages(missing)
        self.assertIn("目录不存在", str(ctx.exception))


class TestMapNoteDisplayDujing(unittest.TestCase):
    def test_with_and_without_b_read(self):
        from retrieval.map_note_json import build_catalog_from_map_note_json
        from retrieval.topic_notes import message_to_direct_block

        cat = build_catalog_from_map_note_json(_FIXTURES)
        with_dj = next(m for m in cat.messages if m.doc_id == "map_note_fx-1")
        no_dj = next(m for m in cat.messages if m.doc_id == "map_note_fx-2")
        b1 = message_to_direct_block(with_dj)
        b2 = message_to_direct_block(no_dj)
        self.assertTrue(b1["has_b_read"])
        self.assertIn("feast-dujing", b1["html_zh"])
        self.assertIn("feast-dujing-label", b1["html_zh"])
        self.assertIn("约三16", b1["html_zh"])
        self.assertIn("神的爱（一）", b1["html_zh"])
        self.assertNotIn("第七系列", b1["html_zh"])
        self.assertFalse(b2["has_b_read"])
        self.assertNotIn("feast-dujing", b2["html_zh"])
        self.assertIn("English 暂无", b1["html_en"])
        self.assertEqual(b1["source"], "map_note_json")

    def test_b_read_without_label_gets_prefix(self):
        from retrieval.topic_notes import MapNoteMessage, message_to_direct_block

        msg = MapNoteMessage(
            book_title="测",
            message_title="第一篇　测",
            message_number=1,
            n_chunks=2,
            blocks=[["第一篇　测", "title"], ["约一1", "b_read"], ["壹　点。", "ot1"]],
            doc_id="map_note_x",
            core="测",
            base="测",
            norm_base="测",
            norm_core="测",
            series_ord=1,
        )
        html = message_to_direct_block(msg)["html_zh"]
        self.assertIn("读经：", html)
        self.assertIn("约一1", html)


class TestMapNoteManifestVerify(unittest.TestCase):
    def test_fixture_sha_and_verify_relaxed(self):
        # 夹具 sha 现场算；verify 对小夹具用 expect_n=3
        import importlib.util

        tools = _BACKEND.parent / "scripts" / "verify_map_note_json.py"
        spec = importlib.util.spec_from_file_location("verify_map_note_json", tools)
        mod = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(mod)

        # 更新 MANIFEST sha 使校验通过
        man_path = _FIXTURES / "MANIFEST.json"
        man = json.loads(man_path.read_text(encoding="utf-8"))
        for meta in man["files"]:
            p = _FIXTURES / meta["path"]
            meta["sha256"] = _sha256(p)
        man_path.write_text(json.dumps(man, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        report = mod.verify_dir(_FIXTURES, expect_n=3, expect_bread=2, missing_csv=None)
        self.assertTrue(report["ok"], report.get("errors"))
        self.assertEqual(report["messages"], 3)
        self.assertEqual(report["with_b_read"], 2)
        self.assertEqual(report["sha_fail"], 0)


if __name__ == "__main__":
    unittest.main()
