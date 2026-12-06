# -*- coding: utf-8 -*-
"""从本机 qa4_outline_feasts 生成 reading_json 补充（仅中文）。

篇号：优先取 message_key 路径中的 folder 序号（…/04/msg.… → 4），
不再用可能撞车的 message_number 字段分篇。

默认目标：
  - 全场：1999 秋长老(if)、2000 春长老(is)、2026 秋长老(if)
  - 覆盖层（主站同 id 仍写补充；加载时若修正丢弃主站则用补充）：2018 春长老(is)
  - 缺篇填补（与主站同场篇题无冲突才写）：1999 安那翰全时间(ftta) #4/#20/#27；
    2006 夏训(st) #1–5

输出：qa4/data/reading_json_supplement/feasts/ + MANIFEST.json

用法：
  python qa4/scripts/build_reading_supplement.py
  python qa4/scripts/build_reading_supplement.py --out qa4/data/reading_json_supplement
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Optional

_REPO = Path(__file__).resolve().parents[2]
_QA4 = _REPO / "qa4"
_BACKEND = _QA4 / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from retrieval.feast_html import strip_feast_prefix  # noqa: E402
from retrieval.life_html import outline_level  # noqa: E402
from retrieval.reading_json import load_feast_code_map  # noqa: E402

# (year, month_code, book_title in ES, mode, only_folders|None)
# mode: "full" = 全场（主站已有同号则跳过）；
#       "overlay" = 全场强制写入（与主站同 id 并存；加载主站优先，除非修正丢弃主站）；
#       "gaps" = 仅 only_folders，且与主站同场篇题冲突则跳过
DEFAULT_TARGETS: list[dict[str, Any]] = [
    {
        "year": 1999,
        "month_code": "05",
        "book_title": "1999年秋季长老训练",
        "mode": "full",
        "prefer_code": "if",
    },
    {
        "year": 2000,
        "month_code": "02",
        "book_title": "2000年春季长老训练",
        "mode": "full",
        "prefer_code": "is",
    },
    {
        "year": 2026,
        "month_code": "05",
        "book_title": "2026年秋季长老训练",
        "mode": "full",
        "prefer_code": "if",
    },
    {
        "year": 2018,
        "month_code": "02",
        "book_title": "2018年春季长老训练",
        "mode": "overlay",
        "prefer_code": "is",
    },
    {
        "year": 1999,
        "month_code": "08",
        "book_title": "1999年安那翰全时间训练",
        "mode": "gaps",
        "prefer_code": "ftta",
        "only_folders": [4, 20, 27],
    },
    {
        "year": 2006,
        "month_code": "04",
        "book_title": "2006年夏季训练",
        "mode": "gaps",
        "prefer_code": "st",
        "only_folders": [1, 2, 3, 4, 5],
    },
]


def _load_env(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def _es_client():
    from config.settings import get_settings, reset_settings_cache
    from elasticsearch import Elasticsearch

    reset_settings_cache()
    s = get_settings(require_runtime=False)
    kwargs: dict[str, Any] = {"hosts": [s.es_url], "verify_certs": bool(s.es_verify)}
    if s.es_user:
        kwargs["basic_auth"] = (s.es_user, s.es_secret)
    return Elasticsearch(**kwargs), "qa4_outline_feasts", s


def folder_num_from_key(message_key: str) -> Optional[int]:
    """从 message_key 路径取篇序：…/04/msg. 1 … → 4。"""
    m = re.search(r"/(\d{1,2})/msg", str(message_key or ""))
    return int(m.group(1)) if m else None


def soft_title(t: str) -> str:
    s = str(t or "").strip()
    s = re.sub(r"^第[0-9一二三四五六七八九十百零〇两]+篇", "", s)
    s = s.replace(" ", "").replace("\u3000", "")
    for a, b in (
        ("─", "—"),
        ("–", "—"),
        ("－", "—"),
        ("-", "—"),
        ("藉", "借"),
        ("惟", "唯"),
    ):
        s = s.replace(a, b)
    s = re.sub(r"[—\-·・\.。，、；：:（）\(\)【】\[\]]", "", s)
    return s.replace("的", "")


def titles_conflict(candidate: str, existing: list[str]) -> Optional[str]:
    """若候选篇题与已有篇题软匹配冲突，返回冲突的已有篇题；否则 None。"""
    sn = soft_title(candidate)
    if not sn:
        return None
    for ex in existing:
        es = soft_title(ex)
        if not es:
            continue
        if sn == es:
            return ex
        short, long = (sn, es) if len(sn) <= len(es) else (es, sn)
        if len(short) >= 8 and short in long and (len(short) / max(1, len(long))) >= 0.72:
            return ex
    return None


def group_docs_by_folder(docs: list[dict[str, Any]]) -> dict[int, list[dict[str, Any]]]:
    """按 folder 篇序分组；无法解析 folder 时回退 message_number。

    orphan（message_key 无 /NN/msg）：按 message_number 收齐该篇**全部** chunk，
    按 chunk_index 排序；已有 folder 路径占用的篇号不混入 orphan。
    同 (message_key, chunk_index) 去重，避免重复块。
    """
    by_folder: dict[int, list[dict[str, Any]]] = defaultdict(list)
    orphan: list[dict[str, Any]] = []
    for d in docs:
        fn = folder_num_from_key(str(d.get("message_key") or ""))
        if fn is None or fn <= 0:
            orphan.append(d)
            continue
        by_folder[fn].append(d)

    orphan_by_mn: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for d in orphan:
        mn = int(d.get("message_number") or 0)
        # 已有路径 folder 占用该号 → 不混入（避免撞车）
        if mn > 0 and mn not in by_folder:
            orphan_by_mn[mn].append(d)

    for mn, group in orphan_by_mn.items():
        seen: set[tuple[str, int]] = set()
        ordered: list[dict[str, Any]] = []
        for d in sorted(
            group,
            key=lambda x: (
                int(x.get("chunk_index") or 0),
                str(x.get("message_key") or ""),
            ),
        ):
            key = (str(d.get("message_key") or ""), int(d.get("chunk_index") or 0))
            if key in seen:
                continue
            seen.add(key)
            ordered.append(d)
        by_folder[mn] = ordered
    return dict(by_folder)


def title_for_folder(group: list[dict[str, Any]], folder: int) -> str:
    for d in group:
        mt = str(d.get("message_title") or "").strip()
        if mt:
            return mt
    return f"第{int(folder)}篇"


def _month_to_codes(month_code: str) -> list[str]:
    codes = (load_feast_code_map().get("month_to_codes") or {}).get(str(month_code).zfill(2)) or []
    return [str(c) for c in codes]


def resolve_conference_code(
    year: int,
    month_code: str,
    *,
    prefer_code: Optional[str] = None,
    main_feasts_dir: Optional[Path] = None,
) -> str:
    """优先 prefer_code（与主站 id 对齐）；否则取月码映射中主站已有的场次码。"""
    if prefer_code:
        return str(prefer_code)
    codes = _month_to_codes(month_code)
    if not codes:
        raise SystemExit(f"month_code {month_code} 无映射")
    if main_feasts_dir and main_feasts_dir.is_dir():
        present = set()
        for p in main_feasts_dir.glob(f"feasts_{int(year)}-*.json"):
            m = re.match(rf"feasts_{int(year)}-(.+)_\d+\.json", p.name)
            if m:
                present.add(m.group(1))
        for c in codes:
            if c in present:
                return c
    return codes[0]


def main_conference_titles(
    main_feasts_dir: Path, year: int, code: str
) -> dict[int, str]:
    """主站同场已有：篇号 → 篇题。"""
    out: dict[int, str] = {}
    if not main_feasts_dir.is_dir():
        return out
    for p in sorted(main_feasts_dir.glob(f"feasts_{int(year)}-{code}_*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        mn = int(d.get("message_number") or 0)
        title = ""
        for b in d.get("blocks") or []:
            if isinstance(b, dict) and b.get("type") == "title":
                title = str(b.get("zh") or "")
                break
        if mn > 0:
            out[mn] = title
    return out


def main_conference_name(main_feasts_dir: Path, year: int, code: str) -> Optional[str]:
    if not main_feasts_dir.is_dir():
        return None
    for p in sorted(main_feasts_dir.glob(f"feasts_{int(year)}-{code}_*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        name = str(d.get("conference_name") or "").strip()
        if name:
            return name
    return None


def _level_to_type(level: int) -> str:
    lv = int(level or 0)
    if lv <= 0:
        return "ot1"
    if lv >= 4:
        return "ot4"
    return f"ot{lv}"


def _fetch_conference(es, index: str, book_title: str) -> list[dict[str, Any]]:
    body = {
        "size": 2000,
        "query": {"term": {"book_title": book_title}},
        "sort": [{"message_number": "asc"}, {"chunk_index": "asc"}],
    }
    resp = es.search(index=index, body=body)
    hits = [h.get("_source") or {} for h in (resp.get("hits") or {}).get("hits") or []]
    if hits:
        return hits
    body["query"] = {"match_phrase": {"book_title": book_title}}
    resp = es.search(index=index, body=body)
    return [h.get("_source") or {} for h in (resp.get("hits") or {}).get("hits") or []]


def _lines_from_docs(docs: list[dict], book_title: str, message_title: str) -> list[str]:
    lines: list[str] = []
    for d in docs:
        body = strip_feast_prefix(str(d.get("text") or ""), book_title, message_title)
        for raw in body.splitlines():
            ln = raw.strip()
            if ln:
                lines.append(ln)
    return lines


def _build_blocks(book_title: str, message_title: str, docs: list[dict]) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    title = (message_title or "").strip()
    if title:
        blocks.append({"i": 0, "type": "title", "zh": title, "en": ""})
    from retrieval.life_html import is_empty_dujing_line
    from retrieval.reading_dujing import is_zh_dujing_text

    for ln in _lines_from_docs(docs, book_title, message_title):
        if is_zh_dujing_text(ln) or is_empty_dujing_line(ln):
            continue
        lv = outline_level(ln)
        blocks.append(
            {
                "i": len(blocks),
                "type": _level_to_type(lv),
                "zh": ln,
                "en": "",
            }
        )
    for i, b in enumerate(blocks):
        b["i"] = i
    return blocks


def _bread(year: int, code: str, conference_name: str, message_number: int) -> list[dict[str, str]]:
    return [
        {"text": "首页", "refid": "index"},
        {"text": "节期", "refid": "feasts"},
        {"text": f"{year}年", "refid": f"feasts_{year}"},
        {"text": conference_name, "refid": f"feasts_{year}-{code}"},
        {"text": f"第{int(message_number)}篇", "refid": ""},
    ]


def build_message_doc(
    *,
    year: int,
    code: str,
    conference_name: str,
    message_number: int,
    message_title: str,
    docs: list[dict],
) -> dict[str, Any]:
    mid = f"feasts_{year}-{code}_{int(message_number)}"
    blocks = _build_blocks(conference_name, message_title, docs)
    return {
        "id": mid,
        "kind": "feasts",
        "bread": _bread(year, code, conference_name, message_number),
        "blocks": blocks,
        "year": int(year),
        "conference_code": code,
        "conference_name": conference_name,
        "message_number": int(message_number),
        "supplement": True,
        "en_status": "missing",
    }


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def select_folders_for_target(
    by_folder: dict[int, list[dict[str, Any]]],
    target: dict[str, Any],
    main_titles: dict[int, str],
) -> tuple[list[int], list[dict[str, Any]]]:
    """返回 (要写入的 folder 列表, 冲突跳过记录)。"""
    mode = target.get("mode") or "full"
    only = target.get("only_folders")
    skipped: list[dict[str, Any]] = []
    if mode in {"full", "overlay"}:
        folders = sorted(by_folder.keys())
    else:
        folders = [int(n) for n in (only or []) if int(n) in by_folder]

    # overlay：与主站同号并存写入（加载时主站优先；修正丢弃主站后用补充）
    if mode == "overlay":
        return folders, []

    keep: list[int] = []
    existing_title_list = list(main_titles.values())
    for fn in folders:
        group = by_folder[fn]
        title = title_for_folder(group, fn)
        if fn in main_titles:
            skipped.append(
                {
                    "folder": fn,
                    "title": title,
                    "reason": "same_message_number_exists_on_main",
                    "main_title": main_titles[fn],
                }
            )
            continue
        hit = titles_conflict(title, existing_title_list)
        if hit is not None:
            skipped.append(
                {
                    "folder": fn,
                    "title": title,
                    "reason": "title_conflicts_with_main",
                    "main_title": hit,
                }
            )
            continue
        keep.append(fn)
    return keep, skipped


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Build reading_json_supplement from qa4_outline_feasts")
    ap.add_argument(
        "--out",
        type=Path,
        default=_QA4 / "data" / "reading_json_supplement",
        help="输出根目录（含 feasts/）",
    )
    ap.add_argument(
        "--main",
        type=Path,
        default=None,
        help="主站 reading_json 根目录（用于缺篇冲突核对与场次码对齐）",
    )
    args = ap.parse_args(argv)

    _load_env(_BACKEND / ".env")
    es, index, settings = _es_client()
    if not es.ping():
        print("ERROR: ES ping failed", file=sys.stderr)
        return 2
    if not es.indices.exists(index=index):
        print(f"ERROR: index missing: {index}", file=sys.stderr)
        return 2

    main_root = Path(args.main) if args.main else Path(settings.reading_json_dir)
    main_feasts = main_root / "feasts"

    out_root: Path = args.out
    feast_dir = out_root / "feasts"
    # 重新生成：清空旧 feasts json
    if feast_dir.is_dir():
        for p in feast_dir.glob("*.json"):
            p.unlink()
    feast_dir.mkdir(parents=True, exist_ok=True)

    written: list[dict[str, Any]] = []
    summary: list[dict[str, Any]] = []
    skipped_all: list[dict[str, Any]] = []
    audit: list[dict[str, Any]] = []

    for target in DEFAULT_TARGETS:
        year = int(target["year"])
        month_code = str(target["month_code"])
        book_title = str(target["book_title"])
        prefer = target.get("prefer_code")
        code = resolve_conference_code(
            year, month_code, prefer_code=prefer, main_feasts_dir=main_feasts
        )
        conf_name = main_conference_name(main_feasts, year, code) or book_title
        docs = _fetch_conference(es, index, book_title)
        if not docs:
            summary.append(
                {
                    "book_title": book_title,
                    "year": year,
                    "code": code,
                    "status": "missing_on_es",
                    "messages": 0,
                    "chunks": 0,
                }
            )
            print(f"MISSING on ES: {book_title}")
            continue

        by_folder = group_docs_by_folder(docs)
        main_titles = main_conference_titles(main_feasts, year, code)
        keep, skipped = select_folders_for_target(by_folder, target, main_titles)
        for s in skipped:
            s.update({"year": year, "conference_code": code, "book_title": book_title})
            skipped_all.append(s)

        # 审计：folder 集合 vs 旧 message_number 集合
        msg_nums = sorted({int(d.get("message_number") or 0) for d in docs if int(d.get("message_number") or 0) > 0})
        audit.append(
            {
                "book_title": book_title,
                "year": year,
                "code": code,
                "mode": target.get("mode"),
                "folders": sorted(by_folder.keys()),
                "message_numbers_field": msg_nums,
                "folder_count": len(by_folder),
                "message_number_count": len(msg_nums),
                "written_folders": keep,
                "skipped": skipped,
            }
        )

        n_files = 0
        for fn in keep:
            group = by_folder[fn]
            # 同 folder 内按 chunk_index 排序
            group = sorted(group, key=lambda d: int(d.get("chunk_index") or 0))
            mt = title_for_folder(group, fn)
            doc = build_message_doc(
                year=year,
                code=code,
                conference_name=conf_name,
                message_number=fn,
                message_title=mt,
                docs=group,
            )
            path = feast_dir / f"{doc['id']}.json"
            raw = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
            path.write_text(raw, encoding="utf-8")
            written.append(
                {
                    "id": doc["id"],
                    "path": str(path.relative_to(out_root)).replace("\\", "/"),
                    "blocks": len(doc["blocks"]),
                    "sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
                    "year": year,
                    "conference_code": code,
                    "conference_name": conf_name,
                    "message_number": fn,
                }
            )
            n_files += 1

        summary.append(
            {
                "book_title": book_title,
                "year": year,
                "code": code,
                "status": "ok",
                "messages": n_files,
                "chunks": len(docs),
                "folders_on_es": len(by_folder),
                "skipped_conflicts": len(skipped),
            }
        )
        print(
            f"OK {book_title} → {code}: wrote {n_files} / folders={len(by_folder)} "
            f"skipped={len(skipped)} chunks={len(docs)}"
        )

    manifest = {
        "kind": "reading_json_supplement",
        "source_index": index,
        "files": written,
        "n_files": len(written),
        "conferences": summary,
        "skipped_conflicts": skipped_all,
        "audit": audit,
        "note": "en 一律空；supplement=true; en_status=missing；篇号取自 message_key folder",
    }
    man_path = out_root / "MANIFEST.json"
    for row in written:
        p = out_root / row["path"]
        row["sha256"] = sha256_file(p)
    man_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("WROTE", man_path, "files", len(written))
    if skipped_all:
        print("SKIPPED conflicts:", len(skipped_all))
        for s in skipped_all:
            print(" ", s)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
