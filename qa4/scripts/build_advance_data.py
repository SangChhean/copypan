# -*- coding: utf-8 -*-
"""进展资料整理：从桌面最新 organic_advance JSON 生成 advance_entries.json。

用法:
  python qa4/scripts/build_advance_data.py build
  python qa4/scripts/build_advance_data.py verify

不连图谱；不读 graph_annotations；不调模型。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

_TOOLS = Path(__file__).resolve().parent
_QA4 = _TOOLS.parent
_BACKEND = _QA4 / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

DEFAULT_SRC = Path(
    r"C:\Users\28121\Desktop\可导入资料\2 特殊标注\【organic_advance】生机关联的进展（最新）.json"
)
DEFAULT_OUT_DIR = _QA4 / "data" / "advance"
EXPECT_ENTRIES = 83


def _id_for_title(title: str) -> str:
    h = hashlib.sha1(title.encode("utf-8")).hexdigest()[:12]
    return f"adv_{h}"


def merge_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """同 title 合并；content 必须完全相同，否则抛错。"""
    by_title: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if not isinstance(r, dict):
            raise ValueError(f"非对象条目：{type(r).__name__}")
        title = str(r.get("title") or "").strip()
        if not title:
            raise ValueError(f"空 title：name={r.get('name')!r}")
        by_title[title].append(r)

    out: list[dict[str, Any]] = []
    for title in sorted(by_title.keys()):
        group = by_title[title]
        contents = [str(x.get("content") or "") for x in group]
        if len(set(contents)) != 1:
            names = [str(x.get("name") or "") for x in group]
            raise SystemExit(
                f"同 title 但 content 不同，已停止：title={title!r} names={names} "
                f"content_lens={[len(c) for c in contents]}"
            )
        aliases: list[str] = []
        seen: set[str] = set()
        for x in group:
            name = str(x.get("name") or "").strip()
            if name and name not in seen:
                seen.add(name)
                aliases.append(name)
        # 确保 title 自身也在 aliases（若某行 name==title 已含；否则补上）
        if title not in seen:
            aliases.insert(0, title)
        out.append(
            {
                "id": _id_for_title(title),
                "title": title,
                "aliases": aliases,
                "content": contents[0],
            }
        )
    return out


def build(*, src: Path, out_dir: Path) -> list[dict[str, Any]]:
    if not src.is_file():
        raise SystemExit(f"源文件不存在：{src}")
    raw = json.loads(src.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise SystemExit(f"源须为数组，实际 {type(raw).__name__}")
    entries = merge_rows(raw)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "advance_entries.json"
    meta = {
        "source": str(src),
        "source_rows": len(raw),
        "entries": len(entries),
        "expect": EXPECT_ENTRIES,
    }
    path.write_text(
        json.dumps(entries, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (out_dir / "_build_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"BUILD ok entries={len(entries)} expect={EXPECT_ENTRIES} -> {path}")
    if len(entries) != EXPECT_ENTRIES:
        print(f"WARN entry count {len(entries)} != expect {EXPECT_ENTRIES}")
    return entries


def verify(*, out_dir: Path) -> int:
    path = out_dir / "advance_entries.json"
    if not path.is_file():
        print(f"VERIFY fail: missing {path}")
        return 1
    entries = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(entries, list):
        print("VERIFY fail: not a list")
        return 1
    ids = [e.get("id") for e in entries]
    titles = [e.get("title") for e in entries]
    ok = True
    if len(entries) != EXPECT_ENTRIES:
        print(f"VERIFY fail: count={len(entries)} expect={EXPECT_ENTRIES}")
        ok = False
    if len(ids) != len(set(ids)):
        print("VERIFY fail: duplicate ids")
        ok = False
    if len(titles) != len(set(titles)):
        print("VERIFY fail: duplicate titles")
        ok = False
    for e in entries:
        if not e.get("id") or not e.get("title"):
            print("VERIFY fail: empty id/title")
            ok = False
            break
        if "content" not in e:
            print("VERIFY fail: missing content")
            ok = False
            break
        aliases = e.get("aliases")
        if not isinstance(aliases, list) or not aliases:
            print(f"VERIFY fail: bad aliases for {e.get('title')}")
            ok = False
            break
    if ok:
        print(f"VERIFY ok entries={len(entries)}")
        return 0
    return 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["build", "verify"])
    p.add_argument("--src", type=Path, default=DEFAULT_SRC)
    p.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    args = p.parse_args(argv)
    if args.cmd == "build":
        build(src=args.src, out_dir=args.out_dir)
        return verify(out_dir=args.out_dir)
    return verify(out_dir=args.out_dir)


if __name__ == "__main__":
    raise SystemExit(main())
