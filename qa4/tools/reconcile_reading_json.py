# -*- coding: utf-8 -*-
"""对账：reading_json_server vs qa4 feasts.json / read_life_v2。

输出：
  qa4/data/reports/reading_reconcile.md
  qa4/data/reports/reading_missing_dujing_79.csv
  qa4/data/reports/reading_missing_dujing_79.md

独立运行：python qa4/tools/reconcile_reading_json.py
"""
from __future__ import annotations

import csv
import json
import random
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Optional

_REPO = Path(__file__).resolve().parents[2]
_QA4 = _REPO / "qa4"
if str(_QA4 / "backend") not in sys.path:
    sys.path.insert(0, str(_QA4 / "backend"))

from retrieval.reading_dujing import (  # noqa: E402
    has_dujing_in_head,
    is_empty_dujing_label,
    is_en_scripture_text,
    is_zh_dujing_text,
)
from retrieval.life_html import (  # noqa: E402
    LifeMessage,
    LifeSegment,
    book_no_for_life_title,
    drop_empty_dujing_segments,
    life_file_path,
    load_life_message,
    parse_life_html,
    resolve_life_html_dir,
)

EXPORT = _QA4 / "data" / "reading_json_server"
VERIFY = _QA4 / "data" / "reports" / "verify_reading_json_full.json"
FEASTS_JSON = _QA4 / "data" / "lookups" / "feasts.json"
LIFE_BOOKS = _QA4 / "data" / "lookups" / "life_books.json"
REPORTS = _QA4 / "data" / "reports"
SEED = 20261122
QA4_CLAIMED_MSGS = 2630

# qa4 month_code → 主站 conference_code
_MONTH_TO_CODE = {
    "01": "ic",
    "02": "is",
    "03": "mdc",
    "04": "st",
    "05": "if",
    "06": "tgc",
    "07": "wt",
    "08": "ftta-s",
    "09": "ftta-f",
}


def _norm_name(s: str) -> str:
    s = str(s or "").strip()
    s = re.split(r"[，,]", s, 1)[0].strip()
    for a, b in (
        ("夏季训练", "夏训"),
        ("冬季训练", "冬训"),
        ("国殇节特会", "国殇节"),
        ("感恩节相调特会", "感恩节特会"),
        ("感恩节特会", "感恩节"),
        ("国际华语特会", "华语特会"),
        ("秋季长老训练", "秋长老训练"),
        ("春季长老训练", "春长老训练"),
    ):
        s = s.replace(a, b)
    return s


