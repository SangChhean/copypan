# -*- coding: utf-8 -*-
"""汇集（书名/篇题匹配）摸底探针：只读 ES + lookups；不调模型；不碰正文检索路径。

用法（在 qa4/backend 或仓库根，需能读 settings / ES）:
  python qa4/tools/_diag_collection_probe.py --mode inventory
  python qa4/tools/_diag_collection_probe.py --mode topic --topic 国度 --terms only
  python qa4/tools/_diag_collection_probe.py --mode topic --topic 国度 --terms with_synonyms
  python qa4/tools/_diag_collection_probe.py --mode all

输出：qa4/data/reports/collection_*.json 与屏幕 SUMMARY 行（仅数字/名字，不含密钥）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Optional

_TOOLS = Path(__file__).resolve().parent
_BACKEND = _TOOLS.parent / "backend"
_QA4 = _TOOLS.parent
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

REPORT_DIR = _QA4 / "data" / "reports"

# 定稿阶段名（顺序固定，保证重跑一致）
STAGES = [
    "倪柝声弟兄职事",
    "李常受弟兄职事第一阶段（1932-1960）",
    "李常受弟兄职事第二阶段（1961-1973）",
    "李常受弟兄职事第三阶段（1974-1984）",
    "李常受弟兄职事第四阶段（1985-1990）",
    "高峰阶段（1991-1997）",
    "无法判定",
]

LOGICAL = [
    "outline_12490",
    "outline_feasts",
    "text_life",
    "text_cwwl",
    "text_cwwn",
    "text_others",
    "map_note",
]


def _setup_env() -> None:
    os.environ.setdefault("QA4_ENV_FILE", str(_BACKEND / ".env"))


def _es_client():
    from config import get_settings, reset_settings_cache
    from core.es_client import EsClient
    from elasticsearch import Elasticsearch

    reset_settings_cache()
    s = get_settings(require_runtime=False)
    es = EsClient(s.es_url, s.es_user, s.es_secret, verify=s.es_verify, index_map=s.index_map)
    # 探针聚合较重：重建底层客户端并拉长超时（不改产品 EsClient）
    if s.es_url:
        kwargs: dict[str, Any] = {
            "hosts": [s.es_url],
            "verify_certs": s.es_verify,
            "request_timeout": 120,
        }
        if s.es_user or s.es_secret:
            kwargs["basic_auth"] = (s.es_user or "", s.es_secret or "")
        es._client = Elasticsearch(**kwargs)
    return es, s


def _physical(settings, logical: str) -> str:
    meta = (settings.index_map.get("indices") or {}).get(logical) or {}
    return str(meta.get("index") or logical)


def _search(es: Any, index: str, body: dict) -> dict:
    return es.search(index=index, body=body) or {}


def _count(es: Any, index: str) -> int:
    # EsClient may wrap; use search size 0 track_total
    r = _search(es, index, {"size": 0, "track_total_hits": True, "query": {"match_all": {}}})
    t = (r.get("hits") or {}).get("total")
    if isinstance(t, dict):
        return int(t.get("value") or 0)
    return int(t or 0)


def _mapping_props(es: Any, index: str) -> dict:
    # EsClient.get_mapping → {logical_or_physical: mappings...}; fall back to _client
    raw = None
    if hasattr(es, "get_mapping"):
        try:
            raw = es.get_mapping(index)
        except Exception:
            raw = None
    if raw is None:
        raw = es._client.indices.get_mapping(index=index)
    if not isinstance(raw, dict):
        return {}
    first = next(iter(raw.values()), {})
    if "mappings" in first:
        return ((first.get("mappings") or {}).get("properties")) or {}
    # some wrappers already return properties
    return (first.get("properties") or first) if isinstance(first, dict) else {}


def _field_meta(props: dict, name: str) -> dict:
    p = props.get(name) or {}
    out = {"exists": bool(p), "type": p.get("type"), "analyzer": p.get("analyzer"), "fields": {}}
    for sub, sp in (p.get("fields") or {}).items():
        out["fields"][sub] = {"type": sp.get("type"), "analyzer": sp.get("analyzer")}
    return out


def _exists_ratio(es: Any, index: str, field: str, total: int) -> dict:
    if total <= 0:
        return {"exists": 0, "missing": 0, "ratio": None}
    r = _search(
        es,
        index,
        {
            "size": 0,
            "track_total_hits": True,
            "query": {"exists": {"field": field}},
        },
    )
    t = (r.get("hits") or {}).get("total")
    n = int(t.get("value") if isinstance(t, dict) else (t or 0))
    return {"exists": n, "missing": max(0, total - n), "ratio": round(n / total, 4)}


def _card(es: Any, index: str, field: str) -> Optional[int]:
    r = _search(
        es,
        index,
        {"size": 0, "aggs": {"c": {"cardinality": {"field": field, "precision_threshold": 40000}}}},
    )
    try:
        return int(((r.get("aggregations") or {}).get("c") or {}).get("value"))
    except Exception:
        return None


def _title_book_query_fields(logical: str) -> tuple[str, str, str, str]:
    """返回 (book_match_field, book_kw_field_or_empty, title_match_field, title_kw_or_empty)。"""
    if logical.startswith("outline_"):
        # keyword + .text
        return "book_title.text", "book_title", "message_title.text", "message_title"
    if logical.startswith("text_") or logical == "map_note":
        # text + .keyword for book; title text only
        return "book_title", "book_title.keyword", "message_title", ""
    return "book_title", "book_title.keyword", "message_title", ""


def stage_for(*, logical: str, author: str, year: Any, book_title: str) -> str:
    """按来源/作者/年份启发式映射；生命读经→第三阶段（设计原文）；无法判定→无法判定。"""
    a = (author or "").strip()
    bt = book_title or ""
    # 倪
    if logical == "text_cwwn" or "倪柝声" in a or "倪柝声" in bt or a in {"nee", "Nee", "倪柝声"}:
        return STAGES[0]
    # 生命读经：设计写明属第三阶段
    if logical == "text_life" or ("生命读经" in bt and "倪" not in bt):
        return STAGES[3]
    y: Optional[int] = None
    try:
        if year is not None and str(year).strip() != "":
            y = int(year)
    except (TypeError, ValueError):
        y = None
    # 从书名抽四位年（李文集/节期）
    if y is None:
        import re

        m = re.search(r"(19\d{2}|20\d{2})", bt)
        if m:
            y = int(m.group(1))
    if y is not None:
        if 1932 <= y <= 1960:
            return STAGES[1]
        if 1961 <= y <= 1973:
            return STAGES[2]
        if 1974 <= y <= 1984:
            return STAGES[3]
        if 1985 <= y <= 1990:
            return STAGES[4]
        if 1991 <= y <= 1997:
            return STAGES[5]
    # 李文集无年
    if logical == "text_cwwl" or "李常受文集" in bt:
        return STAGES[6]
    # others / map_note / outline without year
    if logical in {"text_others", "map_note", "outline_12490", "outline_feasts"}:
        if "倪" in bt:
            return STAGES[0]
        if y is None:
            return STAGES[6]
    return STAGES[6]


def lexicon_terms(topic: str, mode: str) -> list[str]:
    """only=主题词；with_synonyms=主题词+词条关联（same_as / 名称包含 / branch_*）。"""
    terms = [topic]
    if mode != "with_synonyms":
        return terms
    lex_path = _QA4 / "data" / "lookups" / "lexicon.json"
    lex = json.loads(lex_path.read_text(encoding="utf-8"))
    extra: list[str] = []
    exact = None
    for e in lex:
        name = str(e.get("name") or "")
        sa = e.get("same_as")
        if name == topic:
            exact = e
        if sa == topic and name:
            extra.append(name)
        if name != topic and topic in name:
            extra.append(name)
        if sa and name == topic:
            extra.append(str(sa))
    if exact:
        for k in ("branch_directly", "branch_indirectly"):
            v = exact.get(k)
            if isinstance(v, str) and v and v != topic:
                extra.append(v)
            elif isinstance(v, list):
                for x in v:
                    if x and str(x) != topic:
                        extra.append(str(x))
        tr = exact.get("trunk")
        if tr and str(tr) != topic:
            # 同主干下名称含主题的词（控制规模：仅名称包含主题）
            pass
    # 稳定去重保序
    seen = set()
    out: list[str] = []
    for t in terms + extra:
        t = (t or "").strip()
        if not t or t in seen:
            continue
        seen.add(t)
        out.append(t)
    return out


def _contains_should(fields_kw: list[str], fields_text: list[str], term: str) -> list[dict]:
    """字面包含优先 wildcard(keyword)；text 用 match_phrase。"""
    should: list[dict] = []
    for f in fields_kw:
        if f:
            should.append({"wildcard": {f: {"value": f"*{term}*", "case_insensitive": True}}})
    for f in fields_text:
        if f:
            should.append({"match_phrase": {f: term}})
    return should


def inventory(es: Any, settings: Any) -> dict:
    out: dict[str, Any] = {"indices": {}, "queries_note": []}
    for logical in LOGICAL:
        phys = _physical(settings, logical)
        total = _count(es, phys)
        props = _mapping_props(es, phys)
        book_m = _field_meta(props, "book_title")
        title_m = _field_meta(props, "message_title")
        year_m = _field_meta(props, "year")
        author_m = _field_meta(props, "author")
        mk_card = _card(es, phys, "message_key")
        # unique messages approx
        uniq_msgs = mk_card
        book_cov = _exists_ratio(es, phys, "book_title", total)
        # message_title exists
        title_cov = _exists_ratio(es, phys, "message_title", total)
        year_cov = _exists_ratio(es, phys, "year", total) if year_m.get("exists") else None
        # only book no title: exists book, missing title
        r_only_book = _search(
            es,
            phys,
            {
                "size": 0,
                "track_total_hits": True,
                "query": {
                    "bool": {
                        "must": [{"exists": {"field": "book_title"}}],
                        "must_not": [{"exists": {"field": "message_title"}}],
                    }
                },
            },
        )
        t_ob = (r_only_book.get("hits") or {}).get("total")
        only_book = int(t_ob.get("value") if isinstance(t_ob, dict) else (t_ob or 0))

        # sample chunk_total / message reconstruction
        recon = _recon_stats(es, phys, logical)

        unit_key = "message_key (preferred); else book_title + message_number (+ message_title)"
        out["indices"][logical] = {
            "physical": phys,
            "docs": total,
            "unit_key": unit_key,
            "unique_message_key_card": uniq_msgs,
            "book_title": book_m,
            "message_title": title_m,
            "year": year_m,
            "author": author_m,
            "coverage": {
                "book_title": book_cov,
                "message_title": title_cov,
                "year": year_cov,
                "docs_book_without_title": only_book,
            },
            "reconstruct": recon,
            "literal_match_notes": _literal_notes(logical, book_m, title_m),
        }
        out["queries_note"].append(
            {
                "logical": logical,
                "count": f"GET {phys}/_count",
                "card_message_key": f"POST {phys}/_search aggs cardinality message_key",
            }
        )
    return out


def _literal_notes(logical: str, book_m: dict, title_m: dict) -> dict:
    return {
        "book_title": (
            "outline*: keyword 主字段，可用 wildcard 字面包含；.text 为 ik。"
            if logical.startswith("outline_")
            else "text_*/map_note: text+ik 主字段，match_phrase≈分词短语；.keyword 可 wildcard 字面包含。"
        ),
        "message_title": (
            "outline*: keyword+.text，同 book。"
            if logical.startswith("outline_")
            else "text_*/map_note: 仅 text+ik（无 keyword 子字段），只能 match/match_phrase，非整串 keyword 字面通配。"
        ),
        "book_mapping": book_m,
        "title_mapping": title_m,
    }


def _recon_stats(es: Any, index: str, logical: str) -> dict:
    """抽样 message_key 的 chunk 数分布（轻量，避免探针超时）。"""
    r = _search(
        es,
        index,
        {
            "size": 0,
            "aggs": {
                "by_mk": {
                    "terms": {"field": "message_key", "size": 80, "shard_size": 200},
                    "aggs": {"n": {"value_count": {"field": "chunk_id"}}},
                }
            },
        },
    )
    buckets = (((r.get("aggregations") or {}).get("by_mk") or {}).get("buckets")) or []
    counts = [int(b.get("doc_count") or 0) for b in buckets]
    counts_sorted = sorted(counts)
    med = counts_sorted[len(counts_sorted) // 2] if counts_sorted else None
    chars_list: list[int] = []
    for b in buckets[:8]:
        mk = b.get("key")
        r2 = _search(
            es,
            index,
            {
                "size": 100,
                "query": {"term": {"message_key": mk}},
                "_source": ["text", "chunk_id", "chunk_index"],
            },
        )
        hits = ((r2.get("hits") or {}).get("hits")) or []
        text_len = sum(len(str((h.get("_source") or {}).get("text") or "")) for h in hits)
        chars_list.append(text_len)
    chars_sorted = sorted(chars_list)
    return {
        "sample_messages": len(counts),
        "chunks_per_message_median_sample": med,
        "chunks_per_message_max_sample": max(counts) if counts else None,
        "chars_sum_median_sample8": chars_sorted[len(chars_sorted) // 2] if chars_sorted else None,
        "chars_sum_max_sample8": max(chars_list) if chars_list else None,
        "order_field": (
            "chunk_index"
            if logical.startswith("outline_")
            else "chunk_id trailing int (text_*)"
        ),
        "note": "抽样非全量；全量还原成本≈每篇 1 次 term message_key 查询（或 scroll）。",
    }


def topic_search(es: Any, settings: Any, topic: str, terms_mode: str) -> dict:
    terms = lexicon_terms(topic, terms_mode)
    t0 = time.perf_counter()
    per_index: dict[str, Any] = {}
    # dedup global by (logical, message_key or book|num|title)
    global_units: dict[str, dict] = {}
    book_hit_books: dict[str, set[str]] = defaultdict(set)  # logical -> book titles hit via book field

    for logical in LOGICAL:
        phys = _physical(settings, logical)
        book_text, book_kw, title_text, title_kw = _title_book_query_fields(logical)
        should: list[dict] = []
        for term in terms:
            should.extend(
                _contains_should(
                    [book_kw, title_kw],
                    [book_text, title_text],
                    term,
                )
            )
        body = {
            "size": 0,
            "track_total_hits": True,
            "query": {"bool": {"should": should, "minimum_should_match": 1}},
            "aggs": {
                "by_mk": {
                    "terms": {"field": "message_key", "size": 4000, "shard_size": 8000},
                    "aggs": {
                        "ex": {
                            "top_hits": {
                                "size": 1,
                                "_source": [
                                    "book_title",
                                    "message_title",
                                    "message_number",
                                    "message_key",
                                    "author",
                                    "year",
                                ],
                            }
                        }
                    },
                }
            },
        }
        r = _search(es, phys, body)
        buckets = (((r.get("aggregations") or {}).get("by_mk") or {}).get("buckets")) or []
        units = []
        stage_c = Counter()
        hit_book = 0
        hit_title = 0
        hit_both = 0
        for b in buckets:
            src = ((((b.get("ex") or {}).get("hits") or {}).get("hits") or [{}])[0]).get("_source") or {}
            bt = str(src.get("book_title") or "")
            mt = str(src.get("message_title") or "")
            mk = str(src.get("message_key") or b.get("key") or "")
            # which field matched (heuristic: term in field)
            in_book = any(t in bt for t in terms)
            in_title = any(t in mt for t in terms)
            if in_book and in_title:
                hit_both += 1
            elif in_book:
                hit_book += 1
                book_hit_books[logical].add(bt)
            elif in_title:
                hit_title += 1
            else:
                # matched via analysis but substring not in raw — count as title-side unknown
                hit_title += 1
            st = stage_for(
                logical=logical,
                author=str(src.get("author") or ""),
                year=src.get("year"),
                book_title=bt,
            )
            stage_c[st] += 1
            unit = {
                "logical": logical,
                "message_key": mk,
                "book_title": bt,
                "message_title": mt,
                "message_number": src.get("message_number"),
                "year": src.get("year"),
                "author": src.get("author"),
                "stage": st,
                "match_book": in_book,
                "match_title": in_title,
            }
            units.append(unit)
            dedup_key = f"{logical}|{mk}" if mk else f"{logical}|{bt}|{src.get('message_number')}|{mt}"
            if dedup_key not in global_units:
                global_units[dedup_key] = unit

        # for book-only hits: how many messages in that book (card message_key)
        book_msg_counts = {}
        for bt in sorted(book_hit_books.get(logical) or []):
            br = _search(
                es,
                phys,
                {
                    "size": 0,
                    "query": {"term": {"book_title.keyword" if not logical.startswith("outline_") else "book_title": bt}},
                    "aggs": {"c": {"cardinality": {"field": "message_key", "precision_threshold": 40000}}},
                },
            )
            # outline uses book_title as keyword main field
            if logical.startswith("outline_") and ((br.get("aggregations") or {}).get("c") or {}).get("value") in (0, None):
                br = _search(
                    es,
                    phys,
                    {
                        "size": 0,
                        "query": {"term": {"book_title": bt}},
                        "aggs": {"c": {"cardinality": {"field": "message_key", "precision_threshold": 40000}}},
                    },
                )
            book_msg_counts[bt] = int(((br.get("aggregations") or {}).get("c") or {}).get("value") or 0)

        per_index[logical] = {
            "physical": phys,
            "unique_messages": len(units),
            "stage_counts": {k: stage_c.get(k, 0) for k in STAGES},
            "hit_book_only": hit_book,
            "hit_title_only": hit_title,
            "hit_both": hit_both,
            "book_hit_books_message_counts": book_msg_counts,
            "samples": units[:10],
        }

    # cross-index dup by message_title+book_title
    by_bt_mt: dict[tuple[str, str], set[str]] = defaultdict(set)
    for u in global_units.values():
        by_bt_mt[(u["book_title"], u["message_title"])].add(u["logical"])
    multi = {f"{b}|{t}": sorted(v) for (b, t), v in by_bt_mt.items() if len(v) > 1 and b and t}

    elapsed = round(time.perf_counter() - t0, 3)
    stage_all = Counter(u["stage"] for u in global_units.values())
    samples = list(global_units.values())[:10]
    # stable sample: sort
    samples = sorted(global_units.values(), key=lambda u: (u["stage"], u["logical"], u["book_title"], u["message_title"]))[:10]

    summary = {
        "topic": topic,
        "terms_mode": terms_mode,
        "terms": terms,
        "terms_n": len(terms),
        "unique_messages_total": len(global_units),
        "per_index_unique": {k: v["unique_messages"] for k, v in per_index.items()},
        "stage_counts": {k: stage_all.get(k, 0) for k in STAGES},
        "cross_index_same_book_title": len(multi),
        "cross_index_examples": dict(list(multi.items())[:5]),
        "elapsed_s": elapsed,
        "samples10": samples,
        "per_index": per_index,
    }
    return summary


def lexicon_stats() -> dict:
    lex = json.loads((_QA4 / "data" / "lookups" / "lexicon.json").read_text(encoding="utf-8"))
    n = len(lex)
    n_same = sum(1 for e in lex if e.get("same_as"))
    # "近义"无独立字段：统计 branch 非空
    n_branch = sum(
        1
        for e in lex
        if e.get("branch_indirectly")
        or (e.get("branch_directly") and e.get("branch_directly") != e.get("name"))
    )
    avg_branch = 0.0
    sizes = []
    for e in lex:
        ind = e.get("branch_indirectly") or []
        if isinstance(ind, list):
            sizes.append(len(ind))
    if sizes:
        avg_branch = round(sum(sizes) / len(sizes), 2)
    return {
        "lexicon_n": n,
        "same_as_n": n_same,
        "same_as_note": "lookups 仅 8 条 same_as（括号内外映射），无独立「同义词列表」字段",
        "entries_with_branch_indirectly_or_direct": n_branch,
        "avg_branch_indirectly_len": avg_branch,
        "with_synonyms_probe_definition": (
            "主题词 + same_as 互指 + 名称包含主题词的词条名 + 精确词条的 branch_directly/indirectly"
        ),
    }


def _year_range_card(es: Any, index: str, y0: int, y1: int) -> int:
    r = _search(
        es,
        index,
        {
            "size": 0,
            "query": {"range": {"year": {"gte": y0, "lte": y1}}},
            "aggs": {"c": {"cardinality": {"field": "message_key", "precision_threshold": 40000}}},
        },
    )
    return int(((r.get("aggregations") or {}).get("c") or {}).get("value") or 0)


def stage_coverage(es: Any, settings: Any) -> dict:
    """各来源阶段分布：有 year 用 range+cardinality；无 year 用规则整索引归类 + 抽样书名。"""
    out = {}
    for logical in LOGICAL:
        phys = _physical(settings, logical)
        total_mk = _card(es, phys, "message_key") or 0
        c: Counter = Counter()
        unknown_examples: list[str] = []
        year_exists = _field_meta(_mapping_props(es, phys), "year").get("exists")

        if logical == "text_cwwn":
            c[STAGES[0]] = total_mk
        elif logical == "text_life":
            c[STAGES[3]] = total_mk
        elif year_exists:
            bands = [
                (STAGES[1], 1932, 1960),
                (STAGES[2], 1961, 1973),
                (STAGES[3], 1974, 1984),
                (STAGES[4], 1985, 1990),
                (STAGES[5], 1991, 1997),
            ]
            assigned = 0
            for st, y0, y1 in bands:
                n = _year_range_card(es, phys, y0, y1)
                c[st] = n
                assigned += n
            # 无 year 或年不在带内：抽样书名再启发式
            r = _search(
                es,
                phys,
                {
                    "size": 0,
                    "query": {
                        "bool": {
                            "should": [
                                {"bool": {"must_not": [{"exists": {"field": "year"}}]}},
                                {"range": {"year": {"lt": 1932}}},
                                {"range": {"year": {"gt": 1997}}},
                            ],
                            "minimum_should_match": 1,
                        }
                    },
                    "aggs": {
                        "by_mk": {
                            "terms": {"field": "message_key", "size": 800, "shard_size": 1600},
                            "aggs": {
                                "ex": {
                                    "top_hits": {
                                        "size": 1,
                                        "_source": ["book_title", "author", "year"],
                                    }
                                }
                            },
                        }
                    },
                },
            )
            buckets = (((r.get("aggregations") or {}).get("by_mk") or {}).get("buckets")) or []
            for b in buckets:
                src = ((((b.get("ex") or {}).get("hits") or {}).get("hits") or [{}])[0]).get("_source") or {}
                st = stage_for(
                    logical=logical,
                    author=str(src.get("author") or ""),
                    year=src.get("year"),
                    book_title=str(src.get("book_title") or ""),
                )
                c[st] += 1
                if st == STAGES[6] and len(unknown_examples) < 5:
                    unknown_examples.append(str(src.get("book_title") or ""))
            # 若抽样未覆盖全部无年篇，差额记无法判定（粗估）
            sampled = len(buckets)
            remainder = max(0, total_mk - assigned - sampled)
            if remainder:
                c[STAGES[6]] += remainder
        else:
            # 无 year：抽样 + 规则
            r = _search(
                es,
                phys,
                {
                    "size": 0,
                    "aggs": {
                        "by_mk": {
                            "terms": {"field": "message_key", "size": 1200, "shard_size": 2400},
                            "aggs": {
                                "ex": {
                                    "top_hits": {
                                        "size": 1,
                                        "_source": ["book_title", "author", "year"],
                                    }
                                }
                            },
                        }
                    },
                },
            )
            buckets = (((r.get("aggregations") or {}).get("by_mk") or {}).get("buckets")) or []
            for b in buckets:
                src = ((((b.get("ex") or {}).get("hits") or {}).get("hits") or [{}])[0]).get("_source") or {}
                st = stage_for(
                    logical=logical,
                    author=str(src.get("author") or ""),
                    year=src.get("year"),
                    book_title=str(src.get("book_title") or ""),
                )
                c[st] += 1
                if st == STAGES[6] and len(unknown_examples) < 5:
                    unknown_examples.append(str(src.get("book_title") or ""))
            if total_mk > len(buckets):
                # 未抽样部分按抽样比例外推记无法判定差额（标明为估计）
                c[STAGES[6]] += total_mk - len(buckets)

        out[logical] = {
            "message_key_card": total_mk,
            "stage_counts": {k: c.get(k, 0) for k in STAGES},
            "unknown_book_examples": unknown_examples,
            "rule": _stage_rule_text(logical),
            "note": "有 year 的索引：落带用 range+cardinality；带外/无年用抽样+启发式。无 year：抽样归类，未抽样差额记无法判定。",
        }
    return out


def _stage_rule_text(logical: str) -> str:
    if logical == "text_cwwn":
        return "索引=倪文集 → 倪柝声弟兄职事（无 year 字段）"
    if logical == "text_life":
        return "设计原文：生命读经属于李第三阶段（1974-1984）；本探针按此归类（无 year 字段）"
    if logical == "text_cwwl":
        return "优先 doc.year，否则书名四位年；落入五档李阶段；否则无法判定"
    if logical == "outline_feasts":
        return "用 year 落入李五档阶段；无年→无法判定；设计另写「节期按年份排」"
    if logical == "outline_12490":
        return "author/书名含倪→倪；否则 year→李阶段；否则无法判定"
    if logical == "text_others":
        return "无 year；书名含倪→倪；否则无法判定（新约总论/课程归属待核实）"
    if logical == "map_note":
        return "注解块：通常无职事阶段语义；多数无法判定"
    return "待核实"


def cross_dup(es: Any, settings: Any) -> dict:
    """粗估跨索引：抽样 book_title+message_title（轻量 size）。"""

    def titles(logical: str, n: int = 1000) -> dict[str, str]:
        phys = _physical(settings, logical)
        r = _search(
            es,
            phys,
            {
                "size": 0,
                "aggs": {
                    "by_mk": {
                        "terms": {"field": "message_key", "size": n, "shard_size": n * 2},
                        "aggs": {
                            "ex": {
                                "top_hits": {
                                    "size": 1,
                                    "_source": ["book_title", "message_title"],
                                }
                            }
                        },
                    }
                },
            },
        )
        m = {}
        for b in (((r.get("aggregations") or {}).get("by_mk") or {}).get("buckets")) or []:
            src = ((((b.get("ex") or {}).get("hits") or {}).get("hits") or [{}])[0]).get("_source") or {}
            bt, mt = str(src.get("book_title") or ""), str(src.get("message_title") or "")
            if bt or mt:
                m[f"{bt}||{mt}"] = b.get("key")
        return m

    life = titles("text_life", 1200)
    cwwl = titles("text_cwwl", 1200)
    ol = titles("outline_12490", 1200)
    feast = titles("outline_feasts", 800)
    inter_life_cwwl = sorted(set(life) & set(cwwl))
    inter_life_ol = sorted(set(life) & set(ol))
    inter_cwwl_ol = sorted(set(cwwl) & set(ol))
    inter_feast_ol = sorted(set(feast) & set(ol))
    by_title: dict[str, set[str]] = defaultdict(set)
    for k in list(life) + list(cwwl) + list(ol) + list(feast):
        bt, mt = k.split("||", 1)
        if mt:
            by_title[mt].add(bt)
    same_title_diff_book = {t: sorted(bs) for t, bs in by_title.items() if len(bs) > 1}
    examples_st = list(same_title_diff_book.items())[:5]
    return {
        "sample_note": "各索引 terms message_key size≈800–1200 抽样，非全量；数字为下界估计",
        "life_cwwl_same_book_and_title": len(inter_life_cwwl),
        "life_cwwl_examples": inter_life_cwwl[:5],
        "life_outline_same_book_and_title": len(inter_life_ol),
        "life_outline_examples": inter_life_ol[:5],
        "cwwl_outline_same_book_and_title": len(inter_cwwl_ol),
        "cwwl_outline_examples": inter_cwwl_ol[:5],
        "feast_outline_same_book_and_title": len(inter_feast_ol),
        "feast_outline_examples": inter_feast_ol[:5],
        "same_message_title_diff_book_n": len(same_title_diff_book),
        "same_message_title_diff_book_examples": [
            {"message_title": t, "books": bs} for t, bs in examples_st
        ],
        "recommended_dedup_key": "优先 message_key（同索引内）；跨索引用 normalize(book_title)+message_number 或 book_title+message_title；outline 与 text 同篇可能 key 不同（待核实）",
    }


def write_json(name: str, obj: Any) -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORT_DIR / name
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    return path


def print_topic_summary(s: dict) -> None:
    # 固定格式摘要行，便于 diff
    print(
        "SUMMARY\ttopic={topic}\tterms={mode}\tterms_n={tn}\ttotal={total}\t"
        "nee={nee}\ts1={s1}\ts2={s2}\ts3={s3}\ts4={s4}\speak={peak}\tunk={unk}\telapsed_s={el}".format(
            topic=s["topic"],
            mode=s["terms_mode"],
            tn=s["terms_n"],
            total=s["unique_messages_total"],
            nee=s["stage_counts"].get(STAGES[0], 0),
            s1=s["stage_counts"].get(STAGES[1], 0),
            s2=s["stage_counts"].get(STAGES[2], 0),
            s3=s["stage_counts"].get(STAGES[3], 0),
            s4=s["stage_counts"].get(STAGES[4], 0),
            peak=s["stage_counts"].get(STAGES[5], 0),
            unk=s["stage_counts"].get(STAGES[6], 0),
            el=s["elapsed_s"],
        )
    )
    for logical, n in s["per_index_unique"].items():
        print(f"SUMMARY_INDEX\t{logical}\t{n}")


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=["inventory", "topic", "stages", "lexicon", "cross", "all"], default="all")
    p.add_argument("--topic", default="")
    p.add_argument("--terms", choices=["only", "with_synonyms"], default="only")
    args = p.parse_args(argv)

    _setup_env()
    modes = [args.mode] if args.mode != "all" else ["lexicon", "inventory", "stages", "cross", "topic"]
    es = None
    settings = None
    need_es = any(m in modes or args.mode == "all" for m in ("inventory", "topic", "stages", "cross", "all"))
    if need_es or args.mode == "all":
        es, settings = _es_client()

    if "lexicon" in modes or args.mode == "lexicon":
        lex = lexicon_stats()
        path = write_json("collection_lexicon.json", lex)
        print("WROTE", path)
        print("SUMMARY_LEX\tn={}\tsame_as={}\tbranch_avg={}".format(lex["lexicon_n"], lex["same_as_n"], lex["avg_branch_indirectly_len"]))

    if args.mode in ("inventory", "all"):
        inv = inventory(es, settings)
        path = write_json("collection_inventory.json", inv)
        print("WROTE", path)
        for logical, row in inv["indices"].items():
            print(
                f"SUMMARY_INV\t{logical}\tdocs={row['docs']}\tmk_card={row['unique_message_key_card']}\t"
                f"book_ratio={row['coverage']['book_title']['ratio']}\t"
                f"title_ratio={row['coverage']['message_title']['ratio']}\t"
                f"only_book={row['coverage']['docs_book_without_title']}"
            )

    if args.mode in ("stages", "all"):
        st = stage_coverage(es, settings)
        path = write_json("collection_stages.json", st)
        print("WROTE", path)

    if args.mode in ("cross", "all"):
        cr = cross_dup(es, settings)
        path = write_json("collection_cross_dup.json", cr)
        print("WROTE", path)

    topics = []
    if args.mode == "topic":
        topics = [args.topic] if args.topic else []
        term_modes = [args.terms]
    elif args.mode == "all":
        topics = ["国度", "包罗万有的基督", "基督的身体"]
        term_modes = ["only", "with_synonyms"]
    else:
        topics = []
        term_modes = []

    for topic in topics:
        for tm in term_modes:
            s = topic_search(es, settings, topic, tm)
            safe = topic.replace("/", "_")
            path = write_json(f"collection_topic_{safe}_{tm}.json", s)
            print("WROTE", path)
            print_topic_summary(s)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
