# -*- coding: utf-8 -*-
"""从原始 map_note.json 生成一篇一文件的 map_note_json（仅标准库）。

用法：
  python qa4/scripts/build_map_note_json.py \\
    --src "G:/PanAI用/Pansearch数据备份/note_temp/json备份/map_note.json" \\
    --out qa4/data/map_note_json

id 规则：沿用源文档 `id`（如 map_note_75-1-1）；重复生成结果一致。
块：保留 title / b_read / ot1–ot4，跳过 bookname；格式 [文字, 类型]。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

_KEEP_TYPES = frozenset({"title", "b_read", "ot1", "ot2", "ot3", "ot4"})
_MSG_NUM_RE = re.compile(r"^第([一二三四五六七八九十百千〇零○\d]+)篇")
_CN = {
    "〇": 0,
    "零": 0,
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _cn_num(s: str) -> int:
    s = (s or "").strip()
    if not s:
        return 0
    if s.isdigit():
        return int(s)
    if s == "十":
        return 10
    if s.startswith("十"):
        return 10 + _CN.get(s[1:], 0)
    if "十" in s:
        a, _, b = s.partition("十")
        return _CN.get(a, 0) * 10 + (_CN.get(b, 0) if b else 0)
    total = 0
    for ch in s:
        if ch not in _CN:
            return 0
        total = total * 10 + _CN[ch] if total else _CN[ch]
    return total


def message_number_of(doc: dict[str, Any]) -> int:
    title = str(doc.get("text") or "").strip()
    m = _MSG_NUM_RE.match(title)
    if m:
        n = _cn_num(m.group(1))
        if n > 0:
            return n
    # id 末段：map_note_75-1-22 → 22
    mid = str(doc.get("id") or "")
    parts = mid.rsplit("-", 1)
    if len(parts) == 2 and parts[1].isdigit():
        return int(parts[1])
    return 0


def convert_doc(doc: dict[str, Any]) -> dict[str, Any]:
    mid = str(doc.get("id") or "").strip()
    if not mid:
        raise ValueError("missing id")
    book_title = str(doc.get("source") or "").strip()
    message_title = str(doc.get("text") or "").strip()
    blocks: list[list[str]] = []
    for item in doc.get("msg") or []:
        if not isinstance(item, dict):
            continue
        typ = str(item.get("type") or "").strip()
        if typ not in _KEEP_TYPES:
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        blocks.append([text, typ])
    return {
        "id": mid,
        "book_title": book_title,
        "message_title": message_title,
        "message_number": message_number_of(doc),
        "blocks": blocks,
    }


def build(src: Path, out_dir: Path) -> dict[str, Any]:
    data = json.loads(src.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise SystemExit("source must be a JSON array")
    out_dir.mkdir(parents=True, exist_ok=True)
    # 清空旧篇文件（保留目录）
    for old in out_dir.glob("map_note_*.json"):
        old.unlink()
    files_meta: list[dict[str, Any]] = []
    n_bread = 0
    seen: set[str] = set()
    for doc in data:
        if not isinstance(doc, dict):
            continue
        converted = convert_doc(doc)
        mid = converted["id"]
        if mid in seen:
            raise SystemExit(f"duplicate id: {mid}")
        seen.add(mid)
        if any(b[1] == "b_read" for b in converted["blocks"]):
            n_bread += 1
        dest = out_dir / f"{mid}.json"
        dest.write_text(
            json.dumps(converted, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        files_meta.append(
            {
                "id": mid,
                "path": dest.name,
                "sha256": sha256_file(dest),
                "message_title": converted["message_title"],
                "book_title": converted["book_title"],
                "message_number": converted["message_number"],
                "has_b_read": any(b[1] == "b_read" for b in converted["blocks"]),
            }
        )
    files_meta.sort(key=lambda x: x["id"])
    manifest = {
        "format": "map_note_json_v1",
        "source": str(src.resolve()),
        "n_files": len(files_meta),
        "counts": {
            "messages": len(files_meta),
            "with_b_read": n_bread,
            "without_b_read": len(files_meta) - n_bread,
        },
        "id_rule": "源文档 id 原样（如 map_note_75-1-1）；稳定、唯一、可重复生成",
        "files": files_meta,
    }
    man_path = out_dir / "MANIFEST.json"
    man_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build map_note_json from source map_note.json")
    ap.add_argument(
        "--src",
        type=Path,
        default=Path(r"G:\PanAI用\Pansearch数据备份\note_temp\json备份\map_note.json"),
    )
    ap.add_argument(
        "--out",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "data" / "map_note_json",
    )
    args = ap.parse_args(argv)
    if not args.src.is_file():
        print(f"ERR source not found: {args.src}", file=sys.stderr)
        return 2
    man = build(args.src, args.out)
    c = man["counts"]
    print(
        f"OK messages={c['messages']} with_b_read={c['with_b_read']} "
        f"without={c['without_b_read']} out={args.out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
