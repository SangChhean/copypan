# -*- coding: utf-8 -*-
"""离线核对 export_reading_json.py 的输出目录（不连 ES）。

检查：
- 文件数与 MANIFEST 一致、sha256 全部一致
- 每篇 zh/en 块数（同 blocks 内均有 zh/en 字段；空 en 块另计）
- 读经统计（E0.3）：生命有内容/空标签/无；节期有/无（无则列全部 id + 按年）
- 最新场次（年份最大的 5 场）
- 总体积
- 与 qa4/data/lookups/feasts.json 覆盖对比；专项问答 2020 安那翰春季全时间、2024–2026、2026 秋季长老

用法：
  python qa4/scripts/verify_reading_json.py --dir qa4/data/reading_json_test
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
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


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _norm_conf_name(s: str) -> str:
    s = str(s or "").strip()
    s = re.split(r"[，,]", s, 1)[0].strip()
    for a, b in (
        ("夏季训练", "夏训"),
        ("冬季训练", "冬训"),
        ("国殇节特会", "国殇节"),
        ("感恩节特会", "感恩节"),
        ("国际华语特会", "华语特会"),
        ("秋季长老特会", "秋季长老训练"),
        ("春季长老特会", "春季长老训练"),
    ):
        s = s.replace(a, b)
    return s


def classify_life_dujing(blocks: list[dict]) -> str:
    """filled | empty_label | none"""
    zh_lines = []
    en_lines = []
    for b in blocks[:5]:
        zh_lines.append([b.get("zh") or "", b.get("type") or ""])
        en_lines.append([b.get("en") or "", b.get("type") or ""])
    if not has_dujing_in_head(zh_lines, en_lines, head_n=5):
        return "none"
    # 找读经块
    for b in blocks[:5]:
        z = str(b.get("zh") or "")
        e = str(b.get("en") or "")
        if is_zh_dujing_text(z):
            return "empty_label" if is_empty_dujing_label(z) else "filled"
        if is_en_scripture_text(e):
            # 仅英有：算 filled（有内容）
            return "filled"
    return "none"


def classify_feast_dujing(blocks: list[dict]) -> str:
    zh_lines = [[b.get("zh") or "", b.get("type") or ""] for b in blocks[:5]]
    en_lines = [[b.get("en") or "", b.get("type") or ""] for b in blocks[:5]]
    return "has" if has_dujing_in_head(zh_lines, en_lines, head_n=5) else "none"


def load_qa4_feasts() -> list[dict]:
    p = _QA4 / "data" / "lookups" / "feasts.json"
    if not p.is_file():
        return []
    return json.loads(p.read_text(encoding="utf-8"))


def verify_dir(root: Path) -> dict[str, Any]:
    manifest_path = root / "MANIFEST.json"
    report: dict[str, Any] = {"dir": str(root), "ok": True, "errors": []}
    if not manifest_path.is_file():
        report["ok"] = False
        report["errors"].append("MANIFEST.json missing")
        return report

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files_meta = manifest.get("files") or []
    report["manifest_n"] = len(files_meta)
    report["es_version"] = manifest.get("es_version")
    report["exported_at"] = manifest.get("exported_at")
    report["counts"] = manifest.get("counts")

    # disk jsons（排除 MANIFEST/failures）
    disk = sorted(
        p for p in root.rglob("*.json") if p.name not in {"MANIFEST.json", "failures.json"}
    )
    report["disk_n"] = len(disk)
    if len(disk) != len(files_meta):
        report["ok"] = False
        report["errors"].append(f"file count mismatch: disk={len(disk)} manifest={len(files_meta)}")

    # sha256
    meta_by_path = {str(m.get("path")).replace("\\", "/"): m for m in files_meta}
    sha_mismatch = []
    missing_on_disk = []
    for rel, meta in meta_by_path.items():
        p = root / rel
        if not p.is_file():
            missing_on_disk.append(rel)
            continue
        got = sha256_file(p)
        exp = meta.get("sha256")
        if exp and got != exp:
            sha_mismatch.append({"path": rel, "expected": exp, "got": got})
    if missing_on_disk:
        report["ok"] = False
        report["errors"].append(f"manifest paths missing on disk: {len(missing_on_disk)}")
    if sha_mismatch:
        report["ok"] = False
        report["errors"].append(f"sha256 mismatches: {len(sha_mismatch)}")
    report["sha256_mismatch"] = sha_mismatch[:20]
    report["missing_on_disk"] = missing_on_disk[:20]

    # per-doc stats
    life_dujing = Counter()
    feast_dujing = Counter()
    feast_missing_ids: list[str] = []
    feast_missing_by_year: Counter = Counter()
    unequal_blocks = []
    empty_en_msgs = []
    stale_level_ids: list[str] = []
    conferences: dict[tuple, dict] = {}
    total_bytes = 0
    fullwidth_space_msgs = 0

    for p in disk:
        total_bytes += p.stat().st_size
        doc = json.loads(p.read_text(encoding="utf-8"))
        blocks = doc.get("blocks") or []
        kind = doc.get("kind") or ("life" if p.parent.name == "life" else "feasts")
        mid = doc.get("id") or p.stem

        # zh/en「块数」：blocks 数组长度；另计空 en
        n = len(blocks)
        n_empty_en = sum(1 for b in blocks if isinstance(b, dict) and not str(b.get("en") or "").strip())
        # 若某侧完全缺失字段也记 unequal（导出保证等长数组）
        if any(not isinstance(b, dict) for b in blocks):
            unequal_blocks.append(mid)
        if any(isinstance(b, dict) and ("level" in b or "level_src" in b) for b in blocks):
            stale_level_ids.append(str(mid))
        if n_empty_en:
            empty_en_msgs.append({"id": mid, "n_empty_en": n_empty_en, "n_blocks": n})

        # 全角空格探测（E3）
        if any("\u3000" in str((b or {}).get("en") or "") for b in blocks if isinstance(b, dict)):
            fullwidth_space_msgs += 1

        if kind == "life":
            life_dujing[classify_life_dujing(blocks)] += 1
        else:
            cls = classify_feast_dujing(blocks)
            feast_dujing[cls] += 1
            if cls == "none":
                feast_missing_ids.append(str(mid))
                y = doc.get("year")
                feast_missing_by_year[str(y or "?")] += 1
            key = (doc.get("year"), doc.get("conference_code"), doc.get("conference_name"))
            conferences[key] = {
                "year": doc.get("year"),
                "conference_code": doc.get("conference_code"),
                "conference_name": doc.get("conference_name"),
            }

    report["total_bytes"] = total_bytes
    report["life_dujing"] = dict(life_dujing)
    report["feast_dujing"] = dict(feast_dujing)
    report["feast_missing_ids"] = feast_missing_ids
    report["feast_missing_by_year"] = dict(sorted(feast_missing_by_year.items()))
    report["unequal_block_docs"] = unequal_blocks[:20]
    report["empty_en_msgs_n"] = len(empty_en_msgs)
    report["empty_en_msgs_sample"] = empty_en_msgs[:15]
    report["stale_level_fields_n"] = len(stale_level_ids)
    report["stale_level_ids_sample"] = stale_level_ids[:20]
    report["fullwidth_ideographic_space_en_msgs"] = fullwidth_space_msgs

    # 最新 5 场
    conf_list = [c for c in conferences.values() if c.get("year") is not None]
    conf_list.sort(key=lambda c: (int(c.get("year") or 0), str(c.get("conference_code") or "")), reverse=True)
    # unique by year+code
    latest = []
    seen = set()
    for c in conf_list:
        k = (c.get("year"), c.get("conference_code"))
        if k in seen:
            continue
        seen.add(k)
        latest.append(c)
        if len(latest) >= 5:
            break
    report["latest_5_conferences"] = latest

    # vs qa4 feasts.json
    qa4 = load_qa4_feasts()
    export_keys = set()
    export_by_year_code: dict[tuple, dict] = {}
    for c in conferences.values():
        y, code = c.get("year"), c.get("conference_code")
        if y is not None and code:
            export_keys.add((int(y), str(code)))
            export_by_year_code[(int(y), str(code))] = c
        name = _norm_conf_name(c.get("conference_name") or "")
        if y is not None and name:
            export_keys.add(("name", int(y), name))

    qa4_only_name = []
    qa4_only_maybe_missing = []
    for row in qa4:
        y = int(row.get("year") or 0)
        name = str(row.get("name") or "")
        nn = _norm_conf_name(name)
        # month_code 与主站 conference_code 不是同一套；用年+归一化名
        if ("name", y, nn) in export_keys or any(
            _norm_conf_name(c.get("conference_name") or "") == nn and c.get("year") == y
            for c in conferences.values()
        ):
            continue
        # 同名差：导出里同年有近似名
        approx = [
            c
            for c in conferences.values()
            if c.get("year") == y
            and (
                nn in _norm_conf_name(c.get("conference_name") or "")
                or _norm_conf_name(c.get("conference_name") or "") in nn
            )
        ]
        if approx:
            qa4_only_name.append({"qa4": name, "export_approx": approx[0]})
        else:
            qa4_only_maybe_missing.append({"year": y, "name": name, "month_code": row.get("month_code")})

    report["qa4_feasts_n"] = len(qa4)
    report["export_conferences_n"] = len({(c.get("year"), c.get("conference_code")) for c in conferences.values()})
    report["qa4_only_naming_diff_sample"] = qa4_only_name[:25]
    report["qa4_only_likely_missing_sample"] = qa4_only_maybe_missing[:40]
    report["qa4_only_likely_missing_n"] = len(qa4_only_maybe_missing)
    report["qa4_only_naming_diff_n"] = len(qa4_only_name)

    # 专项问题
    def find_conf(*needles: str) -> list[dict]:
        hits = []
        for c in conferences.values():
            blob = f"{c.get('year')} {c.get('conference_code')} {c.get('conference_name')}"
            if all(n in blob for n in needles):
                hits.append(c)
        return hits

    special = {
        "2020_anaheim_spring_ftta": find_conf("2020", "安那翰")
        or [
            c
            for c in conferences.values()
            if c.get("year") == 2020
            and c.get("conference_code")
            and "ftta" in str(c.get("conference_code")).lower()
            and ("s" in str(c.get("conference_code")).lower() or "春" in str(c.get("conference_name") or ""))
        ],
        "years_2024_2026": sorted(
            [
                c
                for c in conferences.values()
                if isinstance(c.get("year"), int) and 2024 <= int(c["year"]) <= 2026
            ],
            key=lambda c: (c.get("year") or 0, str(c.get("conference_code") or "")),
        ),
        "2026_autumn_elders": [
            c
            for c in conferences.values()
            if c.get("year") == 2026
            and (
                "秋" in str(c.get("conference_name") or "")
                or str(c.get("conference_code") or "") in {"if", "it", "el"}
            )
            and ("长老" in str(c.get("conference_name") or "") or "elder" in str(c.get("conference_name") or "").lower() or True)
        ],
    }
    # refine 2026 autumn elders
    special["2026_autumn_elders"] = [
        c
        for c in conferences.values()
        if c.get("year") == 2026
        and (
            "秋季长老" in str(c.get("conference_name") or "")
            or "长老特会" in str(c.get("conference_name") or "")
            or (
                str(c.get("conference_code") or "") in {"if", "it"}
                and "秋" in str(c.get("conference_name") or "")
            )
        )
    ]
    report["special_checks"] = {
        "2020_anaheim_spring_ftta": special["2020_anaheim_spring_ftta"],
        "years_2024_2026_n": len(special["years_2024_2026"]),
        "years_2024_2026": special["years_2024_2026"],
        "2026_autumn_elders": special["2026_autumn_elders"],
    }

    return report


def verify_supplement_dir(root: Path) -> dict[str, Any]:
    """核对补充目录：en 全空不算错误；输出每场篇数。"""
    report: dict[str, Any] = {"dir": str(root), "ok": True, "errors": [], "supplement": True}
    if not root.is_dir():
        report["ok"] = False
        report["errors"].append("supplement dir missing")
        return report
    manifest_path = root / "MANIFEST.json"
    files_meta = []
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        files_meta = manifest.get("files") or []
        report["manifest_n"] = len(files_meta)
        report["conferences_meta"] = manifest.get("conferences")
    else:
        report["errors"].append("MANIFEST.json missing (warn)")
        report["manifest_n"] = 0

    disk = sorted(
        p for p in root.rglob("*.json") if p.name not in {"MANIFEST.json", "failures.json"}
    )
    report["disk_n"] = len(disk)
    by_conf: Counter = Counter()
    empty_en_msgs = 0
    non_empty_en = []
    for p in disk:
        doc = json.loads(p.read_text(encoding="utf-8"))
        mid = doc.get("id") or p.stem
        conf = f"{doc.get('year')} {doc.get('conference_code')} {doc.get('conference_name')}"
        by_conf[conf] += 1
        blocks = doc.get("blocks") or []
        n_empty = sum(1 for b in blocks if isinstance(b, dict) and not str(b.get("en") or "").strip())
        if n_empty == len(blocks) and blocks:
            empty_en_msgs += 1
        elif any(isinstance(b, dict) and str(b.get("en") or "").strip() for b in blocks):
            non_empty_en.append(mid)
        if not doc.get("supplement"):
            report["errors"].append(f"missing supplement=true: {mid}")
    report["msgs_by_conference"] = dict(by_conf.most_common())
    report["empty_en_msgs_n"] = empty_en_msgs
    report["empty_en_ok"] = True  # 补充目录约定 en 可空
    report["non_empty_en_ids"] = non_empty_en[:20]
    if files_meta and len(files_meta) != len(disk):
        report["ok"] = False
        report["errors"].append(f"file count mismatch disk={len(disk)} manifest={len(files_meta)}")
    # sha check soft
    for m in files_meta:
        rel = str(m.get("path") or "").replace("\\", "/")
        p = root / rel
        if not p.is_file():
            report["ok"] = False
            report["errors"].append(f"missing {rel}")
            continue
        if m.get("sha256") and sha256_file(p) != m.get("sha256"):
            report["ok"] = False
            report["errors"].append(f"sha mismatch {rel}")
    return report


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Verify reading JSON export (offline)")
    ap.add_argument("--dir", required=True)
    ap.add_argument("--out", default="", help="可选：写出 JSON 报告")
    ap.add_argument(
        "--supplement",
        action="store_true",
        help="按补充目录规则核对（en 为空不算错误；输出每场篇数）",
    )
    args = ap.parse_args(argv)

    root = Path(args.dir)
    if not root.is_dir():
        print("NOT_A_DIR", root)
        return 2

    if args.supplement:
        report = verify_supplement_dir(root)
        print(f"dir={root} supplement=1 ok={report.get('ok')}")
        if report.get("errors"):
            for e in report["errors"]:
                print("ERROR:", e)
        print(f"disk_n={report.get('disk_n')} empty_en_msgs_n={report.get('empty_en_msgs_n')} (ok)")
        print("msgs_by_conference:")
        for k, n in (report.get("msgs_by_conference") or {}).items():
            print(f"  {k}: {n}")
        if args.out:
            outp = Path(args.out)
            outp.parent.mkdir(parents=True, exist_ok=True)
            outp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print("WROTE", outp)
        return 0 if report.get("ok") else 1

    report = verify_dir(root)
    # 人类可读摘要
    print(f"dir={root}")
    print(f"manifest_n={report.get('manifest_n')} disk_n={report.get('disk_n')} ok={report.get('ok')}")
    if report.get("errors"):
        for e in report["errors"]:
            print("ERROR:", e)
    print(f"total_bytes={report.get('total_bytes')}")
    print(f"life_dujing={report.get('life_dujing')}")
    print(f"feast_dujing={report.get('feast_dujing')}")
    miss = report.get("feast_missing_ids") or []
    print(f"feast_missing_n={len(miss)} by_year={report.get('feast_missing_by_year')}")
    if miss:
        print("--- feast missing dujing ALL ids ---")
        for mid in miss:
            print(mid)
    print(f"empty_en_msgs_n={report.get('empty_en_msgs_n')}")
    print(f"fullwidth_U+3000_en_msgs={report.get('fullwidth_ideographic_space_en_msgs')}")
    print("latest_5_conferences:")
    for c in report.get("latest_5_conferences") or []:
        print(f"  {c.get('year')} {c.get('conference_code')} {c.get('conference_name')}")
    print(
        f"qa4_only naming_diff={report.get('qa4_only_naming_diff_n')} "
        f"likely_missing={report.get('qa4_only_likely_missing_n')}"
    )
    sp = report.get("special_checks") or {}
    print("special 2020 anaheim spring ftta:", sp.get("2020_anaheim_spring_ftta"))
    print("special 2024-2026 n:", sp.get("years_2024_2026_n"))
    print("special 2026 autumn elders:", sp.get("2026_autumn_elders"))

    if args.out:
        outp = Path(args.out)
        outp.parent.mkdir(parents=True, exist_ok=True)
        outp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("WROTE", outp)

    return 0 if report.get("ok") and not miss else (0 if report.get("ok") else 1)


if __name__ == "__main__":
    raise SystemExit(main())
