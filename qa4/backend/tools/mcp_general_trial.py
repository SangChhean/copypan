# -*- coding: utf-8 -*-
"""一般问答 MCP 化试跑：进程内直接跑流水线，把每题的回答、出处、查资料过程、费时费用写成 md。

用法（qa4/backend 下）：
    .venv\\Scripts\\python.exe -m tools.mcp_general_trial                 （跑全部试题，只跑 MCP）
    .venv\\Scripts\\python.exe -m tools.mcp_general_trial --only t1 t5    （只跑某几题）
    .venv\\Scripts\\python.exe -m tools.mcp_general_trial --mode both     （同时跑九步流程对照）
输出：tools/outputs/mcp_general_trial_<时间>.md（每跑完一题就追加写入）
不读缓存、不写缓存，不经登录、不占每日额度。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
if not os.environ.get("QA4_ENV_FILE") and (BACKEND / ".env").is_file():
    os.environ["QA4_ENV_FILE"] = str(BACKEND / ".env")

OUT_DIR = BACKEND / "tools" / "outputs"

QUESTIONS = [
    {"id": "t1", "group": "真理类", "q": "神的爱的定义是什么？"},
    {"id": "t2", "group": "真理类", "q": "神的经纶和基督的身体有什么关系？"},
    {"id": "t3", "group": "圣经类", "q": "罗马书的中心思想是什么？"},
    {"id": "t4", "group": "圣经类", "q": "约瑟预表谁？"},
    {"id": "t5", "group": "查证与辩证类", "q": "神人调和是否涉及混合问题？"},
    {"id": "t6", "group": "查证与辩证类", "q": "「小排聚会不可不去」这句话李常受弟兄在哪里讲过？"},
    {"id": "t7", "group": "经历实行类", "q": "怎样经历基督作生命？"},
    {"id": "t8", "group": "经历实行类", "q": "弟兄姊妹离婚了，还能擘饼吗？"},
    {"id": "t9", "group": "人物与历史类", "q": "倪柝声弟兄是如何蒙召的？"},
    {"id": "t10", "group": "人物与历史类", "q": "召会在台湾是怎样开始的？"},
    # 追问（每组两问，第二问带上第一问的问答）
    {"id": "f1", "group": "追问", "q": "什么是神的经纶？", "follow": "那和召会有什么关系？"},
    {"id": "f2", "group": "追问", "q": "约瑟预表谁？", "follow": "他被卖到埃及这一段有什么属灵的意义？"},
    {"id": "f3", "group": "追问", "q": "倪柝声弟兄是如何蒙召的？", "follow": "他后来受苦的经过呢？"},
    # 范围外
    {"id": "o1", "group": "范围外", "q": "《因祂活着》这首诗歌的作者是谁？"},
    {"id": "o2", "group": "范围外", "q": "明天金边会下雨吗？"},
    {"id": "o3", "group": "范围外", "q": "Python 怎样读取 Excel 文件？"},
    # 作者、年代限定
    {"id": "r1", "group": "作者限定", "q": "倪柝声弟兄怎样讲十字架的工作？"},
    {"id": "r2", "group": "年代限定", "q": "李常受弟兄在1990年代怎样讲神人生活？"},
    {"id": "r3", "group": "作者限定", "q": "李常受弟兄关于神的经纶有哪些主要论点？"},
]


async def run_one(deps: Any, q: str, mode: str, history: list | None = None) -> dict[str, Any]:
    from pipeline.orchestrator import run_pipeline

    t0 = time.perf_counter()
    first = None
    done: dict[str, Any] = {}
    progress: list[str] = []
    errors: list[str] = []
    async for ev in run_pipeline(deps, question=q, history=list(history or []), mode=mode, no_cache=True):
        e = ev.get("event")
        if e == "step" and ev.get("note"):
            progress.append(f"{time.perf_counter() - t0:5.1f}s {ev['note']}")
        if e == "token" and first is None:
            first = time.perf_counter() - t0
        if e == "error":
            errors.append(str(ev.get("message")))
        if e == "done":
            done = ev
    total = time.perf_counter() - t0
    return {"done": done, "first_s": round(first or total, 1), "total_s": round(total, 1), "progress": progress, "errors": errors}


def render(item: dict[str, Any], mode: str, r: dict[str, Any]) -> str:
    d = r["done"]
    lines = [f"### {item['id']}（{item['group']}）{item['q']} — {'有 MCP' if mode == 'mcp' else '九步流程'}", ""]
    lines.append(f"- 首字 {r['first_s']} 秒，全程 {r['total_s']} 秒，费用 ${float(d.get('cost') or 0):.4f}")
    if r["errors"] or d.get("degraded"):
        lines.append(f"- 出错/降级：{r['errors']} {d.get('degraded_reasons')}")
    gen = ((d.get("mcp") or {}) .get("general")) if mode == "mcp" else None
    if gen:
        qs = gen.get("quote_stats") or {}
        lines.append(
            f"- 查资料 {gen.get('research_s')} 秒，{len([x for x in gen.get('rounds') or [] if x.get('calls')])} 轮，"
            f"材料 {gen.get('passages')} 段（写回答用 {gen.get('write_passages')} 段），检索原文 {gen.get('retrieved_chars')} 字；"
            f"引文 {qs.get('total', 0)} 处（逐字 {qs.get('exact', 0)}、修正 {qs.get('fixed', 0)}、去掉 {qs.get('unmatched', 0)}）；出处 {gen.get('sources')} 个"
        )
        for rd in gen.get("rounds") or []:
            for c in rd.get("calls") or []:
                lines.append(f"  - 第{rd['round']}轮 {c['tool']} {json.dumps(c.get('args'), ensure_ascii=False)} → 新 {c.get('new_passages')} 段{' 出错' if c.get('error') else ''}")
        lines += ["", "<details><summary>写作要点</summary>", "", "```", str(gen.get("notes") or ""), "```", "</details>"]
    lines += ["", "**回答**", "", str(d.get("answer") or ""), ""]
    cites = d.get("citations") or []
    if cites:
        lines.append("**出处**")
        lines.append("")
        for c in cites:
            lines.append(f"[{c.get('n')}] {c.get('book_title')}，{c.get('message_title')}")
        lines.append("")
    lines.append("---")
    lines.append("")
    return "\n".join(lines)


async def main(args: argparse.Namespace) -> None:
    from main import create_app

    app = create_app()
    deps = app.state.pipeline_deps
    if deps is None:
        raise SystemExit("流水线未初始化：请检查 .env 与服务连接")
    from pipeline.warmup import warmup

    print("预热中…", flush=True)
    await asyncio.to_thread(warmup, deps)
    items = [x for x in QUESTIONS if (x["id"] in set(args.only)) if args.only] if args.only else [x for x in QUESTIONS if x["id"].startswith("t")]
    modes = ["mcp", "rules"] if args.mode == "both" else [args.mode]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"mcp_general_trial_{datetime.now():%Y%m%d_%H%M}.md"
    out.write_text(f"# 一般问答 MCP 化试跑（{datetime.now():%Y-%m-%d %H:%M}）\n\n", encoding="utf-8")
    for it in items:
        for m in modes:
            print(f"{it['id']} {m} …", flush=True)
            try:
                r = await run_one(deps, it["q"], m)
                block = render(it, m, r)
                if it.get("follow"):
                    hist = [{"question": it["q"], "answer": str(r["done"].get("answer") or ""), "main_type": r["done"].get("main_type"),
                             "plan_source": r["done"].get("plan_source")}]
                    r2 = await run_one(deps, it["follow"], m, hist)
                    it2 = dict(it, q=f"（追问）{it['follow']}")
                    block += render(it2, m, r2)
                    print(f"   追问 首字 {r2['first_s']}s ${float(r2['done'].get('cost') or 0):.4f}", flush=True)
                print(f"   首字 {r['first_s']}s 全程 {r['total_s']}s ${float(r['done'].get('cost') or 0):.4f}", flush=True)
            except Exception:
                block = f"### {it['id']} {it['q']} — {m}\n\n```\n{traceback.format_exc()}\n```\n\n---\n\n"
                print(traceback.format_exc(), flush=True)
            with out.open("a", encoding="utf-8") as f:
                f.write(block)
    print(f"完成：{out}", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--mode", default="mcp", choices=["mcp", "rules", "both"])
    asyncio.run(main(ap.parse_args()))
