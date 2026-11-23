# -*- coding: utf-8 -*-
"""只读列出 2010 ftta-s / 2018 is / 2009 ftta-f 两边详情（不下结论）。"""
from __future__ import annotations

import csv
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Optional

_REPO = Path(__file__).resolve().parents[2]
_QA4 = _REPO / "qa4"
_BACKEND = _QA4 / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

OUT_MD = _QA4 / "data" / "reports" / "reading_conflict_2010ftta_2018is.md"
OUT_CSV = _QA4 / "data" / "reports" / "reading_conflict_2010ftta_2018is.csv"


def _load_env(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def soft(t: str) -> str:
    s = str(t or "").strip()
    s = re.sub(r"^第[0-9一二三四五六七八九十百零〇两]+篇", "", s)
    s = s.replace(" ", "").replace("\u3000", "")
    for a, b in (
        ("─", "—"),
        ("–", "—"),
        ("－", "—"),
        ("-", "—"),
        ("藉", "借"),
        ("惟", "唯"),
    ):
        s = s.replace(a, b)
    s = re.sub(r"[—\-·・\.。，、；：:（）\(\)【】\[\]]", "", s)
    return s.replace("的", "")


def folder_num(mk: str) -> Optional[int]:
    m = re.search(r"/(\d{1,2})/msg", mk or "")
    return int(m.group(1)) if m else None


def titles_match(a: str, b: str) -> bool:
    sa, sb = soft(a), soft(b)
    if not sa or not sb:
        return False
    if sa == sb:
        return True
    short, long = (sa, sb) if len(sa) <= len(sb) else (sb, sa)
    if len(short) >= 8 and short in long and (len(short) / max(1, len(long))) >= 0.72:
        return True
    return False


def esc(s: str) -> str:
    return str(s or "").replace("|", "\\|")


def load_main(year: int, code: str) -> list[dict[str, Any]]:
    root = _QA4 / "data" / "reading_json" / "feasts"
    rows: list[dict[str, Any]] = []

    def _num(p: Path) -> int:
        m = re.search(r"_(\d+)\.json$", p.name)
        return int(m.group(1)) if m else 0

    for p in sorted(root.glob(f"feasts_{year}-{code}_*.json"), key=_num):
        d = json.loads(p.read_text(encoding="utf-8"))
        title_zh = title_en = ""
        for b in d.get("blocks") or []:
            if isinstance(b, dict) and b.get("type") == "title":
                title_zh = str(b.get("zh") or "")
                title_en = str(b.get("en") or "")
                break
        rows.append(
            {
                "id": d.get("id") or p.stem,
                "year": int(d.get("year") or year),
                "conference_code": str(d.get("conference_code") or code),
                "conference_name": str(d.get("conference_name") or ""),
                "message_number": int(d.get("message_number") or 0),
                "title_zh": title_zh,
                "title_en": title_en,
                "n_blocks": len(d.get("blocks") or []),
                "sn": soft(title_zh),
                "path": f"qa4/data/reading_json/feasts/{p.name}",
            }
        )
    return rows


def load_outline(es, book_title: str) -> list[dict[str, Any]]:
    body = {
        "size": 2000,
        "query": {"term": {"book_title": book_title}},
        "_source": [
            "message_key",
            "message_number",
            "message_title",
            "book_title",
            "year",
            "month",
            "chunk_index",
        ],
        "sort": [{"message_number": "asc"}, {"chunk_index": "asc"}],
    }
    resp = es.search(index="qa4_outline_feasts", body=body)
    hits = [h["_source"] for h in resp["hits"]["hits"]]
    by_f: dict[int, list] = defaultdict(list)
    for h in hits:
        fn = folder_num(h.get("message_key"))
        if fn is None:
            fn = int(h.get("message_number") or 0)
        by_f[fn].append(h)
    rows = []
    for fn in sorted(by_f):
        group = sorted(by_f[fn], key=lambda x: int(x.get("chunk_index") or 0))
        title = ""
        for x in group:
            t = str(x.get("message_title") or "").strip()
            if t:
                title = t
                break
        mns = sorted(
            {int(x.get("message_number") or 0) for x in group if int(x.get("message_number") or 0) > 0}
        )
        keys = sorted({str(x.get("message_key") or "") for x in group})
        key0 = keys[0] if keys else ""
        rows.append(
            {
                "book_title": book_title,
                "folder": fn,
                "message_number_field": ";".join(str(x) for x in mns) if mns else "",
                "title_zh": title,
                "sn": soft(title),
                "message_key": key0,
                "n_chunks": len(group),
                "year": int(group[0].get("year") or 0),
                "month": int(group[0].get("month") or 0),
                "path_or_key": key0,
            }
        )
    return rows


def load_all_main() -> list[dict[str, Any]]:
    root = _QA4 / "data" / "reading_json" / "feasts"
    rows = []
    for p in sorted(root.glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        title_zh = title_en = ""
        for b in d.get("blocks") or []:
            if isinstance(b, dict) and b.get("type") == "title":
                title_zh = str(b.get("zh") or "")
                title_en = str(b.get("en") or "")
                break
        rows.append(
            {
                "id": d.get("id") or p.stem,
                "year": int(d.get("year") or 0),
                "conference_code": str(d.get("conference_code") or ""),
                "conference_name": str(d.get("conference_name") or ""),
                "message_number": int(d.get("message_number") or 0),
                "title_zh": title_zh,
                "title_en": title_en,
                "sn": soft(title_zh),
                "n_blocks": len(d.get("blocks") or []),
            }
        )
    return rows


def other_main_hits(
    all_main: list[dict], title: str, exclude_year: int, exclude_code: str
) -> list[dict]:
    hits = []
    for m in all_main:
        if m["year"] == exclude_year and m["conference_code"] == exclude_code:
            continue
        if titles_match(title, m["title_zh"]):
            hits.append(m)
    return hits


def main() -> int:
    _load_env(_BACKEND / ".env")
    from config.settings import get_settings, reset_settings_cache
    from elasticsearch import Elasticsearch

    reset_settings_cache()
    s = get_settings(require_runtime=False)
    kwargs: dict[str, Any] = {"hosts": [s.es_url], "verify_certs": bool(s.es_verify)}
    if s.es_user:
        kwargs["basic_auth"] = (s.es_user, s.es_secret)
    es = Elasticsearch(**kwargs)

    all_main = load_all_main()
    sections = [
        {
            "key": "A",
            "heading": "A. 2010年春季全时间训练",
            "main_year": 2010,
            "main_code": "ftta-s",
            "outline_book_title": "2010年安那翰春季全时间训练",
            "note_main": "主站：安那翰全时间训练 ftta-s 2010",
            "note_outline": "qa4_outline_feasts：book_title=2010年安那翰春季全时间训练",
        },
        {
            "key": "B",
            "heading": "B. 2018年春季长老训练",
            "main_year": 2018,
            "main_code": "is",
            "outline_book_title": "2018年春季长老训练",
            "note_main": "主站：is 2018",
            "note_outline": "qa4_outline_feasts：book_title=2018年春季长老训练",
        },
        {
            "key": "C",
            "heading": "C. 2009年秋季全时间训练（与 A 旧数据第1篇同题）",
            "main_year": 2009,
            "main_code": "ftta-f",
            "outline_book_title": "2009年安那翰秋季全时间训练",
            "note_main": "主站：ftta-f 2009（含与 A 旧#1 同题之篇）",
            "note_outline": "qa4_outline_feasts：book_title=2009年安那翰秋季全时间训练",
        },
    ]

    outline_cache = {
        sec["outline_book_title"]: load_outline(es, sec["outline_book_title"]) for sec in sections
    }
    outline_A = outline_cache["2010年安那翰春季全时间训练"]
    a1 = next(r for r in outline_A if r["folder"] == 1)
    a1_main_hits = [m for m in all_main if titles_match(a1["title_zh"], m["title_zh"])]

    csv_rows: list[dict[str, Any]] = []
    md: list[str] = []
    md.append("# reading_json vs qa4_outline_feasts 两边详情（供官网核对）")
    md.append("")
    md.append(
        "> 只列数据，不下结论。主站=`qa4/data/reading_json`；旧数据=`qa4_outline_feasts`（message_key 路径）。"
    )
    md.append("")
    md.append(
        "篇题匹配规则（仅用于对照标注）：去掉「第N篇」前缀与标点后比较；"
        "短串长度≥8 且为长串子串且长度比≥0.72 亦视为同题。"
    )
    md.append("")

    counts_summary = []

    for sec in sections:
        main_rows = load_main(sec["main_year"], sec["main_code"])
        outline_rows = outline_cache[sec["outline_book_title"]]
        main_name = main_rows[0]["conference_name"] if main_rows else ""
        outline_name = outline_rows[0]["book_title"] if outline_rows else sec["outline_book_title"]
        outline_year = outline_rows[0]["year"] if outline_rows else sec["main_year"]
        outline_month = outline_rows[0]["month"] if outline_rows else ""
        counts_summary.append(
            {
                "key": sec["key"],
                "heading": sec["heading"],
                "main_n": len(main_rows),
                "outline_n": len(outline_rows),
                "main_name": main_name,
                "outline_name": outline_name,
            }
        )

        used_main: set[int] = set()
        used_out: set[int] = set()
        both: list[tuple[dict, dict]] = []
        for oi, o in enumerate(outline_rows):
            for mi, m in enumerate(main_rows):
                if mi in used_main:
                    continue
                if titles_match(o["title_zh"], m["title_zh"]):
                    both.append((m, o))
                    used_main.add(mi)
                    used_out.add(oi)
                    break
        only_main = [m for mi, m in enumerate(main_rows) if mi not in used_main]
        only_out = [o for oi, o in enumerate(outline_rows) if oi not in used_out]

        md.append(f"## {sec['heading']}")
        md.append("")
        md.append("### 场次元数据")
        md.append("")
        md.append("| 侧 | 场名写法 | 年份 | 场次码 | 总篇数 |")
        md.append("|---|---|---:|---|---:|")
        md.append(
            f"| 主站 reading_json | {main_name} | {sec['main_year']} | {sec['main_code']} | {len(main_rows)} |"
        )
        md.append(
            f"| 旧数据 outline_feasts | {outline_name} | {outline_year} | month={outline_month}（ES） | {len(outline_rows)} |"
        )
        md.append("")
        md.append(f"- 主站说明：{sec['note_main']}")
        md.append(f"- 旧数据说明：{sec['note_outline']}")
        md.append("")

        md.append("### 1. 主站一侧")
        md.append("")
        md.append("| id | 篇号 | 篇题（中文） | 篇题（英文） | 块数 |")
        md.append("|---|---:|---|---|---:|")
        for m in main_rows:
            md.append(
                f"| `{m['id']}` | {m['message_number']} | {esc(m['title_zh'])} | "
                f"{esc(m['title_en']) or '—'} | {m['n_blocks']} |"
            )
            csv_rows.append(
                {
                    "section": sec["key"],
                    "table": "main",
                    "match_tag": "",
                    "id": m["id"],
                    "year": m["year"],
                    "conference_code": m["conference_code"],
                    "conference_name": m["conference_name"],
                    "message_number": m["message_number"],
                    "folder": "",
                    "message_number_field": "",
                    "title_zh": m["title_zh"],
                    "title_en": m["title_en"],
                    "n_blocks_or_chunks": m["n_blocks"],
                    "path_or_message_key": m["path"],
                    "other_side_id": "",
                    "other_side_msg": "",
                    "other_side_title": "",
                }
            )
        md.append("")

        md.append("### 2. 旧数据一侧（qa4_outline_feasts）")
        md.append("")
        md.append(
            "| 路径篇号(folder) | 旧 message_number | 篇题 | message_key（路径/文件名） | chunk 数 |"
        )
        md.append("|---:|---|---|---|---:|")
        for o in outline_rows:
            md.append(
                f"| {o['folder']} | {o['message_number_field']} | {esc(o['title_zh'])} | "
                f"`{esc(o['path_or_key'])}` | {o['n_chunks']} |"
            )
            csv_rows.append(
                {
                    "section": sec["key"],
                    "table": "outline",
                    "match_tag": "",
                    "id": "",
                    "year": o["year"],
                    "conference_code": "",
                    "conference_name": o["book_title"],
                    "message_number": o["folder"],
                    "folder": o["folder"],
                    "message_number_field": o["message_number_field"],
                    "title_zh": o["title_zh"],
                    "title_en": "",
                    "n_blocks_or_chunks": o["n_chunks"],
                    "path_or_message_key": o["path_or_key"],
                    "other_side_id": "",
                    "other_side_msg": "",
                    "other_side_title": "",
                }
            )
        md.append("")

        md.append("### 3. 对照（按篇题）")
        md.append("")
        md.append("| 标注 | 主站 id / 篇号 / 篇题 | 旧数据 folder / message_number / 篇题 | 另场同题（若有） |")
        md.append("|---|---|---|---|")

        n_both = n_only_m = n_only_o = n_other = 0

        for m, o in both:
            tag = "两边都有"
            n_both += 1
            md.append(
                f"| {tag} | `{m['id']}` / #{m['message_number']} / {esc(m['title_zh'])} | "
                f"folder={o['folder']} / field={o['message_number_field']} / {esc(o['title_zh'])} | — |"
            )
            csv_rows.append(
                {
                    "section": sec["key"],
                    "table": "compare",
                    "match_tag": tag,
                    "id": m["id"],
                    "year": m["year"],
                    "conference_code": m["conference_code"],
                    "conference_name": m["conference_name"],
                    "message_number": m["message_number"],
                    "folder": o["folder"],
                    "message_number_field": o["message_number_field"],
                    "title_zh": m["title_zh"],
                    "title_en": m["title_en"],
                    "n_blocks_or_chunks": m["n_blocks"],
                    "path_or_message_key": m["path"],
                    "other_side_id": "",
                    "other_side_msg": o["folder"],
                    "other_side_title": o["title_zh"],
                }
            )

        for m in only_main:
            others = other_main_hits(all_main, m["title_zh"], sec["main_year"], sec["main_code"])
            if others:
                tag = "同题但出现在另一场"
                n_other += 1
                other_note = "; ".join(
                    f"`{x['id']}` #{x['message_number']} {x['conference_name']}" for x in others[:5]
                )
            else:
                tag = "只主站有"
                n_only_m += 1
                other_note = "—"
            md.append(
                f"| {tag} | `{m['id']}` / #{m['message_number']} / {esc(m['title_zh'])} | — | {other_note} |"
            )
            csv_rows.append(
                {
                    "section": sec["key"],
                    "table": "compare",
                    "match_tag": tag,
                    "id": m["id"],
                    "year": m["year"],
                    "conference_code": m["conference_code"],
                    "conference_name": m["conference_name"],
                    "message_number": m["message_number"],
                    "folder": "",
                    "message_number_field": "",
                    "title_zh": m["title_zh"],
                    "title_en": m["title_en"],
                    "n_blocks_or_chunks": m["n_blocks"],
                    "path_or_message_key": m["path"],
                    "other_side_id": others[0]["id"] if others else "",
                    "other_side_msg": others[0]["message_number"] if others else "",
                    "other_side_title": others[0]["title_zh"] if others else "",
                }
            )

        for o in only_out:
            others = other_main_hits(all_main, o["title_zh"], sec["main_year"], sec["main_code"])
            if others:
                tag = "同题但出现在另一场"
                n_other += 1
                other_note = "; ".join(
                    f"`{x['id']}` #{x['message_number']} {x['conference_name']}" for x in others[:5]
                )
            else:
                tag = "只旧数据有"
                n_only_o += 1
                other_note = "—"
            md.append(
                f"| {tag} | — | folder={o['folder']} / field={o['message_number_field']} / "
                f"{esc(o['title_zh'])} | {other_note} |"
            )
            csv_rows.append(
                {
                    "section": sec["key"],
                    "table": "compare",
                    "match_tag": tag,
                    "id": others[0]["id"] if others else "",
                    "year": o["year"],
                    "conference_code": others[0]["conference_code"] if others else "",
                    "conference_name": o["book_title"],
                    "message_number": others[0]["message_number"] if others else "",
                    "folder": o["folder"],
                    "message_number_field": o["message_number_field"],
                    "title_zh": o["title_zh"],
                    "title_en": "",
                    "n_blocks_or_chunks": o["n_chunks"],
                    "path_or_message_key": o["path_or_key"],
                    "other_side_id": others[0]["id"] if others else "",
                    "other_side_msg": others[0]["message_number"] if others else "",
                    "other_side_title": others[0]["title_zh"] if others else "",
                }
            )

        md.append("")
        md.append(
            f"对照计数：两边都有={n_both}；只主站有={n_only_m}；只旧数据有={n_only_o}；"
            f"同题但出现在另一场={n_other}。"
        )
        md.append("")

    md.append("## 5. A 旧数据第 1 篇在主站的出现位置")
    md.append("")
    md.append(f"- 旧数据场名：`{a1['book_title']}`")
    md.append(f"- 路径篇号(folder)：`{a1['folder']}`")
    md.append(f"- 旧 message_number：`{a1['message_number_field']}`")
    md.append(f"- 篇题：{a1['title_zh']}")
    md.append(f"- message_key：`{a1['path_or_key']}`")
    md.append("")
    md.append("| 主站 id | 年份 | 场次码 | 场名 | 篇号 | 篇题（中文） | 篇题（英文） |")
    md.append("|---|---:|---|---|---:|---|---|")
    if a1_main_hits:
        for h in a1_main_hits:
            md.append(
                f"| `{h['id']}` | {h['year']} | {h['conference_code']} | {h['conference_name']} | "
                f"{h['message_number']} | {esc(h['title_zh'])} | {esc(h['title_en']) or '—'} |"
            )
            csv_rows.append(
                {
                    "section": "A1_on_main",
                    "table": "a1_location",
                    "match_tag": "同题但出现在另一场",
                    "id": h["id"],
                    "year": h["year"],
                    "conference_code": h["conference_code"],
                    "conference_name": h["conference_name"],
                    "message_number": h["message_number"],
                    "folder": a1["folder"],
                    "message_number_field": a1["message_number_field"],
                    "title_zh": h["title_zh"],
                    "title_en": h["title_en"],
                    "n_blocks_or_chunks": h["n_blocks"],
                    "path_or_message_key": a1["path_or_key"],
                    "other_side_id": "",
                    "other_side_msg": a1["folder"],
                    "other_side_title": a1["title_zh"],
                }
            )
    else:
        md.append("| — | — | — | — | — | （主站未匹配到同题） | — |")
    md.append("")

    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text("\n".join(md) + "\n", encoding="utf-8")
    fields = [
        "section",
        "table",
        "match_tag",
        "id",
        "year",
        "conference_code",
        "conference_name",
        "message_number",
        "folder",
        "message_number_field",
        "title_zh",
        "title_en",
        "n_blocks_or_chunks",
        "path_or_message_key",
        "other_side_id",
        "other_side_msg",
        "other_side_title",
    ]
    with OUT_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in csv_rows:
            w.writerow(r)

    print("WROTE", OUT_MD)
    print("WROTE", OUT_CSV)
    for c in counts_summary:
        print(f"{c['key']}: main={c['main_n']} outline={c['outline_n']} | {c['heading']}")
    print("A1:", a1["title_zh"], "->", [(h["id"], h["message_number"]) for h in a1_main_hits])
    print("TOC:")
    for line in md:
        if line.startswith("## "):
            print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
