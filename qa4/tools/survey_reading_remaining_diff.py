# -*- coding: utf-8 -*-
"""Read-only: outline_feasts vs reading_json(+supplement) remaining diff report."""
from __future__ import annotations

import csv
import json
import os
import re
import sys
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_QA4 = _REPO / "qa4"
_BACKEND = _QA4 / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

REPORTS = _QA4 / "data" / "reports"
MD_OUT = REPORTS / "reading_remaining_diff.md"
CSV_OUT = REPORTS / "reading_remaining_diff.csv"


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


def soft_norm(t: str) -> str:
    t = str(t or "").strip()
    # strip repeated 第N篇 / 第N篇的补充 / 信息 prefixes
    for _ in range(3):
        n2 = re.sub(r"^第[0-9一二三四五六七八九十百零〇两]+篇的?补充", "", t)
        n2 = re.sub(r"^第[0-9一二三四五六七八九十百零〇两]+篇", "", n2)
        n2 = re.sub(r"^信息", "", n2)
        n2 = n2.lstrip("　 \t")
        if n2 == t:
            break
        t = n2
    # parenthetical 信息的补充 suffix
    t = re.sub(r"[（(]信息的补充[）)]", "", t)
    # glued verse refs: 约3：24那时... / 约3:24
    t = re.split(r"约\s*\d+\s*[：:]", t, maxsplit=1)[0]
    t = t.replace(" ", "").replace("\u3000", "")
    for a, b in (
        ("─", "—"),
        ("–", "—"),
        ("－", "—"),
        ("-", "—"),
        ("藉", "借"),
        (";", "；"),
        ("惟", "唯"),
        ("豫", "预"),
        ("顶表", "预表"),
        ("延席", "筵席"),
        ("生机地", "生机的"),
        ("作王的基督", "基督作王"),  # 赞美作王的基督 ↔ 赞美基督作王
    ):
        t = t.replace(a, b)
    # treat lone 一 between CJK as dash (外表一稗子)
    t = re.sub(r"(?<=[\u4e00-\u9fff])一(?=[\u4e00-\u9fff])", "—", t)
    t2 = re.sub(r"[—\-·・\.。，、；：:（）\(\)【】\[\]《》'\"“”‘’]", "", t)
    t2 = t2.replace("的", "")
    return t2


def _contain_ok(a: str, b: str) -> bool:
    """a in b or b in a, but reject short-title traps like sn='神'."""
    if not a or not b:
        return False
    if a == b:
        return True
    short, long = (a, b) if len(a) <= len(b) else (b, a)
    if len(short) < 8:
        return False
    if short not in long:
        return False
    return (len(short) / len(long)) >= 0.72


def folder_num(mk: str):
    m = re.search(r"/(\d{1,2})/msg", mk)
    return int(m.group(1)) if m else None


def codes_for(o, month_to_codes):
    codes = list(month_to_codes.get(str(int(o["month"])).zfill(2)) or [])
    if o["year"] == 1998 and o["month"] in (8, 9):
        codes += list(month_to_codes.get(str(9 if o["month"] == 8 else 8).zfill(2)) or [])
    if "全时间" in o["book_title"]:
        for c in ("ftta-s", "ftta-f", "ftta"):
            if c not in codes:
                codes.append(c)
    seen = set()
    out = []
    for c in codes:
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


