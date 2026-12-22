# -*- coding: utf-8 -*-
"""无 MCP（规则）与有 MCP 对比测试：同一批问题，两种模式各跑 N 次，统计费时、费用、是否识别对。

用法（在 qa4/backend 下，服务所用的同一份 .env）：
    set QA4_ENV_FILE=.env            （Windows；Linux 用 export）
    python -m tools.mcp_compare --runs 3
    python -m tools.mcp_compare --runs 1 --only life-1 verse-4

题目：tools/inputs/mcp_compare_questions.json（6 个功能 × 5 题）。
输出：tools/outputs/mcp_compare_<时间>.csv（每次运行一行）与同名 .md（汇总表）。

说明：
- 进程内直接跑流水线（与网站同一套代码与配置），不经登录、不占每日额度。
- 每次都不读入口缓存（no_cache），两种模式依次跑，互不干扰。
- 费时：从提问到页面出现内容（经文/诗歌/直出原文卡片，或打出第一个字；提示类以结束为准）。
- 开跑前先预热（加载诗歌目录、规则表、MCP 套件等），避免第一题多算加载时间。
- 费用：按 config/prices.json 与各步实际用量计算（规则命中时为 0）。
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

QUESTIONS = BACKEND / "tools" / "inputs" / "mcp_compare_questions.json"
OUT_DIR = BACKEND / "tools" / "outputs"

# 功能 → 期望题型
EXPECT_TYPE = {
    "生命读经": "生命读经",
    "节期纲目": "节期纲目",
    "经文": "经文",
    "经文注解": "注解",
    "查注解": "注解",
    "诗歌": "诗歌",
}
FIRST_CONTENT_EVENTS = {"direct", "verse_data", "hymn_data", "topic_notes_data", "token", "done", "choose"}


def _route_text(done: dict[str, Any]) -> str:
    if done.get("mode") == "mcp":
        info = done.get("mcp") or {}
        calls = info.get("calls") or []
        if not calls:
            return "MCP：未调工具"
        return "MCP：" + "；".join(
            f"{c.get('tool')}({', '.join(f'{k}={v}' for k, v in (c.get('args') or {}).items())})"
            + (f"→{c.get('status')}" if c.get("status") else "")
            for c in calls
        )
    hits = [h.get("kind") for h in (done.get("rule_hits") or []) if h.get("kind")]
    if hits:
        return "规则：" + "、".join(hits)
    return f"规则未命中→大模型（{done.get('plan_source') or ''}）"


# 「没取到资料」的提示语（重判旧 CSV 时用；新跑以 done 的 tip_only / not_found 为准）
FAIL_PHRASES = ("没有这一篇", "没有找到", "没有第", "目前资料中没有", "无此首", "只有", "请多给几个字")


def _norm(v: Any) -> str:
    return str(v).replace(" ", "").replace("：", ":").strip()


def _expect_ok(expect: dict[str, Any], locator: dict[str, Any]) -> bool:
    for k, v in expect.items():
        got = locator.get(k)
        if k == "feast_month":
            if _norm(got).zfill(2) != _norm(v).zfill(2):
                return False
        elif _norm(got) != _norm(v):
            return False
    return True


def judge(item: dict[str, Any], *, main_type: str, failed: bool, answer: str, locator: Any) -> str:
    """识别对否。
    出错题：给出了说明才算对。
    其余：题型对、而且真的显示了资料（不是「没有这一篇」「没有找到」这类提示）；
         题目带预期（expect）且拿得到定位时，还要定位一致（如 约3:16、2025年夏季训练第3篇）。
    """
    if item.get("kind") == "出错/超出":
        return "对" if (failed and (answer or "").strip()) else "错"
    if main_type != EXPECT_TYPE.get(item["func"]):
        return "错"
    if failed:
        return "错"
    exp = item.get("expect")
    if exp and isinstance(locator, dict) and locator:
        return "对" if _expect_ok(exp, locator) else "错"
    return "对"


async def _run_one(deps: Any, item: dict[str, Any], mode: str) -> dict[str, Any]:
    from pipeline.orchestrator import run_pipeline

    t0 = time.perf_counter()
    first_ms = None
    done: dict[str, Any] = {}
    locator: dict[str, Any] = {}
    err = ""
    try:
        async for ev in run_pipeline(deps, question=item["q"], history=[], mode=mode, no_cache=True):
            name = ev.get("event")
            if name == "plan" and isinstance(ev.get("locator"), dict):
                locator = {k: v for k, v in ev["locator"].items() if v not in (None, "", [], {})}
            if first_ms is None and name in FIRST_CONTENT_EVENTS:
                first_ms = (time.perf_counter() - t0) * 1000
            if name == "done":
                done = ev
            if name == "error":
                err = str(ev.get("message") or "error")
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {e}"
    total_ms = (time.perf_counter() - t0) * 1000
    return {
        "id": item["id"],
        "功能": item["func"],
        "写法": item["kind"],
        "问题": item["q"],
        "模式": "有 MCP" if mode == "mcp" else "无 MCP",
        "费时秒": round((first_ms or total_ms) / 1000, 2),
        "费用美元": round(float(done.get("cost") or 0), 4),
        "题型": done.get("main_type") or "",
        "识别": judge(
            item,
            main_type=done.get("main_type") or "",
            failed=bool(done.get("tip_only") or done.get("not_found")),
            answer=done.get("answer") or "",
            locator=locator,
        )
        if done
        else "错",
        "路径": _route_text(done) if done else "",
        "定位": json.dumps(locator, ensure_ascii=False) if locator else "",
        "提示/回答开头": (done.get("answer") or err or "")[:60].replace("\n", " "),
    }


def _mean(xs: list[float]) -> float:
    return round(statistics.mean(xs), 2) if xs else 0.0


def _summary_md(rows: list[dict[str, Any]], runs: int) -> str:
    lines = [f"# 无 MCP / 有 MCP 对比（每题 {runs} 次，取平均）", "", f"生成时间：{datetime.now():%Y-%m-%d %H:%M}", ""]
    # 逐题
    lines += ["## 逐题", "", "| id | 功能 | 写法 | 问题 | 无MCP 费时秒 | 有MCP 费时秒 | 无MCP 费用$ | 有MCP 费用$ | 无MCP 识别 | 有MCP 识别 | 有MCP 路径 |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    ids = list(dict.fromkeys(r["id"] for r in rows))
    for i in ids:
        a = [r for r in rows if r["id"] == i and r["模式"] == "无 MCP"]
        b = [r for r in rows if r["id"] == i and r["模式"] == "有 MCP"]
        x = (a or b)[0]
        def ok(rs):
            return f"{sum(r['识别'] == '对' for r in rs)}/{len(rs)}" if rs else "-"
        lines.append(
            f"| {i} | {x['功能']} | {x['写法']} | {x['问题']} | {_mean([r['费时秒'] for r in a])} | {_mean([r['费时秒'] for r in b])} | "
            f"{round(statistics.mean([r['费用美元'] for r in a]), 4) if a else '-'} | {round(statistics.mean([r['费用美元'] for r in b]), 4) if b else '-'} | "
            f"{ok(a)} | {ok(b)} | {(b[0]['路径'] if b else '').replace('|', '/')} |"
        )
    # 按功能、总计
    lines += ["", "## 按功能汇总", "", "| 功能 | 无MCP 平均费时秒 | 有MCP 平均费时秒 | 无MCP 平均费用$ | 有MCP 平均费用$ | 无MCP 识别对 | 有MCP 识别对 |", "|---|---|---|---|---|---|---|"]
    funcs = list(dict.fromkeys(r["功能"] for r in rows)) + ["合计"]
    for f in funcs:
        a = [r for r in rows if (f == "合计" or r["功能"] == f) and r["模式"] == "无 MCP"]
        b = [r for r in rows if (f == "合计" or r["功能"] == f) and r["模式"] == "有 MCP"]
        lines.append(
            f"| {f} | {_mean([r['费时秒'] for r in a])} | {_mean([r['费时秒'] for r in b])} | "
            f"{round(statistics.mean([r['费用美元'] for r in a]), 4) if a else 0} | {round(statistics.mean([r['费用美元'] for r in b]), 4) if b else 0} | "
            f"{sum(r['识别'] == '对' for r in a)}/{len(a)} | {sum(r['识别'] == '对' for r in b)}/{len(b)} |"
        )
    lines += ["", "说明：费时=从提问到页面出现内容（卡片出现或打出第一个字）；费用按实际用量计算，规则命中不调大模型记 0；识别=功能对、真的显示了资料、且定位与预期一致（如 约3:16）才算对；出错题看是否给出说明。", ""]
    return "\n".join(lines)


def _write(rows: list[dict[str, Any]], runs: int, stem: str) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    keys: list[str] = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    csv_path = OUT_DIR / f"{stem}.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    md_path = csv_path.with_suffix(".md")
    md_path.write_text(_summary_md(rows, runs), encoding="utf-8")
    print(f"\n逐次结果：{csv_path}\n汇总：{md_path}")


def _read_csv(path: str) -> list[dict[str, Any]]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["费时秒"] = float(r.get("费时秒") or 0)
        r["费用美元"] = float(r.get("费用美元") or 0)
    return rows


def _rejudge_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按新标准重判旧结果（不重跑）：没有 done 标记，用提示语判断是否「没取到资料」。"""
    items = {x["id"]: x for x in json.loads(QUESTIONS.read_text(encoding="utf-8"))}
    for r in rows:
        it = items.get(r["id"])
        if not it:
            continue
        ans = r.get("提示/回答开头") or ""
        mt = r.get("题型") or ""
        failed = bool(ans) and (any(p in ans for p in FAIL_PHRASES) or mt != EXPECT_TYPE.get(it["func"]))
        try:
            loc = json.loads(r.get("定位") or "{}")
        except Exception:
            loc = {}
        r["识别"] = judge(it, main_type=mt, failed=failed if it.get("kind") != "出错/超出" else bool(ans), answer=ans, locator=loc)
    return rows


