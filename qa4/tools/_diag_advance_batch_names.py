# -*- coding: utf-8 -*-
"""87 name 批量提问 + 简称只读探测 + 口语问法批量（不调模型，不经 HTTP）。

单条探测：
  python qa4/tools/_diag_advance_batch_names.py --q "问句"

仅跑简称：
  python qa4/tools/_diag_advance_batch_names.py --short-forms

口语问法（领导用）：
  python qa4/tools/_diag_advance_batch_names.py --colloquial

输出：qa4/data/advance_books/batch_test/
  batch_names.csv / summary.txt / short_forms.csv / short_forms_summary.txt
  questions_colloquial.txt / colloquial_results.csv / by_title.csv / colloquial_summary.txt
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

_QA4 = Path(__file__).resolve().parents[1]
_BACKEND = _QA4 / "backend"
for p in (_BACKEND, _QA4 / "tools"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from advance.catalog import get_entries, reset_catalog  # noqa: E402
from advance.parse import match_advance_question  # noqa: E402
from advance.query import resolve_advance  # noqa: E402
from pipeline.step03_rules import apply_rule_plan  # noqa: E402

NAME_CSV = _QA4 / "data" / "advance_books" / "name_to_title.csv"
OUT_DIR = _QA4 / "data" / "advance_books" / "batch_test"
OUT_CSV = OUT_DIR / "batch_names.csv"
OUT_SUMMARY = OUT_DIR / "summary.txt"
OUT_SHORT = OUT_DIR / "short_forms.csv"
OUT_SHORT_SUMMARY = OUT_DIR / "short_forms_summary.txt"
OUT_COLLOQUIAL_Q = OUT_DIR / "questions_colloquial.txt"
OUT_COLLOQUIAL_CSV = OUT_DIR / "colloquial_results.csv"
OUT_BY_TITLE = OUT_DIR / "by_title.csv"
OUT_COLLOQUIAL_SUMMARY = OUT_DIR / "colloquial_summary.txt"

COLLOQUIAL_TEMPLATES = (
    "在职事信息里，{X}是怎么进展的？",
    "已过所有的信息当中，{X}怎么进展？",
    "关于{X}的真理，在职事信息和节期纲目里，是怎么进展的？",
    "我想了解一下，在已过的信息里，{X}是怎么发展的？",
    "请问在主恢复的信息里，{X}的亮光一路是怎么进展的？",
    "从倪弟兄到李弟兄，{X}是怎样一步步进展的？",
    "{X}这个启示，在职事信息里怎么发展？",
    "能不能说说{X}在各个阶段的进展？",
    "{X}在不同时期的信息里有什么进展？",
)

FANCI_WORDS = (
    "生命",
    "圣经",
    "身体",
    "基督的身体",
    "恢复",
    "职事",
    "事奉",
    "工作",
    "神人生活",
)

MANUAL = [
    ("召会生活", "关于召会生活的发展", 1),
    ("基督的身体", "关于基督的身体的发展", 7),
]

_SHORT_PREFIXES = (
    "基督身体的",
    "基督的",
    "神的",
    "生命的",
    "召会的",
    "新的",
    "主的",
    "主恢复的",
    "圣经的",
    "圣经中的",
    "团体的",
    "祭司体系的",
    "高峰的",
    "时代的",
    "新约的",
)


def _split_titles(raw: str) -> list[str]:
    s = (raw or "").strip()
    if not s:
        return []
    parts = [p.strip() for p in s.replace(",", "、").split("、")]
    return [p for p in parts if p]


def _run_one(question: str) -> tuple[str | None, list[str], str]:
    topic = match_advance_question(question)
    if not topic:
        return None, [], ""
    res = resolve_advance(question, topic)
    titles = [h.title for h in (res.hits or [])]
    return topic, titles, res.match_path or ""


def _fazhan_to_jinzhan(q: str) -> str:
    return (q or "").replace("发展", "进展")


def _print_one(question: str) -> None:
    reset_catalog()
    topic = match_advance_question(question)
    if not topic:
        print(f"问句: {question}")
        print("触发: 否")
        print("主题: —")
        print("命中: （无）")
        print("路径: —")
        return
    res = resolve_advance(question, topic)
    titles = [h.title for h in (res.hits or [])]
    print(f"问句: {question}")
    print("触发: 是")
    print(f"门闩主题: {topic}")
    print(f"检索主题: {res.topic or topic}")
    print(f"命中: {'；'.join(titles) if titles else '（无）'}（{len(titles)} 篇）")
    print(f"路径: {res.match_path or '—'}")


def _short_forms_for_title(title: str) -> list[str]:
    """从篇题生成可能的简称（只读探测用，不改表）。"""
    t = (title or "").strip()
    if not t:
        return []
    cands: list[str] = []
    # 去常见前缀
    for pref in _SHORT_PREFIXES:
        if t.startswith(pref) and len(t) > len(pref):
            cands.append(t[len(pref) :])
    # 去所有「的」
    no_de = t.replace("的", "")
    if no_de and no_de != t:
        cands.append(no_de)
    # 破折号后半 / 前半
    if "—" in t:
        left, right = t.split("—", 1)
        if left.strip():
            cands.append(left.strip())
        if right.strip():
            cands.append(right.strip())
    # 「与」两侧
    if "与" in t:
        for part in t.split("与"):
            p = part.strip()
            if p and p != t:
                cands.append(p)
                for pref in _SHORT_PREFIXES:
                    if p.startswith(pref) and len(p) > len(pref):
                        cands.append(p[len(pref) :])
    # 去重保序；去掉过短、等于原题、含空格
    out: list[str] = []
    seen: set[str] = set()
    for c in cands:
        c = re.sub(r"^[的]+|[的]+$", "", c.strip())
        if len(c) < 2 or c == t or c in seen:
            continue
        seen.add(c)
        out.append(c)
    return out


def run_short_forms() -> int:
    reset_catalog()
    entries = get_entries()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    rows_out: list[dict[str, str]] = []
    # 同一简称可能来自多题：各跑一次，行内注明来源
    for e in entries:
        title = str(e.get("title") or "").strip()
        if not title:
            continue
        for short in _short_forms_for_title(title):
            q = f"关于{short}的发展"
            topic, hits, path = _run_one(q)
            rows_out.append(
                {
                    "简称": short,
                    "来自题目": title,
                    "命中篇数": str(len(hits)),
                    "命中条目": "；".join(hits),
                    "路径": path or ("—" if topic else "未触发"),
                }
            )

    with OUT_SHORT.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(
            f, fieldnames=["简称", "来自题目", "命中篇数", "命中条目", "路径"]
        )
        w.writeheader()
        for row in rows_out:
            w.writerow(row)

    zero = [r for r in rows_out if int(r["命中篇数"]) == 0]
    other = []
    for r in rows_out:
        n = int(r["命中篇数"])
        if n == 0:
            continue
        src = r["来自题目"]
        hits = r["命中条目"].split("；") if r["命中条目"] else []
        if src not in hits:
            other.append(r)

    lines = [
        "=== 简称只读探测 summary ===",
        f"总探测行数={len(rows_out)}",
        f"命中 0 篇={len(zero)}",
        f"命中了但未含来源题目={len(other)}",
        "",
        "【命中 0 篇的简称】",
    ]
    for r in zero:
        lines.append(f"  - {r['简称']}（来自 {r['来自题目']}）")
    lines.append("")
    lines.append("【命中了别的题目的简称】（命中列表不含来源篇题）")
    for r in other:
        lines.append(
            f"  - {r['简称']}（来自 {r['来自题目']}）→ {r['命中条目']}（{r['命中篇数']}）"
        )
    text = "\n".join(lines) + "\n"
    OUT_SHORT_SUMMARY.write_text(text, encoding="utf-8")
    print(text)
    print(f"Wrote {OUT_SHORT}")
    print(f"Wrote {OUT_SHORT_SUMMARY}")
    return 0


def run_batch() -> int:
    reset_catalog()
    rows_in = list(csv.DictReader(NAME_CSV.open(encoding="utf-8-sig")))
    if len(rows_in) != 87:
        print(f"WARN: name_to_title.csv 行数={len(rows_in)}（期望 87）", file=sys.stderr)

    name_to_title = {r["name"].strip(): r.get("title", "").strip() for r in rows_in}
    out_rows: list[dict[str, str]] = []

    for r in rows_in:
        name = r["name"].strip()
        mapped = r.get("title", "").strip()
        q_fazhan = f"关于{name}的发展"
        q_jinzhan = _fazhan_to_jinzhan(q_fazhan)

        topic_f, hits_f, path_f = _run_one(q_fazhan)
        topic_j, hits_j, path_j = _run_one(q_jinzhan)
        mapped_titles = set(_split_titles(mapped))
        has_own = (
            "是" if mapped_titles and any(t in mapped_titles for t in hits_f) else "否"
        )
        same = hits_f == hits_j

        out_rows.append(
            {
                "name": name,
                "question": q_fazhan,
                "对应title": mapped,
                "命中篇数": str(len(hits_f)),
                "命中条目": "；".join(hits_f),
                "含本名对应条目": has_own,
                "手动对照": "否",
                "_发展触发": "是" if topic_f else "否",
                "_发展主题": topic_f or "",
                "_发展路径": path_f,
                "_进展主题": topic_j or "",
                "_进展命中篇数": str(len(hits_j)),
                "_进展命中条目": "；".join(hits_j),
                "_进展路径": path_j,
                "_发展进展一致": "是" if same else "否",
            }
        )

    for name, q_fazhan, _expected in MANUAL:
        mapped = name_to_title.get(name, "")
        q_jinzhan = _fazhan_to_jinzhan(q_fazhan)
        topic_f, hits_f, path_f = _run_one(q_fazhan)
        topic_j, hits_j, path_j = _run_one(q_jinzhan)
        mapped_titles = set(_split_titles(mapped))
        if mapped_titles:
            has_own = "是" if any(t in mapped_titles for t in hits_f) else "否"
        else:
            has_own = "是" if name in hits_f else "否"
        same = hits_f == hits_j

        existing = next(
            (x for x in out_rows if x["name"] == name and x["手动对照"] == "否"), None
        )
        row = {
            "name": name,
            "question": q_fazhan,
            "对应title": mapped,
            "命中篇数": str(len(hits_f)),
            "命中条目": "；".join(hits_f),
            "含本名对应条目": has_own,
            "手动对照": "是",
            "_发展触发": "是" if topic_f else "否",
            "_发展主题": topic_f or "",
            "_发展路径": path_f,
            "_进展主题": topic_j or "",
            "_进展命中篇数": str(len(hits_j)),
            "_进展命中条目": "；".join(hits_j),
            "_进展路径": path_j,
            "_发展进展一致": "是" if same else "否",
        }
        if existing:
            existing.update(row)
        else:
            out_rows.append(row)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "name",
        "question",
        "对应title",
        "命中篇数",
        "命中条目",
        "含本名对应条目",
        "手动对照",
    ]
    with OUT_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        for row in out_rows:
            w.writerow(row)

    counts = Counter(int(r["命中篇数"]) for r in out_rows)
    zero_names = [r["name"] for r in out_rows if int(r["命中篇数"]) == 0]
    no_own = [r["name"] for r in out_rows if r["含本名对应条目"] == "否"]
    # 87 name 行（手动「基督的身体」可能另附）
    name_rows = [r for r in out_rows if r["name"] in name_to_title]
    no_own_87 = [r["name"] for r in name_rows if r["含本名对应条目"] == "否"]
    top10 = sorted(out_rows, key=lambda r: (-int(r["命中篇数"]), r["name"]))[:10]

    fazhan_triggered = sum(1 for r in out_rows if r["_发展触发"] == "是")
    same_n = sum(1 for r in out_rows if r["_发展进展一致"] == "是")
    diff_names = [r["name"] for r in out_rows if r["_发展进展一致"] == "否"]

    lines: list[str] = []
    lines.append("=== 进展批量 name 测试 summary ===")
    lines.append("")
    lines.append("【路径说明】")
    lines.append(
        "  门闩: advance.parse.match_advance_question  （「进展」或收尾「发展」）"
    )
    lines.append(
        "  检索: advance.query.resolve_advance + co_bring.csv 同时带出（只一层）"
    )
    lines.append("  整条规则路径不调用模型；本探针也不调模型、不经 HTTP。")
    lines.append("")
    lines.append("【发展形式触发】")
    lines.append(f"  发展形式触发数={fazhan_triggered}/{len(out_rows)}")
    lines.append(
        f"  发展形式与进展形式命中的篇完全一致的 name 数={same_n}/{len(out_rows)}"
    )
    if diff_names:
        lines.append(f"  不一致的 name（{len(diff_names)}）：")
        for n in diff_names:
            r = next(x for x in out_rows if x["name"] == n)
            lines.append(
                f"    - {n}: 发展[{r['命中条目'] or '（无）'}]"
                f" vs 进展[{r['_进展命中条目'] or '（无）'}]"
            )
    else:
        lines.append("  不一致的 name：无")
    lines.append("")
    lines.append("【命中篇数分布】（发展形式）")
    for n in sorted(counts):
        lines.append(f"  {n} 篇: {counts[n]} 个 name")
    lines.append("")
    lines.append(f"【命中 0 篇】共 {len(zero_names)} 个")
    for n in zero_names:
        lines.append(f"  - {n}")
    lines.append("")
    lines.append(
        f"【含本名对应条目=否】共 {len(no_own)} 个"
        f"（其中 87 name 内 {len(no_own_87)} 个）"
    )
    for n in no_own:
        lines.append(f"  - {n}")
    lines.append("")
    lines.append("【命中最多前 10】")
    for i, r in enumerate(top10, 1):
        lines.append(f"  {i}. {r['name']}: {r['命中篇数']} 篇")
    lines.append("")
    lines.append("【手动对照】")
    for name, q_user, expected in MANUAL:
        row = next(r for r in out_rows if r["name"] == name and r["手动对照"] == "是")
        n_f = int(row["命中篇数"])
        ok = "一致" if n_f == expected else "不一致"
        lines.append(f"  问句: {q_user}")
        lines.append(f"    发展形式命中: {n_f} 篇 | 期望 {expected} | {ok}")
        lines.append(
            f"    进展形式命中: {row['_进展命中篇数']} 篇 | 与发展一致: {row['_发展进展一致']}"
        )
        lines.append(f"    命中条目: {row['命中条目'] or '（无）'}")
        lines.append(f"    路径: {row['_发展路径'] or '—'}")

    text = "\n".join(lines) + "\n"
    OUT_SUMMARY.write_text(text, encoding="utf-8")
    print(text)
    print(f"Wrote {OUT_CSV}")
    print(f"Wrote {OUT_SUMMARY}")
    return 0


def _unique_titles_from_name_csv() -> list[str]:
    """name_to_title.csv 展开顿号后的 83 个不重复 title（保序）。"""
    rows = list(csv.DictReader(NAME_CSV.open(encoding="utf-8-sig")))
    out: list[str] = []
    seen: set[str] = set()
    for r in rows:
        for t in _split_titles(r.get("title") or ""):
            if t not in seen:
                seen.add(t)
                out.append(t)
    return out


def _load_short_forms_index() -> tuple[dict[str, list[str]], dict[str, list[str]], set[str]]:
    """返回 (title→简称列表, 简称→来源题目列表, 全部进展题目名)。"""
    by_title: dict[str, list[str]] = defaultdict(list)
    by_short: dict[str, list[str]] = defaultdict(list)
    if OUT_SHORT.is_file():
        for r in csv.DictReader(OUT_SHORT.open(encoding="utf-8-sig")):
            title = (r.get("来自题目") or "").strip()
            short = (r.get("简称") or "").strip()
            if not title or not short:
                continue
            if short not in by_title[title]:
                by_title[title].append(short)
            if title not in by_short[short]:
                by_short[short].append(title)
    reset_catalog()
    all_titles = {str(e.get("title") or "").strip() for e in get_entries()}
    all_titles.discard("")
    return dict(by_title), dict(by_short), all_titles


def _pick_x_for_title(
    title: str,
    by_title: dict[str, list[str]],
    by_short: dict[str, list[str]],
    all_titles: set[str],
) -> str:
    """选口语 {X}：优先 unambiguous 简称，否则原名。"""
    for short in by_title.get(title, []):
        sources = by_short.get(short, [])
        if len(sources) > 1:
            continue  # 多题共用 → 歧义
        if short in all_titles and short != title:
            continue  # 简称本身是另一篇题名 → 歧义
        return short
    return title


def _build_colloquial_questions() -> list[tuple[str, str, str]]:
    """返回 [(类别, 题目, 问句), ...] 共 92 条。"""
    by_title, by_short, all_titles = _load_short_forms_index()
    titles = _unique_titles_from_name_csv()
    if len(titles) != 83:
        print(f"WARN: 期望 83 个不重复 title，实际 {len(titles)}", file=sys.stderr)
    items: list[tuple[str, str]] = [("题目", t) for t in titles]
    items.extend(("泛词", w) for w in FANCI_WORDS)
    rows: list[tuple[str, str, str]] = []
    for i, (cat, subject) in enumerate(items):
        tmpl = COLLOQUIAL_TEMPLATES[i % len(COLLOQUIAL_TEMPLATES)]
        if cat == "题目":
            x = _pick_x_for_title(subject, by_title, by_short, all_titles)
        else:
            x = subject
        q = tmpl.replace("{X}", x)
        rows.append((cat, subject, q))
    return rows


def _context_extra_hits(question: str, x_used: str, hit_titles: list[str]) -> list[str]:
    """命中篇题名出现在问句「非 X」上下文中 → 视为模板带出的额外命中。"""
    # 去掉第一处 X，剩余视为模板脚手架
    ctx = question.replace(x_used, "\0", 1).replace("\0", "")
    extras: list[str] = []
    for t in hit_titles:
        if t and t in ctx:
            extras.append(t)
    return extras


def _infer_x_used(question: str, subject: str, cat: str) -> str:
    """从已生成问句反推填入的 {X}（用于上下文分析）。"""
    if cat == "泛词":
        return subject
    # 对 83 题目：在 9 模板里找能还原的 X
    for tmpl in COLLOQUIAL_TEMPLATES:
        if "{X}" not in tmpl:
            continue
        left, right = tmpl.split("{X}", 1)
        if question.startswith(left) and question.endswith(right):
            return question[len(left) : len(question) - len(right) if right else None]
    return subject


class _EmptyDeps:
    cfg = {"rule_preplan_enabled": True}
    bible = None
    lyrics_index = None
    lookups = None


def run_colloquial() -> int:
    """生成口语问句、跑门闩+检索、写结果与汇总。"""
    reset_catalog()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    qrows = _build_colloquial_questions()

    # 1) questions file
    with OUT_COLLOQUIAL_Q.open("w", encoding="utf-8", newline="\n") as f:
        for cat, subject, q in qrows:
            f.write(f"{cat}|{subject}|{q}\n")

    # 2) run each question as-is
    result_rows: list[dict[str, str]] = []
    for i, (cat, subject, q) in enumerate(qrows, 1):
        gate = match_advance_question(q)
        triggered = "是" if gate else "否"
        gate_topic = gate or ""
        hit_titles: list[str] = []
        path = ""
        resolve_topic = ""
        if gate:
            res = resolve_advance(q, gate)
            hit_titles = [h.title for h in (res.hits or [])]
            path = res.match_path or ""
            resolve_topic = res.topic or gate
        out = apply_rule_plan(q, q, _EmptyDeps())
        src = getattr(out.plan, "source", None) if out.plan else None
        short_circuit = "是" if (out.skip_llm and src == "advance_rule") else "否"

        result_rows.append(
            {
                "序号": str(i),
                "类别": cat,
                "题目": subject,
                "问句": q,
                "触发": triggered,
                "门闩主题": gate_topic,
                "检索主题": resolve_topic,
                "命中篇数": str(len(hit_titles)),
                "命中条目": "；".join(hit_titles),
                "路径": path if path else ("—" if not gate else ""),
                "是否短路": short_circuit,
                "_hits": hit_titles,
            }
        )

    with OUT_COLLOQUIAL_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        fields = [
            "序号",
            "类别",
            "题目",
            "问句",
            "触发",
            "门闩主题",
            "检索主题",
            "命中篇数",
            "命中条目",
            "路径",
            "是否短路",
        ]
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in result_rows:
            w.writerow(r)

    # 3) by_title.csv — 仅 83 题目
    title_rows = [r for r in result_rows if r["类别"] == "题目"]
    with OUT_BY_TITLE.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["题目", "问句", "命中篇数", "命中条目", "是否只出自己"],
        )
        w.writeheader()
        for r in title_rows:
            hits = r["_hits"] if isinstance(r.get("_hits"), list) else []
            only_self = (
                "是"
                if len(hits) == 1 and hits[0] == r["题目"]
                else "否"
            )
            w.writerow(
                {
                    "题目": r["题目"],
                    "问句": r["问句"],
                    "命中篇数": r["命中篇数"],
                    "命中条目": r["命中条目"],
                    "是否只出自己": only_self,
                }
            )

    # 4) summary
    one = [r for r in title_rows if int(r["命中篇数"]) == 1]
    multi = [r for r in title_rows if int(r["命中篇数"]) > 1]
    zero = [r for r in title_rows if int(r["命中篇数"]) == 0]
    not_trig = [r for r in title_rows if r["触发"] == "否"]
    fanci = [r for r in result_rows if r["类别"] == "泛词"]
    c_path = [r for r in result_rows if r["路径"] == "C"]

    # 误命中：触发且命中不含本题目（题目类）；或 0 命中
    miss_self = [
        r
        for r in title_rows
        if r["触发"] == "是"
        and r["题目"] not in (r["_hits"] if isinstance(r.get("_hits"), list) else [])
    ]

    lines: list[str] = []
    lines.append("=== 口语问法批量测试 summary ===")
    lines.append(f"总问句={len(result_rows)}（题目 {len(title_rows)} + 泛词 {len(fanci)}）")
    lines.append(f"题目类：命中 1 篇={len(one)}；命中多篇={len(multi)}；命中 0 篇={len(zero)}；未触发={len(not_trig)}")
    lines.append("")
    lines.append("【命中多篇的题目】")
    for r in multi:
        lines.append(f"  · {r['题目']}（{r['命中篇数']}）")
        lines.append(f"    问句: {r['问句']}")
        lines.append(f"    命中: {r['命中条目']}")
    lines.append("")
    lines.append("【命中 0 篇 / 未触发 / 命中不含本题目】")
    for r in zero:
        lines.append(f"  · 0篇 {r['题目']} | 触发={r['触发']} | 问句: {r['问句']}")
    for r in not_trig:
        if r not in zero:
            lines.append(f"  · 未触发 {r['题目']} | 问句: {r['问句']}")
    for r in miss_self:
        if int(r["命中篇数"]) > 0:
            lines.append(
                f"  · 误命中(不含本篇) {r['题目']} → {r['命中条目']} | 问句: {r['问句']}"
            )
    lines.append("")
    lines.append("【泛词 9 条】")
    for r in fanci:
        lines.append(
            f"  · {r['题目']}: 触发={r['触发']} 篇数={r['命中篇数']} 路径={r['路径'] or '—'} "
            f"短路={r['是否短路']}"
        )
        lines.append(f"    问句: {r['问句']}")
        lines.append(f"    命中: {r['命中条目'] or '（无）'}")
        lines.append(f"    门闩主题={r['门闩主题'] or '—'} 检索主题={r['检索主题'] or '—'}")
    lines.append("")
    lines.append("【走 C 路径的问句】")
    if not c_path:
        lines.append("  （无）")
    for r in c_path:
        hits = r["_hits"] if isinstance(r.get("_hits"), list) else []
        x_used = _infer_x_used(r["问句"], r["题目"], r["类别"])
        extras = _context_extra_hits(r["问句"], x_used, hits)
        lines.append(f"  · [{r['类别']}] {r['题目']} | 问句: {r['问句']}")
        lines.append(f"    命中: {r['命中条目'] or '（无）'}")
        if extras:
            lines.append(
                "    上下文词额外命中: "
                + "；".join(extras)
                + "（题目名只作为问句脚手架出现）"
            )
        else:
            lines.append("    上下文词额外命中: （未标出）")
    lines.append("")
    lines.append("说明：问句原样走 match_advance_question → resolve_advance；不改产品代码。")

    text = "\n".join(lines) + "\n"
    OUT_COLLOQUIAL_SUMMARY.write_text(text, encoding="utf-8")
    print(text)
    print(f"Wrote {OUT_COLLOQUIAL_Q}")
    print(f"Wrote {OUT_COLLOQUIAL_CSV}")
    print(f"Wrote {OUT_BY_TITLE}")
    print(f"Wrote {OUT_COLLOQUIAL_SUMMARY}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="进展批量 name / 单条 / 简称 / 口语探测")
    ap.add_argument("--q", dest="question", default="", help="单条问句探测")
    ap.add_argument(
        "--short-forms",
        action="store_true",
        help="只跑简称只读探测（不改表、不改产品逻辑）",
    )
    ap.add_argument(
        "--batch",
        action="store_true",
        help="只跑 87 name 批量（默认：批量 + 简称）",
    )
    ap.add_argument(
        "--colloquial",
        action="store_true",
        help="口语问法批量（92 条，写 questions/results/by_title/summary）",
    )
    args = ap.parse_args()
    if (args.question or "").strip():
        _print_one(args.question.strip())
        return 0
    if args.colloquial:
        return run_colloquial()
    if args.short_forms:
        return run_short_forms()
    if args.batch:
        return run_batch()
    rc = run_batch()
    if rc != 0:
        return rc
    return run_short_forms()


if __name__ == "__main__":
    raise SystemExit(main())