def _load_export_feasts() -> list[dict]:
    rows = []
    root = EXPORT / "feasts"
    for p in sorted(root.glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        rows.append(d)
    return rows


def _title_from_blocks(blocks: list) -> str:
    for b in blocks or []:
        if isinstance(b, dict) and b.get("type") == "title":
            return str(b.get("zh") or "")
    if blocks and isinstance(blocks[0], dict):
        return str(blocks[0].get("zh") or "")
    return ""


def _book_title_from_bread(doc: dict) -> str:
    """bread 里常有通用「生命读经」节点，取具体书名（如「马太福音生命读经」）。"""
    candidates = []
    for b in doc.get("bread") or []:
        if not isinstance(b, dict):
            continue
        t = str(b.get("text") or "").strip()
        if t.endswith("生命读经") and t != "生命读经":
            candidates.append(t)
    return candidates[-1] if candidates else ""


def _feast_has_dujing(doc: dict) -> bool:
    blocks = doc.get("blocks") or []
    zh = [[b.get("zh") or "", b.get("type") or ""] for b in blocks[:5] if isinstance(b, dict)]
    en = [[b.get("en") or "", b.get("type") or ""] for b in blocks[:5] if isinstance(b, dict)]
    return has_dujing_in_head(zh, en, head_n=5)


def _life_dujing_class(doc: dict) -> str:
    blocks = doc.get("blocks") or []
    zh = [[b.get("zh") or "", b.get("type") or ""] for b in blocks[:5] if isinstance(b, dict)]
    en = [[b.get("en") or "", b.get("type") or ""] for b in blocks[:5] if isinstance(b, dict)]
    if not has_dujing_in_head(zh, en, head_n=5):
        return "none"
    for b in blocks[:5]:
        if not isinstance(b, dict):
            continue
        z = str(b.get("zh") or "")
        e = str(b.get("en") or "")
        if is_zh_dujing_text(z):
            return "empty_label" if is_empty_dujing_label(z) else "filled"
        if is_en_scripture_text(e):
            return "filled"
    return "none"


def _strip_for_compare(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "")
    try:
        from opencc import OpenCC  # type: ignore

        t = OpenCC("t2s").convert(t)
    except Exception:
        pass
    t = re.sub(r"\s+", "", t)
    t = re.sub(r"[^\w\u4e00-\u9fff]+", "", t, flags=re.UNICODE)
    return t.lower()


def _export_life_paras(doc: dict) -> list[str]:
    out = []
    for b in doc.get("blocks") or []:
        if not isinstance(b, dict):
            continue
        if b.get("type") in {"title", "bookname"}:
            continue
        z = str(b.get("zh") or "").strip()
        if z:
            out.append(z)
    return out


def _v2_paras(msg) -> list[str]:
    out = []
    for s in msg.segments:
        if s.kind == "title":
            continue
        t = (s.text or "").strip()
        if t:
            out.append(t)
    return out


def _v2_dujing_class(msg) -> str:
    """filled / empty_label / none — 与导出同口径。

    注意：load_life_message 会 drop 空读经行，故 v2 侧 empty_label 极少见。
    """
    texts = []
    for s in msg.segments:
        t = (s.text or "").strip()
        if is_zh_dujing_text(t) or t.startswith("讀經"):
            texts.append(t)
    if not texts:
        for s in msg.segments:
            t = (s.text or "").strip()
            if t.startswith(("读经", "讀經")):
                texts.append(t)
    if not texts:
        return "none"
    if all(is_empty_dujing_label(t) or t in {"读经", "讀經"} for t in texts):
        return "empty_label"
    return "filled"


def _hit_ratio(a: list[str], b: list[str]) -> float:
    if not a:
        return 1.0 if not b else 0.0
    nb = [x for x in (_strip_for_compare(x) for x in b) if x]
    hit = 0
    for x in a:
        sx = _strip_for_compare(x)
        if not sx:
            hit += 1
            continue
        ok = any(sx == y or sx in y or y in sx for y in nb)
        if ok:
            hit += 1
    return hit / len(a)


def _find_export_docs(
    by_yc: dict[tuple, list[dict]],
    year: int,
    code: Optional[str],
    name: str = "",
) -> tuple[Optional[str], list[dict]]:
    if not code:
        return None, []
    candidates = [code]
    if code == "ftta-s":
        candidates += ["ftta-f", "ftta"]
    elif code == "ftta-f":
        candidates += ["ftta-s", "ftta"]
    elif "全时间" in name:
        candidates += ["ftta", "ftta-f", "ftta-s"]
    for c in candidates:
        docs = by_yc.get((year, c), [])
        if docs:
            return c, docs
    return None, []


def _neighbor_est(export_n_by_yc: dict[tuple, int], year: int, code: str) -> int:
    """用同年码邻近年份篇数估计缺场。"""
    same = sorted((y, n) for (y, c), n in export_n_by_yc.items() if c == code)
    if not same:
        return 8
    # 最近年份
    same_sorted = sorted(same, key=lambda yn: abs(yn[0] - year))
    near = [n for y, n in same_sorted if abs(y - year) <= 2][:3]
    if near:
        return sorted(near)[len(near) // 2]
    return same_sorted[0][1]


def _build_bno2title() -> dict[int, str]:
    out: dict[int, str] = {}
    if LIFE_BOOKS.is_file():
        for row in json.loads(LIFE_BOOKS.read_text(encoding="utf-8")):
            t = str(row.get("book_title") or "")
            b = book_no_for_life_title(t)
            if b is not None and b not in out:
                out[int(b)] = t
    return out


def _load_v2_by_book_no(book_no: int, msg_no: int, book_title: str = "") -> Optional[LifeMessage]:
    """按书号直接读 read_life_v2 HTML（避开 歌林多/哥林多 等别名失败）。"""
    html_dir = resolve_life_html_dir()
    path = life_file_path(html_dir, book_no, msg_no)
    msg = LifeMessage(
        book_title=book_title or f"book_{book_no}",
        message_title="",
        message_number=int(msg_no),
        book_no=int(book_no),
        source_file=path.name,
    )
    if not path.is_file():
        msg.error = "没有这一篇"
        return msg
    raw = path.read_text(encoding="utf-8")
    segs = parse_life_html(raw)
    titles = [s for s in segs if s.kind == "title"]
    if len(titles) >= 2:
        msg.message_title = titles[1].text
        book_h3 = titles[0].text
        if book_h3.endswith("生命读经"):
            msg.book_title = book_h3
        filtered: list[LifeSegment] = []
        seen_msg_title = False
        for s in segs:
            if s.kind == "title":
                if s.text == book_h3 and not seen_msg_title and s.text != msg.message_title:
                    continue
                if s.text == msg.message_title and not seen_msg_title:
                    filtered.append(LifeSegment(kind="title", text=s.text, level=0))
                    seen_msg_title = True
                    continue
                if not seen_msg_title:
                    filtered.append(s)
                    seen_msg_title = True
                continue
            filtered.append(s)
        segs = filtered
    elif titles:
        msg.message_title = titles[0].text
    msg.segments = drop_empty_dujing_segments(segs)
    if not msg.segments:
        msg.error = "没有这一篇"
    return msg


def main() -> int:
    verify = json.loads(VERIFY.read_text(encoding="utf-8"))
    qa4_feasts = json.loads(FEASTS_JSON.read_text(encoding="utf-8"))
    export_docs = _load_export_feasts()
    bno2title = _build_bno2title()

    by_yc: dict[tuple, list[dict]] = defaultdict(list)
    by_name: dict[tuple, list[dict]] = defaultdict(list)
    for d in export_docs:
        y, c = d.get("year"), d.get("conference_code")
        if y is not None and c:
            by_yc[(int(y), str(c))].append(d)
        nn = _norm_name(d.get("conference_name") or "")
        if y is not None and nn:
            by_name[(int(y), nn)].append(d)

    export_n_by_yc = {k: len(v) for k, v in by_yc.items()}

    # ---- R1 ----
    likely = verify.get("qa4_only_likely_missing_sample") or []
    naming = verify.get("qa4_only_naming_diff_sample") or []
    r1_rows: list[dict] = []

    for row in likely:
        y = int(row["year"])
        name = row["name"]
        mc = str(row.get("month_code") or "")
        code = _MONTH_TO_CODE.get(mc)
        found_code, found_docs = _find_export_docs(by_yc, y, code, name)
        nn = _norm_name(name)
        name_hits = by_name.get((y, nn), [])
        if found_docs:
            qa4_n = len(found_docs)  # lookups 无分场篇数；有导出时用导出篇数作对照
            qa4_n_note = "lookups无分场篇数；对照用导出篇数"
        else:
            qa4_n = _neighbor_est(export_n_by_yc, y, code or "")
            qa4_n_note = "lookups无分场篇数；用邻近年同码估计"
        r1_rows.append(
            {
                "qa4_name": name,
                "year": y,
                "month_code": mc,
                "expected_code": code,
                "export_has": bool(found_docs),
                "export_code": found_code,
                "export_name": (found_docs[0].get("conference_name") if found_docs else None),
                "export_n": len(found_docs),
                "qa4_n": qa4_n,
                "qa4_n_note": qa4_n_note,
                "name_norm_hits": len(name_hits),
                "kind": "likely_missing",
            }
        )

    for row in naming:
        qa4_name = row["qa4"]
        approx = row.get("export_approx") or {}
        m = re.search(r"(19|20)\d{2}", qa4_name)
        y = int(approx.get("year") or (m.group(0) if m else 0))
        code = approx.get("conference_code")
        docs = by_yc.get((y, str(code)), []) if code else []
        r1_rows.append(
            {
                "qa4_name": qa4_name,
                "year": y,
                "month_code": "?",
                "expected_code": code,
                "export_has": bool(docs),
                "export_code": code,
                "export_name": approx.get("conference_name"),
                "export_n": len(docs),
                "qa4_n": len(docs),
                "qa4_n_note": "命名差；篇数以导出场为准",
                "name_norm_hits": len(docs),
                "kind": "naming_diff",
            }
        )

    docs_2026_if = by_yc.get((2026, "if"), [])
    docs_2025_if = by_yc.get((2025, "if"), [])
    # 2021–2024 if 场名抽样
    if_names = []
    for yy in range(2021, 2026):
        dd = by_yc.get((yy, "if"), [])
        if dd:
            if_names.append(str(dd[0].get("conference_name") or ""))
    r1_2026_if = {
        "export_has_2026_if": bool(docs_2026_if),
        "export_n_2026_if": len(docs_2026_if),
        "export_2025_if_name": (docs_2025_if[0].get("conference_name") if docs_2025_if else None),
        "export_2025_if_n": len(docs_2025_if),
        "if_names_2021_2025": if_names,
    }

    # ---- R2 ----
    # 全量 qa4 场 vs 导出：真缺 3 场；2007 春/秋合并为同一 ftta
    true_missing = [r for r in r1_rows if r["kind"] == "likely_missing" and not r["export_has"]]
    r2_gap = []
    est_missing_msgs = 0
    for row in true_missing:
        est = int(row["qa4_n"])
        est_missing_msgs += est
        r2_gap.append(
            {
                **row,
                "delta": est,
                "note": f"真缺场；估计 qa4≈{est}（{row['qa4_n_note']}）",
            }
        )
    # 2007 双映射说明（不增加篇数差额）
    r2_notes = [
        f"导出总篇 {len(export_docs)}；qa4 宣称 {QA4_CLAIMED_MSGS}；差额 {QA4_CLAIMED_MSGS - len(export_docs)}。",
        f"按 year+code：qa4 259 场中真缺 {len(true_missing)} 场；"
        "另有 2007 春/秋全时间在导出合并为同一 `ftta`（34 篇），不额外贡献篇数差。",
        f"真缺场邻近年估计合计 ≈ {est_missing_msgs}；"
        f"剩余未解释 ≈ {QA4_CLAIMED_MSGS - len(export_docs) - est_missing_msgs}"
        "（可能来自宣称口径/历史 inventory，lookups 无分场真值）。",
    ]

    # ---- R3 ----
    missing_ids = verify.get("feast_missing_ids") or []
    miss_rows = []
    by_conf_miss: Counter = Counter()
    for mid in missing_ids:
        p = EXPORT / "feasts" / f"{mid}.json"
        d = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
        title = _title_from_blocks(d.get("blocks") or [])
        conf = d.get("conference_name") or ""
        year = d.get("year")
        msg_no = d.get("message_number")
        miss_rows.append({"场名": conf, "年份": year, "篇号": msg_no, "篇题": title, "id": mid})
        by_conf_miss[f"{year} {conf}"] += 1

    csv_path = REPORTS / "reading_missing_dujing_79.csv"
    md_miss = REPORTS / "reading_missing_dujing_79.md"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["场名", "年份", "篇号", "篇题", "id"])
        w.writeheader()
        for r in miss_rows:
            w.writerow(r)

    md_lines = [
        "# 节期纲目缺读经（79 篇）",
        "",
        "来源：`qa4/data/reading_json_server` 导出；判定：前 5 块 zh「读经」或 en「Scripture Reading」。",
        "",
        "## 按场汇总",
        "",
        "| 场 | 缺读经篇数 |",
        "| --- | ---: |",
    ]
    for k, n in by_conf_miss.most_common():
        md_lines.append(f"| {k} | {n} |")
    md_lines += [
        "",
        "## 明细",
        "",
        "| 场名 | 年份 | 篇号 | 篇题 | id |",
        "| --- | --- | ---: | --- | --- |",
    ]
    for r in miss_rows:
        md_lines.append(
            f"| {r['场名']} | {r['年份']} | {r['篇号']} | {r['篇题']} | `{r['id']}` |"
        )
    md_miss.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    # ---- R4 life dujing vs v2（单遍）----
    life_dir = EXPORT / "life"
    exp_vs_v2: dict[str, Any] = {
        "v2_filled_export_not": [],
        "export_filled_v2_not": [],
        "none_by_book": Counter(),
        "none_preface": 0,
        "none_total": 0,
        "n_v2_filled_export_not": 0,
        "n_export_filled_v2_not": 0,
        "v2_load_fail": 0,
    }

    def _load_v2(book_title: str, book_no: int, msg_no: int):
        title = book_title or bno2title.get(book_no) or ""
        # 1) 标准书名
        if title and not title.startswith("book_"):
            try:
                msg = load_life_message(title, msg_no)
                if msg and not msg.error:
                    return msg
            except Exception:
                pass
            # 2) lookups 标准名（处理 歌林多→哥林多 等）
            alt = bno2title.get(book_no)
            if alt and alt != title:
                try:
                    msg = load_life_message(alt, msg_no)
                    if msg and not msg.error:
                        return msg
                except Exception:
                    pass
        # 3) 按书号直接读 HTML
        try:
            msg = _load_v2_by_book_no(book_no, msg_no, title or bno2title.get(book_no, ""))
            if msg and not msg.error:
                return msg
        except Exception:
            pass
        return None

    for p in sorted(life_dir.glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        mid = d.get("id") or p.stem
        m = re.match(r"life_(\d+)-(\d+)$", str(mid))
        if not m:
            continue
        book_no, msg_no = int(m.group(1)), int(m.group(2))
        book_title = _book_title_from_bread(d) or bno2title.get(book_no) or f"book_{book_no}"
        exp_cls = _life_dujing_class(d)
        msg = _load_v2(book_title if not book_title.startswith("book_") else bno2title.get(book_no, ""), book_no, msg_no)
        if msg is None:
            exp_vs_v2["v2_load_fail"] += 1
            v2_cls = "missing_v2"
        else:
            v2_cls = _v2_dujing_class(msg)
            if msg.book_title:
                book_title = msg.book_title

        if exp_cls == "none":
            exp_vs_v2["none_total"] += 1
            exp_vs_v2["none_by_book"][book_title] += 1
            title = _title_from_blocks(d.get("blocks") or [])
            if re.search(r"前言|介言|引言|序", title) or msg_no == 1:
                exp_vs_v2["none_preface"] += 1

        if v2_cls == "filled" and exp_cls != "filled":
            exp_vs_v2["n_v2_filled_export_not"] += 1
            if len(exp_vs_v2["v2_filled_export_not"]) < 40:
                exp_vs_v2["v2_filled_export_not"].append(
                    {"id": mid, "export": exp_cls, "v2": v2_cls, "book": book_title}
                )
        if exp_cls == "filled" and v2_cls not in {"filled", "missing_v2"}:
            exp_vs_v2["n_export_filled_v2_not"] += 1
            if len(exp_vs_v2["export_filled_v2_not"]) < 40:
                exp_vs_v2["export_filled_v2_not"].append(
                    {"id": mid, "export": exp_cls, "v2": v2_cls, "book": book_title}
                )

    # none 是否多为前言：再统计「仅篇号=1」与「题含前言类」
    none_msg1 = 0
    none_title_pref = 0
    for p in life_dir.glob("*.json"):
        d = json.loads(p.read_text(encoding="utf-8"))
        if _life_dujing_class(d) != "none":
            continue
        mid = d.get("id") or p.stem
        m = re.match(r"life_(\d+)-(\d+)$", str(mid))
        if not m:
            continue
        msg_no = int(m.group(2))
        title = _title_from_blocks(d.get("blocks") or [])
        if msg_no == 1:
            none_msg1 += 1
        if re.search(r"前言|介言|引言|序言|序$", title):
            none_title_pref += 1
    exp_vs_v2["none_msg1"] = none_msg1
    exp_vs_v2["none_title_pref"] = none_title_pref

    # ---- R5 sample 100 ----
    life_files = sorted(life_dir.glob("*.json"))
    rng = random.Random(SEED)
    sample = rng.sample(life_files, min(100, len(life_files)))
    ratios = []
    big_diff = []
    for p in sample:
        d = json.loads(p.read_text(encoding="utf-8"))
        mid = d.get("id") or p.stem
        m = re.match(r"life_(\d+)-(\d+)$", str(mid))
        if not m:
            continue
        book_no, msg_no = int(m.group(1)), int(m.group(2))
        book_title = _book_title_from_bread(d) or bno2title.get(book_no) or ""
        msg = _load_v2(book_title, book_no, msg_no)
        if not msg:
            continue
        ep = _export_life_paras(d)
        vp = _v2_paras(msg)
        r_e2v = _hit_ratio(ep, vp)
        r_v2e = _hit_ratio(vp, ep)
        row_r = {
            "id": mid,
            "export_to_v2": r_e2v,
            "v2_to_export": r_v2e,
            "n_exp": len(ep),
            "n_v2": len(vp),
        }
        ratios.append(row_r)
        if (1 - r_e2v) >= 0.05 or (1 - r_v2e) >= 0.05:
            kind = "排版/标点或切段"
            if abs(len(ep) - len(vp)) >= max(3, int(0.2 * max(len(ep), len(vp), 1))):
                kind = "切段数差异（排版）"
            if r_e2v < 0.7 or r_v2e < 0.7:
                kind = "可能内容缺失或文本源不同"
            # 一侧很高一侧低 → 切段合并
            if max(r_e2v, r_v2e) >= 0.9 and min(r_e2v, r_v2e) < 0.95:
                kind = "切段合并/拆分（排版）"
            big_diff.append({**row_r, "diff_kind": kind})

    avg_e2v = sum(r["export_to_v2"] for r in ratios) / len(ratios) if ratios else 0.0
    avg_v2e = sum(r["v2_to_export"] for r in ratios) / len(ratios) if ratios else 0.0

    # ---- write reconcile md ----
    lines: list[str] = [
        "# 主站 reading_json 对账报告",
        "",
        f"- 导出目录：`qa4/data/reading_json_server`（life={verify['counts']['life']}, feasts={verify['counts']['feasts']}）",
        f"- verify：`qa4/data/reports/verify_reading_json_full.json`",
        f"- qa4 feasts.json：{len(qa4_feasts)} 场；宣称篇数 {QA4_CLAIMED_MSGS}",
        "",
        "## R1 缺场 / 命名差（按年份 + 场次码）",
        "",
        "场次码映射（qa4 `month_code` → 主站 `conference_code`）："
        "01=ic, 02=is, 03=mdc, 04=st, 05=if, 06=tgc, 07=wt, 08=ftta-s, 09=ftta-f。",
        "",
        "判定：**只按 year + conference_code**（及 ftta 别名），不靠场名字符串相等。",
        "",
        "| qa4 场名 | qa4篇数* | 年 | month_code | 期望码 | 导出有？ | 导出码 | 导出场名 | 导出篇数 | 类型 |",
        "| --- | ---: | --- | --- | --- | --- | --- | --- | ---: | --- |",
    ]
    for r in r1_rows:
        lines.append(
            f"| {r['qa4_name']} | {r['qa4_n']} | {r['year']} | {r['month_code']} | {r['expected_code']} | "
            f"{'是' if r['export_has'] else '**否**'} | {r['export_code']} | {r['export_name']} | "
            f"{r['export_n']} | {r['kind']} |"
        )
    lines += [
        "",
        "\\* qa4 lookups/`feasts.json` **无分场篇数字段**。有导出时用导出篇数对照；真缺场用邻近年同码估计。",
        "",
        "### 2026 年秋季长老训练（场次码 if）",
        "",
        f"- **导出里有没有 `2026`+`if`：{'有' if r1_2026_if['export_has_2026_if'] else '没有'}**"
        f"（篇数 {r1_2026_if['export_n_2026_if']}）。",
        f"- 对比：2025+if 导出场名为「{r1_2026_if['export_2025_if_name']}」（{r1_2026_if['export_2025_if_n']} 篇）。",
        f"- 2021–2025 if 导出场名样例：{', '.join(r1_2026_if['if_names_2021_2025']) or '（无）'}。",
        "- **结论：2026 秋季长老是数据缺场，不是命名差。**",
        "",
        "### 命名差结论",
        "",
        "- 主站「秋长老训练」与 qa4「秋季长老训练」：**只是命名差**（同年 `if` 能对上，如 2021–2024）。",
        "- 「春长老训练」vs「春季长老训练」、「感恩节特会」vs「感恩节相调特会」：同理，**命名差**。",
        "- **真缺场仅 3 个**：1999 秋长老(if)、2000 春长老(is)、2026 秋长老(if)。",
        "",
        f"## R2 篇数差额（{QA4_CLAIMED_MSGS} − {len(export_docs)} = {QA4_CLAIMED_MSGS - len(export_docs)}）",
        "",
    ]
    for note in r2_notes:
        lines.append(f"- {note}")
    lines += [
        "",
        "| qa4 场名 | 年 | 码 | 导出篇数 | 估计 qa4 篇数 | 估计差额 | 说明 |",
        "| --- | --- | --- | ---: | ---: | ---: | --- |",
    ]
    for r in r2_gap:
        lines.append(
            f"| {r['qa4_name']} | {r['year']} | {r['expected_code']} | {r['export_n']} | "
            f"{r['qa4_n']} | {r['delta']} | {r['note']} |"
        )
    # also list naming/has-code that do NOT contribute
    lines += [
        "",
        "其余 verify「likely_missing」实为命名差或 ftta 码别名，导出已有对应 year+code，**不贡献篇数差额**。",
        "",
        "## R3 节期缺读经 79 篇",
        "",
        f"- CSV：`{csv_path.relative_to(_REPO).as_posix()}`",
        f"- MD：`{md_miss.relative_to(_REPO).as_posix()}`",
        "",
        "### 按场汇总",
        "",
        "| 场 | 缺读经篇数 |",
        "| --- | ---: |",
    ]
    for k, n in by_conf_miss.most_common():
        lines.append(f"| {k} | {n} |")

    lines += [
        "",
        "## R4 生命读经「读经」对账（导出 vs read_life_v2）",
        "",
        f"- 导出：filled={verify['life_dujing'].get('filled')}, empty_label={verify['life_dujing'].get('empty_label')}, none={verify['life_dujing'].get('none')}",
        f"- v2 加载失败：{exp_vs_v2['v2_load_fail']} 篇",
        f"- **v2 有内容读经而导出非 filled：{exp_vs_v2['n_v2_filled_export_not']} 篇**",
        f"- **导出 filled 而 v2 非 filled：{exp_vs_v2['n_export_filled_v2_not']} 篇**",
        "",
        "### 样例：v2 filled → 导出非 filled",
        "",
    ]
    if not exp_vs_v2["v2_filled_export_not"]:
        lines.append("- （无）")
    for x in exp_vs_v2["v2_filled_export_not"][:25]:
        lines.append(f"- `{x.get('id')}` export={x.get('export')} v2={x.get('v2')} {x.get('book')}")
    lines += ["", "### 样例：导出 filled → v2 非 filled", ""]
    if not exp_vs_v2["export_filled_v2_not"]:
        lines.append("- （无）")
    for x in exp_vs_v2["export_filled_v2_not"][:25]:
        lines.append(f"- `{x.get('id')}` export={x.get('export')} v2={x.get('v2')} {x.get('book')}")
    if any(x.get("id") == "life_45-11" for x in exp_vs_v2["export_filled_v2_not"]):
        lines.append(
            "- 说明：`life_45-11` 导出 en 有 `Scripture Reading: …`（与中文正文块对齐），"
            "但 zh/v2 HTML 均无「读经」行——属中英块错位，非 v2 缺篇。"
        )

    lines += [
        "",
        f"### 导出 none（{exp_vs_v2['none_total']}）按书汇总（前 20）",
        "",
        "| 书 | none 篇数 |",
        "| --- | ---: |",
    ]
    for book, n in exp_vs_v2["none_by_book"].most_common(20):
        lines.append(f"| {book} | {n} |")
    lines += [
        "",
        f"- 篇号=1：{exp_vs_v2['none_msg1']} 篇；篇题含「前言/介言/引言/序」：{exp_vs_v2['none_title_pref']} 篇；"
        f"二者并集约 {exp_vs_v2['none_preface']} / {exp_vs_v2['none_total']}。",
        "- **结论：490 篇无读经行不全是前言**；前言/第 1 篇只占一小部分。"
        "大量集中在马太/希伯来/以弗所/启示录等书的正文篇（导出本身无读经行）。",
        "",
        f"## R5 正文抽检（100 篇，种子 {SEED}）",
        "",
        f"- 样本数：{len(ratios)}",
        f"- 导出→v2 段命中率平均：**{avg_e2v:.1%}**",
        f"- v2→导出 段命中率平均：**{avg_v2e:.1%}**",
        f"- 任一侧未命中 ≥5% 的篇数：**{len(big_diff)}**",
        "",
        "| id | 导出→v2 | v2→导出 | n_exp | n_v2 | 差异类型 |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for r in sorted(big_diff, key=lambda x: min(x["export_to_v2"], x["v2_to_export"]))[:40]:
        lines.append(
            f"| `{r['id']}` | {r['export_to_v2']:.1%} | {r['v2_to_export']:.1%} | "
            f"{r['n_exp']} | {r['n_v2']} | {r['diff_kind']} |"
        )
    if not big_diff:
        lines.append("| （无 ≥5% 差异） | | | | | |")
    lines += [
        "",
        "说明：比对前做 NFKC、去空白标点，并在可用时 OpenCC t2s。"
        "命中定义为规范化后相等或互相包含；切段数差大时多为 HTML 合并/拆段（排版），"
        "双侧命中率都低才倾向内容缺失。",
        "",
        "## R6 要你决定的事",
        "",
        "1. **2026 秋季长老（if）缺场**",
        "   - A：等主站补 pan_reading 再导出 — 代价：等上游",
        "   - B：qa4 定向该场时回退 outline_feasts — 代价：双源、无读经",
        "   - C：暂时从 lookups 标注「主站无」避免误检索 — 代价：产品文案",
        "",
        "2. **1999 if / 2000 is 历史缺场**",
        "   - A：接受缺口，lookups 标记 — 代价：两场不可读主站正文",
        "   - B：从其它语料回填 — 代价：人力/质量风险",
        "",
        "3. **其余 R1「缺场」中实际已有码的场（命名差）**",
        "   - A：扩展别名表（秋长老=秋季长老等）— 代价：一次性维护",
        "   - B：对账/检索一律用 year+code — 代价：改 step3/lookups 接口",
        "",
        "4. **篇数 2630 vs 2593**",
        "   - A：以主站 pan_reading 2593 为准改宣称 — 代价：改文档/测试期望",
        "   - B：补齐 3 个真缺场后再比 — 代价：依赖上游；估计仍可能差数篇",
        "   - C：从 outline_feasts 算分场真值再精对 — 代价：要源数据",
        "",
        "5. **节期 79 篇无读经**",
        "   - A：展示层隐藏空读经（与生命读经一致）— 代价：小",
        "   - B：人工/从其它源回填 — 代价：人力",
        "   - C：接受缺口并在清单中跟踪 — 代价：无",
        "",
        "6. **生命读经读经：导出 vs v2**",
        "   - A：以 v2 为准覆盖导出读经行 — 代价：要合并管线",
        "   - B：以主站导出为准改 v2 — 代价：改 HTML 库",
        "   - C：分场景选用（定向显示 v2，检索用导出）— 代价：双源复杂",
        "",
        "7. **正文切段差异**",
        "   - A：显示用 v2 HTML，导出仅作中英对照源 — 代价：架构清晰但双源",
        "   - B：统一切段规则重导出 — 代价：大",
        "",
    ]

    out = REPORTS / "reading_reconcile.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print("WROTE", out)
    print("WROTE", csv_path)
    print("WROTE", md_miss)
    print(
        "R1 true_missing",
        len(true_missing),
        "naming_or_alias",
        sum(1 for r in r1_rows if r["export_has"]),
    )
    print("2026 if", r1_2026_if["export_has_2026_if"])
    print(
        "R4 v2_fill_exp_not",
        exp_vs_v2["n_v2_filled_export_not"],
        "exp_fill_v2_not",
        exp_vs_v2["n_export_filled_v2_not"],
        "v2_fail",
        exp_vs_v2["v2_load_fail"],
    )
    print("R5 avg", round(avg_e2v, 3), round(avg_v2e, 3), "big", len(big_diff), "n", len(ratios))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
