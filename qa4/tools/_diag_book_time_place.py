# -*- coding: utf-8 -*-
"""倪/李文集：时间地点信息摸底探针（只读；不调模型；不查 ES）。

用法：
  python qa4/tools/_diag_book_time_place.py

输出：
  qa4/data/reports/book_time_place_diag.json
  屏幕 SUMMARY 行
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Optional

_TOOLS = Path(__file__).resolve().parent
_QA4 = _TOOLS.parent
_DATA = _QA4 / "data"
_CATALOG = _DATA / "collection" / "collection_catalog.jsonl"
_REPORT = _DATA / "reports" / "book_time_place_diag.json"

ALLOWED = frozenset({"cwwn", "cwwl"})
STAGE = {
    1: "倪柝声弟兄职事",
    2: "李常受第一阶段（1932-1960）",
    3: "李常受第二阶段（1961-1973）",
    4: "李常受第三阶段（1974-1984）",
    5: "李常受第四阶段（1985-1990）",
    6: "高峰阶段（1991-1997）",
}

# 说明类篇题关键词（子串）
PREFACE_MARKERS = (
    "序言",
    "介言",
    "说明",
    "出版说明",
    "前言",
    "编者",
    "出版者",
    "引言",
    "导言",
    "序",  # 最短放后，避免单独匹配时误伤；匹配用 any in title
)

# 宽松时间/地点
RE_TIME_PLACE = [
    re.compile(r"[一二三四五六七八九〇零两]+年"),
    re.compile(r"年.{0,6}月"),
    re.compile(r"讲于"),
    re.compile(r"在.{1,6}(市|城|堂|会所)"),
    re.compile(r"于.{1,8}(讲|举行|召开)"),
]

# 篇开头「年月日+地点」宽松模式（用于第3问）
RE_HEAD_TP = re.compile(
    r"(?:"
    r"[一二三四五六七八九〇零两\d]{2,6}年"
    r".{0,12}?"
    r"(?:[一二三四五六七八九〇零两\d]{1,3}月)?"
    r".{0,12}?"
    r"(?:[一二三四五六七八九〇零两\d]{1,3}日)?"
    r".{0,20}?"
    r"(?:于|在|讲于)"
    r".{1,20}"
    r")"
)

# 倪篇题：括号内含「年」且含逗号/顿号（年月，地点）
RE_CWWN_TITLE_PAREN = re.compile(
    r"[（(][^）)]*年[^）)]*[，,][^）)]*[）)]"
)
# 倪篇题：含「…年…月…」并邻接地名/聚会字样（非严格括号）
RE_CWWN_TITLE_YEAR_PLACE = re.compile(
    r"[一二三四五六七八九〇零两\d]{2,6}年.{0,6}月.{0,20}(?:福州|上海|鼓岭|聚会|谈话)"
)

# 李篇题：同时含「年」与已知地名（避免仅书名年份误伤）
RE_CWWL_TITLE_YEAR = re.compile(r"[一二三四五六七八九〇零两\d]{2,6}年|(?:19|20)\d{2}年")

RE_BOOK_EVENT = re.compile(r"(特会|训练|大会|研习|座谈会)")

# 书名/篇题用地名表（仅字面；未出现在表中的地名本探针不认）
PLACE_TOKENS = (
    "鼓岭", "瓦伦", "沙加缅度", "俄亥俄",
    "台北", "台中", "台南", "高雄", "旧金山", "洛杉矶", "安那翰", "纽约", "伦敦",
    "马尼拉", "雅加达", "新加坡", "首尔", "汉城", "东京", "大阪", "香港", "曼谷",
    "吉隆坡", "墨尔本", "悉尼", "奥克兰", "多伦多", "温哥华", "波士顿", "芝加哥",
    "达拉斯", "休斯敦", "西雅图", "波特兰", "伯克利", "尔湾", "富勒顿",
    "福州", "上海", "南京", "杭州", "北京", "天津", "广州", "武汉", "成都",
    "重庆", "厦门", "烟台", "青岛", "大连", "沈阳", "哈尔滨", "长沙", "南昌",
    "昆明", "贵阳", "西安", "兰州", "菲律宾", "印尼", "日本", "韩国",
    "加州", "美国", "英国", "欧洲", "亚洲", "非洲", "澳洲", "纽西兰", "新西兰",
    "加拿大", "巴西", "墨西哥", "德国", "法国",
)


def load_catalog() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with _CATALOG.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            if r.get("kind") not in ALLOWED:
                continue
            g = int(r.get("group") or 0)
            if g not in STAGE:
                continue
            rows.append(r)
    return rows


def read_msg(path_rel: str) -> Optional[dict[str, Any]]:
    fp = _DATA / path_rel
    if not fp.is_file():
        return None
    return json.loads(fp.read_text(encoding="utf-8"))


def block_preview(b: dict[str, Any], n: int = 40) -> dict[str, Any]:
    zh = str(b.get("zh") or "")
    return {"type": b.get("type"), "zh40": zh[:n]}


def is_preface_title(title: str) -> bool:
    t = title or ""
    # 「序」单独：整题等于序，或以序/序言等开头或含明确词
    for m in ("序言", "介言", "说明", "出版说明", "前言", "编者", "出版者", "引言", "导言"):
        if m in t:
            return True
    if t.strip() in {"序", "序一", "序二", "序三"}:
        return True
    if t.startswith("序") and len(t) <= 6:
        return True
    if "序" in t and any(x in t for x in ("出版", "编者", "中文", "英文", "译本")):
        return True
    # 含「序」且较短
    if "序" in t and len(t) <= 12:
        return True
    return False


def find_tp_spans(text: str) -> list[str]:
    hits: list[str] = []
    for rx in RE_TIME_PLACE:
        for m in rx.finditer(text):
            # 扩一点上下文，截 60 字
            start = max(0, m.start() - 10)
            end = min(len(text), m.end() + 30)
            frag = text[start:end].replace("\n", "")
            if len(frag) > 60:
                frag = frag[:60]
            if frag and frag not in hits:
                hits.append(frag)
    return hits


def head_blocks_text(blocks: list[dict[str, Any]], n: int = 3) -> str:
    parts: list[str] = []
    for b in (blocks or [])[:n]:
        if isinstance(b, dict):
            parts.append(str(b.get("zh") or ""))
    return "\n".join(parts)


def book_has_event_and_place(book_title: str) -> bool:
    if not RE_BOOK_EVENT.search(book_title):
        return False
    return any(p in book_title for p in PLACE_TOKENS)


def places_in(text: str) -> list[str]:
    return [p for p in PLACE_TOKENS if p in (text or "")]


def extract_head_tp(text: str) -> Optional[str]:
    m = RE_HEAD_TP.search(text)
    if not m:
        return None
    frag = m.group(0).replace("\n", "")
    return frag[:60]


def verify_cmd(path: str, snippet: str) -> str:
    key = (snippet or "")[:10].replace('"', "")
    return f'Select-String -Path "{path}" -Pattern "{key}" -SimpleMatch -Encoding UTF8'


def main() -> int:
    rows = load_catalog()
    books: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows:
        key = (str(r["kind"]), str(r["book_title"]))
        if key not in books:
            books[key] = {
                "kind": r["kind"],
                "book_title": r["book_title"],
                "group": int(r["group"]),
                "year": r.get("year"),
                "year_end": r.get("year_end"),
                "msgs": [],
            }
        books[key]["msgs"].append(r)

    # ---- 1 全量扫 type + 抽样篇 ----
    type_counter: Counter[str] = Counter()
    field_names: set[str] = set()
    missing_files = 0
    sample_targets = {1: None, 2: None, 4: None, 6: None}  # 倪、李一、李三、高峰

    # 说明类
    preface_msgs: list[dict[str, Any]] = []
    preface_books: set[tuple[str, str]] = set()

    # 第3问：开头模式
    head_stats = {g: {"msgs": 0, "hit": 0} for g in STAGE}
    head_examples: list[dict[str, Any]] = []

    # 第4问篇题
    cwwn_title_paren = {"n": 0, "hit": 0, "examples": []}
    cwwn_title_year_place = {"n": 0, "hit": 0, "examples": []}
    cwwl_title_tp = {"n": 0, "hit": 0, "examples": []}

    # 第2问原句
    preface_tp_books: set[tuple[str, str]] = set()
    preface_sentences: list[dict[str, Any]] = []
    preface_samples_by_stage: dict[int, list[dict[str, Any]]] = defaultdict(list)

    # 按书聚合（第6问）：从各篇开头抽时间地点串
    book_head_labels: dict[tuple[str, str], list[str]] = defaultdict(list)

    print(f"catalog ni/li msgs={len(rows)} books={len(books)}")

    for i, r in enumerate(rows):
        data = read_msg(str(r.get("path") or ""))
        if data is None:
            missing_files += 1
            continue
        field_names.update(data.keys())
        blocks = [b for b in (data.get("blocks") or []) if isinstance(b, dict)]
        for b in blocks:
            type_counter[str(b.get("type") or "")] += 1

        g = int(r["group"])
        kind = str(r["kind"])
        mt = str(r.get("message_title") or "")
        bt = str(r.get("book_title") or "")
        key = (kind, bt)
        path_abs = str(_DATA / str(r["path"]).replace("/", "\\"))

        # 抽样一篇/阶段：优先 message_number==0 且说明类；否则第0篇
        if g in sample_targets and sample_targets[g] is None:
            want = False
            if g in (4, 6) and mt.strip() in {"说明", "介言", "序言"}:
                want = True
            elif g == 2 and (mt.strip() in {"说明", "介言"} or "引言" in mt):
                want = int(r.get("message_number") or -1) <= 1
            elif g == 1 and int(r.get("message_number") or -1) == 0:
                want = True
            if want:
                sample_targets[g] = {
                    "id": r.get("id"),
                    "path": r.get("path"),
                    "path_abs": path_abs,
                    "book_title": bt,
                    "message_title": mt,
                    "group": g,
                    "stage": STAGE[g],
                    "first5": [block_preview(b) for b in blocks[:5]],
                }

        # 说明类
        if is_preface_title(mt):
            preface_msgs.append(r)
            preface_books.add(key)
            # 正文开头 200 字
            body = "".join(str(b.get("zh") or "") for b in blocks[:12])
            body200 = body[:200]
            if len(preface_samples_by_stage[g]) < 3:
                # 每阶段最多记若干本（按书去重）
                if not any(s["book_title"] == bt for s in preface_samples_by_stage[g]):
                    preface_samples_by_stage[g].append(
                        {
                            "book_title": bt,
                            "message_title": mt,
                            "path": r.get("path"),
                            "path_abs": path_abs,
                            "body200": body200,
                            "verify": verify_cmd(path_abs, body200[:10] if body200 else mt[:10]),
                        }
                    )
            spans = find_tp_spans(body)
            if spans:
                preface_tp_books.add(key)
                for s in spans:
                    if len(preface_sentences) < 10:
                        preface_sentences.append(
                            {
                                "sentence": s,
                                "path": r.get("path"),
                                "path_abs": path_abs,
                                "book_title": bt,
                                "message_title": mt,
                                "verify": verify_cmd(path_abs, s[:10]),
                            }
                        )

        # 第3问：前3块
        head = head_blocks_text(blocks, 3)
        head_stats[g]["msgs"] += 1
        ht = extract_head_tp(head)
        if ht:
            head_stats[g]["hit"] += 1
            book_head_labels[key].append(ht)
            if len(head_examples) < 10:
                head_examples.append(
                    {
                        "sentence": ht,
                        "path": r.get("path"),
                        "path_abs": path_abs,
                        "book_title": bt,
                        "message_title": mt,
                        "group": g,
                        "stage": STAGE[g],
                        "verify": verify_cmd(path_abs, ht[:10]),
                    }
                )
        else:
            book_head_labels[key].append("")  # 占位：该篇无

        # 第4问篇题
        if kind == "cwwn":
            cwwn_title_paren["n"] += 1
            cwwn_title_year_place["n"] += 1
            if RE_CWWN_TITLE_PAREN.search(mt):
                cwwn_title_paren["hit"] += 1
                if len(cwwn_title_paren["examples"]) < 5:
                    cwwn_title_paren["examples"].append(
                        {
                            "message_title": mt,
                            "book_title": bt,
                            "path": r.get("path"),
                            "path_abs": path_abs,
                            "verify": verify_cmd(path_abs, mt[:10]),
                        }
                    )
            if RE_CWWN_TITLE_YEAR_PLACE.search(mt):
                cwwn_title_year_place["hit"] += 1
                if len(cwwn_title_year_place["examples"]) < 5:
                    cwwn_title_year_place["examples"].append(
                        {
                            "message_title": mt,
                            "book_title": bt,
                            "path": r.get("path"),
                            "path_abs": path_abs,
                            "verify": verify_cmd(path_abs, mt[:10]),
                        }
                    )
        else:
            cwwl_title_tp["n"] += 1
            # 篇题同时含「年」与地名表中词（不用书名顶替篇题的年份误报）
            if RE_CWWL_TITLE_YEAR.search(mt) and places_in(mt):
                cwwl_title_tp["hit"] += 1
                if len(cwwl_title_tp["examples"]) < 5:
                    cwwl_title_tp["examples"].append(
                        {
                            "message_title": mt,
                            "book_title": bt,
                            "path": r.get("path"),
                            "path_abs": path_abs,
                            "places": places_in(mt),
                            "verify": verify_cmd(path_abs, mt[:10]),
                        }
                    )

        if (i + 1) % 1000 == 0:
            print(f"  scanned {i+1}/{len(rows)}")

    # 补齐尚未抽到的阶段样本（任意一篇）
    for r in rows:
        g = int(r["group"])
        if g in sample_targets and sample_targets[g] is None:
            data = read_msg(str(r.get("path") or ""))
            if not data:
                continue
            blocks = [b for b in (data.get("blocks") or []) if isinstance(b, dict)]
            path_abs = str(_DATA / str(r["path"]).replace("/", "\\"))
            sample_targets[g] = {
                "id": r.get("id"),
                "path": r.get("path"),
                "path_abs": path_abs,
                "book_title": r.get("book_title"),
                "message_title": r.get("message_title"),
                "group": g,
                "stage": STAGE[g],
                "first5": [block_preview(b) for b in blocks[:5]],
            }

    # 第5问书名
    event_place_books: list[dict[str, Any]] = []
    for key, info in books.items():
        bt = info["book_title"]
        if book_has_event_and_place(bt):
            event_place_books.append(
                {
                    "book_title": bt,
                    "kind": info["kind"],
                    "group": info["group"],
                    "stage": STAGE[info["group"]],
                }
            )

    # 第6问按书聚合
    agg = {"single": [], "multi_or_range": [], "none": []}
    for key, labels in book_head_labels.items():
        nonempty = [x for x in labels if x]
        info = books[key]
        item = {
            "book_title": info["book_title"],
            "kind": info["kind"],
            "group": info["group"],
            "n_msgs": len(info["msgs"]),
            "n_head_hits": len(nonempty),
            "unique_labels": sorted(set(nonempty))[:8],
        }
        if not nonempty:
            agg["none"].append(item)
        elif len(set(nonempty)) == 1:
            agg["single"].append(item)
        else:
            agg["multi_or_range"].append(item)

    # 第7问三类
    # ① 明确时间地点：书名活动+地名，或篇题括号，或开头模式单一
    # ② 只有时间：catalog year/year_end 或书名年份，但无地点证据
    # ③ 都没有
    re_year_in_title = re.compile(r"(?:一九|二零|[12]\d{3}).{0,6}年|(?:19|20)\d{2}")

    class1: list[dict[str, Any]] = []
    class2: list[dict[str, Any]] = []
    class3: list[dict[str, Any]] = []

    # 书是否有篇题括号/开头命中
    books_with_title_tp: set[tuple[str, str]] = set()
    for r in rows:
        mt = str(r.get("message_title") or "")
        key = (str(r["kind"]), str(r["book_title"]))
        if r["kind"] == "cwwn" and (
            RE_CWWN_TITLE_PAREN.search(mt) or RE_CWWN_TITLE_YEAR_PLACE.search(mt)
        ):
            books_with_title_tp.add(key)
        if r["kind"] == "cwwl" and RE_CWWL_TITLE_YEAR.search(mt) and places_in(mt):
            books_with_title_tp.add(key)

    event_set = {(b["kind"], b["book_title"]) for b in event_place_books}
    single_set = {(b["kind"], b["book_title"]) for b in agg["single"]}

    for key, info in books.items():
        bt = info["book_title"]
        reasons: list[str] = []
        has_place_time = False
        if key in event_set:
            has_place_time = True
            reasons.append("书名含活动名+地名")
        if key in books_with_title_tp:
            has_place_time = True
            reasons.append("篇题含时间/地点表达")
        if key in single_set:
            has_place_time = True
            reasons.append("各篇开头模式聚合为单一时间地点")
        has_year = False
        if info.get("year") is not None:
            has_year = True
        if re_year_in_title.search(bt):
            has_year = True
        item = {
            "book_title": bt,
            "kind": info["kind"],
            "group": info["group"],
            "stage": STAGE[info["group"]],
            "year": info.get("year"),
            "year_end": info.get("year_end"),
            "reasons": reasons,
        }
        if has_place_time:
            class1.append(item)
        elif has_year:
            class2.append(item)
        else:
            class3.append(item)

    report = {
        "meta": {
            "catalog": str(_CATALOG),
            "n_msgs": len(rows),
            "n_books": len(books),
            "missing_files": missing_files,
            "field_names": sorted(field_names),
            "block_type_counts": dict(type_counter),
        },
        "q1_samples": {str(k): v for k, v in sample_targets.items()},
        "q2_preface": {
            "n_msgs": len(preface_msgs),
            "n_books": len(preface_books),
            "n_books_total": len(books),
            "pct_books": round(100.0 * len(preface_books) / max(1, len(books)), 2),
            "n_books_with_tp_in_body": len(preface_tp_books),
            "samples_by_stage": {str(k): v for k, v in preface_samples_by_stage.items()},
            "sentences": preface_sentences,
        },
        "q3_head": {
            "by_stage": {
                str(g): {
                    "stage": STAGE[g],
                    "msgs": head_stats[g]["msgs"],
                    "hit": head_stats[g]["hit"],
                    "pct": round(
                        100.0 * head_stats[g]["hit"] / max(1, head_stats[g]["msgs"]), 2
                    ),
                }
                for g in STAGE
            },
            "examples": head_examples,
        },
        "q4_title": {
            "cwwn_paren_year_comma_place": {
                "n": cwwn_title_paren["n"],
                "hit": cwwn_title_paren["hit"],
                "pct": round(
                    100.0 * cwwn_title_paren["hit"] / max(1, cwwn_title_paren["n"]), 2
                ),
                "examples": cwwn_title_paren["examples"],
            },
            "cwwn_year_month_place_loose": {
                "n": cwwn_title_year_place["n"],
                "hit": cwwn_title_year_place["hit"],
                "pct": round(
                    100.0
                    * cwwn_title_year_place["hit"]
                    / max(1, cwwn_title_year_place["n"]),
                    2,
                ),
                "examples": cwwn_title_year_place["examples"],
            },
            "cwwl_year_and_place_token": {
                "n": cwwl_title_tp["n"],
                "hit": cwwl_title_tp["hit"],
                "pct": round(
                    100.0 * cwwl_title_tp["hit"] / max(1, cwwl_title_tp["n"]), 2
                ),
                "examples": cwwl_title_tp["examples"],
            },
        },
        "q5_book_event_place": {
            "n": len(event_place_books),
            "examples20": event_place_books[:20],
            "note": "活动名(特会|训练|大会|研习|座谈会)且书名含 PLACE_TOKENS 中任一词；不足20则全列",
        },
        "q6_agg": {
            "single": len(agg["single"]),
            "multi_or_range": len(agg["multi_or_range"]),
            "none": len(agg["none"]),
            "examples_single3": agg["single"][:3],
            "examples_multi3": agg["multi_or_range"][:3],
            "examples_none3": agg["none"][:3],
        },
        "q7_classes": {
            "n_books": len(books),
            "class1_clear_tp": len(class1),
            "class2_year_only": len(class2),
            "class3_none": len(class3),
            "examples_class1": class1[:3],
            "examples_class2": class2[:3],
            "examples_class3": class3[:3],
        },
    }

    _REPORT.parent.mkdir(parents=True, exist_ok=True)
    _REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SUMMARY", json.dumps({
        "books": len(books),
        "msgs": len(rows),
        "types": dict(type_counter),
        "preface_msgs": len(preface_msgs),
        "preface_books": len(preface_books),
        "event_place_books": len(event_place_books),
        "agg": {k: len(v) if isinstance(v, list) else v for k, v in [
            ("single", agg["single"]),
            ("multi", agg["multi_or_range"]),
            ("none", agg["none"]),
        ]},
        "class": {
            "c1": len(class1),
            "c2": len(class2),
            "c3": len(class3),
        },
        "report": str(_REPORT),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
