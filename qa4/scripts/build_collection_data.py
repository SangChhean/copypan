# -*- coding: utf-8 -*-
"""汇集资料整理：从 clear_data 分片生成 reading_json/cwwl|cwwn 与 collection_catalog.jsonl。

用法:
  python qa4/scripts/build_collection_data.py build
  python qa4/scripts/build_collection_data.py verify
  python qa4/scripts/build_collection_data.py build --src-root <clear_data> --out qa4/data

只读源目录；不连 ES；不调模型。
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

_TOOLS = Path(__file__).resolve().parent
_QA4 = _TOOLS.parent
_BACKEND = _QA4 / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

DEFAULT_SRC_ROOT = Path(r"G:\PanAI用\Pansearch数据备份\pansearch\clear_data")
DEFAULT_OUT = _QA4 / "data"

# 摸底预期篇数（survey_wenji_json.md）
EXPECT_CWWL = 7456
EXPECT_CWWN = 1366

# 李文集阶段：首年 → group 2–6
_LEE_BANDS = [
    (2, 1932, 1960),
    (3, 1961, 1973),
    (4, 1974, 1984),
    (5, 1985, 1990),
    (6, 1991, 1997),
]

# type 规范化：源脏值 → life/feasts 已用类型（文本一字不改）
# 规则清单见阶段一汇报
_TYPE_MAP_EXACT = {
    "title": "title",
    "text": "text",
    "heading": "heading",
    "heading_1": "heading",
    "heading_2": "heading",
    "heading_3": "heading",
    "heading_4": "heading",
    "headings": "heading",
    "bible_reading": "b_read",
    "preface": "text",
    "preface_heading": "heading",
    "tilte": "title",  # 拼写错误
    "Title": "title",
    "bookname": None,  # 不入 blocks，仅元数据
}


def _norm_type(raw: Any) -> Optional[str]:
    s = str(raw or "")
    stripped = s.strip()
    if stripped in _TYPE_MAP_EXACT:
        return _TYPE_MAP_EXACT[stripped]
    low = stripped.lower().replace(" ", "_")
    if low in {"title", "tilte", "titel", "tittle"}:
        return "title"
    if low in {"bible_reading", "bible-reading", "b_read"}:
        return "b_read"
    if low.startswith("heading"):
        return "heading"
    if low == "text":
        return "text"
    # 整句英文等异常 type：按正文块保留
    if stripped and " " in stripped and not stripped.startswith("heading"):
        return "text"
    if stripped == "":
        return "text"
    return "text"


def _src_level_from_type(raw: Any) -> Optional[int]:
    """源 heading_N → N（1–4）；无编号 heading / 其它 → None。"""
    s = str(raw or "").strip().lower().replace(" ", "_")
    m = re.match(r"^heading_([1-4])$", s)
    if m:
        return int(m.group(1))
    return None


def _message_id_from_rec(rec: dict) -> Optional[str]:
    for t in rec.get("tags") or []:
        if isinstance(t, (list, tuple)) and len(t) >= 2 and t[0] == "查看整篇":
            return str(t[1])
    rid = str(rec.get("id") or "")
    if "#" not in rid:
        return None
    left, right = rid.split("#", 1)
    if "-" in right:
        return f"{left}#{right.rsplit('-', 1)[0]}"
    return rid


def _book_id_from_rec(rec: dict) -> Optional[str]:
    if str(rec.get("type") or "") == "bookname":
        return str(rec.get("id") or "") or None
    for t in rec.get("tags") or []:
        if isinstance(t, (list, tuple)) and len(t) >= 2 and t[0] == "查看目录":
            return str(t[1])
    return None


def _chunk_ord(rec_id: str, message_id: str) -> int:
    """块序：id 去掉 message_id 前缀后的尾数。"""
    rid = str(rec_id or "")
    prefix = message_id + "-"
    if rid.startswith(prefix):
        tail = rid[len(prefix) :]
        try:
            return int(tail)
        except ValueError:
            return 0
    # title 块 id 形如 …#1-1
    if "#" in rid:
        right = rid.split("#", 1)[1]
        if "-" in right:
            try:
                return int(right.rsplit("-", 1)[1])
            except ValueError:
                return 0
    return 0


def _parse_msg_number(message_id: str) -> int:
    """# 后：数字→int；A→-1（序言类，排在 0 前）。"""
    if "#" not in message_id:
        return 0
    suf = message_id.split("#", 1)[1]
    if suf.isdigit() or (suf.startswith("-") and suf[1:].isdigit()):
        return int(suf)
    if suf.upper() == "A":
        return -1
    # 其它非数字：尽量取前导数字
    m = re.match(r"(\d+)", suf)
    return int(m.group(1)) if m else 0


