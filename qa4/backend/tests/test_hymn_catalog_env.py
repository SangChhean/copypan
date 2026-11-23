# -*- coding: utf-8 -*-
"""QA4_HYMN_CATALOG_JSON：默认路径 / 环境变量覆盖 / 缺失提示。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from hymn.catalog import DEFAULT_JSON, HymnCatalog, _resolve_catalog_json, reset_catalog


def _mini_catalog_json(path: Path) -> None:
    """最小合法整首块（chunk_index=0）。"""
    row = {
        "chunk_index": 0,
        "series": "诗歌",
        "hymn_number": 1,
        "name": "测",
        "title": "测",
        "text": "一行",
    }
    path.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")


class TestHymnCatalogEnv(unittest.TestCase):
    def setUp(self) -> None:
        self._old = os.environ.get("QA4_HYMN_CATALOG_JSON")
        os.environ.pop("QA4_HYMN_CATALOG_JSON", None)
        reset_catalog()

    def tearDown(self) -> None:
        os.environ.pop("QA4_HYMN_CATALOG_JSON", None)
        if self._old is not None:
            os.environ["QA4_HYMN_CATALOG_JSON"] = self._old
        reset_catalog()

    def test_resolve_default_when_env_unset(self) -> None:
        self.assertEqual(_resolve_catalog_json(None), DEFAULT_JSON)

    def test_env_overrides_default(self) -> None:
        with tempfile.TemporaryDirectory(prefix="qa4_hymn_cat_") as td:
            p = Path(td) / "chunks_hymns.json"
            _mini_catalog_json(p)
            os.environ["QA4_HYMN_CATALOG_JSON"] = str(p)
            self.assertEqual(_resolve_catalog_json(None), p)
            cat = HymnCatalog()
            cat.ensure_loaded()
            self.assertTrue(cat.exists("big", 1))
            self.assertEqual(Path(cat.source), p)

    def test_missing_file_message_hints_env(self) -> None:
        missing = Path(tempfile.mkdtemp(prefix="qa4_hymn_miss_")) / "no_such.json"
        os.environ["QA4_HYMN_CATALOG_JSON"] = str(missing)
        cat = HymnCatalog()
        with self.assertRaises(FileNotFoundError) as cm:
            cat.ensure_loaded()
        msg = str(cm.exception)
        self.assertIn("QA4_HYMN_CATALOG_JSON", msg)
        self.assertIn(str(missing), msg)


if __name__ == "__main__":
    unittest.main()
