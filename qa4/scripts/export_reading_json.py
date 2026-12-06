# -*- coding: utf-8 -*-
"""从主站 ES 只读导出生命读经 / 节期 pan_reading 为一篇一 JSON。

单文件、仅标准库（兼容 Python 3.8）；不依赖 elasticsearch 包，也不 import 仓库内模块。
账号密码只从环境变量 ES_USER / ES_PASS 读取（或 --local-env 映射），永不打印、不接受命令行传密。

服务器（脚本已 scp 到工作目录后）：
  python3 export_reading_json.py --es-url http://127.0.0.1:9201 --check
  python3 export_reading_json.py --es-url http://127.0.0.1:9201 \\
    --kinds life,feasts --out ./out --qps 5
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

# ---------- ES HTTP（白名单） ----------

_POST_SUFFIXES = ("/_search", "/_count")


def _normalize_path(path: str) -> str:
    p = path if path.startswith("/") else "/" + path
    return p.split("?", 1)[0]


def assert_request_allowed(method: str, path: str) -> None:
    """只允许 GET；POST 仅 _search / _count。其它一律抛错。"""
    m = (method or "").upper()
    p = _normalize_path(path)
    if m == "GET":
        return
    if m == "POST" and any(p.endswith(suf) for suf in _POST_SUFFIXES):
        return
    raise PermissionError("ES request blocked: {} {}".format(m, p))


class EsHttp(object):
    """极简 ES 客户端（urllib + basic auth）。"""

    def __init__(self, base_url, user, password, timeout=60.0):
        # type: (str, str, str, float) -> None
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        token = base64.b64encode(
            "{}:{}".format(user, password).encode("utf-8")
        ).decode("ascii")
        self._auth = "Basic {}".format(token)
        self.last_requests = []  # type: List[Tuple[str, str]]

    def request(self, method, path, body=None):
        # type: (str, str, Optional[dict]) -> dict
        assert_request_allowed(method, path)
        self.last_requests.append((method.upper(), _normalize_path(path)))
        url = self.base_url + (path if path.startswith("/") else "/" + path)
        data = None
        headers = {
            "Authorization": self._auth,
            "Accept": "application/json",
        }
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(
                "ES HTTP {} {} {}: {}".format(e.code, method, path, detail)
            )

    def get(self, path):
        # type: (str) -> dict
        return self.request("GET", path)

    def post(self, path, body):
        # type: (str, dict) -> dict
        return self.request("POST", path, body)


# ---------- .env / 连接 ----------

def load_env_file(path):
    # type: (Path) -> Dict[str, str]
    """标准库解析 KEY=VALUE；不打印。"""
    out = {}  # type: Dict[str, str]
    if not path.is_file():
        raise FileNotFoundError(str(path))
    with path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            k = k.strip()
            v = v.strip().strip("'").strip('"')
            out[k] = v
    return out


def _find_local_env():
    # type: () -> Path
    """本机 --local-env：相对本文件或 cwd 找 back_mic/backend/.env。"""
    here = Path(__file__).resolve()
    candidates = [
        here.parents[2] / "back_mic" / "backend" / ".env",  # …/copypan/qa4/scripts/→repo
        Path.cwd() / "back_mic" / "backend" / ".env",
        Path.cwd() / ".." / "back_mic" / "backend" / ".env",
    ]
    for p in candidates:
        try:
            rp = p.resolve()
        except Exception:
            continue
        if rp.is_file():
            return rp
    raise FileNotFoundError("back_mic/backend/.env not found for --local-env")


def resolve_connection(args):
    # type: (argparse.Namespace) -> Tuple[str, str, str]
    """返回 (es_url, user, password)。密码来自环境，不打印。"""
    if getattr(args, "local_env", False):
        vals = load_env_file(_find_local_env())
        host = vals.get("ES_HOST") or "localhost"
        port = vals.get("ES_PORT") or "9200"
        url = args.es_url or "http://{}:{}".format(host, port)
        user = vals.get("ES_USERNAME") or os.environ.get("ES_USER") or ""
        password = vals.get("ES_PASSWORD") or os.environ.get("ES_PASS") or ""
        if user and not os.environ.get("ES_USER"):
            os.environ["ES_USER"] = user
        if password and not os.environ.get("ES_PASS"):
            os.environ["ES_PASS"] = password
        return url, user, password

    url = args.es_url
    if not url:
        raise SystemExit("需要 --es-url，或本机调试加 --local-env")
    user = os.environ.get("ES_USER") or ""
    password = os.environ.get("ES_PASS") or ""
    if not user:
        raise SystemExit("请设置环境变量 ES_USER（密码用 ES_PASS；勿用命令行传密）")
    return url, user, password


# ---------- 取篇目 ----------

def _extract_refid_from_title_hit(hit):
    # type: (dict) -> Optional[str]
    src = hit.get("_source") or {}
    tags = src.get("tags")
    if isinstance(tags, list):
        for t in tags:
            if isinstance(t, (list, tuple)) and len(t) >= 2 and "整篇" in str(t[0]):
                rid = str(t[1]).strip()
                return rid or None
    doc_id = str(hit.get("_id") or "")
    m = re.match(r"(life_\d+-\d+)", doc_id)
    if m:
        return m.group(1)
    m2 = re.match(r"(feasts_.+_\d+)-\d+$", doc_id)
    if m2:
        return m2.group(1)
    m3 = re.match(r"(feasts_.+_\d+)$", doc_id)
    if m3:
        return m3.group(1)
    return None


def _title_sort_clauses():
    # type: () -> List[dict]
    return [
        {"id.keyword": {"order": "asc", "unmapped_type": "keyword", "missing": "_last"}},
        {"_shard_doc": "asc"},
    ]


def iter_title_refids(es, index, page_size=100, limit=None):
    # type: (EsHttp, str, int, Optional[int]) -> List[str]
    """search_after 分页取全部篇 refid。不用 scroll。"""
    refids = []  # type: List[str]
    seen = set()  # type: set
    search_after = None
    sort = _title_sort_clauses()
    while True:
        body = {
            "size": page_size,
            "sort": sort,
            "_source": ["id", "tags", "title", "zh"],
            "query": {"match_all": {}},
        }  # type: Dict[str, Any]
        if search_after is not None:
            body["search_after"] = search_after
        try:
            r = es.post("/{}/_search".format(index), body)
        except RuntimeError as e:
            if search_after is None and "_shard_doc" in str(e):
                sort = [{"id.keyword": {"order": "asc", "unmapped_type": "keyword"}}]
                continue
            if search_after is None and "id.keyword" in str(e):
                sort = [{"_shard_doc": "asc"}]
                continue
            raise
        hits = ((r.get("hits") or {}).get("hits")) or []
        if not hits:
            break
        for h in hits:
            rid = _extract_refid_from_title_hit(h)
            if rid and rid not in seen:
                seen.add(rid)
                refids.append(rid)
                if limit is not None and len(refids) >= limit:
                    return refids
        search_after = hits[-1].get("sort")
        if search_after is None:
            break
    return refids


# ---------- 文档转换（无 level；层级读取时再算） ----------

_LIFE_ID_RE = re.compile(r"^life_(\d+)-(\d+)$")
_FEAST_ID_RE = re.compile(r"^feasts_((?:19|20)\d{2})-([A-Za-z0-9-]+)_(\d+)$")


def _bread_texts(bread):
    # type: (Any) -> List[str]
    out = []  # type: List[str]
    if isinstance(bread, list):
        for b in bread:
            if isinstance(b, dict) and b.get("text"):
                out.append(str(b["text"]))
    return out


def _life_meta(doc_id):
    # type: (str) -> dict
    m = _LIFE_ID_RE.match(doc_id)
    return {
        "book_no": int(m.group(1)) if m else None,
        "message_number": int(m.group(2)) if m else None,
    }


def _feast_meta(doc_id, bread):
    # type: (str, List[str]) -> dict
    m = _FEAST_ID_RE.match(doc_id)
    year = int(m.group(1)) if m else None
    conf_code = m.group(2) if m else None
    msg_no = int(m.group(3)) if m else None
    conf_name = None  # type: Optional[str]
    for t in bread:
        if t in ("首页", "节期"):
            continue
        if re.fullmatch(r"(19|20)\d{2}年", t):
            continue
        if "篇" in t and len(t) <= 6:
            continue
        conf_name = t
    return {
        "year": year,
        "conference_code": conf_code,
        "conference_name": conf_name,
        "message_number": msg_no,
    }


def pan_source_to_doc(src, kind, doc_id):
    # type: (dict, str, str) -> dict
    """只写原文 + 从 id/bread 可解析的标识；不写 level/level_src。"""
    zh = src.get("zh") if isinstance(src.get("zh"), list) else []
    en = src.get("en") if isinstance(src.get("en"), list) else []
    n = max(len(zh), len(en))
    blocks = []  # type: List[dict]
    kind_norm = "life" if kind == "life" else "feasts"
    for i in range(n):
        z_row = zh[i] if i < len(zh) else ["", ""]
        e_row = en[i] if i < len(en) else ["", ""]
        z_text = z_row[0] if isinstance(z_row, (list, tuple)) and len(z_row) > 0 else ""
        e_text = e_row[0] if isinstance(e_row, (list, tuple)) and len(e_row) > 0 else ""
        z_type = z_row[1] if isinstance(z_row, (list, tuple)) and len(z_row) > 1 else ""
        blocks.append({"i": i, "type": z_type, "zh": z_text, "en": e_text})
    bread = src.get("bread")
    out = {
        "id": doc_id,
        "kind": kind_norm,
        "bread": bread,
        "blocks": blocks,
    }  # type: Dict[str, Any]
    if kind_norm == "life":
        out.update(_life_meta(doc_id))
    else:
        out.update(_feast_meta(doc_id, _bread_texts(bread)))
    return out


def kind_from_refid(rid):
    # type: (str) -> str
    if rid.startswith("life_"):
        return "life"
    if rid.startswith("feasts_"):
        return "feasts"
    raise ValueError("cannot infer kind from id: {}".format(rid))


def sha256_file(path):
    # type: (Path) -> str
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


class RateLimiter(object):
    def __init__(self, qps):
        # type: (float) -> None
        self.min_interval = 1.0 / max(qps, 0.01)
        self._last = 0.0

    def wait(self):
        # type: () -> None
        now = time.monotonic()
        gap = self._last + self.min_interval - now
        if gap > 0:
            time.sleep(gap)
        self._last = time.monotonic()


def run_check(es):
    # type: (EsHttp) -> int
    """只读：打印 ES 版本 + 三个索引 _count。"""
    es.last_requests = []
    info = es.get("/")
    ver = ((info.get("version") or {}).get("number")) or "?"
    cluster = info.get("cluster_name")
    print("es_version={}".format(ver))
    print("cluster_name={}".format(cluster))
    for index in ("pan_reading", "life_titles", "feasts_titles"):
        r = es.post("/{}/_count".format(index), {"query": {"match_all": {}}})
        print("{} count={}".format(index, r.get("count")))
    # 校验：除 GET / 外只应有 _count
    for method, path in es.last_requests:
        if method == "GET" and path == "/":
            continue
        if method == "POST" and path.endswith("/_count"):
            continue
        raise RuntimeError("--check issued unexpected request: {} {}".format(method, path))
    return 0


def export_refids(es, refids, out_dir, qps, failures):
    # type: (EsHttp, List[str], Path, float, List[dict]) -> List[dict]
    limiter = RateLimiter(qps)
    entries = []  # type: List[dict]
    for i, rid in enumerate(refids, 1):
        try:
            kind = kind_from_refid(rid)
        except ValueError as e:
            failures.append({"id": rid, "error": "KindError", "message": str(e)[:200]})
            continue
        sub = out_dir / kind
        sub.mkdir(parents=True, exist_ok=True)
        rel = "{}/{}.json".format(kind, rid)
        dest = out_dir / rel
        if dest.is_file():
            try:
                with dest.open("r", encoding="utf-8") as f:
                    doc = json.load(f)
                n_blocks = len(doc.get("blocks") or [])
            except Exception:
                n_blocks = -1
            entries.append(
                {
                    "path": rel.replace("\\", "/"),
                    "id": rid,
                    "blocks": n_blocks,
                    "sha256": sha256_file(dest),
                    "skipped_existing": True,
                }
            )
            continue
        try:
            limiter.wait()
            path = "/pan_reading/_doc/{}".format(quote(rid, safe=""))
            r = es.get(path)
            src = r.get("_source") or {}
            doc = pan_source_to_doc(src, kind, rid)
            text = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
            with dest.open("w", encoding="utf-8") as f:
                f.write(text)
            entries.append(
                {
                    "path": rel.replace("\\", "/"),
                    "id": rid,
                    "blocks": len(doc.get("blocks") or []),
                    "sha256": sha256_file(dest),
                    "skipped_existing": False,
                }
            )
        except Exception as e:
            failures.append(
                {
                    "kind": kind,
                    "id": rid,
                    "error": type(e).__name__,
                    "message": str(e)[:200],
                }
            )
            print("FAIL {}: {}".format(rid, type(e).__name__))
        if i % 50 == 0:
            print("progress {}/{}".format(i, len(refids)))
    return entries


def export_kind(es, kind, out_dir, qps, limit, failures):
    # type: (EsHttp, str, Path, float, Optional[int], List[dict]) -> List[dict]
    title_index = "life_titles" if kind == "life" else "feasts_titles"
    print("[{}] listing refids from {}…".format(kind, title_index))
    RateLimiter(qps).wait()
    refids = iter_title_refids(es, title_index, limit=limit)
    print("[{}] refids={}".format(kind, len(refids)))
    return export_refids(es, refids, out_dir, qps, failures)


def main(argv=None):
    # type: (Optional[List[str]]) -> int
    ap = argparse.ArgumentParser(
        description="Export pan_reading to JSON (stdlib-only, single file)"
    )
    ap.add_argument("--es-url", default="", help="如 http://127.0.0.1:9201（勿写账号密码）")
    ap.add_argument(
        "--local-env",
        action="store_true",
        help="本机调试：从 back_mic/backend/.env 读连接（不打印值）",
    )
    ap.add_argument("--kinds", default="life,feasts", help="life,feasts 逗号分隔")
    ap.add_argument("--out", default="", help="输出目录（--check 时不需要）")
    ap.add_argument("--limit", type=int, default=None, help="每类最多篇数（调试）")
    ap.add_argument("--qps", type=float, default=5.0, help="请求限速（默认 5）")
    ap.add_argument(
        "--check",
        action="store_true",
        help="不导出：只打印 ES 版本与 pan_reading/life_titles/feasts_titles 的 _count",
    )
    ap.add_argument(
        "--ids",
        default="",
        help="只导出指定 refid，逗号分隔（本机调试）",
    )
    args = ap.parse_args(argv)

    url, user, password = resolve_connection(args)
    if not user:
        raise SystemExit("缺少 ES_USER（或 --local-env 中的 ES_USERNAME）")

    es = EsHttp(url, user, password)

    if args.check:
        try:
            return run_check(es)
        except Exception as e:
            print("CHECK failed: {}".format(type(e).__name__))
            return 2

    if not args.out:
        raise SystemExit("导出需要 --out")

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    try:
        info = es.get("/")
        es_version = ((info.get("version") or {}).get("number")) or "?"
        cluster = info.get("cluster_name")
    except Exception as e:
        print("ES connect failed: {}".format(type(e).__name__))
        return 2

    failures = []  # type: List[dict]
    all_entries = []  # type: List[dict]
    counts = {}  # type: Dict[str, int]
    t0 = time.time()

    ids_raw = [x.strip() for x in (args.ids or "").split(",") if x.strip()]
    if ids_raw:
        print("export ids={}".format(len(ids_raw)))
        entries = export_refids(es, ids_raw, out_dir, float(args.qps), failures)
        all_entries.extend(entries)
        for e in entries:
            k = kind_from_refid(e["id"]) if e.get("id") else "?"
            counts[k] = counts.get(k, 0) + 1
        kinds = sorted(counts.keys())
    else:
        kinds = [k.strip() for k in args.kinds.split(",") if k.strip()]
        for k in kinds:
            if k not in ("life", "feasts"):
                raise SystemExit("unknown kind: {}".format(k))
        for kind in kinds:
            entries = export_kind(
                es,
                kind,
                out_dir,
                float(args.qps),
                args.limit,
                failures,
            )
            all_entries.extend(entries)
            counts[kind] = len(entries)

    manifest = {
        "exported_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "es_version": es_version,
        "cluster_name": cluster,
        "kinds": kinds,
        "counts": counts,
        "n_files": len(all_entries),
        "n_failures": len(failures),
        "limit": args.limit,
        "ids": ids_raw or None,
        "qps": args.qps,
        "elapsed_sec": round(time.time() - t0, 2),
        "note": "JSON 不含 level；层级由读取方现算。本机 --limit/--ids 不可作最终数据。",
        "files": all_entries,
    }
    with (out_dir / "MANIFEST.json").open("w", encoding="utf-8") as f:
        f.write(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    with (out_dir / "failures.json").open("w", encoding="utf-8") as f:
        f.write(json.dumps({"failures": failures}, ensure_ascii=False, indent=2) + "\n")
    print(
        "DONE files={} failures={} es={} out={}".format(
            len(all_entries), len(failures), es_version, out_dir
        )
    )
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