def load_feasts(root: Path, src: str):
    rows = []
    feasts = Path(root) / "feasts"
    if not feasts.is_dir():
        return rows
    for p in sorted(feasts.glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        title = ""
        for b in d.get("blocks") or []:
            if isinstance(b, dict) and b.get("type") == "title":
                title = str(b.get("zh") or "")
                break
        if not title and d.get("blocks") and isinstance(d["blocks"][0], dict):
            title = str(d["blocks"][0].get("zh") or "")
        rows.append(
            {
                "id": d.get("id") or p.stem,
                "year": int(d.get("year") or 0),
                "conference_code": str(d.get("conference_code") or ""),
                "conference_name": str(d.get("conference_name") or ""),
                "message_number": int(d.get("message_number") or 0),
                "title": title,
                "sn": soft_norm(title),
                "source": src,
            }
        )
    return rows


def fetch_outline(es, index: str):
    outline = []
    after = None
    while True:
        body = {
            "size": 0,
            "aggs": {
                "mk": {
                    "composite": {
                        "size": 500,
                        "sources": [{"mk": {"terms": {"field": "message_key"}}}],
                    },
                    "aggs": {
                        "top": {
                            "top_hits": {
                                "size": 1,
                                "_source": [
                                    "book_title",
                                    "message_number",
                                    "message_title",
                                    "year",
                                    "month",
                                ],
                            }
                        },
                        "nchunks": {"value_count": {"field": "chunk_index"}},
                    },
                }
            },
        }
        if after:
            body["aggs"]["mk"]["composite"]["after"] = after
        resp = es.search(index=index, body=body)
        buckets = resp["aggregations"]["mk"]["buckets"]
        if not buckets:
            break
        for b in buckets:
            src = b["top"]["hits"]["hits"][0]["_source"]
            mk = b["key"]["mk"]
            title = src.get("message_title") or ""
            outline.append(
                {
                    "message_key": mk,
                    "book_title": src.get("book_title") or "",
                    "message_number": int(src.get("message_number") or 0),
                    "folder_num": folder_num(mk),
                    "message_title": title,
                    "year": int(src.get("year") or 0),
                    "month": int(src.get("month") or 0),
                    "nchunks": int(b["nchunks"]["value"]),
                    "sn": soft_norm(title),
                }
            )
        after = resp["aggregations"]["mk"].get("after_key")
        if not after:
            break
    return outline


def fuzzy_find(o, all_rj, codes, threshold=0.90):
    codes_set = set(codes)
    pref = [
        r
        for r in all_rj
        if r["year"] == o["year"] and r["sn"] and r["conference_code"] in codes_set
    ]
    pool = pref or [r for r in all_rj if r["year"] == o["year"] and r["sn"]]
    same_num = [
        r
        for r in pref
        if r["message_number"] == o["message_number"]
        or (o["folder_num"] and r["message_number"] == o["folder_num"])
    ]
    search = same_num + [r for r in pool if r not in same_num]
    best = None
    best_r = 0.0
    for r in search:
        ratio = SequenceMatcher(None, o["sn"], r["sn"]).ratio()
        if ratio > best_r:
            best_r = ratio
            best = r
            if ratio >= 0.97:
                break
    if best and best_r >= threshold:
        return best, best_r
    return None, best_r


def main():
    _load_env(_BACKEND / ".env")
    from config.settings import get_settings, reset_settings_cache
    from elasticsearch import Elasticsearch
    from retrieval.reading_json import load_feast_code_map

    reset_settings_cache()
    s = get_settings(require_runtime=False)
    code_map = load_feast_code_map()
    month_to_codes = code_map.get("month_to_codes") or {}
    labels = code_map.get("labels") or {}

    kwargs = {"hosts": [s.es_url], "verify_certs": bool(s.es_verify)}
    if s.es_user:
        kwargs["basic_auth"] = (s.es_user, s.es_secret)
    es = Elasticsearch(**kwargs)

    outline = fetch_outline(es, "qa4_outline_feasts")
    main_rows = load_feasts(Path(s.reading_json_dir), "main")
    sup_rows = load_feasts(Path(s.reading_json_supplement_dir), "sup")
    all_rj = main_rows + sup_rows

    rj_ysn = defaultdict(list)
    rj_ycsn = defaultdict(list)
    for r in all_rj:
        if r["sn"]:
            rj_ysn[(r["year"], r["sn"])].append(r)
            rj_ycsn[(r["year"], r["conference_code"], r["sn"])].append(r)

    matched = []
    missing = []
    used = set()
    how_c = Counter()
    fuzzy_pairs = []

    for o in outline:
        codes = codes_for(o, month_to_codes)
        found = None
        how = None
        if o["sn"]:
            for c in codes:
                hits = rj_ycsn.get((o["year"], c, o["sn"]))
                if hits:
                    found = hits[0]
                    how = "exact_code"
                    break
            if not found:
                hits = rj_ysn.get((o["year"], o["sn"]))
                if hits:
                    pref = [h for h in hits if h["conference_code"] in codes]
                    found = (pref or hits)[0]
                    how = "exact_year"
            if not found:
                for c in codes:
                    for r in all_rj:
                        if r["year"] != o["year"] or r["conference_code"] != c or not r["sn"]:
                            continue
                        if _contain_ok(o["sn"], r["sn"]):
                            found = r
                            how = "contain"
                            break
                    if found:
                        break
            if not found:
                for r in all_rj:
                    if r["year"] != o["year"] or not r["sn"]:
                        continue
                    if r["conference_code"] not in codes:
                        continue
                    if _contain_ok(o["sn"], r["sn"]):
                        found = r
                        how = "contain_code"
                        break
        if not found and o["sn"]:
            fr, sc = fuzzy_find(o, all_rj, codes, threshold=0.92)
            if fr:
                found = fr
                how = f"fuzzy_{sc:.2f}"
                fuzzy_pairs.append((o, fr, sc))
        # reading 篇题为空时：同年同码同篇号视为占位同一篇（避免空标题导致假缺）
        if not found:
            disp_num = o["folder_num"] if o["folder_num"] else o["message_number"]
            for c in codes:
                for r in all_rj:
                    if (
                        r["year"] == o["year"]
                        and r["conference_code"] == c
                        and r["message_number"] in (o["message_number"], disp_num)
                        and not (r["sn"] or "").strip()
                    ):
                        found = r
                        how = "empty_title_ycm"
                        break
                if found:
                    break
        if found:
            matched.append((o, found, how))
            key = how.split("_")[0] if how and how.startswith("fuzzy") else (how or "?")
            how_c[key] += 1
            used.add(found["id"])
        else:
            missing.append(o)

    reading_only = [r for r in all_rj if r["id"] not in used]

    # Display code for missing rows
    rows_out = []
    for o in missing:
        codes = codes_for(o, month_to_codes)
        code = codes[0] if codes else f"m{int(o['month']):02d}"
        disp_num = o["folder_num"] if o["folder_num"] else o["message_number"]
        rows_out.append(
            {
                "year": o["year"],
                "conference_code": code,
                "conference_name": o["book_title"],
                "message_number": disp_num,
                "message_number_field": o["message_number"],
                "folder_num": o["folder_num"] if o["folder_num"] is not None else "",
                "message_title": o["message_title"],
                "message_key": o["message_key"],
                "nchunks": o["nchunks"],
                "month": o["month"],
            }
        )
    rows_out.sort(
        key=lambda r: (r["year"], r["conference_code"], r["message_number"], r["message_title"])
    )

    by_conf = defaultdict(list)
    for r in rows_out:
        by_conf[(r["year"], r["conference_code"], r["conference_name"])].append(r)

    # Duplicate collision groups (same year/month/msg_num/book, different keys/titles)
    dup_ymm = defaultdict(list)
    for o in outline:
        dup_ymm[(o["year"], o["month"], o["message_number"], o["book_title"])].append(o)
    dup_groups = []
    for k, vs in sorted(dup_ymm.items()):
        if len({v["message_key"] for v in vs}) <= 1:
            continue
        dup_groups.append(
            {
                "year": k[0],
                "month": k[1],
                "message_number": k[2],
                "book_title": k[3],
                "n_keys": len(vs),
                "entries": [
                    {
                        "title": v["message_title"],
                        "folder": v["folder_num"],
                        "key": v["message_key"],
                        "nchunks": v["nchunks"],
                    }
                    for v in vs
                ],
            }
        )
    extra_dup_keys = sum(d["n_keys"] - 1 for d in dup_groups)

    # Supplement breakdown
    sup_by = Counter((r["year"], r["conference_code"]) for r in sup_rows)
    # How many outline keys match supplement content
    sup_ids = {r["id"] for r in sup_rows}
    outline_to_sup = sum(1 for o, r, h in matched if r["id"] in sup_ids)

    # Gap arithmetic
    outline_n = len(outline)
    main_n = len(main_rows)
    sup_n = len(sup_rows)
    union_n = main_n + sup_n
    claimed_gap = outline_n - main_n  # 37
    residual = outline_n - union_n  # 13
    multi_extras = len(matched) - len(used)

    REPORTS.mkdir(parents=True, exist_ok=True)

    # CSV
    with CSV_OUT.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "year",
                "conference_code",
                "conference_name",
                "message_number",
                "message_title",
                "message_number_field",
                "folder_num",
                "month",
                "nchunks",
                "message_key",
            ],
        )
        w.writeheader()
        for r in rows_out:
            w.writerow(r)

    # Markdown
    lines = []
    lines.append("# reading_json 剩余差额对账（outline 有 / reading 无）")
    lines.append("")
    lines.append("> 只读对账：本机 ES `qa4_outline_feasts` vs `reading_json` + `reading_json_supplement`。未改任何数据。")
    lines.append("")
    lines.append("## 1. 数量总览")
    lines.append("")
    lines.append(f"| 源 | 篇数（唯一键） |")
    lines.append(f"|---|---:|")
    lines.append(f"| `qa4_outline_feasts` 唯一 `message_key` | {outline_n} |")
    lines.append(f"| `reading_json` 主库 | {main_n} |")
    lines.append(f"| `reading_json_supplement` | {sup_n} |")
    lines.append(f"| 主库 + 补充 | {union_n} |")
    lines.append("")
    lines.append(f"- 宣称差额：`{outline_n} − {main_n} = {claimed_gap}`")
    lines.append(f"- 补充 24 篇后净差额：`{outline_n} − {union_n} = {residual}`")
    lines.append(
        f"- 篇题软匹配后：**outline 有而主库+补充皆无** = **{len(rows_out)}** 篇"
        f"（详见下表 / CSV）；reading 侧有而 outline 篇题对不上 = {len(reading_only)} 篇（多为异体字/标点/前缀，或同场不同内容）。"
    )
    lines.append(
        f"- 匹配方式计数：{dict(how_c)}；fuzzy 配对 {len(fuzzy_pairs)}；"
        f"一对多多余命中 {multi_extras}。"
    )
    lines.append("")
    lines.append("## 2. `2630 − 2593 = 37` 中，补充 24 之外的 13 落在哪里")
    lines.append("")
    lines.append("### 2.1 补充已覆盖的 24")
    lines.append("")
    lines.append("| 年 | 场次码 | 篇数 | 说明 |")
    lines.append("|---:|---|---:|---|")
    for (y, c), n in sorted(sup_by.items()):
        lines.append(f"| {y} | {c} | {n} | `reading_json_supplement` |")
    lines.append(f"| **合计** |  | **{sup_n}** | outline 篇题命中补充文件 **{outline_to_sup}** 个 `message_key` |")
    lines.append("")
    lines.append("### 2.2 剩余净差额 13 的恒等式")
    lines.append("")
    lines.append("在「一年 + 软归一化篇题」匹配下：")
    lines.append("")
    lines.append(
        f"`|outline| − |main∪sup| = (一对多多余) + (outline-only) − (reading-only-未配对)`"
    )
    lines.append("")
    lines.append(
        f"`{residual} = {multi_extras} + {len(missing)} − {len(reading_only)}`"
    )
    lines.append("")
    lines.append(
        "也就是说：净多出的 13 个 outline `message_key`，"
        "不是「还有 13 篇内容完全不在 reading」这么简单，而是："
    )
    lines.append("")
    lines.append(
        f"1. **outline 独有内容（软匹配后仍无）**：{len(missing)} 篇（下表）；"
    )
    lines.append(
        f"2. **reading 有、但篇题与 outline 对不上（未计入配对）**：{len(reading_only)} 篇；"
    )
    lines.append(
        f"3. 二者相减 `{len(missing)} − {len(reading_only)} = {len(missing) - len(reading_only)}`，"
        f"再加上一对多多余 `{multi_extras}`，等于净差额 `{residual}`。"
    )
    lines.append("")
    lines.append("### 2.3 旧数据是否有「重复的篇」")
    lines.append("")
    lines.append(
        f"**有「篇号碰撞」，不是同文重复。** "
        f"同一 `(year, month, message_number, book_title)` 下出现多个不同 `message_key` / 篇题的组："
        f"**{len(dup_groups)}** 组，多出 **{extra_dup_keys}** 个 `message_key`。"
    )
    lines.append("")
    lines.append(
        "典型原因：源路径按周/段重置了 `msg. N`（如 `.../04/msg. 1`、`.../07/msg. 1`），"
        "`message_number` 字段撞号，但 `message_key` 与篇题不同——是**不同篇被编成相同篇号**，"
        "不是同一篇存了两份。"
    )
    lines.append("")
    if dup_groups:
        lines.append("| 年 | 月码 | 撞号篇号 | 场名 | 键数 | 各键篇题（folder） |")
        lines.append("|---:|---:|---:|---|---:|---|")
        for d in dup_groups:
            titles = "；".join(
                f"{e['title'][:40]}(folder={e['folder']})" for e in d["entries"]
            )
            lines.append(
                f"| {d['year']} | {d['month']:02d} | {d['message_number']} | {d['book_title']} | {d['n_keys']} | {titles} |"
            )
    lines.append("")
    lines.append(
        "其中 2000/2002 春秋长老训练的撞号，使 outline 的 `message_key` 数多于「按篇号去重」的逻辑篇数；"
        "2000 春补充只做了篇号 1–3（对应 folder 01–03），**folder 04–09 六篇仍在 outline-only**。"
    )
    lines.append("")
    lines.append("### 2.4 剩余 13 与「真缺篇」对照（便于同事核对）")
    lines.append("")
    lines.append("| 类别 | 篇数 | 说明 |")
    lines.append("|---|---:|---|")
    lines.append(f"| 补充已覆盖 | 24 | 1999-if / 2000-is / 2026-if |")
    lines.append(
        f"| 净差额 residual | 13 | `2630 − (2593+24)`；恒等式见上 |"
    )
    lines.append(
        f"| outline 软匹配后仍缺 | {len(missing)} | 含真缺 + 与 reading 异文/错字未配对 |"
    )
    # Highlight clear true gaps
    n_1999 = sum(1 for r in rows_out if r["year"] == 1999 and r["conference_code"] == "ftta-s")
    n_2006 = sum(1 for r in rows_out if r["year"] == 2006 and r["conference_code"] == "st")
    n_2000 = sum(1 for r in rows_out if r["year"] == 2000 and r["conference_code"] == "is")
    lines.append(
        f"| 其中较明确的真缺（1999 全时间空洞 + 2006 夏训缺前篇 + 2000 春 folder04–09） | "
        f"{n_1999 + n_2006 + n_2000} "
        f"（1999×{n_1999} + 2006×{n_2006} + 2000-is×{n_2000}） | "
        f"reading 侧对应场次有空洞或补充不全 |"
    )
    lines.append(
        "| 另：2018-is 等同场码但篇题集合与 pan_reading 几乎无交集 | "
        f"{sum(1 for r in rows_out if r['year']==2018 and r['conference_code']=='is')} | "
        "更像同码不同内容/换题，而非简单漏文件 |"
    )
    lines.append("")
    lines.append("## 3. 按场汇总（outline 有 / 主库+补充无）")
    lines.append("")
    lines.append("| 年 | 场次码 | 场名 | 缺篇数 | 篇号列表 |")
    lines.append("|---:|---|---|---:|---|")
    for (y, c, name), msgs in sorted(by_conf.items()):
        nums = [str(m["message_number"]) for m in msgs]
        lines.append(f"| {y} | {c} | {name} | {len(msgs)} | {', '.join(nums)} |")
    lines.append(f"|  |  | **合计** | **{len(rows_out)}** |  |")
    lines.append("")
    lines.append("## 4. 逐篇清单")
    lines.append("")
    lines.append("| 年 | 场次码 | 场名 | 篇号 | 篇题 |")
    lines.append("|---:|---|---|---:|---|")
    for r in rows_out:
        title = r["message_title"].replace("|", "\\|")
        lines.append(
            f"| {r['year']} | {r['conference_code']} | {r['conference_name']} | {r['message_number']} | {title} |"
        )
    lines.append("")
    lines.append("## 5. reading 有但未与 outline 篇题配对（恒等式另一侧）")
    lines.append("")
    lines.append(
        f"共 **{len(reading_only)}** 篇。与 §4 的 outline-only 一起解释净差额 13："
        f"`{len(rows_out)} − {len(reading_only)} = {len(rows_out) - len(reading_only)}`。"
    )
    lines.append("")
    lines.append("| 年 | 场次码 | 场名 | 篇号 | 篇题（reading） | 备注 |")
    lines.append("|---:|---|---|---:|---|---|")
    for r in sorted(
        reading_only,
        key=lambda x: (x["year"], x["conference_code"], x["message_number"]),
    ):
        title = (r["title"] or "").replace("|", "\\|")
        note = ""
        if not soft_norm(r["title"]):
            note = "reading 篇题为空"
        elif r["year"] == 2018 and r["conference_code"] == "is":
            note = "同场码、与 outline 篇题集合不同"
        elif "约" in (r["title"] or "") and "：" in (r["title"] or ""):
            note = "篇题粘连经文"
        lines.append(
            f"| {r['year']} | {r['conference_code']} | {r['conference_name']} | "
            f"{r['message_number']} | {title} | {note} |"
        )
    lines.append("")
    lines.append("## 6. 产物")
    lines.append("")
    lines.append(f"- Markdown：`{MD_OUT.relative_to(_QA4).as_posix()}`")
    lines.append(f"- CSV（UTF-8 BOM，outline-only）：`{CSV_OUT.relative_to(_QA4).as_posix()}`")
    lines.append("")
    lines.append("## 7. 方法说明（只读）")
    lines.append("")
    lines.append(
        "- outline 侧唯一键：ES `message_key` 基数（与宣称 2630 一致）。"
    )
    lines.append(
        "- reading 侧：`reading_json/feasts/*.json` + `reading_json_supplement/feasts/*.json`。"
    )
    lines.append(
        "- 配对：同年 + 软归一化篇题（去「第N篇/信息」前缀、统一破折号/惟唯/豫预、去「的」与标点）；"
        "失败则严格 containment / SequenceMatcher≥0.92；"
        "reading 空篇题时回退同年同码同篇号；月码→场次码用 `feast_code_map.json`，全时间场同时试 `ftta-s/ftta-f/ftta`。"
    )
    lines.append(
        "- 表中「篇号」优先取 `message_key` 路径中的 folder 号（避免撞号字段误导），并保留 CSV 中的 `message_number_field`。"
    )
    lines.append("- 本脚本不写 ES、不改 reading_json。")
    lines.append("")

    MD_OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"outline={outline_n} main={main_n} sup={sup_n} union={union_n}")
    print(f"gap={claimed_gap} residual={residual}")
    print(f"missing={len(missing)} reading_only={len(reading_only)} multi={multi_extras}")
    print(f"dup_groups={len(dup_groups)} extra_keys={extra_dup_keys}")
    print(f"wrote {MD_OUT}")
    print(f"wrote {CSV_OUT}")
    for (y, c, name), msgs in sorted(by_conf.items()):
        print(f"  {y} {c} {name}: {len(msgs)}")


if __name__ == "__main__":
    main()
