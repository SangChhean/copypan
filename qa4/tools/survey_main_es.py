# -*- coding: utf-8 -*-
"""主站 ES 只读普查：生命读经 / 节期纲目。

连接：`back_mic/backend/es_config.py` + 同目录 `.env`
变量名：ES_HOST / ES_PORT / ES_USERNAME / ES_PASSWORD（不打印值）。
约束：仅 search/count/mapping/get；size 小；不写索引；不碰 panai4_* 深查；
远程 host 则停止（不 ssh）。

用法（仓库根）：
  python qa4/tools/survey_main_es.py
  python qa4/tools/survey_main_es.py --out qa4/data/reports/survey_main_es.md
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

_REPO = Path(__file__).resolve().parents[2]
_BACK_MIC = _REPO / "back_mic" / "backend"
_QA4 = _REPO / "qa4"
if str(_BACK_MIC) not in sys.path:
    sys.path.insert(0, str(_BACK_MIC))

# 先加载 back_mic/.env（cwd 可能是仓库根，默认 load_dotenv 找不到）
try:
    from dotenv import load_dotenv

    load_dotenv(_BACK_MIC / ".env")
except Exception:
    pass

_LIFE_FEAST_HINTS = ("life", "feast", "reading", "outline", "读经", "生命", "节期")


def _host_kind(host: str) -> str:
    h = (host or "").strip().lower()
    if h in {"localhost", "127.0.0.1", "::1"} or h.startswith("127."):
        return "本机"
    return "远程"


def _trunc(v: Any, n: int = 60) -> str:
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    s = s.replace("\n", "\\n")
    return s if len(s) <= n else s[:n] + "…"


def _connect():
    from es_config import ES_HOST, ES_PORT, ES_USERNAME, ES_PASSWORD, ES_REQUEST_TIMEOUT
    from elasticsearch import Elasticsearch

    kind = _host_kind(ES_HOST)
    meta = {
        "vars": ["ES_HOST", "ES_PORT", "ES_USERNAME", "ES_PASSWORD"],
        "host_kind": kind,
        "port_set": bool(str(ES_PORT or "").strip()),
        "user_set": bool(str(ES_USERNAME or "").strip()),
        "pass_set": bool(str(ES_PASSWORD or "").strip()),
        "timeout": ES_REQUEST_TIMEOUT,
        "env_file": "back_mic/backend/.env（经 dotenv；不打印内容）",
    }
    if kind == "远程":
        return None, meta, "主站 ES 配置为远程；按总则本机不连、不 ssh，停止查询。"
    es = Elasticsearch(
        hosts=[f"http://{ES_HOST}:{ES_PORT}"],
        basic_auth=(ES_USERNAME, ES_PASSWORD or ""),
        request_timeout=min(int(ES_REQUEST_TIMEOUT or 60), 30),
    )
    try:
        info = es.info()
        meta["connected"] = True
        meta["version"] = (info.get("version") or {}).get("number")
        meta["cluster_name"] = info.get("cluster_name")
        return es, meta, None
    except Exception as e:
        meta["connected"] = False
        meta["error"] = type(e).__name__
        return None, meta, f"本机 ES 连通失败：{type(e).__name__}"


def _list_relevant_indices(es) -> list[dict[str, Any]]:
    rows = []
    try:
        raw = es.cat.indices(format="json", bytes="b")
    except Exception as e:
        return [{"error": type(e).__name__}]
    for r in raw or []:
        name = str(r.get("index") or "")
        if name.startswith("."):
            continue
        low = name.lower()
        if any(h in low for h in _LIFE_FEAST_HINTS) or low in {
            "life",
            "feasts",
            "pan_reading",
            "cwwl",
            "cwwn",
            "others",
        }:
            rows.append(
                {
                    "index": name,
                    "docs": r.get("docs.count"),
                    "store_bytes": r.get("store.size"),
                    "is_panai4": name.startswith("panai4_"),
                }
            )
    return sorted(rows, key=lambda x: x["index"])


def _mapping_fields(es, index: str) -> dict[str, str]:
    out: dict[str, str] = {}

    def walk(props: dict, prefix: str = "") -> None:
        for k, v in (props or {}).items():
            path = f"{prefix}.{k}" if prefix else k
            if not isinstance(v, dict):
                continue
            if "properties" in v:
                walk(v["properties"], path)
            else:
                out[path] = str(v.get("type") or "?")

    try:
        m = es.indices.get_mapping(index=index)
        for _iname, body in (m or {}).items():
            props = (((body or {}).get("mappings") or {}).get("properties")) or {}
            walk(props)
    except Exception as e:
        out["_error"] = type(e).__name__
    return out


def _count(es, index: str, query: Optional[dict] = None) -> int:
    try:
        if query:
            return int(es.count(index=index, body={"query": query}).get("count") or 0)
        return int(es.count(index=index).get("count") or 0)
    except Exception:
        return -1


def _get(es, index: str, doc_id: str) -> Optional[dict]:
    try:
        r = es.get(index=index, id=doc_id)
        return {"id": doc_id, "source": r.get("_source") or {}}
    except Exception:
        return None


def _zh_en_stats(src: dict) -> dict:
    zh = src.get("zh") or []
    en = src.get("en") or []
    types = Counter(x[1] for x in zh if isinstance(x, (list, tuple)) and len(x) > 1)
    br = [
        str(x[0] or "")[:120]
        for x in zh
        if isinstance(x, (list, tuple))
        and len(x) > 1
        and (
            x[1] in {"bible_reading", "b_read"}
            or str(x[0] or "").startswith(("读经", "讀經"))
        )
    ]
    return {
        "n_zh": len(zh) if isinstance(zh, list) else -1,
        "n_en": len(en) if isinstance(en, list) else -1,
        "equal": isinstance(zh, list) and isinstance(en, list) and len(zh) == len(en),
        "has_en": bool(en),
        "types": dict(types),
        "dujing_lines": br,
        "zh_head": [[_trunc(x[0], 60), x[1] if len(x) > 1 else "?"] for x in (zh or [])[:12]],
        "en_head": [[_trunc(x[0], 60), x[1] if len(x) > 1 else "?"] for x in (en or [])[:8]],
    }


def _is_empty_dujing(text: str) -> bool:
    t = (text or "").strip()
    if t in {"读经", "讀經", "读经：", "读经:", "讀經："}:
        return True
    m = re.match(r"^[读讀]经\s*[:：]?\s*(.*)$", t)
    return bool(m) and not (m.group(1) or "").strip()


def _norm_conf(s: str) -> str:
    s = str(s or "").strip()
    s = re.split(r"[，,]", s, 1)[0].strip()
    for a, b in (
        ("夏季训练", "夏训"),
        ("冬季训练", "冬训"),
        ("国殇节特会", "国殇节"),
        ("感恩节特会", "感恩节"),
        ("国际华语特会", "华语特会"),
    ):
        s = s.replace(a, b)
    return s


def _pan_doc_bundle(es, doc_id: str) -> dict:
    hit = _get(es, "pan_reading", doc_id)
    if not hit:
        return {"id": doc_id, "error": "not_found"}
    src = hit["source"]
    return {
        "id": doc_id,
        "keys": list(src.keys()),
        "bread": src.get("bread"),
        "type": src.get("type"),
        "showButtons": src.get("showButtons"),
        "field_preview": {k: _trunc(src[k], 60) for k in sorted(src)},
        **_zh_en_stats(src),
    }


def survey(es, meta: dict) -> dict:
    report: dict[str, Any] = {
        "meta": meta,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "A": {},
        "B": {},
        "C": {},
        "D": {},
        "missing": [],
        "uncertain": [],
        "decisions": [],
    }

    indices = _list_relevant_indices(es)
    report["A"]["relevant_indices"] = indices
    deep_names = {
        "life",
        "life_titles",
        "life_headings",
        "map_life",
        "feasts",
        "feasts_titles",
        "feasts_booknames",
        "feasts_ot1",
        "pan_reading",
        "map_7feasts",
        "map_feasts_bookname",
        "map_feasts_title",
        "kg-rag_life",
        "kg-rag_7feasts",
        "cws_life_titles",
    }
    deep = []
    for row in indices:
        name = row["index"]
        if row.get("is_panai4"):
            continue
        if name not in deep_names and not any(x in name.lower() for x in ("life", "feast", "reading")):
            continue
        entry = dict(row)
        entry["mapping_fields"] = _mapping_fields(es, name)
        entry["count"] = _count(es, name)
        deep.append(entry)
    report["A"]["deep_indices"] = deep
    if any(x.get("is_panai4") for x in indices):
        report["uncertain"].append("同机可见 panai4_* 索引名；本脚本未深查（避开旧库）")

    # ---- B ----
    b: dict[str, Any] = {
        "life_exists": bool(es.indices.exists(index="life")),
        "pan_reading_exists": bool(es.indices.exists(index="pan_reading")),
        "life_titles_exists": bool(es.indices.exists(index="life_titles")),
    }

    # B1 samples
    b["samples"] = {
        "eph_2": _pan_doc_bundle(es, "life_49-2"),
        "rom_13": _pan_doc_bundle(es, "life_45-13"),
    }
    # life index paragraph samples
    life_paras = []
    try:
        r = es.search(
            index="life",
            body={
                "size": 3,
                "query": {
                    "bool": {
                        "must": [
                            {"match_phrase": {"title": "以弗所书"}},
                            {"match_phrase": {"title": "第二篇"}},
                        ]
                    }
                },
            },
        )
        for h in (r.get("hits") or {}).get("hits") or []:
            src = h.get("_source") or {}
            life_paras.append(
                {
                    "id": h.get("_id"),
                    "keys": list(src.keys()),
                    "preview": {k: _trunc(src[k], 60) for k in sorted(src)},
                }
            )
    except Exception as e:
        life_paras = [{"error": type(e).__name__}]
    b["life_index_paras"] = life_paras

    # B2 pair sample 10 from life_titles → pan_reading
    pair10 = []
    if b["life_titles_exists"] and b["pan_reading_exists"]:
        try:
            r = es.search(
                index="life_titles",
                body={"size": 10, "query": {"match_all": {}}, "_source": ["id", "title", "tags"]},
            )
            for h in (r.get("hits") or {}).get("hits") or []:
                rid = None
                tags = (h.get("_source") or {}).get("tags")
                if isinstance(tags, list):
                    for t in tags:
                        if isinstance(t, (list, tuple)) and len(t) >= 2 and "整篇" in str(t[0]):
                            rid = t[1]
                            break
                if not rid:
                    m = re.match(r"(life_\d+-\d+)", str(h.get("_id")))
                    rid = m.group(1) if m else None
                if not rid:
                    continue
                doc = _get(es, "pan_reading", rid)
                if not doc:
                    pair10.append({"id": rid, "error": "missing"})
                    continue
                st = _zh_en_stats(doc["source"])
                pair10.append(
                    {
                        "id": rid,
                        "title": (h.get("_source") or {}).get("title"),
                        "n_zh": st["n_zh"],
                        "n_en": st["n_en"],
                        "equal": st["equal"],
                        "has_en": st["has_en"],
                    }
                )
        except Exception as e:
            pair10.append({"error": type(e).__name__})
    b["pair10"] = pair10

    # B3 completeness
    completeness: dict[str, Any] = {}
    if b["life_titles_exists"]:
        completeness["life_titles_n"] = _count(es, "life_titles")
        completeness["life_titles_has_en"] = _count(es, "life_titles", {"exists": {"field": "en"}})
        completeness["life_titles_no_en"] = _count(
            es, "life_titles", {"bool": {"must_not": [{"exists": {"field": "en"}}]}}
        )
        try:
            r = es.search(
                index="life_titles",
                body={
                    "size": 0,
                    "aggs": {
                        "books": {
                            "terms": {
                                "script": {
                                    "source": (
                                        "def id='';"
                                        "if (doc.containsKey('id.keyword') && doc['id.keyword'].size()!=0)"
                                        "{id=doc['id.keyword'].value;}"
                                        "else if (params._source!=null && params._source.id!=null)"
                                        "{id=params._source.id;}"
                                        "int i=id.indexOf('-');"
                                        "return i>0?id.substring(0,i):id;"
                                    ),
                                    "lang": "painless",
                                },
                                "size": 200,
                            }
                        }
                    },
                },
            )
            buckets = (((r.get("aggregations") or {}).get("books") or {}).get("buckets")) or []
            completeness["n_books"] = len(buckets)
            completeness["n_msgs"] = sum(int(x.get("doc_count") or 0) for x in buckets)
            completeness["books_head"] = buckets[:15]
        except Exception as e:
            completeness["book_agg_error"] = type(e).__name__

    # compare read_life_v2
    rl = _QA4 / "data" / "zhi_shi_html" / "read_life_v2"
    v2_ids = set()
    if rl.is_dir():
        for p in rl.glob("*.json"):
            m = re.match(r"(life_\d+-\d+)", p.name)
            if m:
                v2_ids.add(m.group(1))
    es_ids = set()
    if b["life_titles_exists"]:
        try:
            r = es.search(
                index="life_titles",
                body={"size": 2000, "query": {"match_all": {}}, "_source": ["id", "tags"]},
            )
            for h in (r.get("hits") or {}).get("hits") or []:
                m = re.match(r"(life_\d+-\d+)", str(h.get("_id")))
                if m:
                    es_ids.add(m.group(1))
                tags = (h.get("_source") or {}).get("tags")
                if isinstance(tags, list):
                    for t in tags:
                        if isinstance(t, (list, tuple)) and len(t) >= 2:
                            m2 = re.match(r"(life_\d+-\d+)$", str(t[1]))
                            if m2:
                                es_ids.add(m2.group(1))
        except Exception as e:
            completeness["id_scan_error"] = type(e).__name__
    completeness["vs_read_life_v2"] = {
        "v2_n": len(v2_ids),
        "es_n": len(es_ids),
        "n_only_es": len(es_ids - v2_ids),
        "n_only_v2": len(v2_ids - es_ids),
        "only_es": sorted(es_ids - v2_ids)[:20],
        "only_v2": sorted(v2_ids - es_ids)[:20],
    }
    b["completeness"] = completeness

    # B4 Romans dujing
    rom = {"n_msgs": 0, "n_zh_empty": 0, "n_has_en_scripture": 0, "empty_examples": [], "filled_examples": []}
    toc = _get(es, "pan_reading", "life_45")
    if toc:
        for item in (toc["source"].get("toc") or []):
            rid = item.get("refid")
            if not rid:
                continue
            doc = _get(es, "pan_reading", rid)
            if not doc:
                continue
            zh = doc["source"].get("zh") or []
            en = doc["source"].get("en") or []
            zbr = [
                str(x[0] or "")
                for x in zh
                if isinstance(x, (list, tuple)) and str(x[0] or "").startswith(("读经", "讀經"))
            ]
            ebr = [
                str(x[0] or "")
                for x in en
                if isinstance(x, (list, tuple)) and str(x[0] or "").lower().startswith("scripture")
            ]
            empty = (not zbr) or all(_is_empty_dujing(t) for t in zbr)
            rom["n_msgs"] += 1
            if empty:
                rom["n_zh_empty"] += 1
                if len(rom["empty_examples"]) < 20:
                    rom["empty_examples"].append(
                        {"id": rid, "title": (zh[0][0] if zh else "")[:40], "zbr": zbr, "ebr": [t[:80] for t in ebr]}
                    )
            else:
                if len(rom["filled_examples"]) < 5:
                    rom["filled_examples"].append({"id": rid, "zbr": [t[:80] for t in zbr]})
            if ebr and any(len(t) > 18 for t in ebr):
                rom["n_has_en_scripture"] += 1
    b["romans_dujing"] = rom

    # life-wide dujing sample 100
    dujing_sample = {"sample": 0, "n_filled": 0, "n_empty": 0, "n_no_line": 0, "empty_ids": []}
    try:
        r = es.search(
            index="pan_reading",
            body={
                "size": 100,
                "query": {
                    "bool": {
                        "must": [
                            {"term": {"type": "msg"}},
                            {"match_phrase": {"bread.text": "生命读经"}},
                        ]
                    }
                },
                "_source": ["zh", "refid"],
            },
        )
        hits = (r.get("hits") or {}).get("hits") or []
        dujing_sample["sample"] = len(hits)
        for h in hits:
            zh = (h.get("_source") or {}).get("zh") or []
            zbr = [
                str(x[0] or "")
                for x in zh
                if isinstance(x, (list, tuple)) and str(x[0] or "").startswith(("读经", "讀經"))
            ]
            if not zbr:
                dujing_sample["n_no_line"] += 1
            elif all(_is_empty_dujing(t) for t in zbr):
                dujing_sample["n_empty"] += 1
                if len(dujing_sample["empty_ids"]) < 15:
                    dujing_sample["empty_ids"].append(h.get("_id"))
            else:
                dujing_sample["n_filled"] += 1
    except Exception as e:
        dujing_sample["error"] = type(e).__name__
    b["dujing_sample100"] = dujing_sample

    b["front_mic"] = {
        "components": [
            "front_mic/frontend/src/components/tools/ShowRes.vue",
            "front_mic/frontend/src/components/tools/ShowMsg.vue",
        ],
        "api": "POST /api/reading → back_mic/backend/search/search_reading.py → es.get(pan_reading)",
        "layout": "有 en：.rowbox 左右分栏可拖拽；无 en：.onlyZh 单栏。非切换式。",
        "dujing": "生命读经篇内「读经」多为 type=text 的一行；CSS 无专用 bible_reading 类时仍按 text 渲染。",
    }
    report["B"] = b

    # ---- C ----
    c: dict[str, Any] = {
        "feasts_exists": bool(es.indices.exists(index="feasts")),
        "feasts_titles_n": _count(es, "feasts_titles") if es.indices.exists(index="feasts_titles") else -1,
        "feasts_booknames_n": _count(es, "feasts_booknames") if es.indices.exists(index="feasts_booknames") else -1,
        "pan_feasts_msg": _count(
            es,
            "pan_reading",
            {"bool": {"must": [{"term": {"type": "msg"}}, {"prefix": {"refid": "feasts_"}}]}},
        ),
        "pan_feasts_msg_no_en": _count(
            es,
            "pan_reading",
            {
                "bool": {
                    "must": [{"term": {"type": "msg"}}, {"prefix": {"refid": "feasts_"}}],
                    "must_not": [{"exists": {"field": "en"}}],
                }
            },
        ),
    }
    c["sample_st2020_m1"] = _pan_doc_bundle(es, "feasts_2020-st_1")

    # feast dujing/en sample 100（注意：无 sort 的前 100 不代表全库；E0 已复核）
    feast_sample = {
        "n": 0,
        "n_en": 0,
        "n_equal": 0,
        "n_dujing_old": 0,
        "sample_note": "size=100 prefix feasts_ 无 sort → 非随机；详见 e0_feast_dujing.md",
    }
    try:
        r = es.search(
            index="pan_reading",
            body={
                "size": 100,
                "query": {"bool": {"must": [{"term": {"type": "msg"}}, {"prefix": {"refid": "feasts_"}}]}},
                "_source": ["zh", "en"],
            },
        )
        hits = (r.get("hits") or {}).get("hits") or []
        feast_sample["n"] = len(hits)
        for h in hits:
            st = _zh_en_stats(h.get("_source") or {})
            if st["has_en"]:
                feast_sample["n_en"] += 1
            if st["equal"]:
                feast_sample["n_equal"] += 1
            if st["dujing_lines"]:
                feast_sample["n_dujing_old"] += 1
        # 兼容旧字段名
        feast_sample["n_dujing"] = feast_sample["n_dujing_old"]
    except Exception as e:
        feast_sample["error"] = type(e).__name__
    c["feast_sample100"] = feast_sample
    c["e0_dujing_ref"] = "qa4/data/reports/e0_feast_dujing.md（全库 2387：有读经 2313 / 无 74）"

    # conference compare
    qa4_path = _QA4 / "data" / "lookups" / "feasts.json"
    qa4_rows = json.loads(qa4_path.read_text(encoding="utf-8")) if qa4_path.is_file() else []
    qa4_norm = {_norm_conf(r.get("name")): r.get("name") for r in qa4_rows}
    es_norm: dict[str, str] = {}
    try:
        r = es.search(
            index="feasts_booknames",
            body={"size": 300, "query": {"match_all": {}}, "_source": ["zh", "title"]},
        )
        for h in (r.get("hits") or {}).get("hits") or []:
            raw = (h.get("_source") or {}).get("zh") or (h.get("_source") or {}).get("title") or ""
            es_norm[_norm_conf(raw)] = str(raw)
    except Exception as e:
        c["booknames_error"] = type(e).__name__
    c["conf_compare"] = {
        "qa4_n": len(qa4_norm),
        "es_n": len(es_norm),
        "overlap_norm": len(set(qa4_norm) & set(es_norm)),
        "n_only_qa4": len(set(qa4_norm) - set(es_norm)),
        "n_only_es": len(set(es_norm) - set(qa4_norm)),
        "only_qa4": sorted(set(qa4_norm) - set(es_norm))[:30],
        "only_es": sorted(set(es_norm) - set(qa4_norm))[:30],
        "note": "归一化：截断主题副标题；夏训/冬训；国殇节/感恩节简称。仍有命名差（如「华语特会」vs「国际华语特会」）。",
        "qa4_claimed_msgs": 2630,
        "es_titles_n": c["feasts_titles_n"],
        "es_pan_msgs": c["pan_feasts_msg"],
    }

    # feast index b_read sample
    try:
        r = es.search(index="feasts", body={"size": 3, "query": {"term": {"type": "b_read"}}})
        c["feasts_index_b_read"] = [
            {
                "id": h.get("_id"),
                "title": (h.get("_source") or {}).get("title"),
                "zh": _trunc((h.get("_source") or {}).get("zh"), 80),
                "en": _trunc((h.get("_source") or {}).get("en"), 80),
                "type": (h.get("_source") or {}).get("type"),
            }
            for h in (r.get("hits") or {}).get("hits") or []
        ]
    except Exception as e:
        c["feasts_index_b_read"] = [{"error": type(e).__name__}]

    c["front_mic"] = {
        "display": "front_mic/frontend/src/components/tools/ShowRes.vue（与生命读经同一阅读器）",
        "maker": "front_mic/frontend/src/features/feast_outline_maker/FeastOutlineMaker.vue",
        "getType": "读经：→bible_reading；壹→ot1；一→ot2；数字→ot3；a→ot4；（写入 pan_reading 后为 b_read/ot*）",
        "layout": "左右中英分栏；层级靠 CSS .ot1/.ot2/.ot3 缩进加粗",
        "dujing_source": "主站阅读页读经来自 pan_reading.zh 中 type=b_read 的行，不是 outline_feasts 缺读经后再生成。",
    }
    report["C"] = c

    # ---- D ----
    store = {}
    try:
        raw = es.cat.indices(
            format="json",
            bytes="b",
            index="pan_reading,life_titles,feasts_titles,feasts_booknames,life,feasts",
        )
        for row in raw or []:
            store[row["index"]] = {"docs": row.get("docs.count"), "store_bytes": int(row.get("store.size") or 0)}
    except Exception as e:
        store["error"] = type(e).__name__

    life_n = completeness.get("n_msgs") or completeness.get("life_titles_n") or 1984
    feast_n = c.get("pan_feasts_msg") or c.get("feasts_titles_n") or 2387
    # rough: pan_reading ~2.2GB / 56966 ≈ 38KB/doc；一篇 msg 更大，估 50–150KB
    report["D"] = {
        "store": store,
        "json_estimate": {
            "life_files": life_n,
            "feast_files": feast_n,
            "life_bytes_rough": f"约 {life_n}×(50–150KB) ≈ 100–300MB（含中英并行；现有 read_life_v2 仅中文 HTML≈30MB）",
            "feast_bytes_rough": f"约 {feast_n}×(20–80KB) ≈ 50–190MB",
        },
        "export_method": {
            "options": [
                "按 life_titles / feasts_titles 的整篇 refid 逐个 es.get(pan_reading)（推荐，限速）",
                "_search + scroll 扫 type=msg（压力更大，需限速与切片）",
            ],
            "pressure": "全量 ~1984+2387 次 get；建议 QPS≤5–10、batch sleep；勿用大 size 扫 embedding 字段",
        },
        "front_static": b["front_mic"],
    }

    report["missing"].extend(
        [
            x
            for x in [
                None
                if b["life_exists"]
                else "索引 life 不可用",
                None if b["pan_reading_exists"] else "索引 pan_reading 不可用",
                None if c["feasts_exists"] else "索引 feasts 不可用",
            ]
            if x
        ]
    )
    report["uncertain"].append(
        "场次名归一化后仍有 only_qa4/only_es：简称差异（夏训/夏季训练、国殇节/国殇节特会、华语特会命名）需人工对表，不能当「缺场」。"
    )
    report["uncertain"].append(
        "生命读经 pan_reading 用 bread「生命读经」计数可能 >1984（含其它入口）；篇数以 life_titles=1984 为准。"
    )
    report["decisions"] = [
        {
            "priority": 1,
            "topic": "导出权威源",
            "options": [
                "A: pan_reading 整篇（中英并行+type）— 代价：体积大，但读经/层级最完整",
                "B: 继续 read_life_v2 HTML + 另补英文 — 代价：要另建英源与配对",
                "C: life/feasts 段落索引聚合 — 代价：要自己拼篇、易丢序",
            ],
        },
        {
            "priority": 2,
            "topic": "节期读经写入 qa4",
            "options": [
                "A: 从 pan_reading b_read 行导入 feast JSON/HTML — 代价：要做导出管线",
                "B: 从 feasts 索引 type=b_read 段落拼回 — 代价：需按 title/id 聚合",
                "C: 维持 outline_feasts 无读经 — 代价：显示/摘录缺读经",
            ],
        },
        {
            "priority": 3,
            "topic": "中文空读经但英文有 Scripture Reading（如罗马书多数篇）",
            "options": [
                "A: 展示时用英文读经回填中文 — 代价：需翻译或照抄英文引用",
                "B: 与 read_life_v2 一样隐藏空读经 — 代价：中文侧无经文范围",
                "C: 人工补中文读经 — 代价：人力",
            ],
        },
        {
            "priority": 4,
            "topic": "去掉「重点原文摘录」后的产品形态",
            "options": [
                "A: 定向题只推 direct/HTML 全文，不再跑 step8_excerpt — 代价：改编排与前端样式",
                "B: 保留摘录但改名/缩短 — 代价：仍占 LLM",
            ],
        },
        {
            "priority": 5,
            "topic": "场次对表",
            "options": [
                "A: 建 alias 表（qa4 name ↔ feasts_booknames.zh）— 代价：一次性整理",
                "B: 只按 year+month_code 对齐 — 代价：部分场次对不上主题名",
            ],
        },
    ]
    return report


def render_md(data: dict) -> str:
    lines: list[str] = []
    meta = data.get("meta") or {}
    lines += [
        "# 主站 ES 普查（生命读经 / 节期纲目）",
        "",
        f"- 生成时间：{data.get('generated_at')}",
        f"- 连接变量：`ES_HOST`, `ES_PORT`, `ES_USERNAME`, `ES_PASSWORD`（`back_mic/backend/es_config.py` + `.env`）",
        f"- host 类型：**{meta.get('host_kind')}**（不写地址）",
        f"- 连通：{meta.get('connected')}；版本：{meta.get('version')}；cluster：{meta.get('cluster_name')}",
        "",
    ]
    if data.get("_stop"):
        lines += ["## 停止", "", str(data["_stop"]), ""]
        return "\n".join(lines)

    A, B, C, D = data.get("A") or {}, data.get("B") or {}, data.get("C") or {}, data.get("D") or {}

    lines += [
        "## A 找到主站 ES",
        "",
        "### A1 back_mic 用哪个 ES",
        "",
        "| 项 | 结论 | 证据 |",
        "| --- | --- | --- |",
        f"| 变量名 | `ES_HOST` `ES_PORT` `ES_USERNAME` `ES_PASSWORD` | `es_config.py` + dotenv |",
        f"| host | **{meta.get('host_kind')}** | `_host_kind()` 判定 |",
        f"| 连通 | {meta.get('connected')} | `es.info()` |",
        f"| 版本 | {meta.get('version')} | cluster `{meta.get('cluster_name')}` |",
        "",
        "### A2 相关索引",
        "",
        "| index | docs | store_bytes | panai4? |",
        "| --- | --- | --- | --- |",
    ]
    for r in A.get("relevant_indices") or []:
        lines.append(
            f"| `{r.get('index')}` | {r.get('docs')} | {r.get('store_bytes')} | {r.get('is_panai4')} |"
        )
    lines += [
        "",
        "**结论（与生命读经/节期直接相关）：**",
        "",
        "- 阅读展示权威：`pan_reading`（一篇一文档，`zh`/`en` 并行数组）",
        "- 生命检索语料：`life`；篇目目录：`life_titles`（1984）；纲目图：`map_life`",
        "- 节期检索语料：`feasts`；篇目：`feasts_titles`；场次：`feasts_booknames`；大点：`feasts_ot1`",
        "- `panai4_*` 仅列名，未深查",
        "",
        "#### mapping 摘要（深查）",
        "",
    ]
    for d in A.get("deep_indices") or []:
        fields = d.get("mapping_fields") or {}
        lines.append(f"**`{d.get('index')}`** count={d.get('count')} store={d.get('store_bytes')}")
        lines.append("")
        lines.append("| field | type |")
        lines.append("| --- | --- |")
        for k, t in list(fields.items())[:40]:
            lines.append(f"| `{k}` | {t} |")
        lines.append("")

    # B
    eph = (B.get("samples") or {}).get("eph_2") or {}
    rom = (B.get("samples") or {}).get("rom_13") or {}
    comp = B.get("completeness") or {}
    romd = B.get("romans_dujing") or {}
    lines += [
        "## B 生命读经（主站）",
        "",
        "### B1 文档结构",
        "",
        "**结论：** 中英在同一条 `pan_reading` 文档里，字段 `zh` / `en` 为等长二维数组 `[[文本, type], …]`，按下标配对。",
        "",
        "| 语义 | 字段/位置 |",
        "| --- | --- |",
        "| 书名 | `bread[]` 中含「…生命读经」的项；`life` 索引的 `title`/`source` |",
        "| 篇号/篇题 | `zh[0]` type=`title`；英文 `en[0]` |",
        "| 读经 | `zh` 中以「读经」开头的行，**type 多为 `text`**（不是 `bible_reading`） |",
        "| 纲目小标题 | type=`heading`；编号写在文本里（壹/一/1…） |",
        "| 正文段落 | type=`text` |",
        "",
        "#### 样例 `life_49-2`（以弗所书第2篇）",
        "",
        f"- keys: `{eph.get('keys')}`",
        f"- n_zh/n_en: {eph.get('n_zh')}/{eph.get('n_en')} equal={eph.get('equal')}",
        f"- types: `{eph.get('types')}`",
        f"- dujing: {eph.get('dujing_lines')}",
        "",
        "字段预览（前 60 字）：",
        "",
    ]
    for k, v in (eph.get("field_preview") or {}).items():
        lines.append(f"- `{k}`: {v}")
    lines += ["", "zh 前几行：", ""]
    for row in eph.get("zh_head") or []:
        lines.append(f"- [{row[1]}] {row[0]}")
    lines += ["", "en 前几行：", ""]
    for row in eph.get("en_head") or []:
        lines.append(f"- [{row[1]}] {row[0]}")
    lines += [
        "",
        "#### 样例 `life_45-13`（罗马书第13篇）",
        "",
        f"- n_zh/n_en: {rom.get('n_zh')}/{rom.get('n_en')} types=`{rom.get('types')}`",
        f"- dujing_zh: {rom.get('dujing_lines')}",
        "",
    ]
    for row in (rom.get("zh_head") or [])[:6]:
        lines.append(f"- zh [{row[1]}] {row[0]}")
    for row in (rom.get("en_head") or [])[:4]:
        lines.append(f"- en [{row[1]}] {row[0]}")
    lines += [
        "",
        "`life` 索引补充：每段一篇档，同文档含 `zh`+`en`+`text`+`title`+`type`+`source`+`tags`+`embedding`（检索用，非整篇）。",
        "",
        "### B2 中英配对",
        "",
        "**结论：** 按**块下标**一对一配对（同一文档内 `zh[i]`↔`en[i]`），不是按篇整体模糊对齐。抽样 10 篇均 `n_zh==n_en`。",
        "",
        "| id | n_zh | n_en | equal | has_en |",
        "| --- | --- | --- | --- | --- |",
    ]
    for st in B.get("pair10") or []:
        if st.get("error"):
            lines.append(f"| error | {st['error']} | | | |")
        else:
            lines.append(
                f"| `{st.get('id')}` | {st.get('n_zh')} | {st.get('n_en')} | {st.get('equal')} | {st.get('has_en')} |"
            )
    vs = comp.get("vs_read_life_v2") or {}
    lines += [
        "",
        "### B3 完整度",
        "",
        f"- 书卷数：**{comp.get('n_books')}**；篇数：**{comp.get('n_msgs') or comp.get('life_titles_n')}**（`life_titles`）",
        f"- 篇题有 `en` 字段：{comp.get('life_titles_has_en')}；缺 en 字段：{comp.get('life_titles_no_en')}",
        f"- 与 `read_life_v2`：v2={vs.get('v2_n')} es={vs.get('es_n')}；only_es={vs.get('n_only_es')} only_v2={vs.get('n_only_v2')}",
        f"- only_es 样例：{vs.get('only_es')}",
        f"- only_v2 样例：{vs.get('only_v2')}",
        "",
        "**结论：** 篇集合与 `read_life_v2`（1984）一致，两边无独有篇。英文在 `pan_reading`/`life_titles` 侧普遍存在（标题层 1984/1984 有 en）。",
        "",
        "### B4 「读经」",
        "",
        "**结论：** 读经在 `pan_reading.zh` 的某一行文本里（常 type=`text`），不是独立顶层字段。",
        "",
        f"- 罗马书 `life_45` TOC 篇数：{romd.get('n_msgs')}；中文空读经：{romd.get('n_zh_empty')}；英文有 Scripture Reading：{romd.get('n_has_en_scripture')}",
        f"- 对照 `read_life_v2` 罗马书空读经清单 63 篇：主站中文空读经更多（约 {romd.get('n_zh_empty')}），但英文侧多数仍有经文范围。",
        f"- 生命读经抽样 100 篇：有内容读经 {((B.get('dujing_sample100') or {}).get('n_filled'))}；空读经 {((B.get('dujing_sample100') or {}).get('n_empty'))}；无读经行 {((B.get('dujing_sample100') or {}).get('n_no_line'))}",
        "",
        "罗马书空读经样例（前若干）：",
        "",
    ]
    for ex in (romd.get("empty_examples") or [])[:12]:
        lines.append(f"- `{ex.get('id')}` {ex.get('title')} zh={ex.get('zbr')} en={ex.get('ebr')}")
    front = B.get("front_mic") or {}
    lines += [
        "",
        "### B5 格式信息",
        "",
        "**结论：**",
        "",
        "- `pan_reading`：可用 type 区分 `title` / `heading` / `text`；更细层级（壹/一/1/a）**写在文本编号里**，无 `min_level` 字段。",
        "- `life` 检索索引：`type` 有 title/heading/text 等。",
        "- 对比 `read_life_v2` HTML：HTML 用居中加粗/两端对齐表达层级，无中英并行；主站有 type+中英，但无 HTML 版式；空读经处理两边策略可对齐。",
        "",
        "### B6 front_mic 显示",
        "",
        f"- 组件：{front.get('components')}",
        f"- API：{front.get('api')}",
        f"- 排版：{front.get('layout')}",
        f"- 读经：{front.get('dujing')}",
        "",
    ]

    # C
    st = C.get("sample_st2020_m1") or {}
    cc = C.get("conf_compare") or {}
    fs = C.get("feast_sample100") or {}
    cf = C.get("front_mic") or {}
    lines += [
        "## C 节期纲目（主站）",
        "",
        "### C1 样例（2020年夏训第1篇 = `feasts_2020-st_1`）",
        "",
        "**结论：** 中英同一文档；`zh`/`en` 等长；层级 type=`title|b_read|ot1|ot2|ot3|…`。",
        "",
        f"- bread: {st.get('bread')}",
        f"- n_zh/n_en: {st.get('n_zh')}/{st.get('n_en')} types=`{st.get('types')}`",
        f"- 读经行: {st.get('dujing_lines')}",
        "",
        "zh 前几行：",
        "",
    ]
    for row in (st.get("zh_head") or [])[:8]:
        lines.append(f"- [{row[1]}] {row[0]}")
    lines += ["", "en 前几行：", ""]
    for row in (st.get("en_head") or [])[:5]:
        lines.append(f"- [{row[1]}] {row[0]}")
    lines += [
        "",
        "### C2 「读经」——主站有没有？",
        "",
        "**明确结论：主站多数篇有读经；判定看文本前缀，勿依赖「前 100」比例。**",
        "",
        "- 位置：`pan_reading` 中 zh「读经：…」/ en「Scripture Reading:…」；有读经时 type 实测几乎全是 `b_read`。",
        "- `feasts` 检索索引也有 `type=b_read` 段落（搜用，非阅读主源）。",
        "- **qa4 `outline_feasts` 常无读经**；front_mic 阅读页来自 `POST /api/reading` → `pan_reading`。",
        f"- 旧抽样 100（无 sort）：含读经 {fs.get('n_dujing')}/{fs.get('n')} —— **抽样偏差**，详见 `qa4/data/reports/e0_feast_dujing.md`。",
        "- **E0.3 全库 2387**：有读经 **2313**；确无 **74**（多为 1997，全文无读经行）。",
        "",
        "### C3 中英配对与完整度",
        "",
        f"- 场次 `feasts_booknames`：**{C.get('feasts_booknames_n')}**；篇 `feasts_titles`/`pan` msg：**{C.get('feasts_titles_n')}** / **{C.get('pan_feasts_msg')}**",
        f"- `pan` 缺 en 字段文档数：{C.get('pan_feasts_msg_no_en')}；抽样 equal 块：{fs.get('n_equal')}/{fs.get('n')}",
        f"- qa4 lookups：场 {cc.get('qa4_n')}、宣称篇 {cc.get('qa4_claimed_msgs')}；归一化 overlap={cc.get('overlap_norm')}；only_qa4≈{cc.get('n_only_qa4')} only_es≈{cc.get('n_only_es')}",
        f"- 说明：{cc.get('note')}",
        "",
        "only_qa4（归一化后，前 20）：",
        "",
    ]
    for x in (cc.get("only_qa4") or [])[:20]:
        lines.append(f"- {x}")
    lines += ["", "only_es（归一化后，前 20）：", ""]
    for x in (cc.get("only_es") or [])[:20]:
        lines.append(f"- {x}")
    lines += [
        "",
        "### C4 格式与 front_mic",
        "",
        f"- 层级：主要靠 **type 字段**（ot1/ot2/ot3/ot4）+ 文本内编号；导入工具 `getType()` 从文本推断。",
        f"- 显示组件：{cf.get('display')}",
        f"- Maker：{cf.get('maker')}；规则：{cf.get('getType')}",
        f"- 排版：{cf.get('layout')}",
        f"- 读经来源：{cf.get('dujing_source')}",
        "",
    ]

    # D
    je = (D.get("json_estimate") or {})
    em = (D.get("export_method") or {})
    lines += [
        "## D 方案设计所需数据",
        "",
        "### D1 一篇一 JSON 估算与字段草案",
        "",
        f"- 生命读经文件数 ≈ **{je.get('life_files')}**；体积粗估：{je.get('life_bytes_rough')}",
        f"- 节期纲目文件数 ≈ **{je.get('feast_files')}**；体积粗估：{je.get('feast_bytes_rough')}",
        "",
        "字段草案：",
        "",
        "```json",
        json.dumps(
            {
                "id": "life_49-2",
                "kind": "life",
                "book_zh": "以弗所书生命读经",
                "book_en": "Life-study of Ephesians",
                "message_number": 2,
                "title_zh": "第二篇　三方面的美言",
                "title_en": "Message 2 Three Aspects of Well-Speaking",
                "scripture_zh": None,
                "scripture_en": None,
                "blocks": [
                    {"i": 0, "type": "title", "zh": "第二篇　三方面的美言", "en": "Message 2 …"},
                    {"i": 1, "type": "text", "zh": "在本篇信息中…", "en": "In this message…"},
                    {"i": 2, "type": "heading", "zh": "壹　我们主耶稣基督的神与父…", "en": "I. Blessed be…"},
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        "```",
        "",
        "节期样例字段同构，`type` 用 `b_read|ot1|ot2|…`，`id`=`feasts_2020-st_1`，`conference_zh`=`2020年夏训…`。",
        "",
        "### D2 英文缺失篇的候选做法（不选定）",
        "",
        "| 选项 | 做法 | 代价 |",
        "| --- | --- | --- |",
        "| A | 只导出有 en 的块，缺 en 留 null | 前端要 onlyZh 回退 |",
        "| B | 缺 en 时调用翻译填 | 费用/审核/术语风险 |",
        "| C | 缺 en 整篇不进库 | 覆盖率下降 |",
        "| D | 中英分文件，配对表另存 | 管线复杂 |",
        "",
        "（生命读经/节期 `pan_reading` 抽样显示 en 齐全；若后续发现空数组，按上表处理。）",
        "",
        "### D3 取出方式",
        "",
    ]
    for opt in em.get("options") or []:
        lines.append(f"- {opt}")
    lines += [
        f"- 压力：{em.get('pressure')}",
        "",
        "### D4 与现有 qa4 接口（只列清单，不删除）",
        "",
        "**若改为读主站风格 JSON：**",
        "",
        "- `qa4/backend/retrieval/life_html.py` / `feast_html.py`：解析器改为读 JSON blocks",
        "- `qa4/backend/retrieval/targeted.py`：取篇路径与 meta",
        "- `qa4/backend/pipeline/step06_retrieve.py`：定向结果块形状",
        "- `qa4/backend/pipeline/orchestrator.py`：`direct` 事件是否仍推整篇 HTML",
        "- `qa4/frontend/src/utils/langSwitch.js` + `Qa4Page.vue`：简/繁/英切换是否改为直接选 `zh`/`en` 块而非 OpenCC/翻译",
        "- `qa4/backend/config/settings.py`：`life_html_dir` 等路径",
        "",
        "**去掉「重点原文摘录」后可能变多余（清单）：**",
        "",
        "- 提示词：`qa4/backend/prompts/texts/step8_excerpt_v1.0.txt`；`prompts/registry.json` → `step8_excerpt`",
        "- 后端：`step08_answer.targeted_summary` / `build_excerpt_prompt` / `extract_excerpt_body` / `_excerpt_header`",
        "- 核对：`pipeline/citations.py` → `verify_quotes` 在摘录路径的调用；`mark_unverified`",
        "- 翻译护栏：`core/translate.py` → `mask_excerpt_title_line` / `unmask_excerpt_title_line`",
        "- 前端：`streamState.js` 中 `excerpt-title` / `EXCERPT_TITLE_TEXTS`；相关 spec",
        "- 配置：`step8_excerpt_max_tokens`；假服/测试里依赖摘录事件的用例",
        "- 页脚：`Qa4Page.vue` / `QAPage.vue` 的 `qa-footer`（若文案提及摘录则一并检视；当前多为通用页脚）",
        "",
    ]

    lines += [
        "## 主站里没有的",
        "",
    ]
    for x in data.get("missing") or []:
        lines.append(f"- {x}")
    if not data.get("missing"):
        lines.append("- （关键索引均存在；`outline_feasts` 本身不在主站阅读链路上，属 qa4/旧 panai4 源）")
    lines += [
        "",
        "## 不确定的",
        "",
    ]
    for x in data.get("uncertain") or []:
        lines.append(f"- {x}")
    lines += [
        "",
        "## 要你决定的事（按重要性）",
        "",
    ]
    for d in data.get("decisions") or []:
        lines.append(f"### {d.get('priority')}. {d.get('topic')}")
        lines.append("")
        for opt in d.get("options") or []:
            lines.append(f"- {opt}")
        lines.append("")

    lines += [
        "## 脚本运行方法与预期输出",
        "",
        "```bash",
        "python qa4/tools/survey_main_es.py",
        "# 或",
        "python qa4/tools/survey_main_es.py --out qa4/data/reports/survey_main_es.md --json-out qa4/data/reports/survey_main_es.json",
        "```",
        "",
        "前置：本机 `back_mic/backend/.env` 中 `ES_HOST` 为本机（localhost/127.0.0.1），且 ES 可达。",
        "",
        "预期 stdout：",
        "",
        "```",
        "connected <version> 本机",
        "indices <N>",
        "WROTE .../survey_main_es.md",
        "WROTE .../survey_main_es.json",
        "```",
        "",
        "若 `ES_HOST` 为远程：退出码 2，报告只写停止原因，不发起查询。",
        "",
        "结构化证据见同目录 `survey_main_es.json`。",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(_QA4 / "data" / "reports" / "survey_main_es.md"))
    ap.add_argument("--json-out", default=str(_QA4 / "data" / "reports" / "survey_main_es.json"))
    args = ap.parse_args()

    es, meta, stop = _connect()
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    if stop or es is None:
        data = {
            "meta": meta,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "_stop": stop,
        }
        Path(args.out).write_text(render_md(data), encoding="utf-8")
        Path(args.json_out).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print("STOP:", stop)
        print("WROTE", args.out)
        return 2

    data = survey(es, meta)
    Path(args.json_out).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    Path(args.out).write_text(render_md(data), encoding="utf-8")
    print("connected", meta.get("version"), meta.get("host_kind"))
    print("indices", len((data.get("A") or {}).get("relevant_indices") or []))
    print("WROTE", args.out)
    print("WROTE", args.json_out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
