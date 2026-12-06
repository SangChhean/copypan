# -*- coding: utf-8 -*-
"""离线校验 map_note_json（不连 ES）。

检查：MANIFEST/sha256、篇数 3500、有读经 3437、块非空、id 不重复；
无读经 63 篇写入 CSV。

用法：
  python qa4/scripts/verify_map_note_json.py --dir qa4/data/map_note_json
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path
from typing import Any


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_dir(
    root: Path,
    *,
    expect_n: int = 3500,
    expect_bread: int = 3437,
    missing_csv: Path | None = None,
) -> dict[str, Any]:
    report: dict[str, Any] = {"dir": str(root), "ok": True, "errors": []}
    man_path = root / "MANIFEST.json"
    if not man_path.is_file():
        report["ok"] = False
        report["errors"].append("MANIFEST.json missing")
        return report
    manifest = json.loads(man_path.read_text(encoding="utf-8"))
    files_meta = list(manifest.get("files") or [])
    report["manifest_n"] = len(files_meta)
    disk = sorted(p for p in root.glob("map_note_*.json"))
    report["disk_n"] = len(disk)
    if len(disk) != len(files_meta):
        report["ok"] = False
        report["errors"].append(
            f"file count mismatch: disk={len(disk)} manifest={len(files_meta)}"
        )

    by_path = {str(m.get("path") or m.get("id") or ""): m for m in files_meta}
    sha_fail = 0
    ids: list[str] = []
    empty_blocks = 0
    with_bread = 0
    missing_rows: list[dict[str, str]] = []

    for p in disk:
        meta = by_path.get(p.name) or by_path.get(p.stem)
        dig = sha256_file(p)
        if meta and dig != str(meta.get("sha256") or ""):
            sha_fail += 1
            report["ok"] = False
        doc = json.loads(p.read_text(encoding="utf-8"))
        mid = str(doc.get("id") or p.stem)
        ids.append(mid)
        blocks = doc.get("blocks") or []
        if not isinstance(blocks, list) or not blocks:
            empty_blocks += 1
            report["ok"] = False
        has = any(
            isinstance(b, (list, tuple)) and len(b) >= 2 and str(b[1]) == "b_read"
            for b in blocks
        )
        if has:
            with_bread += 1
        else:
            missing_rows.append(
                {
                    "id": mid,
                    "篇题": str(doc.get("message_title") or ""),
                    "系列": str(doc.get("book_title") or ""),
                }
            )

    report["sha_fail"] = sha_fail
    if sha_fail:
        report["errors"].append(f"sha256 mismatch: {sha_fail}")
    if empty_blocks:
        report["errors"].append(f"empty blocks: {empty_blocks}")
    dup = len(ids) - len(set(ids))
    report["dup_ids"] = dup
    if dup:
        report["ok"] = False
        report["errors"].append(f"duplicate ids: {dup}")

    report["messages"] = len(ids)
    report["with_b_read"] = with_bread
    report["without_b_read"] = len(ids) - with_bread
    if len(ids) != expect_n:
        report["ok"] = False
        report["errors"].append(f"messages={len(ids)} expect={expect_n}")
    if with_bread != expect_bread:
        report["ok"] = False
        report["errors"].append(f"with_b_read={with_bread} expect={expect_bread}")

    if missing_csv is not None:
        missing_csv.parent.mkdir(parents=True, exist_ok=True)
        with missing_csv.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["id", "篇题", "系列"])
            w.writeheader()
            for row in sorted(missing_rows, key=lambda r: r["id"]):
                w.writerow(row)
        report["missing_csv"] = str(missing_csv)
        report["missing_n"] = len(missing_rows)

    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "data" / "map_note_json",
    )
    ap.add_argument(
        "--missing-csv",
        type=Path,
        default=Path(__file__).resolve().parents[1]
        / "data"
        / "reports"
        / "map_note_missing_dujing_63.csv",
    )
    args = ap.parse_args(argv)
    if not args.dir.is_dir():
        print(f"ERR dir not found: {args.dir}", file=sys.stderr)
        return 2
    report = verify_dir(args.dir, missing_csv=args.missing_csv)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
