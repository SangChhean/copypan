# -*- coding: utf-8 -*-
"""读经加载时修正表：合成夹具（假篇题），不写真实篇文。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Optional

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


def _write_feast(
    root: Path,
    *,
    year: int,
    code: str,
    mn: int,
    title: str,
    body: str = "壹　假正文",
    conf_name: Optional[str] = None,
) -> str:
    mid = f"feasts_{year}-{code}_{mn}"
    name = conf_name or f"{year}年{code}"
    doc: dict[str, Any] = {
        "id": mid,
        "kind": "feasts",
        "year": year,
        "conference_code": code,
        "conference_name": name,
        "message_number": mn,
        "blocks": [
            {"i": 0, "type": "title", "zh": title, "en": f"EN {mn}"},
            {"i": 1, "type": "heading", "zh": body, "en": f"EN body {mn}"},
        ],
    }
    d = root / "feasts"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{mid}.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return mid


def _write_supp(
    root: Path,
    *,
    year: int,
    code: str,
    mn: int,
    title: str,
) -> str:
    mid = f"feasts_{year}-{code}_{mn}"
    doc = {
        "id": mid,
        "kind": "feasts",
        "year": year,
        "conference_code": code,
        "conference_name": f"{year}年补充{code}",
        "message_number": mn,
        "supplement": True,
        "en_status": "missing",
        "blocks": [
            {"i": 0, "type": "title", "zh": title, "en": ""},
            {"i": 1, "type": "heading", "zh": f"补充正文{mn}", "en": ""},
        ],
    }
    d = root / "feasts"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{mid}.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return mid


class TestFtta2010Renumber(unittest.TestCase):
    def setUp(self):
        from retrieval.reading_json import clear_reading_json_caches

        clear_reading_json_caches()

    def tearDown(self):
        from retrieval.reading_json import clear_reading_json_caches

        clear_reading_json_caches()

    def _mk_trigger_main(self, td: Path) -> Path:
        main = td / "main"
        # 2009: 16 篇；#16 含官网迁出篇题
        for n in range(1, 16):
            _write_feast(
                main,
                year=2009,
                code="ftta-f",
                mn=n,
                title=f"第{n}篇　假秋篇{n}",
                body=f"秋体{n}",
                conf_name="2009年安那翰秋季全时间训练",
            )
        _write_feast(
            main,
            year=2009,
            code="ftta-f",
            mn=16,
            title="第十六篇　召会—神永远经纶里隐藏的奥秘以及珍贵的珠子",
            body="珠子正文MARKER",
            conf_name="2009年安那翰秋季全时间训练",
        )
        # 2010: 16 篇；#1 以第十七篇开头
        for n in range(1, 17):
            prefix = "第十七篇" if n == 1 else f"第{16 + n}篇"
            _write_feast(
                main,
                year=2010,
                code="ftta-s",
                mn=n,
                title=f"{prefix}　假春篇{n}",
                body=f"春体{n}",
                conf_name="2010年安那翰春季全时间训练",
            )
        return main

    def test_applied_renumber_15_17_and_content(self):
        from retrieval.reading_json import build_feast_index, load_message, resolve_feast_message_id

        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        main = self._mk_trigger_main(Path(td.name))

        idx = build_feast_index(main, include_supplement=False)
        self.assertEqual(len(idx[(2009, "ftta-f")].message_numbers), 15)
        self.assertEqual(len(idx[(2010, "ftta-s")].message_numbers), 17)
        self.assertNotIn(16, idx[(2009, "ftta-f")].message_numbers)
        self.assertIn(17, idx[(2010, "ftta-s")].message_numbers)

        doc1 = load_message("feasts_2010-ftta-s_1", root=main, include_supplement=False, use_cache=False)
        self.assertEqual(doc1["id"], "feasts_2010-ftta-s_1")
        self.assertEqual(doc1["message_number"], 1)
        self.assertEqual(doc1["year"], 2010)
        self.assertEqual(doc1["conference_code"], "ftta-s")
        texts = " ".join(str(b.get("zh") or "") for b in doc1["blocks"])
        self.assertIn("珠子正文MARKER", texts)
        # 篇题文字不改
        self.assertIn("召会", doc1["blocks"][0]["zh"])

        doc17 = load_message("feasts_2010-ftta-s_17", root=main, include_supplement=False, use_cache=False)
        self.assertEqual(doc17["message_number"], 17)
        self.assertIn("春体16", " ".join(str(b.get("zh") or "") for b in doc17["blocks"]))

        mid, err = resolve_feast_message_id(2009, "09", 16, root=main, include_supplement=False)
        self.assertIsNone(mid)
        self.assertEqual(err, "没有这一篇（只有15篇）")

    def test_skipped_when_already_official(self):
        from retrieval.reading_corrections import evaluate_corrections
        from retrieval.reading_json import build_feast_index, load_message

        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        main = Path(td.name) / "main"
        # 已是官网：2009 仅 15 篇；2010 有 17 篇且 #1 不是第十七篇开头
        for n in range(1, 16):
            _write_feast(main, year=2009, code="ftta-f", mn=n, title=f"秋{n}")
        for n in range(1, 18):
            _write_feast(
                main,
                year=2010,
                code="ftta-s",
                mn=n,
                title=f"春官网{n}",
                body=f"官网春{n}",
            )
        plan = evaluate_corrections(main)
        ftta = next(d for d in plan.decisions if d.id == "ftta_2010_renumber")
        self.assertFalse(ftta.applied)

        idx = build_feast_index(main, include_supplement=False)
        self.assertEqual(len(idx[(2009, "ftta-f")].message_numbers), 15)
        self.assertEqual(len(idx[(2010, "ftta-s")].message_numbers), 17)
        doc = load_message("feasts_2010-ftta-s_1", root=main, include_supplement=False, use_cache=False)
        self.assertIn("官网春1", " ".join(str(b.get("zh") or "") for b in doc["blocks"]))


class TestIs2018Replace(unittest.TestCase):
    def setUp(self):
        from retrieval.reading_json import clear_reading_json_caches

        clear_reading_json_caches()

    def tearDown(self):
        from retrieval.reading_json import clear_reading_json_caches

        clear_reading_json_caches()

    def test_applied_uses_supplement(self):
        from retrieval.reading_json import build_feast_index, load_message

        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        main = Path(td.name) / "main"
        supp = Path(td.name) / "supp"
        titles = [f"重复篇题{n}" for n in range(1, 9)]
        for n, t in enumerate(titles, 1):
            _write_feast(main, year=2017, code="is", mn=n, title=f"第{n}篇　{t}", body=f"2017主{n}")
            _write_feast(main, year=2018, code="is", mn=n, title=f"第{n}篇　{t}", body=f"2018主{n}")
            _write_supp(supp, year=2018, code="is", mn=n, title=f"官网补充{n}")

        idx = build_feast_index(main, supplement_dir=supp)
        self.assertEqual(len(idx[(2018, "is")].message_numbers), 8)
        doc = load_message(
            "feasts_2018-is_1", root=main, supplement_dir=supp, use_cache=False
        )
        self.assertTrue(doc.get("supplement"))
        self.assertIn("官网补充1", doc["blocks"][0]["zh"])
        self.assertIn("补充正文1", " ".join(str(b.get("zh") or "") for b in doc["blocks"]))

    def test_skipped_keeps_main(self):
        from retrieval.reading_corrections import evaluate_corrections
        from retrieval.reading_json import load_message

        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        main = Path(td.name) / "main"
        supp = Path(td.name) / "supp"
        for n in range(1, 9):
            _write_feast(main, year=2017, code="is", mn=n, title=f"第{n}篇　二零一七独有{n}")
            _write_feast(main, year=2018, code="is", mn=n, title=f"第{n}篇　二零一八独有{n}", body=f"主站2018-{n}")
            _write_supp(supp, year=2018, code="is", mn=n, title=f"补充{n}")

        plan = evaluate_corrections(main)
        d = next(x for x in plan.decisions if x.id == "is_2018_replace_from_supplement")
        self.assertFalse(d.applied)

        doc = load_message(
            "feasts_2018-is_1", root=main, supplement_dir=supp, use_cache=False
        )
        self.assertFalse(doc.get("supplement"))
        self.assertIn("主站2018-1", " ".join(str(b.get("zh") or "") for b in doc["blocks"]))


class TestOverlaySelect(unittest.TestCase):
    def test_overlay_keeps_all_folders_despite_main(self):
        tools = Path(__file__).resolve().parents[2] / "scripts"
        if str(tools) not in sys.path:
            sys.path.insert(0, str(tools))
        from build_reading_supplement import group_docs_by_folder, select_folders_for_target

        docs = [
            {
                "message_key": f"gmfeasts/2018-02 x/{i:02d}/msg. {i} t",
                "message_number": i,
                "message_title": f"题{i}",
                "chunk_index": 0,
                "text": "壹",
            }
            for i in range(1, 9)
        ]
        by_f = group_docs_by_folder(docs)
        keep, skipped = select_folders_for_target(
            by_f,
            {"mode": "overlay"},
            {i: f"主站题{i}" for i in range(1, 9)},
        )
        self.assertEqual(keep, list(range(1, 9)))
        self.assertEqual(skipped, [])


if __name__ == "__main__":
    unittest.main()