def _runs_of(rows: list[dict[str, Any]]) -> int:
    from collections import Counter

    c = Counter((r["id"], r["模式"]) for r in rows)
    return max(c.values()) if c else 1


async def _main(args: argparse.Namespace) -> None:
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    if args.rejudge:
        rows = _rejudge_rows(_read_csv(args.rejudge))
        _write(rows, _runs_of(rows), Path(args.rejudge).stem + "_重判")
        return

    from main import create_app

    app = create_app()
    deps = app.state.pipeline_deps
    if deps is None:
        raise SystemExit("流水线未初始化：请检查 .env（QA4_ENV_FILE）与服务连接")
    try:
        from retrieval.topic_notes import schedule_catalog_prebuild

        schedule_catalog_prebuild(map_note_json_dir=getattr(app.state.settings, "map_note_json_dir", None))
    except Exception:
        pass
    from pipeline.warmup import warmup

    print("预热中…", flush=True)
    await asyncio.to_thread(warmup, deps)
    items = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    if args.only:
        items = [x for x in items if x["id"] in set(args.only)]
    modes = ["rules", "mcp"] if args.mode == "both" else [args.mode]
    rows: list[dict[str, Any]] = []
    for it in items:
        for _ in range(args.runs):
            for m in modes:
                r = await _run_one(deps, it, m)
                rows.append(r)
                print(f"{r['id']:9s} {r['模式']}  费时 {r['费时秒']:>5}s  ${r['费用美元']:.4f}  {r['识别']}  {r['路径']}", flush=True)
    _write(rows, args.runs, f"mcp_compare_{stamp}")
    if args.merge:
        base = _rejudge_rows(_read_csv(args.merge))
        redone = {(r["id"], r["模式"]) for r in rows}
        merged = [r for r in base if (r["id"], r["模式"]) not in redone] + rows
        order = {x["id"]: i for i, x in enumerate(json.loads(QUESTIONS.read_text(encoding="utf-8")))}
        merged.sort(key=lambda r: (order.get(r["id"], 999), r["模式"] != "无 MCP"))
        _write(merged, _runs_of(merged), f"mcp_compare_{stamp}_合并")


def main() -> None:
    ap = argparse.ArgumentParser(description="无 MCP / 有 MCP 对比测试")
    ap.add_argument("--runs", type=int, default=3, help="每题每种模式跑几次（默认 3）")
    ap.add_argument("--mode", choices=["both", "rules", "mcp"], default="both")
    ap.add_argument("--only", nargs="*", help="只跑这些题 id，如 life-1 verse-4")
    ap.add_argument("--rejudge", help="不重跑：按新判对标准重判这个 CSV，输出 <原名>_重判.csv/.md")
    ap.add_argument("--merge", help="跑完后与这个旧 CSV 合并（同题同模式以新跑为准），输出 _合并.csv/.md")
    asyncio.run(_main(ap.parse_args()))


if __name__ == "__main__":
    main()
