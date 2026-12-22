# -*- coding: utf-8 -*-
"""节期纲目索引（qa4_outline_feasts）清点：按「年份｜书名」统计段数，并找重复的 chunk_id。

本机：  python -m tools.feasts_census --save      → 写 tools/feasts_census_baseline.json（作为对照）
服务器：QA4_ENV_FILE=/etc/qa4/qa4.env /opt/qa4_venv/bin/python -m tools.feasts_census
        → 与对照比，只列出多出、少了或段数不同的书名
只读，不改任何数据。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config.settings import get_settings  # noqa: E402
from core.es_client import EsClient  # noqa: E402

INDEX = "qa4_outline_feasts"
BASELINE = Path(__file__).with_name("feasts_census_baseline.json")


def census(es: EsClient) -> dict:
    body = {
        "size": 0,
        "aggs": {
            "book": {
                "composite": {
                    "size": 1000,
                    "sources": [
                        {"year": {"terms": {"field": "year", "missing_bucket": True}}},
                        {"book": {"terms": {"field": "book_title.keyword", "missing_bucket": True}}},
                    ],
                }
            }
        },
    }
    books: dict[str, int] = {}
    after = None
    while True:
        if after:
            body["aggs"]["book"]["composite"]["after"] = after
        r = es.search(INDEX, body)
        agg = r["aggregations"]["book"]
        for b in agg["buckets"]:
            books[f'{b["key"]["year"]}｜{b["key"]["book"]}'] = b["doc_count"]
        after = agg.get("after_key")
        if not agg["buckets"] or not after:
            break
    dup = es.search(INDEX, {"size": 0, "aggs": {"d": {"terms": {"field": "chunk_id", "min_doc_count": 2, "size": 50}}}})
    dups = {b["key"]: b["doc_count"] for b in dup["aggregations"]["d"]["buckets"]}
    return {"total": es.count(INDEX), "books": books, "dup_chunk_ids": dups}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", action="store_true", help="把本次结果存成对照文件")
    a = ap.parse_args()
    s = get_settings()
    es = EsClient(s.es_url, s.es_user, s.es_secret, verify=s.es_verify, index_map=s.index_map)
    if not es.ping():
        sys.exit("ES 连不上")
    cur = census(es)
    print(f"总段数 {cur['total']}，书名 {len(cur['books'])} 个，重复 chunk_id {len(cur['dup_chunk_ids'])} 个")
    for k, v in cur["dup_chunk_ids"].items():
        print(f"  重复：{k} ×{v}")
    if a.save:
        BASELINE.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"已存对照：{BASELINE}")
        return
    if not BASELINE.is_file():
        sys.exit("没有对照文件（先在本机跑 --save）")
    base = json.loads(BASELINE.read_text(encoding="utf-8"))
    print(f"对照（本机）总段数 {base['total']}，书名 {len(base['books'])} 个")
    keys = sorted(set(base["books"]) | set(cur["books"]))
    diff = 0
    for k in keys:
        x, y = base["books"].get(k), cur["books"].get(k)
        if x != y:
            diff += 1
            tag = "多出" if x is None else ("少了" if y is None else "段数不同")
            print(f"  {tag}：{k}  本机 {x or 0} / 这里 {y or 0}")
    print("没有差别" if not diff else f"共 {diff} 处不同")


if __name__ == "__main__":
    main()
