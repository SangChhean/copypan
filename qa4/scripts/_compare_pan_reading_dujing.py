# -*- coding: utf-8 -*-
"""Compare ES pan_reading vs local reading_json/life for 读经 (batched mget)."""
from __future__ import annotations

import base64
import json
import re
import sys
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ENV_PATH = Path(r"G:\copypan\back_mic\backend\.env")
LOCAL_LIFE = Path(r"G:\copypan\qa4\data\reading_json\life")
OUT_DIR = Path(r"G:\copypan\qa4\data\reading_json")
BATCH = 50


def load_env(path: Path) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        out[k.strip()] = v.strip().strip("'").strip('"')
    return out


class EsHttp:
    def __init__(self, base_url: str, user: str, password: str, timeout: float = 120.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        token = base64.b64encode(f"{user}:{password}".encode()).decode("ascii")
        self._auth = f"Basic {token}"

    def request(self, method: str, path: str, body: Optional[dict] = None) -> dict:
        url = self.base_url + (path if path.startswith("/") else "/" + path)
        data = None
        headers = {"Authorization": self._auth, "Accept": "application/json"}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}

    def get(self, path: str) -> dict:
        return self.request("GET", path)

    def post(self, path: str, body: dict) -> dict:
        return self.request("POST", path, body)

    def mget(self, index: str, ids: List[str]) -> List[dict]:
        body = {"docs": [{"_id": i} for i in ids]}
        res = self.post(f"/{index}/_mget", body)
        return res.get("docs") or []


def is_dujing_text(zh: str = "", en: str = "") -> bool:
    z = (zh or "").strip()
    e = (en or "").strip()
    return z.startswith(("读经", "讀經")) or e.startswith("Scripture Reading")


def extract_dujing_from_es_source(src: dict) -> Optional[Tuple[str, str, str]]:
    zh = src.get("zh") if isinstance(src.get("zh"), list) else []
    en = src.get("en") if isinstance(src.get("en"), list) else []
    n = max(len(zh), len(en))
    for i in range(n):
        z_row = zh[i] if i < len(zh) else ["", ""]
        e_row = en[i] if i < len(en) else ["", ""]
        z_text = z_row[0] if isinstance(z_row, (list, tuple)) and len(z_row) > 0 else ""
        e_text = e_row[0] if isinstance(e_row, (list, tuple)) and len(e_row) > 0 else ""
        z_type = z_row[1] if isinstance(z_row, (list, tuple)) and len(z_row) > 1 else ""
        if is_dujing_text(z_text, e_text) or z_type in ("b_read", "bible_reading"):
            return (str(z_type), str(z_text), str(e_text))
    return None


def extract_dujing_from_local(doc: dict) -> Optional[Tuple[str, str, str]]:
    for b in doc.get("blocks") or []:
        zh = str(b.get("zh") or "")
        en = str(b.get("en") or "")
        typ = str(b.get("type") or "")
        if is_dujing_text(zh, en) or typ in ("b_read", "bible_reading"):
            return (typ, zh, en)
    return None


def normalize_dujing(zh: str) -> str:
    t = (zh or "").strip()
    t = re.sub(r"\s+", "", t)
    t = t.replace("：", ":")
    return t


def chunks(lst: List[str], n: int):
    for i in range(0, len(lst), n):
        yield lst[i : i + n]


