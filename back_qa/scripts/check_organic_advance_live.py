# -*- coding: utf-8 -*-
"""手动验证：用真实 Haiku 跑「生机关联的进展」判断（会产生少量费用）。

运行（需显式加 --yes，防止误跑）：
    python back_qa/scripts/check_organic_advance_live.py --yes

逐条打印 prefilter 与 judge 结果，最后打印总费用。不写缓存、不写监控、不调用其他接口。
"""
from __future__ import annotations

import argparse
import asyncio
import io
import sys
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
from back_qa.qa.qa_service import STEP3_MODEL, _calc_cost, _call_llm  # noqa: E402

# (分组, 问题, 预期 titles；None 表示预期不命中)
CASES: list[tuple[str, str, list[str] | None, str]] = [
    ("应命中", "神的经纶在职事信息中如何发展？", ["神的经纶"], ""),
    ("应命中", "倪弟兄到李弟兄，对祷告的认识是怎样一步步推进的？", ["祷告"], ""),
    ("应命中", "请讲讲“神人调和”在职事中的脉络", ["神人调和"], ""),
    ("应命中", "聖經在職事中的進展", ["圣经—神的话", "圣经的结晶意义"], ""),
    ("应命中", "How did the truth of God's economy develop in the ministry?", ["神的经纶"], ""),
    ("应命中", "倪弟兄和李弟兄对神的经纶的看见有什么不同？", ["神的经纶"], ""),
    ("应命中", "李弟兄晚年对“神人”的讲法比早期加深了什么？", ["神人"], ""),
    ("不应命中", "什么是神的经纶？", None, ""),
    ("不应命中", "怎样祷告？", None, ""),
    ("不应命中", "生命的长大有哪些阶段？", None, ""),
    ("不应命中", "以弗所书的结晶意义如何发展？", None, ""),
    ("不应命中", "召会生活的发展需要什么？", None, ""),
    ("混合", "神的经纶在职事中如何发展？它和神的分赐有什么关系？", ["神的经纶"], "（后半句改写）"),
]


async def main() -> None:
    total_cost = 0.0
    n_ok = 0
    for group, q, expect, expect_remaining in CASES:
        print("=" * 80)
        print(f"[{group}] {q}")
        pre = oa.prefilter(q)
        if pre is None:
            print("  prefilter: None（不调用 Haiku）")
            res = None
        else:
            cands = [c["title"] for c in pre["candidates"]]
            shown = cands if len(cands) <= 10 else cands[:10] + [f"...共 {len(cands)} 篇"]
            print(f"  prefilter: lang={pre['lang']} traditional={pre.get('traditional', False)} candidates={shown}")
            usage_box: list = []

            async def call_llm(prompt, model, temperature, max_tokens):
                text, usage = await _call_llm(prompt, model, temperature=temperature, max_tokens=max_tokens)
                usage_box.append(usage)
                print(f"  haiku raw: {text.strip()[:300]}")
                return text, usage

            res = await oa.judge(q, pre, call_llm)
            cost = sum(_calc_cost(STEP3_MODEL, u) for u in usage_box)
            total_cost += cost
            print(f"  cost: ${cost:.6f}")

        if res is None:
            print("  judge: None")
            ok = expect is None
        else:
            print(f"  judge: titles={res['titles']} remaining={res['remaining']!r} truncated={res['truncated']}")
            ok = expect is not None and res["titles"] == expect
        if expect_remaining:
            print(f"  预期 remaining：{expect_remaining}")
        print(f"  预期: {expect}  →  {'✓' if ok else '✗'}")
        n_ok += int(ok)

    print("=" * 80)
    print(f"符合预期 {n_ok}/{len(CASES)}；总费用 ${total_cost:.6f}（模型 {STEP3_MODEL}）")


if __name__ == "__main__":
    if hasattr(sys.stdout, "buffer"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--yes", action="store_true", help="确认调用真实 Haiku（会产生少量费用）")
    args = ap.parse_args()
    if not args.yes:
        raise SystemExit("会调用真实 Haiku 并产生少量费用；确认后加 --yes 运行。")
    asyncio.run(main())
