# -*- coding: utf-8 -*-
"""手动验证：用真实 Haiku 跑「生机关联的进展」判断（会产生少量费用）。

【每次修改触发词、提示词或识别逻辑后，必须跑这套用例，全部符合才上线。】
固定测试集：back_qa/scripts/organic_advance_cases.json（应命中 / 不应命中 / 混合 / 观察）。
「不应命中却走了纲目」是最严重的错误，必须为 0。

盲测题：back_qa/scripts/organic_advance_holdout.json，用 --cases 指定。
修问题时不要把盲测题原句写进提示词，否则它就失去盲测作用。

运行（需显式加 --yes，防止误跑）：
    python back_qa/scripts/check_organic_advance_live.py --yes

逐条打印 prefilter、Haiku 判断、evidence、核查结果、最终是否走纲目，最后汇总并打印总费用。不写缓存、不写监控、不调用其他接口。
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from dotenv import load_dotenv

    load_dotenv(ROOT / "back_mic" / "backend" / ".env")
except ImportError:
    pass

from back_qa.qa import organic_advance as oa  # noqa: E402
from back_qa.qa.qa_service import STEP3_MODEL, _call_llm, _safe_parse_json  # noqa: E402
from back_qa.qa.usage_pricing import compute_cost, find_price  # noqa: E402

CASES_PATH = Path(__file__).resolve().parent / "organic_advance_cases.json"


def _cost(usage) -> float:
    """按官方价（与费用页同一张价格表）。"""
    units = {"input": usage.input_tokens, "output": usage.output_tokens}
    return compute_cost(find_price("claude", STEP3_MODEL, datetime.now(timezone.utc)), units) or 0.0


async def main(cases_path: Path = CASES_PATH) -> None:
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    total_cost = 0.0
    n_ok = 0
    n_scored = 0
    n_bad_json = 0
    n_failed_call = 0
    times: list[float] = []
    failed: list[str] = []
    wrongly_hit: list[str] = []  # 不应命中却走了纲目（最严重）
    for group, items in cases.items():
        for case in items:
            q = case["question"]
            expect = case.get("titles")  # None = 预期不走纲目
            print("=" * 80)
            print(f"[{group}] {q}")
            pre = oa.prefilter(q)
            res = None
            if pre is None:
                print("  prefilter: None（不调用 Haiku）")
            else:
                cands = [c["title"] for c in pre["candidates"]]
                shown = cands if len(cands) <= 10 else cands[:10] + [f"...共 {len(cands)} 篇"]
                print(f"  prefilter: lang={pre['lang']} traditional={pre.get('traditional', False)} candidates={shown}")
                for g in pre.get("groups") or []:
                    print(f"    词条「{g['term']}」 默认={g['default']} 相关={g['related']}")
                box: list = []

                async def call_llm(prompt, model, temperature, max_tokens, **kw):
                    text, usage = await _call_llm(prompt, model, temperature=temperature, max_tokens=max_tokens, **kw)
                    box.append((text, usage))
                    return text, usage

                t0 = time.perf_counter()
                res = await oa.judge(q, pre, call_llm)
                times.append(time.perf_counter() - t0)
                cost = sum(_cost(u) for _t, u in box)
                total_cost += cost
                if not box:
                    n_failed_call += 1
                    print("  haiku: 调用失败或超时")
                for text, _u in box:
                    print(f"  haiku raw: {(text or '').strip()[:400]}")
                    parsed = _safe_parse_json(text or "")
                    if not parsed:
                        n_bad_json += 1
                        print("  haiku 判断: JSON 解析失败")
                        continue
                    evidence = parsed.get("progression_evidence")
                    print(f"  haiku 判断: is_progression={parsed.get('is_progression')} titles={parsed.get('titles')}")
                    print(f"  subject: {parsed.get('progression_subject')!r}")
                    print(f"  evidence: {evidence!r}")
                    if parsed.get("is_progression") is True:
                        reason = oa.check_subject(parsed.get("progression_subject")) or oa.check_evidence(q, evidence, pre["lang"])
                        print(f"  核查: {'无效：' + reason if reason else '有效'}")
                    else:
                        print("  核查: 不需要（Haiku 判断不是进展）")
                print(f"  cost: ${cost:.6f}  {times[-1]:.2f}s")

            if res is None:
                print("  最终: 走正常问答")
            else:
                print(f"  最终: 走纲目 titles={res['titles']} remaining={res['remaining']!r} truncated={res['truncated']}")
            if case.get("remaining_note"):
                print(f"  预期 remaining：{case['remaining_note']}")
            if group == "观察":
                print("  （观察用例，只看结果，不计对错）")
                continue

            ok = (res["titles"] if res else None) == expect
            if group == "混合":
                ok = ok and bool(res and res["remaining"])
            if case.get("prefilter_none"):
                ok = ok and pre is None
            want = expect or ("prefilter 直接拦截" if case.get("prefilter_none") else "走正常问答")
            print(f"  预期: {want}  →  {'✓' if ok else '✗'}")
            n_ok += int(ok)
            n_scored += 1
            if not ok:
                failed.append(f"[{group}] {q}")
            if group == "不应命中" and res is not None:
                wrongly_hit.append(f"{q} → {res['titles']} evidence={res['evidence']!r}")

    print("=" * 80)
    print(f"符合预期 {n_ok}/{n_scored}；总费用 ${total_cost:.6f}（模型 {STEP3_MODEL}）")
    print(f"不应命中却走了纲目（必须为 0）：{len(wrongly_hit)}")
    for line in wrongly_hit:
        print(f"  ✗ {line}")
    print(f"JSON 解析失败：{n_bad_json}；调用失败或超时：{n_failed_call}")
    if times:
        print(f"调用 {len(times)} 次（思考{'打开' if oa.JUDGE_THINKING else '关闭'}）："
              f"平均 {sum(times) / len(times):.2f}s，最长 {max(times):.2f}s，每题 ${total_cost / len(times):.6f}")
    if failed:
        print("全部不符合预期的题目：")
        for line in failed:
            print(f"  ✗ {line}")


if __name__ == "__main__":
    if hasattr(sys.stdout, "buffer"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--yes", action="store_true", help="确认调用真实 Haiku（会产生少量费用）")
    ap.add_argument("--cases", type=Path, default=CASES_PATH, help="用例文件（默认 organic_advance_cases.json）")
    args = ap.parse_args()
    if not args.yes:
        raise SystemExit("会调用真实 Haiku 并产生少量费用；确认后加 --yes 运行。")
    asyncio.run(main(args.cases))
