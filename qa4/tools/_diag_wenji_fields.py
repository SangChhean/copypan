# -*- coding: utf-8 -*-
"""文集 clear_data 源字段摸底（只读；不改源目录）。

用法:
  python qa4/tools/_diag_wenji_fields.py --src cwwl
  python qa4/tools/_diag_wenji_fields.py --src cwwn
  python qa4/tools/_diag_wenji_fields.py --src both

输出:
  - 屏幕固定 SUMMARY 行
  - qa4/data/reports/wenji_{src}_*.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Optional

_TOOLS = Path(__file__).resolve().parent
_QA4 = _TOOLS.parent
_BACKEND = _QA4 / "backend"
REPORT_DIR = _QA4 / "data" / "reports"

DEFAULT_ROOT = Path(r"G:\PanAI用\Pansearch数据备份\pansearch\clear_data")

# 定稿六阶段（仅用于年份可判定覆盖率统计）
STAGE_BANDS = [
    ("倪柝声弟兄职事", None, None),  # 非 year 带
    ("李常受弟兄职事第一阶段（1932-1960）", 1932, 1960),
    ("李常受弟兄职事第二阶段（1961-1973）", 1961, 1973),
    ("李常受弟兄职事第三阶段（1974-1984）", 1974, 1984),
    ("李常受弟兄职事第四阶段（1985-1990）", 1985, 1990),
    ("高峰阶段（1991-1997）", 1991, 1997),
]


def _setup_env() -> None:
    os.environ.setdefault("QA4_ENV_FILE", str(_BACKEND / ".env"))


def _src_dir(root: Path, src: str) -> Path:
    return Path(root) / src


def _shard_files(src_dir: Path, src: str) -> list[Path]:
    files = list(src_dir.glob(f"{src}_*.json"))

    def _num(p: Path) -> int:
        m = re.search(rf"{re.escape(src)}_(\d+)\.json$", p.name)
        return int(m.group(1)) if m else 10**9

    return sorted(files, key=_num)


def _trunc(s: Any, n: int = 60) -> str:
    t = str(s or "").replace("\n", " ").replace("\r", " ")
    return t if len(t) <= n else t[:n] + "…"


def _message_id_from_record(rec: dict) -> Optional[str]:
    """一篇：优先 tags「查看整篇」；否则 id 去掉末段 -chunk。"""
    for t in rec.get("tags") or []:
        if isinstance(t, (list, tuple)) and len(t) >= 2 and t[0] == "查看整篇":
            return str(t[1])
    rid = str(rec.get("id") or "")
    if "#" not in rid:
        return None
    # cwwl_…#1-2 / cwwn_…#0-1 → message cwwl_…#1 / cwwn_…#0
    left, right = rid.split("#", 1)
    if "-" in right:
        msg_no = right.rsplit("-", 1)[0]
        return f"{left}#{msg_no}"
    return rid


def _book_id_from_record(rec: dict) -> Optional[str]:
    if rec.get("type") == "bookname":
        return str(rec.get("id") or "") or None
    for t in rec.get("tags") or []:
        if isinstance(t, (list, tuple)) and len(t) >= 2 and t[0] == "查看目录":
            return str(t[1])
    return None


def _years_from_text(*texts: str) -> list[int]:
    years: list[int] = []
    for t in texts:
        if not t:
            continue
        # 四位年；区间取首年
        for m in re.finditer(r"(19\d{2}|20\d{2})", t):
            y = int(m.group(1))
            if 1900 <= y <= 2100:
                years.append(y)
    return years


def _cwwl_es_message_key(src_msg: str) -> Optional[str]:
    """源篇 id cwwl_YYYY[-YYYY]-VOL-BOOK#MSG → ES message_key 常去掉 -BOOK。

    例: cwwl_1932-1949-3-1#1 → cwwl_1932-1949-3#1
        cwwl_1963-2-4#3 → cwwl_1963-2#3
    """
    m = re.match(r"^(cwwl_\d{4}(?:-\d{4})?-\d+)-\d+#(\d+)$", src_msg)
    if m:
        return f"{m.group(1)}#{m.group(2)}"
    # 已无 book 段
    m2 = re.match(r"^(cwwl_\d{4}(?:-\d{4})?-\d+)#(\d+)$", src_msg)
    if m2:
        return src_msg
    return None


def _cwwn_es_message_key(src_msg: str) -> Optional[str]:
    """源篇 id 与 ES 多为同形 cwwn_辑-BOOK#MSG。"""
    if re.match(r"^cwwn_\d+-\d+#\d+$", src_msg):
        return src_msg
    return None