def _cwwl_years(message_id: str) -> tuple[Optional[int], Optional[int]]:
    m = re.match(r"^cwwl_(\d{4})(?:-(\d{4}))?-", message_id)
    if not m:
        return None, None
    y0 = int(m.group(1))
    y1 = int(m.group(2)) if m.group(2) else y0
    return y0, y1


def _cwwl_vol_book(message_id: str) -> tuple[int, int]:
    # cwwl_YYYY[-YYYY]-VOL-BOOK#MSG
    left = message_id.split("#", 1)[0]
    m = re.match(r"^cwwl_\d{4}(?:-\d{4})?-(\d+)-(\d+)$", left)
    if m:
        return int(m.group(1)), int(m.group(2))
    return 0, 0


def _cwwn_series_book(message_id: str) -> tuple[int, int]:
    left = message_id.split("#", 1)[0]
    m = re.match(r"^cwwn_(\d+)-(\d+)$", left)
    if m:
        return int(m.group(1)), int(m.group(2))
    return 0, 0


def _lee_group(year0: Optional[int]) -> int:
    if year0 is None:
        return 2  # 不应出现；摸底全有年
    for g, a, b in _LEE_BANDS:
        if a <= year0 <= b:
            return g
    # 超出六阶段年带：仍写入，group 暂挂 6 邻近？指令未写 → 用 0 标记异常
    return 0


def _filename_for_id(message_id: str) -> str:
    return message_id.replace("#", "_") + ".json"


def _windows_safe(name: str) -> bool:
    return not any(c in name for c in '<>:"/\\|?*')


def _sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _shard_files(src_dir: Path, kind: str) -> list[Path]:
    files = list(src_dir.glob(f"{kind}_*.json"))

    def num(p: Path) -> int:
        m = re.search(rf"{re.escape(kind)}_(\d+)\.json$", p.name)
        return int(m.group(1)) if m else 10**9

    return sorted(files, key=num)


