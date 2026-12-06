# -*- coding: utf-8 -*-
"""只读：打印读经修正表状态与关键场次篇数/来源。

用法：
  python qa4/scripts/show_reading_corrections.py
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Optional

_REPO = Path(__file__).resolve().parents[2]
_QA4 = _REPO / "qa4"
_BACKEND = _QA4 / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


def _title(doc: dict[str, Any]) -> str:
    t = str(doc.get("message_title") or "").strip()
    if t:
        return t
    for b in doc.get("blocks") or []:
        if isinstance(b, dict) and b.get("type") == "title":
            return str(b.get("zh") or "").strip()
    return ""


def _raw_count(feast_dir: Path, year: int, code: str) -> int:
    if not feast_dir.is_dir():
        return 0
    return len(list(feast_dir.glob(f"feasts_{year}-{code}_*.json")))


def _source_for_id(
    mid: str,
    *,
    main: Path,
    supp: Optional[Path],
    plan,
) -> str:
    from retrieval.reading_corrections import resolve_load_source

    physical, rewrite = resolve_load_source(plan, mid, main=main)
    if physical == "__missing__":
        return "（逻辑缺失）"
    if physical == "__discard_main__":
        if supp and (supp / "feasts" / f"{mid}.json").is_file():
            return "补充"
        return "补充（缺文件）"
    if physical:
        return f"主站改挂←{physical}"
    main_p = main / "feasts" / f"{mid}.json"
    supp_p = (supp / "feasts" / f"{mid}.json") if supp else None
    if main_p.is_file():
        return "主站"
    if supp_p is not None and supp_p.is_file():
        return "补充"
    return "缺失"


def main() -> int:
    from config.settings import get_settings, reset_settings_cache
    from retrieval.reading_corrections import evaluate_corrections, log_correction_plan
    from retrieval.reading_json import (
        build_feast_index,
        clear_reading_json_caches,
        resolve_reading_json_dir,
        resolve_reading_supplement_dir,
    )

    reset_settings_cache()
    clear_reading_json_caches()
    s = get_settings(require_runtime=False)
    main = Path(s.reading_json_dir)
    supp = resolve_reading_supplement_dir()
    print("main:", main)
    print("supplement:", supp or "(none)")
    print()

    plan = evaluate_corrections(main)
    log_correction_plan(plan, also_print=True)
    print("—— 修正条目 ——")
    for d in plan.decisions:
        if d.applied:
            print(f"  [已应用] {d.id} / {d.name}")
        else:
            print(f"  [已跳过] {d.id} / {d.name} — {d.reason or '（无原因）'}")
    print()

    idx = build_feast_index(main, supplement_dir=supp, include_supplement=True)
    watch = [
        (2009, "ftta-f"),
        (2010, "ftta-s"),
        (2018, "is"),
        (2017, "is"),
    ]
    print("—— 场次篇数与来源 ——")
    for y, code in watch:
        info = idx.get((y, code))
        logical_n = len(info.message_numbers) if info else 0
        raw_main = _raw_count(main / "feasts", y, code)
        raw_supp = _raw_count(supp / "feasts", y, code) if supp else 0
        nums = sorted(info.message_numbers) if info else []
        print(f"{y}-{code}: 逻辑篇数={logical_n} 主站文件={raw_main} 补充文件={raw_supp} 篇号={nums}")
        # 每篇来源（最多列前 3 + 末 1）
        show_nums = nums[:3] + ([nums[-1]] if nums and nums[-1] not in nums[:3] else [])
        for n in show_nums:
            mid = f"feasts_{y}-{code}_{n}"
            src = _source_for_id(mid, main=main, supp=supp, plan=plan)
            print(f"  #{n} {mid} → {src}")
        if len(nums) > len(show_nums):
            print(f"  … 共 {len(nums)} 篇")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