def inventory_shards(src: str, root: Path) -> dict[str, Any]:
    src_dir = _src_dir(root, src)
    files = _shard_files(src_dir, src)
    t0 = time.perf_counter()
    ext_counter: Counter = Counter()
    total_bytes = 0
    for p in src_dir.rglob("*"):
        if p.is_file():
            total_bytes += p.stat().st_size
            ext_counter[p.suffix.lower() or "(noext)"] += 1

    # 全量扫字段
    field_present: Counter = Counter()
    field_nonempty: Counter = Counter()
    field_types: dict[str, Counter] = defaultdict(Counter)
    field_examples: dict[str, list] = defaultdict(list)
    type_counter: Counter = Counter()
    index_labels: Counter = Counter()
    tag0_counter: Counter = Counter()
    n_records = 0
    n_parse_errors = 0
    encodings_ok_utf8 = 0
    book_ids: set[str] = set()
    msg_ids: set[str] = set()
    msg_meta: dict[str, dict] = {}  # msg_id -> meta
    chunk_ids: set[str] = set()
    dup_chunk: Counter = Counter()
    empty_zh = 0
    empty_en = 0
    missing_en = 0  # en key missing vs empty
    type_typos: Counter = Counter()
    year_from_id: dict[str, Optional[int]] = {}
    book_title_by_msg: dict[str, str] = {}
    title_by_msg: dict[str, str] = {}
    blocks_per_msg: Counter = Counter()
    msg_types: dict[str, Counter] = defaultdict(Counter)

    for fp in files:
        try:
            text = fp.read_text(encoding="utf-8")
            encodings_ok_utf8 += 1
            data = json.loads(text)
        except Exception as e:
            n_parse_errors += 1
            print(f"SUMMARY_ERR\t{src}\t{fp.name}\t{type(e).__name__}")
            continue
        if not isinstance(data, list):
            n_parse_errors += 1
            print(f"SUMMARY_ERR\t{src}\t{fp.name}\tnot_list")
            continue
        for rec in data:
            if not isinstance(rec, dict):
                continue
            n_records += 1
            for k, v in rec.items():
                field_present[k] += 1
                nonempty = v is not None and v != "" and v != [] and v != {}
                if nonempty:
                    field_nonempty[k] += 1
                field_types[k][type(v).__name__] += 1
                if len(field_examples[k]) < 3 and nonempty:
                    if k in {"zh", "en", "text", "title"}:
                        field_examples[k].append(_trunc(v, 60))
                    else:
                        field_examples[k].append(v if not isinstance(v, str) else _trunc(v, 80))

            typ = str(rec.get("type") or "")
            type_counter[typ] += 1
            if typ in {"tilte", "titel", "tittle"}:
                type_typos[typ] += 1
            for lab in rec.get("index") or []:
                index_labels[str(lab)] += 1
            for t in rec.get("tags") or []:
                if isinstance(t, (list, tuple)) and t:
                    tag0_counter[str(t[0])] += 1

            zh = rec.get("zh")
            en = rec.get("en")
            if zh is None or str(zh).strip() == "":
                empty_zh += 1
            if "en" not in rec:
                missing_en += 1
            elif en is None or str(en).strip() == "":
                empty_en += 1

            rid = str(rec.get("id") or "")
            if rid:
                dup_chunk[rid] += 1
                if "#" in rid:
                    chunk_ids.add(rid)

            bid = _book_id_from_record(rec)
            if bid:
                book_ids.add(bid)
            mid = _message_id_from_record(rec)
            if mid:
                msg_ids.add(mid)
                blocks_per_msg[mid] += 1
                msg_types[mid][typ] += 1
                meta = msg_meta.setdefault(
                    mid,
                    {
                        "message_id": mid,
                        "book_id": None,
                        "book_title_zh": None,
                        "message_title_zh": None,
                        "message_title_en": None,
                        "years": [],
                        "has_title_block": False,
                        "has_en_any": False,
                        "types": Counter(),
                    },
                )
                meta["types"][typ] += 1
                if bid:
                    meta["book_id"] = bid
                if typ == "title":
                    meta["has_title_block"] = True
                    meta["message_title_zh"] = str(zh or "") or meta["message_title_zh"]
                    meta["message_title_en"] = str(en or "") or meta["message_title_en"]
                    title_by_msg[mid] = str(zh or "")
                if typ == "bookname":
                    meta["book_title_zh"] = str(zh or "") or meta["book_title_zh"]
                # title 字段常带「书名+篇题」
                full_title = str(rec.get("title") or "")
                if full_title and not meta.get("book_title_zh"):
                    # 启发式：逗号/， 前为书名
                    for sep in ("，", ","):
                        if sep in full_title:
                            meta["book_title_zh"] = full_title.split(sep, 1)[0]
                            break
                    else:
                        # 篇题粘在书名后时：用去掉末篇题
                        if typ == "title" and zh and full_title.endswith(str(zh)):
                            meta["book_title_zh"] = full_title[: -len(str(zh))].rstrip("，, ")
                        elif not meta.get("book_title_zh"):
                            meta["book_title_zh"] = full_title
                if en and str(en).strip():
                    meta["has_en_any"] = True
                ys = _years_from_text(mid, full_title, str(zh or ""), str(rec.get("source") or ""))
                if ys and not meta["years"]:
                    meta["years"] = sorted(set(ys))

    # 回填 book_title：从 bookname 记录
    # （上面循环已尽量填）

    # 阶段 / 年份覆盖
    stage_counts: Counter = Counter()
    no_year_books: Counter = Counter()
    yearable = 0
    for mid, meta in msg_meta.items():
        ys = meta.get("years") or []
        y0 = ys[0] if ys else None
        year_from_id[mid] = y0
        bt = meta.get("book_title_zh") or ""
        book_title_by_msg[mid] = bt
        if src == "cwwn":
            stage_counts["倪柝声弟兄职事"] += 1
            yearable += 1  # 作者库可判定，非 year
            continue
        if y0 is None:
            stage_counts["无法判定"] += 1
            no_year_books[bt or "(empty)"] += 1
            continue
        hit = False
        for name, a, b in STAGE_BANDS[1:]:
            if a is not None and b is not None and a <= y0 <= b:
                stage_counts[name] += 1
                yearable += 1
                hit = True
                break
        if not hit:
            stage_counts["无法判定"] += 1
            no_year_books[bt or "(empty)"] += 1

    dup_ids = {k: v for k, v in dup_chunk.items() if v > 1}
    elapsed = round(time.perf_counter() - t0, 3)

    # 估计一篇一文件体积：按记录字数粗算
    # 用 nonempty zh+en 总长 / 篇数
    sample_chars = 0
    sample_n = 0
    # 已扫完无法再扫；用 blocks_per_msg 中位 * 估
    bcounts = sorted(blocks_per_msg.values())
    med_blocks = bcounts[len(bcounts) // 2] if bcounts else 0

    fields_report = {}
    for k in sorted(field_present.keys()):
        fields_report[k] = {
            "present": field_present[k],
            "nonempty": field_nonempty[k],
            "coverage_nonempty": round(field_nonempty[k] / n_records, 4) if n_records else None,
            "value_types": dict(field_types[k]),
            "examples": field_examples[k],
        }

    out = {
        "src": src,
        "root": str(src_dir),
        "structure": {
            "subdir_depth": 0,
            "note": "扁平目录：仅 {src}_N.json，无子文件夹",
            "file_count": len(files),
            "files": [p.name for p in files],
            "extensions": dict(ext_counter),
            "total_bytes": total_bytes,
            "total_mb": round(total_bytes / (1024 * 1024), 2),
            "unit": "每个 json 是多本书/多篇的块数组分片，不是一篇一文件",
            "naming": f"{src}_<n>.json（n 连续整数；按数字序，非整数字符串序）",
            "encoding": "UTF-8（无 BOM）；探针 utf-8 成功读入 shards=" + str(encodings_ok_utf8),
        },
        "records": {
            "n_records": n_records,
            "n_parse_errors": n_parse_errors,
            "unique_ids": len(dup_chunk),
            "duplicate_ids_n": len(dup_ids),
            "duplicate_id_examples": list(dup_ids.items())[:5],
            "empty_zh": empty_zh,
            "empty_en": empty_en,
            "missing_en_key": missing_en,
            "type_counts": dict(type_counter),
            "type_typos": dict(type_typos),
            "index_label_counts": dict(index_labels),
            "tag0_counts": dict(tag0_counter),
        },
        "fields": fields_report,
        "units": {
            "book_ids_n": len(book_ids),
            "message_ids_n": len(msg_ids),
            "chunk_ids_with_hash_n": len(chunk_ids),
            "message_id_rule": "tags「查看整篇」第二项；否则 id 去掉 #<msg>-<chunk> 的 chunk 段",
            "book_id_rule": "type=bookname 的 id，或 tags「查看目录」",
            "blocks_per_message_median": med_blocks,
            "blocks_per_message_max": max(bcounts) if bcounts else 0,
            "blocks_per_message_min": min(bcounts) if bcounts else 0,
            "sample_message_ids": sorted(msg_ids)[:8],
            "sample_book_ids": sorted(book_ids)[:8],
        },
        "year_stage": {
            "messages_total": len(msg_ids),
            "yearable_or_nee": yearable,
            "stage_counts": dict(stage_counts),
            "no_year_or_out_of_band_n": stage_counts.get("无法判定", 0),
            "no_year_book_title_top30": no_year_books.most_common(30),
            "year_source": "从 id/title/zh/source 抽四位年（取首次出现）；cwwn 整库计倪职事",
        },
        "size_estimate": {
            "source_total_mb": round(total_bytes / (1024 * 1024), 2),
            "note": "若拆成一篇一文件，元数据+中英块约与源同量级；另加每文件 JSON 结构开销与篇目表。粗估 ≈ 源体积 ×1.05–1.2 + 篇目表小文件。",
            "estimated_json_set_mb_low": round(total_bytes / (1024 * 1024) * 1.05, 1),
            "estimated_json_set_mb_high": round(total_bytes / (1024 * 1024) * 1.25, 1),
            "messages_n": len(msg_ids),
        },
        "elapsed_s": elapsed,
        "msg_meta_sample": [
            {
                "message_id": mid,
                "book_title_zh": (msg_meta[mid].get("book_title_zh") or "")[:80],
                "message_title_zh": (msg_meta[mid].get("message_title_zh") or "")[:60],
                "years": msg_meta[mid].get("years"),
                "has_en_any": msg_meta[mid].get("has_en_any"),
                "n_blocks": blocks_per_msg[mid],
                "types": dict(msg_meta[mid]["types"]),
            }
            for mid in sorted(msg_ids)[:12]
        ],
    }
    # 供对齐用的轻量清单
    catalog = {
        "src": src,
        "message_ids": sorted(msg_ids),
        "book_ids": sorted(book_ids),
        "message_to_book_title": {m: book_title_by_msg.get(m, "") for m in sorted(msg_ids)},
        "message_to_title": {m: title_by_msg.get(m, "") for m in sorted(msg_ids)},
        "message_to_year0": {m: year_from_id.get(m) for m in sorted(msg_ids)},
    }
    return out, catalog


def es_message_keys(logical: str) -> set[str]:
    if str(_BACKEND) not in sys.path:
        sys.path.insert(0, str(_BACKEND))
    _setup_env()
    from config import get_settings, reset_settings_cache
    from core.es_client import EsClient
    from elasticsearch import Elasticsearch

    reset_settings_cache()
    s = get_settings(require_runtime=False)
    es = EsClient(s.es_url, s.es_user, s.es_secret, verify=s.es_verify, index_map=s.index_map)
    kwargs: dict[str, Any] = {"hosts": [s.es_url], "verify_certs": s.es_verify, "request_timeout": 120}
    if s.es_user or s.es_secret:
        kwargs["basic_auth"] = (s.es_user or "", s.es_secret or "")
    es._client = Elasticsearch(**kwargs)
    phys = ((s.index_map.get("indices") or {}).get(logical) or {}).get("index") or f"qa4_{logical}"
    # composite agg for all message_keys
    keys: set[str] = set()
    after = None
    while True:
        comp: dict[str, Any] = {
            "size": 1000,
            "sources": [{"mk": {"terms": {"field": "message_key"}}}],
        }
        if after:
            comp["after"] = after
        body = {"size": 0, "aggs": {"m": {"composite": comp}}}
        r = es.search(index=phys, body=body)
        buckets = (((r.get("aggregations") or {}).get("m") or {}).get("buckets")) or []
        if not buckets:
            break
        for b in buckets:
            k = (b.get("key") or {}).get("mk")
            if k:
                keys.add(str(k))
        after = ((r.get("aggregations") or {}).get("m") or {}).get("after_key")
        if not after:
            break
    return keys


def align(src: str, catalog: dict, es_keys: set[str]) -> dict[str, Any]:
    src_msgs = set(catalog["message_ids"])
    mapped: dict[str, str] = {}
    unmapped_src: list[str] = []
    for mid in sorted(src_msgs):
        if src == "cwwl":
            ek = _cwwl_es_message_key(mid)
        else:
            ek = _cwwn_es_message_key(mid)
        if ek and ek in es_keys:
            mapped[mid] = ek
        elif mid in es_keys:
            mapped[mid] = mid
        else:
            unmapped_src.append(mid)

    es_hit = set(mapped.values())
    es_only = sorted(es_keys - es_hit)
    # 原因粗分
    reasons: Counter = Counter()
    reason_examples: dict[str, list] = defaultdict(list)
    for mid in unmapped_src[:5000]:
        if src == "cwwl":
            ek = _cwwl_es_message_key(mid)
            if ek is None:
                reasons["src_id_pattern_unexpected"] += 1
                reason_examples["src_id_pattern_unexpected"].append(mid)
            elif ek not in es_keys:
                # 可能 ES 把多书压成同一 key 而本书缺；或缺篇
                reasons["mapped_key_absent_in_es"] += 1
                reason_examples["mapped_key_absent_in_es"].append(f"{mid}->{ek}")
            else:
                reasons["other"] += 1
        else:
            if mid not in es_keys:
                reasons["src_msg_absent_in_es"] += 1
                reason_examples["src_msg_absent_in_es"].append(mid)
    # ES only reasons
    for ek in es_only[:200]:
        reasons["es_only"] += 1
        if len(reason_examples["es_only"]) < 5:
            reason_examples["es_only"].append(ek)

    # many-src-to-one-es
    inv: dict[str, list[str]] = defaultdict(list)
    for sm, ek in mapped.items():
        inv[ek].append(sm)
    multi = {k: v for k, v in inv.items() if len(v) > 1}

    return {
        "src": src,
        "src_messages_n": len(src_msgs),
        "es_messages_n": len(es_keys),
        "matched_src_n": len(mapped),
        "matched_es_keys_n": len(es_hit),
        "src_only_n": len(unmapped_src),
        "es_only_n": len(es_only),
        "src_only_examples5": unmapped_src[:5],
        "es_only_examples5": es_only[:5],
        "multi_src_to_one_es_n": len(multi),
        "multi_src_to_one_es_examples5": dict(list(multi.items())[:5]),
        "reason_counts": dict(reasons),
        "reason_examples": {k: v[:5] for k, v in reason_examples.items()},
        "mapping_rule": (
            "cwwl: 去掉 # 前最后一个 -BOOK 段得 ES message_key；"
            "cwwn: 源篇 id 与 ES message_key 同形"
        ),
        "note": "不查 outline；对齐对象为 text_cwwl / text_cwwn 的 message_key",
    }


def write_json(name: str, obj: Any) -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORT_DIR / name
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    return path


def print_summary(inv: dict, align_row: Optional[dict]) -> None:
    src = inv["src"]
    u = inv["units"]
    r = inv["records"]
    st = inv["structure"]
    ys = inv["year_stage"]
    print(
        "SUMMARY\tsrc={src}\tfiles={files}\tbytes_mb={mb}\trecords={rec}\t"
        "books={books}\tmessages={msgs}\ttypes={ntypes}\tdup_ids={dup}\t"
        "empty_zh={ezh}\tempty_en={een}\telapsed_s={el}".format(
            src=src,
            files=st["file_count"],
            mb=st["total_mb"],
            rec=r["n_records"],
            books=u["book_ids_n"],
            msgs=u["message_ids_n"],
            ntypes=len(r["type_counts"]),
            dup=r["duplicate_ids_n"],
            ezh=r["empty_zh"],
            een=r["empty_en"],
            el=inv["elapsed_s"],
        )
    )
    print(
        "SUMMARY_STAGE\tsrc={src}\tyearable_or_nee={y}\tunk={u}\ttop_unk_book={b}".format(
            src=src,
            y=ys["yearable_or_nee"],
            u=ys["no_year_or_out_of_band_n"],
            b=(ys["no_year_book_title_top30"][0][0] if ys["no_year_book_title_top30"] else ""),
        )
    )
    if align_row:
        print(
            "SUMMARY_ALIGN\tsrc={src}\tsrc_n={sn}\tes_n={en}\tmatched_src={m}\t"
            "src_only={so}\tes_only={eo}\tmulti={mu}".format(
                src=src,
                sn=align_row["src_messages_n"],
                en=align_row["es_messages_n"],
                m=align_row["matched_src_n"],
                so=align_row["src_only_n"],
                eo=align_row["es_only_n"],
                mu=align_row["multi_src_to_one_es_n"],
            )
        )
    # type histogram line
    tc = ",".join(f"{k}:{v}" for k, v in sorted(r["type_counts"].items(), key=lambda x: -x[1])[:12])
    print(f"SUMMARY_TYPES\t{src}\t{tc}")


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--src", choices=["cwwl", "cwwn", "both"], default="both")
    p.add_argument("--root", default=str(DEFAULT_ROOT))
    p.add_argument("--skip-es", action="store_true")
    args = p.parse_args(argv)

    sources = ["cwwl", "cwwn"] if args.src == "both" else [args.src]
    root = Path(args.root)

    for src in sources:
        inv, catalog = inventory_shards(src, root)
        write_json(f"wenji_{src}_inventory.json", inv)
        write_json(f"wenji_{src}_catalog.json", catalog)
        align_row = None
        if not args.skip_es:
            logical = "text_cwwl" if src == "cwwl" else "text_cwwn"
            try:
                keys = es_message_keys(logical)
                align_row = align(src, catalog, keys)
                write_json(f"wenji_{src}_align.json", align_row)
            except Exception as e:
                align_row = {"error": type(e).__name__, "message": str(e)[:200]}
                write_json(f"wenji_{src}_align.json", align_row)
                print(f"SUMMARY_ERR\t{src}\talign\t{type(e).__name__}")
        print("WROTE", REPORT_DIR / f"wenji_{src}_inventory.json")
        print_summary(inv, align_row if isinstance(align_row, dict) and "src" in align_row else None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