def load_source_kind(src_root: Path, kind: str) -> tuple[dict[str, list[dict]], dict[str, str]]:
    """返回 message_id → 块记录列表（未排序）；book_id → 书名 zh。"""
    src_dir = src_root / kind
    msgs: dict[str, list[dict]] = defaultdict(list)
    books: dict[str, str] = {}
    for fp in _shard_files(src_dir, kind):
        data = json.loads(fp.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise RuntimeError(f"{fp.name} 根节点不是数组")
        for rec in data:
            if not isinstance(rec, dict):
                continue
            bid = _book_id_from_rec(rec)
            if bid and str(rec.get("type") or "") == "bookname":
                books[bid] = str(rec.get("zh") or "")
            mid = _message_id_from_rec(rec)
            if mid:
                msgs[mid].append(rec)
    # 每篇按块序稳定排序
    for mid, recs in msgs.items():
        recs.sort(key=lambda r: (_chunk_ord(str(r.get("id") or ""), mid), str(r.get("id") or "")))
    return dict(msgs), books


def _book_id_for_message(kind: str, message_id: str) -> str:
    left = message_id.split("#", 1)[0]
    if kind == "cwwn":
        m = re.match(r"^(cwwn_\d+)-(\d+)$", left)
        if m:
            return f"{m.group(1)}_{m.group(2)}"
    return left


def _volume_label(kind: str, message_id: str, book_title: str) -> str:
    if kind == "cwwn":
        s, b = _cwwn_series_book(message_id)
        return f"第{s}辑第{b}册"
    y0, y1 = _cwwl_years(message_id)
    vol, book = _cwwl_vol_book(message_id)
    if y0 and y1 and y0 != y1:
        return f"{y0}-{y1}年第{vol}册-{book}"
    if y0:
        return f"{y0}年第{vol}册-{book}"
    return book_title.split("，")[0] if book_title else ""


def _recover_message_title(book_title: str, recs: list[dict]) -> Optional[str]:
    """无 title 块时：若粘连 title 字段以书名为前缀，剩余非空且不是书名重复 → 作篇题。

    规则（确定才用）：
    - 取该篇任一非空 rec['title']（粘连「书名＋篇题」）
    - book_title 非空且 sticky.startswith(book_title)
    - rest = sticky[len(book_title):]（不剥标点，因源常无分隔符）
    - rest 非空、rest != book_title、且不以 book_title 开头 → 采用
    不猜：书名整段重复粘贴等情形返回 None。
    """
    bt = (book_title or "").strip()
    if not bt:
        return None
    sticky = ""
    for rec in recs:
        t = str(rec.get("title") or "")
        if t.strip():
            sticky = t
            break
    if not sticky.startswith(bt):
        return None
    rest = sticky[len(bt) :]
    if not rest.strip():
        return None
    if rest == bt or rest.startswith(bt):
        return None

    def _compact(s: str) -> str:
        return re.sub(r"[\s，,、．.]+", "", s or "")

    # 书名重复粘贴（仅空白/标点差异）→ 不恢复
    if _compact(rest) == _compact(bt):
        return None
    # 二次确认：source 中文串含「篇题」且含 rest
    for rec in recs:
        src = rec.get("source")
        if not isinstance(src, list) or not src:
            continue
        s0 = str(src[0] or "")
        if "篇题" in s0 and bt in s0 and rest in s0:
            return rest
    # 无 source 可证时，仍接受 strip 结果（cwwl 多数 sticky/source 一致）
    return rest


def build_message_doc(
    kind: str,
    message_id: str,
    recs: list[dict],
    books: dict[str, str],
) -> dict[str, Any]:
    author = "李常受" if kind == "cwwl" else "倪柝声"
    bid = _book_id_for_message(kind, message_id)
    book_title = books.get(bid) or books.get(message_id.split("#", 1)[0]) or ""
    message_title = ""
    blocks: list[dict] = []
    i = 0
    for rec in recs:
        nt = _norm_type(rec.get("type"))
        if nt is None:
            continue
        zh = rec.get("zh")
        en = rec.get("en")
        # 文本一字不改（含 None→仍写空串以对齐 life 习惯用 str）
        zh_s = "" if zh is None else str(zh)
        en_s = "" if en is None else str(en)
        if nt == "title" and not message_title:
            message_title = zh_s
        block: dict[str, Any] = {"i": i, "type": nt, "zh": zh_s, "en": en_s}
        # 仅 cwwl：源 heading_N 保留 src_level；无编号 heading 不加
        if kind == "cwwl" and nt == "heading":
            src_lv = _src_level_from_type(rec.get("type"))
            if src_lv is not None:
                block["src_level"] = src_lv
        blocks.append(block)
        i += 1
    # 若书名仍空：从首块 title 字段粘连启发式
    if not book_title:
        for rec in recs:
            full = str(rec.get("title") or "")
            if full:
                if message_title and full.endswith(message_title):
                    book_title = full[: -len(message_title)].rstrip("，, ")
                else:
                    for sep in ("，", ","):
                        if sep in full:
                            book_title = full.split(sep, 1)[0]
                            break
                if book_title:
                    break
    if not message_title:
        recovered = _recover_message_title(book_title, recs)
        if recovered:
            message_title = recovered
    msg_no = _parse_msg_number(message_id)
    y0 = y1 = None
    if kind == "cwwl":
        y0, y1 = _cwwl_years(message_id)
    volume = _volume_label(kind, message_id, book_title)
    bread = [
        {"text": "首页", "refid": "index"},
        {"text": "李常受文集" if kind == "cwwl" else "倪柝声文集", "refid": kind},
        {"text": book_title or volume, "refid": bid},
        {"text": message_title or f"第{msg_no}篇", "refid": ""},
    ]
    doc = {
        "id": message_id,
        "kind": kind,
        "bread": bread,
        "blocks": blocks,
        "message_number": msg_no,
        "author": author,
        "book_title": book_title,
        "message_title": message_title,
        "volume": volume,
        "year": y0,
        "year_end": y1,
        "source_message_id": message_id,
    }
    return doc


def write_kind_messages(
    kind: str,
    msgs: dict[str, list[dict]],
    books: dict[str, str],
    out_reading: Path,
) -> list[dict[str, Any]]:
    dest = out_reading / kind
    if dest.exists():
        for p in dest.glob("*.json"):
            p.unlink()
    else:
        dest.mkdir(parents=True, exist_ok=True)
    catalog_rows: list[dict[str, Any]] = []
    names: set[str] = set()
    for mid in sorted(msgs.keys()):
        fname = _filename_for_id(mid)
        if not _windows_safe(fname):
            raise RuntimeError(f"非法文件名: {fname}")
        if fname in names:
            raise RuntimeError(f"文件名冲突: {fname}")
        names.add(fname)
        doc = build_message_doc(kind, mid, msgs[mid], books)
        path = dest / fname
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        rel = f"reading_json/{kind}/{fname}"
        y0, y1 = doc.get("year"), doc.get("year_end")
        if kind == "cwwn":
            group = 1
            s, b = _cwwn_series_book(mid)
            sort = f"1|{s:02d}|{b:02d}|{doc['message_number']:05d}|{mid}"
        else:
            group = _lee_group(y0 if isinstance(y0, int) else None)
            vol, book = _cwwl_vol_book(mid)
            sort = (
                f"{group}|{int(y0 or 0):04d}|{vol:03d}|{book:03d}|"
                f"{doc['message_number']:05d}|{mid}"
            )
        catalog_rows.append(
            {
                "id": mid,
                "kind": kind,
                "group": group,
                "author": doc["author"],
                "book_title": doc["book_title"],
                "message_title": doc["message_title"],
                "message_number": doc["message_number"],
                "year": y0,
                "year_end": y1,
                "sort": sort,
                "path": rel,
            }
        )
    return catalog_rows


def scan_life_catalog(out: Path) -> list[dict[str, Any]]:
    from retrieval.life_html import book_no_for_life_title
    from retrieval.reading_json import (
        load_message,
        resolve_reading_json_dir,
        resolve_reading_supplement_dir,
    )

    main = out / "reading_json"
    if not main.is_dir():
        main = resolve_reading_json_dir()
    life_dir = main / "life"
    supp = out / "reading_json_supplement"
    if not supp.is_dir():
        try:
            supp = resolve_reading_supplement_dir() or Path()
        except Exception:
            supp = Path()
    ids: set[str] = set()
    if life_dir.is_dir():
        for p in life_dir.glob("life_*.json"):
            ids.add(p.stem)
    supp_life = Path(supp) / "life" if supp else Path()
    if supp_life.is_dir():
        for p in supp_life.glob("life_*.json"):
            ids.add(p.stem)
    rows: list[dict[str, Any]] = []
    for mid in sorted(ids):
        try:
            doc = load_message(
                mid,
                root=main,
                supplement_dir=Path(supp) if Path(supp).is_dir() else None,
                include_supplement=True,
                use_cache=False,
                apply_corrections=False,
            )
        except Exception:
            continue
        book_title = ""
        for b in doc.get("bread") or []:
            if isinstance(b, dict):
                t = str(b.get("text") or "")
                if t.endswith("生命读经") and t != "生命读经":
                    book_title = t
                    break
        if not book_title:
            book_title = str(doc.get("book_title") or "")
        message_title = ""
        for b in doc.get("blocks") or []:
            if isinstance(b, dict) and b.get("type") == "title":
                message_title = str(b.get("zh") or "")
                break
        msg_no = int(doc.get("message_number") or 0)
        # 优先磁盘 book_no（夹具/导出已写）；再回退书名映射（个别异体字书名可能映射失败）
        bno = int(doc.get("book_no") or 0) or (book_no_for_life_title(book_title) or 0)
        fname = mid + ".json"
        # path：主站有则主站，否则 supplement
        if (main / "life" / fname).is_file():
            rel = f"reading_json/life/{fname}"
        else:
            rel = f"reading_json_supplement/life/{fname}"
        sort = f"4|{int(bno):03d}|{msg_no:05d}|{mid}"
        rows.append(
            {
                "id": mid,
                "kind": "life",
                "group": 4,
                "author": "李常受",
                "book_title": book_title,
                "message_title": message_title,
                "message_number": msg_no,
                "year": None,
                "year_end": None,
                "sort": sort,
                "path": rel,
            }
        )
    return rows


def scan_feasts_catalog(out: Path) -> list[dict[str, Any]]:
    from retrieval.reading_corrections import evaluate_corrections, resolve_load_source
    from retrieval.reading_json import (
        build_feast_index,
        load_message,
        message_path,
        resolve_reading_json_dir,
        resolve_reading_supplement_dir,
    )

    main = out / "reading_json"
    if not main.is_dir():
        main = resolve_reading_json_dir()
    try:
        supp = out / "reading_json_supplement"
        if not supp.is_dir():
            supp = resolve_reading_supplement_dir()
    except Exception:
        supp = None
    supp_path = Path(supp) if supp and Path(supp).is_dir() else None

    idx = build_feast_index(
        root=main,
        supplement_dir=supp_path,
        include_supplement=True,
        apply_corrections=True,
    )
    plan = evaluate_corrections(main)
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for (year, code), info in sorted(idx.items()):
        for mno in sorted(info.message_numbers):
            mid = f"feasts_{year}-{code}_{mno}"
            if mid in seen:
                continue
            seen.add(mid)
            try:
                doc = load_message(
                    mid,
                    root=main,
                    supplement_dir=supp_path,
                    include_supplement=True,
                    use_cache=False,
                    apply_corrections=True,
                )
            except Exception:
                continue
            message_title = ""
            for b in doc.get("blocks") or []:
                if isinstance(b, dict) and b.get("type") == "title":
                    message_title = str(b.get("zh") or "")
                    break
            conf = str(doc.get("conference_name") or info.conference_name or "")
            # 物理路径：修正表可能改挂文件名（逻辑 id 仍用 mid）
            physical_mid, _meta = resolve_load_source(plan, mid, main=main)
            disk_mid = mid
            rel = None
            if physical_mid and physical_mid not in {"__missing__", "__discard_main__"}:
                disk_mid = physical_mid
                p_main = message_path(main, disk_mid)
                if p_main.is_file():
                    rel = f"reading_json/feasts/{p_main.name}"
            if rel is None:
                p_main = message_path(main, mid)
                if p_main.is_file():
                    rel = f"reading_json/feasts/{p_main.name}"
                elif supp_path is not None:
                    p_supp = message_path(supp_path, mid)
                    if p_supp.is_file():
                        rel = f"reading_json_supplement/feasts/{p_supp.name}"
                    else:
                        p_supp2 = message_path(supp_path, disk_mid)
                        if p_supp2.is_file():
                            rel = f"reading_json_supplement/feasts/{p_supp2.name}"
            if rel is None:
                # 仍写相对路径占位，verify 会报
                rel = f"reading_json/feasts/{mid}.json"
            sort = f"7|{int(year):04d}|{code}|{int(mno):05d}|{mid}"
            rows.append(
                {
                    "id": mid,
                    "kind": "feasts",
                    "group": 7,
                    "author": "李常受",
                    "book_title": conf,
                    "message_title": message_title,
                    "message_number": int(mno),
                    "year": int(year),
                    "year_end": int(year),
                    "sort": sort,
                    "path": rel,
                }
            )
    return rows


def cmd_build(src_root: Path, out: Path) -> int:
    reading = out / "reading_json"
    collection = out / "collection"
    collection.mkdir(parents=True, exist_ok=True)

    all_rows: list[dict[str, Any]] = []
    for kind in ("cwwl", "cwwn"):
        print(f"BUILD loading {kind} …")
        msgs, books = load_source_kind(src_root, kind)
        print(f"BUILD {kind} messages={len(msgs)} books={len(books)}")
        rows = write_kind_messages(kind, msgs, books, reading)
        all_rows.extend(rows)
        print(f"BUILD wrote reading_json/{kind}/ n={len(rows)}")

    print("BUILD scanning life …")
    life_rows = scan_life_catalog(out)
    all_rows.extend(life_rows)
    print(f"BUILD life catalog n={len(life_rows)}")

    print("BUILD scanning feasts …")
    feast_rows = scan_feasts_catalog(out)
    all_rows.extend(feast_rows)
    print(f"BUILD feasts catalog n={len(feast_rows)}")

    # 按 sort 稳定写出
    all_rows.sort(key=lambda r: (r["sort"], r["id"]))
    # id 去重（后写覆盖：life/feasts 与文集不应撞 id）
    seen: set[str] = set()
    uniq: list[dict] = []
    for r in all_rows:
        if r["id"] in seen:
            print(f"BUILD WARN duplicate catalog id {r['id']}")
            continue
        seen.add(r["id"])
        uniq.append(r)

    cat_path = collection / "collection_catalog.jsonl"
    with cat_path.open("w", encoding="utf-8", newline="\n") as f:
        for r in uniq:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
    print(f"BUILD catalog {cat_path} lines={len(uniq)}")

    # 跨界册报告旁路文件（供汇报，非产品）
    cross = []
    for r in uniq:
        if r["kind"] != "cwwl":
            continue
        y0, y1 = r.get("year"), r.get("year_end")
        if isinstance(y0, int) and isinstance(y1, int) and y0 != y1:
            g0 = _lee_group(y0)
            g1 = _lee_group(y1)
            if g0 != g1:
                cross.append(
                    {
                        "book_title": r["book_title"],
                        "year": y0,
                        "year_end": y1,
                        "group": r["group"],
                        "id": r["id"],
                    }
                )
    # 按书去重
    by_book: dict[str, dict] = {}
    for c in cross:
        key = f"{c['book_title']}|{c['year']}|{c['year_end']}"
        by_book.setdefault(key, c)
    meta = {
        "cross_band_books": list(by_book.values()),
        "expect_cwwl": EXPECT_CWWL,
        "expect_cwwn": EXPECT_CWWN,
        "type_map": {k: v for k, v in _TYPE_MAP_EXACT.items()},
    }
    (collection / "_build_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return 0


def _concat_hashes_from_recs(recs: list[dict], message_id: str) -> tuple[str, str, int]:
    zh_parts: list[str] = []
    en_parts: list[str] = []
    n = 0
    for rec in recs:
        nt = _norm_type(rec.get("type"))
        if nt is None:
            continue
        zh = "" if rec.get("zh") is None else str(rec.get("zh"))
        en = "" if rec.get("en") is None else str(rec.get("en"))
        zh_parts.append(zh)
        en_parts.append(en)
        n += 1
    return _sha256_text("".join(zh_parts)), _sha256_text("".join(en_parts)), n


def _concat_hashes_from_doc(doc: dict) -> tuple[str, str, int]:
    zh_parts: list[str] = []
    en_parts: list[str] = []
    blocks = doc.get("blocks") or []
    for b in blocks:
        if not isinstance(b, dict):
            continue
        zh_parts.append("" if b.get("zh") is None else str(b.get("zh")))
        en_parts.append("" if b.get("en") is None else str(b.get("en")))
    return _sha256_text("".join(zh_parts)), _sha256_text("".join(en_parts)), len(blocks)


def cmd_verify(src_root: Path, out: Path) -> int:
    reading = out / "reading_json"
    collection = out / "collection"
    cat_path = collection / "collection_catalog.jsonl"

    file_counts = {"cwwl": 0, "cwwn": 0}
    mismatch = {"cwwl": 0, "cwwn": 0}
    for kind in ("cwwl", "cwwn"):
        msgs, books = load_source_kind(src_root, kind)
        dest = reading / kind
        files = list(dest.glob("*.json")) if dest.is_dir() else []
        file_counts[kind] = len(files)
        # 文件名 = id.replace('#','_')；id 中通常只有一个 #。用源清单核对。
        expected_names = {_filename_for_id(mid) for mid in msgs}
        actual_names = {p.name for p in files}
        if expected_names != actual_names:
            only_exp = sorted(expected_names - actual_names)[:5]
            only_act = sorted(actual_names - expected_names)[:5]
            print(f"VERIFY_WARN {kind} name_diff exp_only={only_exp} act_only={only_act}")
            # 多出的文件计 mismatch；缺的在下方逐篇计
            mismatch[kind] += len(actual_names - expected_names)
        for mid, recs in msgs.items():
            path = dest / _filename_for_id(mid)
            if not path.is_file():
                mismatch[kind] += 1
                continue
            doc = json.loads(path.read_text(encoding="utf-8"))
            hz, he, n = _concat_hashes_from_recs(recs, mid)
            hz2, he2, n2 = _concat_hashes_from_doc(doc)
            if hz != hz2 or he != he2 or n != n2:
                mismatch[kind] += 1
        # 篇数预期
        if kind == "cwwl" and len(msgs) != EXPECT_CWWL:
            print(f"VERIFY_WARN cwwl messages={len(msgs)} expect={EXPECT_CWWL}")
        if kind == "cwwn" and len(msgs) != EXPECT_CWWN:
            print(f"VERIFY_WARN cwwn messages={len(msgs)} expect={EXPECT_CWWN}")

    print(f"SUMMARY_FILES cwwl={file_counts['cwwl']} cwwn={file_counts['cwwn']}")
    print(f"SUMMARY_TEXT cwwl mismatch={mismatch['cwwl']} cwwn mismatch={mismatch['cwwn']}")

    src_level_blocks = 0
    cwwl_dest = reading / "cwwl"
    if cwwl_dest.is_dir():
        for path in cwwl_dest.glob("*.json"):
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            for b in doc.get("blocks") or []:
                if isinstance(b, dict) and "src_level" in b:
                    src_level_blocks += 1
    print(f"SUMMARY_LEVEL cwwl src_level_blocks={src_level_blocks}")

    groups = Counter()
    total = 0
    dup = 0
    seen = set()
    bad_path = 0
    if cat_path.is_file():
        for line in cat_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            total += 1
            g = int(row.get("group") or 0)
            groups[g] += 1
            rid = row.get("id")
            if rid in seen:
                dup += 1
            seen.add(rid)
            rel = str(row.get("path") or "")
            if not (out / rel).is_file():
                bad_path += 1
    print(
        "SUMMARY_CATALOG "
        + " ".join(f"g{i}={groups.get(i, 0)}" for i in range(1, 8))
        + f" total={total}"
    )
    if dup:
        print(f"VERIFY_WARN catalog_dup_ids={dup}")
    if bad_path:
        print(f"VERIFY_WARN catalog_bad_path={bad_path}")
    return 0 if mismatch["cwwl"] == 0 and mismatch["cwwn"] == 0 and bad_path == 0 and dup == 0 else 1


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["build", "verify"])
    p.add_argument("--src-root", default=str(DEFAULT_SRC_ROOT))
    p.add_argument("--out", default=str(DEFAULT_OUT))
    args = p.parse_args(argv)
    src_root = Path(args.src_root)
    out = Path(args.out)
    if args.command == "build":
        return cmd_build(src_root, out)
    return cmd_verify(src_root, out)


if __name__ == "__main__":
    raise SystemExit(main())