def main() -> int:
    env = load_env(ENV_PATH)
    host = env.get("ES_REMOTE_HOST") or ""
    port = env.get("ES_REMOTE_PORT") or "9201"
    user = env.get("ES_REMOTE_USERNAME") or ""
    password = env.get("ES_REMOTE_PASSWORD") or ""
    url = f"http://{host}:{port}"
    print(f"Connecting ES {url} user={user}", flush=True)
    es = EsHttp(url, user, password)

    info = es.get("/")
    print(
        f"cluster={info.get('cluster_name')} ver={(info.get('version') or {}).get('number')}",
        flush=True,
    )

    local_files = sorted(LOCAL_LIFE.glob("life_*.json"))
    ids = [fp.stem for fp in local_files]
    local_map = {fp.stem: fp for fp in local_files}
    print(f"local files: {len(ids)}", flush=True)

    stats = Counter()
    both_missing: List[str] = []
    es_has_local_no: List[dict] = []
    local_has_es_no: List[dict] = []
    both_present_diff: List[dict] = []
    es_not_found: List[str] = []
    samples: Dict[str, Any] = {}

    done = 0
    for batch in chunks(ids, BATCH):
        docs = es.mget("pan_reading", batch)
        by_id = {str(d.get("_id")): d for d in docs}
        for doc_id in batch:
            local = json.loads(local_map[doc_id].read_text(encoding="utf-8"))
            local_d = extract_dujing_from_local(local)
            d = by_id.get(doc_id) or {}
            if not d.get("found"):
                stats["es_not_found"] += 1
                es_not_found.append(doc_id)
                done += 1
                continue
            src = d.get("_source") or {}
            es_d = extract_dujing_from_es_source(src)

            if doc_id in ("life_1-1", "life_25-2", "life_42-3"):
                samples[doc_id] = {
                    "local": local_d,
                    "es": es_d,
                    "es_zh_head": [
                        (
                            (row[0][:60] if isinstance(row, (list, tuple)) and row else ""),
                            (row[1] if isinstance(row, (list, tuple)) and len(row) > 1 else ""),
                        )
                        for row in (src.get("zh") or [])[:6]
                    ],
                }

            if local_d and es_d:
                stats["both_has"] += 1
                if normalize_dujing(local_d[1]) == normalize_dujing(es_d[1]):
                    stats["same_text"] += 1
                    if local_d[0] != es_d[0]:
                        stats["same_text_diff_type"] += 1
                else:
                    stats["diff_text"] += 1
                    if len(both_present_diff) < 50:
                        both_present_diff.append(
                            {
                                "id": doc_id,
                                "local_type": local_d[0],
                                "es_type": es_d[0],
                                "local_zh": local_d[1][:150],
                                "es_zh": es_d[1][:150],
                            }
                        )
            elif not local_d and not es_d:
                stats["both_missing"] += 1
                both_missing.append(doc_id)
            elif es_d and not local_d:
                stats["es_has_local_no"] += 1
                if len(es_has_local_no) < 50:
                    es_has_local_no.append(
                        {"id": doc_id, "es_type": es_d[0], "es_zh": es_d[1][:150]}
                    )
            else:
                stats["local_has_es_no"] += 1
                if len(local_has_es_no) < 50:
                    local_has_es_no.append(
                        {
                            "id": doc_id,
                            "local_type": local_d[0],
                            "local_zh": local_d[1][:150],
                        }
                    )
            done += 1
        print(f"Compared {done}/{len(ids)}...", flush=True)

    # book breakdown for both_missing
    by_book = Counter()
    for x in both_missing:
        m = re.match(r"life_(\d+)-", x)
        by_book[m.group(1) if m else "?"] += 1

    report = {
        "es_url": url,
        "local_dir": str(LOCAL_LIFE),
        "local_count": len(ids),
        "stats": dict(stats),
        "both_missing_count": len(both_missing),
        "both_missing_by_book": dict(sorted(by_book.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 999)),
        "both_missing_all": both_missing,
        "es_has_local_no_count": stats.get("es_has_local_no", 0),
        "es_has_local_no_sample": es_has_local_no,
        "local_has_es_no_count": stats.get("local_has_es_no", 0),
        "local_has_es_no_sample": local_has_es_no,
        "diff_text_sample": both_present_diff,
        "es_not_found": es_not_found,
        "samples": samples,
    }
    out = OUT_DIR / "_compare_pan_reading_dujing_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    # also write missing ids list
    miss_path = OUT_DIR / "_life_both_missing_dujing_ids.txt"
    miss_path.write_text("\n".join(both_missing) + ("\n" if both_missing else ""), encoding="utf-8")

    print("\n=== SUMMARY ===", flush=True)
    for k, v in stats.most_common():
        print(f"{k}: {v}", flush=True)
    print(f"both_missing: {len(both_missing)}", flush=True)
    print(f"by_book: {dict(by_book)}", flush=True)
    print(f"Report: {out}", flush=True)
    print(f"Missing ids: {miss_path}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
