
# -*- coding: utf-8 -*-
"""export_reading_json：白名单、单文件独立、--check 只发 _count。"""
from __future__ import annotations

import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

import importlib.util
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
_TOOL = _REPO / "qa4" / "scripts" / "export_reading_json.py"

def _load_export_mod():
    spec = importlib.util.spec_from_file_location("export_reading_json", _TOOL)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod

class ExportReadingHttpWhitelistTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_export_mod()

    def test_get_allowed(self):
        self.mod.assert_request_allowed("GET", "/pan_reading/_doc/life_1-1")
        self.mod.assert_request_allowed("get", "/")

    def test_post_search_count_allowed(self):
        self.mod.assert_request_allowed("POST", "/life_titles/_search")
        self.mod.assert_request_allowed("POST", "/feasts_titles/_count")

    def test_put_blocked(self):
        with self.assertRaises(PermissionError):
            self.mod.assert_request_allowed("PUT", "/pan_reading/_doc/x")

    def test_delete_blocked(self):
        with self.assertRaises(PermissionError):
            self.mod.assert_request_allowed("DELETE", "/pan_reading/_doc/x")

    def test_post_other_path_blocked(self):
        with self.assertRaises(PermissionError):
            self.mod.assert_request_allowed("POST", "/pan_reading/_update/x")
        with self.assertRaises(PermissionError):
            self.mod.assert_request_allowed("POST", "/_bulk")
        with self.assertRaises(PermissionError):
            self.mod.assert_request_allowed("POST", "/pan_reading/_doc/x")

    def test_client_request_respects_whitelist(self):
        es = self.mod.EsHttp("http://127.0.0.1:9", "u", "p", timeout=1)
        with self.assertRaises(PermissionError):
            es.request("DELETE", "/foo")
        with self.assertRaises(PermissionError):
            es.request("PUT", "/life/_doc/1", {"a": 1})
        with self.assertRaises(PermissionError):
            es.request("POST", "/_bulk", {})

class ExportReadingStandaloneTest(unittest.TestCase):
    def test_copy_to_empty_tmpdir_help_no_importerror(self):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "export_reading_json.py"
            shutil.copy2(_TOOL, dest)
            proc = subprocess.run(
                [sys.executable, str(dest), "--help"],
                cwd=td,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertNotIn("ImportError", proc.stderr)
            self.assertNotIn("ModuleNotFoundError", proc.stderr)
            self.assertIn("usage:", proc.stdout.lower())

class ExportReadingCheckTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_export_mod()

    def test_run_check_only_get_root_and_count(self):
        es = self.mod.EsHttp("http://127.0.0.1:9", "u", "p", timeout=1)
        seen = []

        def fake_request(method, path, body=None):
            self.mod.assert_request_allowed(method, path)
            np = self.mod._normalize_path(path)
            seen.append((method.upper(), np))
            es.last_requests.append((method.upper(), np))
            if method.upper() == "GET" and np == "/":
                return {"version": {"number": "9.0.0"}, "cluster_name": "c"}
            if method.upper() == "POST" and np.endswith("/_count"):
                return {"count": 7}
            raise AssertionError("bad request {} {}".format(method, path))

        es.request = fake_request  # type: ignore
        rc = self.mod.run_check(es)
        self.assertEqual(rc, 0)
        self.assertEqual(seen[0], ("GET", "/"))
        self.assertEqual(
            [p for m, p in seen if m == "POST"],
            ["/pan_reading/_count", "/life_titles/_count", "/feasts_titles/_count"],
        )
        self.assertFalse(any(p.endswith("/_search") for _, p in seen))
        self.assertFalse(any(m in ("PUT", "DELETE") for m, _ in seen))

class ExportReadingTransformTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_export_mod()

    def test_no_level_fields_in_json(self):
        src = {
            "bread": [{"text": "节期"}, {"text": "2020年夏训"}],
            "zh": [["第一篇　题", "title"], ["读经：耶一1", "b_read"]],
            "en": [["Message One", "title"], ["Scripture Reading: Jer. 1:1", "b_read"]],
        }
        doc = self.mod.pan_source_to_doc(src, "feasts", "feasts_2020-st_1")
        self.assertEqual(doc["blocks"][1]["zh"], "读经：耶一1")
        self.assertNotIn("level", doc["blocks"][1])
        self.assertNotIn("level_src", doc["blocks"][1])
        self.assertEqual(doc["year"], 2020)
        self.assertEqual(doc["conference_code"], "st")
        self.assertEqual(doc["message_number"], 1)

    def test_life_meta_from_id(self):
        src = {
            "bread": [{"text": "生命读经"}, {"text": "罗马书生命读经"}],
            "zh": [["第十一篇　题", "title"]],
            "en": [["Message 11", "title"]],
        }
        doc = self.mod.pan_source_to_doc(src, "life", "life_45-11")
        self.assertEqual(doc["book_no"], 45)
        self.assertEqual(doc["message_number"], 11)
        self.assertNotIn("book_name", doc)
        self.assertNotIn("level", doc["blocks"][0])

if __name__ == "__main__":
    unittest.main()
