# -*- coding: utf-8 -*-
"""定向取篇：生命读经篇、节期纲目篇、诗歌、经文、注解。

不经检索直接取；程序内显式排序（不依赖 ES 默认顺序）；核对取全。
统一返回 TargetedResult(status ∈ ok / not_found / incomplete / unknown_total / not_supported,
blocks 有序, meta)。
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from typing import Any, Optional

from retrieval.config import field_name, filter_field, index_cfg, params, retrieval_cfg

OK = "ok"
NOT_FOUND = "not_found"
INCOMPLETE = "incomplete"
UNKNOWN_TOTAL = "unknown_total"
NOT_SUPPORTED = "not_supported"

_STATUS_RANK = {OK: 0, UNKNOWN_TOTAL: 1, INCOMPLETE: 2, NOT_FOUND: 3, NOT_SUPPORTED: 3}

_TRAIL_INT = re.compile(r"(\d+)(?!.*\d)")

KIND_VERSE = "verse_range"
KIND_CHAPTER = "whole_chapter"
KIND_CROSS = "cross_chapter"
KIND_BOOK = "whole_book"
KIND_CHAPTER_RANGE = "chapter_range"


@lru_cache(maxsize=1)
def _scripture_cfg() -> dict[str, Any]:
    from config import load_config_json

    return load_config_json("scripture.json")


def scripture_caps() -> tuple[int, int]:
    """(max_chapters, max_verses)，默认来自 config/scripture.json。"""
    cfg = _scripture_cfg()
    return int(cfg.get("max_chapters", 10)), int(cfg.get("max_verses", 200))


def book_verse_total(bible: Any, book_no: int) -> int:
    n = 0
    for ch in range(1, int(bible.chapter_count(book_no)) + 1):
        n += int(bible.verse_count(book_no, ch))
    return n


def _verse_block(row: dict[str, Any], flags: list[Any]) -> dict[str, Any]:
    return {
        "index": "bible_data",
        "order": (int(row["chapter"]) * 1000 + int(row["verse"])),
        "ref": row.get("ref_gb"),
        "book_title": row.get("book_name"),
        "text": row.get("text_gb_plain") or row.get("text_gb") or "",
        "flags": list(flags),
    }


@dataclass
class TargetedResult:
    status: str
    blocks: list[dict[str, Any]] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)
    kind: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def order_value(doc: dict[str, Any], logical: str, cfg: Optional[dict] = None) -> int:
    """段序：配置里 order 字段；derive=trailing_int 时取 chunk_id 末尾数字。"""
    fmeta = ((index_cfg(logical, cfg).get("fields") or {}).get("order")) or {}
    name = fmeta.get("name") or "chunk_index"
    raw = doc.get(name)
    if fmeta.get("derive") == "trailing_int":
        m = _TRAIL_INT.search(str(raw or doc.get("_id") or ""))
        return int(m.group(1)) if m else 0
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0


def order_base_for(logical: str, cfg: Optional[dict] = None) -> int:
    """序号起点：纲目/节期为 1；诗歌 full 为 0；可由 retrieval.json order_base 覆盖。"""
    icfg = index_cfg(logical, cfg)
    if "order_base" in icfg:
        return int(icfg["order_base"])
    fmeta = ((icfg.get("fields") or {}).get("order")) or {}
    if "order_base" in fmeta:
        return int(fmeta["order_base"])
    if fmeta.get("derive") == "trailing_int":
        return 0  # text_*：无固定期望序列，base 仅作诊断
    return 1


def _worst_status(*statuses: str) -> str:
    worst = OK
    for s in statuses:
        if _STATUS_RANK.get(s, 0) > _STATUS_RANK.get(worst, 0):
            worst = s
    return worst


def analyze_orders(
    orders: list[int],
    *,
    expected_total: Optional[int],
    orders_base: int,
    hits_total: Optional[int],
    fetched: int,
    has_total_field: bool,
) -> dict[str, Any]:
    """数据驱动完整性：返回 orders_base / missing_orders / extra_orders / status 等。"""
    sorted_orders = sorted(orders)
    info: dict[str, Any] = {
        "fetched": fetched,
        "hits_total": hits_total,
        "expected_total": expected_total,
        "orders_base": orders_base,
        "orders": sorted_orders,
        "missing_orders": [],
        "extra_orders": [],
        "orders_contiguous": False,
        "duplicate_orders": [],
        "chunk_totals": [],
        "status": OK,
    }

    # 重复序号
    seen: set[int] = set()
    dups: list[int] = []
    for o in sorted_orders:
        if o in seen and o not in dups:
            dups.append(o)
        seen.add(o)
    info["duplicate_orders"] = dups

    truncated = hits_total is not None and hits_total > fetched

    if has_total_field and expected_total is not None and expected_total > 0:
        expect = set(range(orders_base, orders_base + expected_total))
        actual = set(sorted_orders)
        missing = sorted(expect - actual)
        extra = sorted(actual - expect)
        info["missing_orders"] = missing
        info["extra_orders"] = extra
        info["orders_contiguous"] = not missing and not extra and not dups
        if truncated or missing or extra or dups or fetched != expected_total:
            info["status"] = INCOMPLETE
        else:
            info["status"] = OK
        return info

    # 无总段数字段（text_* 等）：不能把断档当缺口
    if truncated or dups:
        info["status"] = INCOMPLETE
        info["possibly_incomplete"] = True
        if truncated:
            info["total_note"] = "命中数大于取回数（可能被 targeted_max_size 截断）"
        if dups:
            info["total_note"] = (info.get("total_note") or "") + "；同篇序号重复"
        return info

    info["status"] = UNKNOWN_TOTAL
    info["possibly_incomplete"] = False
    info["total_note"] = (
        "该索引无总段数字段；chunk_id 末尾数字作序；断档为源编号特性（heading/空段跳过、短段合并），"
        "不代表正文缺失；仅按 ES 命中总数核对"
    )
    info["orders_contiguous"] = False
    return info


def _block(doc: dict[str, Any], logical: str, cfg: Optional[dict] = None) -> dict[str, Any]:
    tf = index_cfg(logical, cfg).get("text_field") or "text"
    out = {
        "index": logical,
        "id": doc.get("_id") or doc.get("chunk_id"),
        "order": order_value(doc, logical, cfg),
        "book_title": doc.get("book_title") or doc.get("name"),
        "message_title": doc.get("message_title") or doc.get("title"),
        "message_number": doc.get("message_number"),
        "text": doc.get(tf) or "",
    }
    # source_en / source_zh 从 _source 直取（常为 index:false）
    for k in ("source_zh", "source_en"):
        v = doc.get(k)
        if v not in (None, ""):
            out[k] = v
    return out


class TargetedFetcher:
    def __init__(
        self,
        es: Any,
        *,
        bible: Any = None,
        feasts: Optional[list[dict[str, Any]]] = None,
        retrieval: Any = None,
        cfg: Optional[dict[str, Any]] = None,
        life_books: Optional[list[dict[str, Any]]] = None,
        life_html_dir: Optional[Any] = None,
        reading_json_dir: Optional[Any] = None,
        reading_json_supplement_dir: Optional[Any] = None,
        include_reading_supplement: bool = True,
    ) -> None:
        self.es = es
        self.bible = bible
        self.feasts = feasts or []
        self.retrieval = retrieval
        self.cfg = cfg or retrieval_cfg()
        self.max_size = int(params(self.cfg).get("targeted_max_size", 2000))
        self.life_books = life_books or []
        self.life_html_dir = life_html_dir
        self.reading_json_dir = reading_json_dir
        self.reading_json_supplement_dir = reading_json_supplement_dir
        self.include_reading_supplement = bool(include_reading_supplement)

    async def _fetch(self, logical: str, terms: dict[str, Any]) -> tuple[list[dict[str, Any]], Optional[int]]:
        from retrieval.es_search import hits_total, normalize_hits, run_search_raw

        flt = [{"term": {k: v}} for k, v in terms.items() if v is not None]
        body: dict[str, Any] = {"size": self.max_size, "query": {"bool": {"filter": flt}}}
        ofield = ((index_cfg(logical, self.cfg).get("fields") or {}).get("order")) or {}
        if ofield.get("name") and not ofield.get("derive"):
            body["sort"] = [{ofield["name"]: "asc"}]
        resp = await run_search_raw(self.es, logical, body)
        return normalize_hits(logical, resp), hits_total(resp)

    def _part_info(
        self, docs: list[dict[str, Any]], total_hits: Optional[int], logical: str
    ) -> dict[str, Any]:
        tname = field_name(logical, "total", self.cfg)
        has_total = bool(tname)
        totals: list[int] = []
        expected: Optional[int] = None
        if has_total and docs:
            raw_totals = [d.get(tname) for d in docs if d.get(tname) is not None]
            totals = sorted({int(x) for x in raw_totals})
            if totals:
                expected = max(totals)
        base = order_base_for(logical, self.cfg)
        orders = [order_value(d, logical, self.cfg) for d in docs]
        info = analyze_orders(
            orders,
            expected_total=expected,
            orders_base=base,
            hits_total=total_hits,
            fetched=len(docs),
            has_total_field=has_total,
        )
        info["chunk_totals"] = totals
        return info

    # ---------------- 生命读经 ----------------
    async def life_study(self, book_title: str, message_number: int) -> TargetedResult:
        """从 reading_json 取整篇；不查 ES、不读 read_life_v2。"""
        from pathlib import Path

        from retrieval.life_html import book_no_for_life_title, canonical_life_book_title
        from retrieval.reading_json import ReadingJsonError, load_message
        from retrieval.reading_render import life_doc_to_block

        canon = canonical_life_book_title(book_title)
        mn = int(message_number)
        out = TargetedResult(
            status=OK,
            kind="生命读经",
            meta={
                "book_title": canon,
                "message_number": mn,
                "source": "reading_json",
            },
        )
        bno = book_no_for_life_title(canon)
        out.meta["book_no"] = int(bno or 0)
        if bno is None:
            out.status = NOT_FOUND
            out.meta["missing"] = f"{canon} 第{mn}篇"
            out.meta["notes"] = ["没有这一篇"]
            return out

        if self.life_books:
            from retrieval.life_html import _life_books_index

            row = _life_books_index(self.life_books).get(canon)
            if row is None:
                out.status = NOT_FOUND
                out.meta["missing"] = f"{canon} 第{mn}篇"
                out.meta["notes"] = ["没有这一篇"]
                return out
            mc = int(row.get("message_count") or 0)
            if mc > 0 and (mn < 1 or mn > mc):
                out.status = NOT_FOUND
                out.meta["missing"] = f"{canon} 第{mn}篇"
                out.meta["notes"] = ["没有这一篇"]
                return out

        mid = f"life_{int(bno)}-{mn}"
        out.meta["source_file"] = f"{mid}.json"
        root = Path(self.reading_json_dir) if self.reading_json_dir else None
        supp = (
            Path(self.reading_json_supplement_dir)
            if self.reading_json_supplement_dir
            else None
        )
        try:
            doc = load_message(
                mid,
                root=root,
                supplement_dir=supp,
                include_supplement=self.include_reading_supplement,
            )
        except ReadingJsonError as e:
            # 目录缺失：明确错误；单篇缺失：没有这一篇
            msg = str(e)
            out.status = NOT_FOUND
            out.meta["missing"] = f"{canon} 第{mn}篇"
            if "目录不存在" in msg or "缺少 feasts" in msg:
                out.meta["notes"] = [msg]
            else:
                out.meta["notes"] = ["没有这一篇"]
            return out
        blk = life_doc_to_block(doc)
        if not (blk.get("html") or blk.get("html_zh")):
            out.status = NOT_FOUND
            out.meta["missing"] = f"{canon} 第{mn}篇"
            out.meta["notes"] = ["没有这一篇"]
            return out
        if not blk.get("book_title"):
            blk["book_title"] = canon
        out.blocks = [blk]
        out.meta["parts"] = {
            "life_html": {
                "fetched": 1,
                "blocks": len(doc.get("blocks") or []),
                "status": OK,
            }
        }
        out.status = OK
        return out

    # ---------------- 节期纲目 ----------------
    def feast_name(self, year: int, month_code: str) -> Optional[str]:
        mc = str(month_code).zfill(2)
        for f in self.feasts:
            if int(f.get("year") or 0) == int(year) and str(f.get("month_code")).zfill(2) == mc:
                return str(f.get("name"))
        return None

    async def feast(self, year: int, month_code: str, message_number: Optional[int] = None) -> TargetedResult:
        """从 reading_json 取节期纲目；场次不在数据中 → 如实说明，不回落 ES。"""
        from pathlib import Path

        from retrieval.reading_json import (
            ReadingJsonError,
            load_message,
            resolve_feast_message_id,
        )
        from retrieval.reading_render import feast_doc_to_block

        mc = str(month_code).zfill(2)
        out = TargetedResult(
            status=OK,
            kind="节期纲目",
            meta={"year": int(year), "month_code": mc, "source": "reading_json"},
        )
        name = self.feast_name(year, mc)
        if name:
            out.meta["feast_name"] = name

        if message_number is None:
            out.status = NOT_FOUND
            out.meta["missing"] = name or f"{year}/{mc}"
            out.meta["notes"] = ["没有这一篇"]
            return out

        root = Path(self.reading_json_dir) if self.reading_json_dir else None
        supp = (
            Path(self.reading_json_supplement_dir)
            if self.reading_json_supplement_dir
            else None
        )
        try:
            mid, err = resolve_feast_message_id(
                int(year),
                mc,
                int(message_number),
                feast_name=name,
                root=root,
                supplement_dir=supp,
                include_supplement=self.include_reading_supplement,
            )
        except ReadingJsonError as e:
            out.status = NOT_FOUND
            out.meta["missing"] = name or f"{year}/{mc}"
            out.meta["notes"] = [str(e)]
            return out

        if err:
            out.status = NOT_FOUND
            out.meta["missing"] = name or f"{year}/{mc}"
            # 场次缺失 vs 篇号越界
            if "没有这一场" in err:
                out.meta["notes"] = ["当前数据中没有这一场"]
            else:
                out.meta["notes"] = ["没有这一篇" if "没有这一篇" in err else err]
            return out

        assert mid is not None
        try:
            doc = load_message(
                mid,
                root=root,
                supplement_dir=supp,
                include_supplement=self.include_reading_supplement,
            )
        except ReadingJsonError:
            out.status = NOT_FOUND
            out.meta["missing"] = f"{name or mid} 第{message_number}篇"
            out.meta["notes"] = ["没有这一篇"]
            return out

        blk = feast_doc_to_block(doc)
        if name and not blk.get("book_title"):
            blk["book_title"] = name
        out.blocks = [blk]
        out.meta["message_title"] = blk.get("message_title")
        out.meta["message_number"] = int(message_number)
        out.meta["conference_code"] = doc.get("conference_code")
        out.meta["parts"] = {
            "feast_html": {
                "fetched": 1,
                "blocks": len(doc.get("blocks") or []),
                "status": OK,
            }
        }
        out.status = OK
        return out

    # ---------------- 诗歌 ----------------
    async def hymn(self, number: int, series: Optional[str] = None) -> TargetedResult:
        logical = "hymns"
        icfg = index_cfg(logical, self.cfg)
        series = series or icfg.get("default_series") or "诗歌"
        out = TargetedResult(status=OK, kind="诗歌", meta={"series": series, "hymn_number": int(number)})
        terms = {
            (filter_field(logical, "series", self.cfg) or "series"): series,
            (filter_field(logical, "hymn_number", self.cfg) or "hymn_number"): int(number),
            (field_name(logical, "order", self.cfg) or "chunk_index"): int(icfg.get("full_chunk_index", 0)),
        }
        docs, _ = await self._fetch(logical, terms)
        docs.sort(key=lambda d: order_value(d, logical, self.cfg))
        if not docs:
            out.status = NOT_FOUND
            out.meta["missing"] = f"{series}第{number}首"
            return out
        blk = _block(docs[0], logical, self.cfg)
        # 供前端 hymn_data / 标题：系列与首数；reference 含中/英/西对照（有则带）
        blk["series"] = series
        blk["hymn_number"] = int(number)
        blk["name"] = docs[0].get("name") or blk.get("book_title")
        blk["title"] = docs[0].get("title") or blk.get("message_title")
        ref = docs[0].get("reference")
        if ref:
            blk["reference"] = str(ref)
        out.blocks = [blk]
        return out

    async def _book_outline(self, book_no: int) -> Optional[dict[str, Any]]:
        """从 qa4_bible 取该卷 book_outline；无 ES / 未命中则 None。"""
        if self.es is None:
            return None
        try:
            terms = {
                (filter_field("bible", "chunk_type", self.cfg) or "chunk_type"): "book_outline",
                (field_name("bible", "book_no", self.cfg) or "book_no"): int(book_no),
            }
            docs, _ = await self._fetch("bible", terms)
        except Exception:
            return None
        return docs[0] if docs else None

    # ---------------- 经文 ----------------
    async def scripture(self, refs: list[Any]) -> TargetedResult:
        out = TargetedResult(status=OK, kind="经文", meta={"refs": [r.label() for r in refs]})
        if self.bible is None:
            out.status = NOT_SUPPORTED
            out.meta["reason"] = "未加载 bible_data"
            return out
        max_chapters, max_verses = scripture_caps()
        missing: list[str] = []
        reasons: list[str] = []
        for r in refs:
            flags = list(r.flags)
            if r.kind == KIND_BOOK:
                out.meta["kind"] = KIND_BOOK
                n_ch = int(self.bible.chapter_count(r.book_no))
                if n_ch <= 0:
                    missing.append(r.label())
                    reasons.append(f"{r.label()}：书卷不存在")
                    continue
                n_vs = book_verse_total(self.bible, r.book_no)
                name = self.bible.book_name(r.book_no) or r.book
                out.meta["book_title"] = name
                out.meta["chapter_count"] = n_ch
                out.meta["verse_count"] = n_vs
                out.blocks.append(
                    {
                        "index": "bible_data",
                        "order": 0,
                        "ref": r.label(),
                        "book_title": name,
                        "book_no": int(r.book_no),
                        "chapter_count": n_ch,
                        "verse_count": n_vs,
                        "unit": "book_overview",
                        "text": "",
                        "flags": flags,
                    }
                )
                outline = await self._book_outline(r.book_no)
                out.meta["has_outline"] = outline is not None
                if outline is not None:
                    out.blocks.append(
                        {
                            "index": "bible",
                            "id": outline.get("_id") or outline.get("chunk_id"),
                            "order": 1,
                            "ref": r.label(),
                            "book_title": outline.get("book_title") or name,
                            "book_no": int(r.book_no),
                            "chunk_type": "book_outline",
                            "text": outline.get("text") or "",
                            "flags": flags,
                        }
                    )
                continue

            if r.kind == KIND_CHAPTER_RANGE:
                out.meta["kind"] = KIND_CHAPTER_RANGE
                c1, c2 = int(r.chapter), int(r.end_chapter)
                if c2 < c1:
                    missing.append(r.label())
                    reasons.append(f"{r.label()}：止章小于起章")
                    continue
                if not self.bible.chapter_exists(r.book_no, c1):
                    missing.append(r.label())
                    reasons.append(f"{r.label()}：起章不存在")
                    continue
                if not self.bible.chapter_exists(r.book_no, c2):
                    missing.append(r.label())
                    reasons.append(f"{r.label()}：止章不存在")
                    continue
                requested = c2 - c1 + 1
                returned = min(requested, max_chapters)
                out.meta["requested_chapters"] = requested
                out.meta["returned_chapters"] = returned
                if returned < requested:
                    out.meta["truncated"] = True
                for ch in range(c1, c1 + returned):
                    for row in self.bible.get_chapter(r.book_no, ch):
                        out.blocks.append(_verse_block(row, flags))
                continue

            if r.kind == KIND_CHAPTER:
                if not self.bible.chapter_exists(r.book_no, r.chapter):
                    missing.append(r.label())
                    reasons.append(f"{r.label()}：章不存在")
                    continue
                rows = self.bible.get_chapter(r.book_no, r.chapter)
                if not rows:
                    missing.append(r.label())
                    continue
                for row in rows:
                    out.blocks.append(_verse_block(row, flags))
                continue

            if r.kind == KIND_CROSS:
                if r.end_chapter < r.chapter or (
                    r.end_chapter == r.chapter and r.v_end < r.v_start
                ):
                    missing.append(r.label())
                    reasons.append(f"{r.label()}：止点小于起点")
                    continue
                if not self.bible.verse_exists(r.book_no, r.chapter, r.v_start):
                    missing.append(r.label())
                    reasons.append(f"{r.label()}：起点不存在")
                    continue
                if not self.bible.verse_exists(r.book_no, r.end_chapter, r.v_end):
                    missing.append(r.label())
                    reasons.append(f"{r.label()}：止点不存在")
                    continue
                rows = self.bible.get_cross(r.book_no, r.chapter, r.v_start, r.end_chapter, r.v_end)
                requested = len(rows)
                if requested > max_verses:
                    rows = rows[:max_verses]
                    out.meta["truncated"] = True
                    out.meta["requested_verses"] = requested
                    out.meta["returned_verses"] = len(rows)
                if not rows:
                    missing.append(r.label())
                    continue
                for row in rows:
                    out.blocks.append(_verse_block(row, flags))
                continue

            # verse_range（及其它按节范围）
            if not self.bible.chapter_exists(r.book_no, r.chapter):
                missing.append(r.label())
                reasons.append(f"{r.label()}：章不存在")
                continue
            rows = self.bible.get_range(r.book_no, r.chapter, r.v_start, r.v_end)
            want = abs(int(r.v_end) - int(r.v_start)) + 1
            if len(rows) != want:
                missing.append(r.label())
            requested = len(rows)
            if requested > max_verses:
                rows = rows[:max_verses]
                out.meta["truncated"] = True
                out.meta["requested_verses"] = requested
                out.meta["returned_verses"] = len(rows)
            if not rows:
                if r.label() not in missing:
                    missing.append(r.label())
                continue
            for row in rows:
                out.blocks.append(_verse_block(row, flags))

        if missing:
            out.meta["missing"] = sorted(set(missing))
            if reasons:
                out.meta["reason"] = "；".join(reasons)
            out.status = NOT_FOUND if not out.blocks else INCOMPLETE
        return out

    # ---------------- 注解 ----------------
    async def notes_by_topic(
        self,
        topic: str,
        *,
        book_no: Optional[int] = None,
    ) -> TargetedResult:
        """话题注解：map_note 篇题匹配 → 整篇纲目 HTML（见 retrieval.topic_notes）。

        book_no 本版忽略（带书卷限定的问句不进本路径）。
        """
        _ = book_no
        out = TargetedResult(
            status=OK,
            kind="注解",
            meta={"mode": "by_title", "topic": topic},
        )
        from retrieval.topic_notes import get_catalog, search_topic_notes

        if get_catalog() is None and self.es is None:
            # 仍可走 map_note_json；仅当目录也未就绪时由 search 返回 tip
            pass
        res = await search_topic_notes(
            self.es,
            topic,
            bible=self.bible,
            cfg=self.cfg,
        )
        out.meta.update(res.get("meta") or {})
        out.meta["match_mode"] = res.get("mode") or out.meta.get("match_mode")
        if res.get("tip"):
            out.meta["tip"] = res["tip"]
        for b in res.get("blocks") or []:
            if isinstance(b, dict):
                out.blocks.append(b)
        mode = res.get("mode")
        if mode in {"hit", "exact"} and out.blocks:
            out.status = OK
        elif mode == "error":
            out.status = NOT_SUPPORTED
            out.meta["tip_only"] = True
        else:
            # none：无匹配 tip_only，不列相近篇题
            out.status = NOT_FOUND
            out.meta["tip_only"] = True
        return out

    def footnotes_for(self, ref: Any) -> TargetedResult:
        """仅 bible_data 按节取注解。整章/范围过大时用 scripture_caps。"""
        out = TargetedResult(status=OK, kind="注解", meta={"ref": ref.label(), "mode": "by_verse"})
        if self.bible is None:
            out.status = NOT_SUPPORTED
            out.meta["reason"] = "未加载 bible_data"
            return out
        max_chapters, max_verses = scripture_caps()
        pairs: list[tuple[int, int]] = []  # (chapter, verse)
        kind = getattr(ref, "kind", None) or ""
        b = int(getattr(ref, "book_no", 0) or 0)
        if kind == KIND_VERSE:
            ch = int(ref.chapter)
            vs = int(ref.v_start or 0)
            ve = int(ref.v_end or vs or 0)
            if vs == 0 and ve == 0:
                for row in self.bible.get_chapter(b, ch):
                    pairs.append((ch, int(row["verse"])))
            else:
                for v in range(min(vs, ve), max(vs, ve) + 1):
                    pairs.append((ch, v))
        elif kind == KIND_CHAPTER:
            ch = int(ref.chapter)
            for row in self.bible.get_chapter(b, ch):
                pairs.append((ch, int(row["verse"])))
        elif kind == KIND_CHAPTER_RANGE:
            c1 = int(ref.chapter)
            c2 = int(getattr(ref, "end_chapter", c1) or c1)
            requested_ch = abs(c2 - c1) + 1
            if requested_ch > max_chapters:
                out.meta["truncated"] = True
                out.meta["requested_chapters"] = requested_ch
                out.meta["returned_chapters"] = max_chapters
                c2 = c1 + max_chapters - 1 if c2 >= c1 else c1 - max_chapters + 1
            for c in range(min(c1, c2), max(c1, c2) + 1):
                for row in self.bible.get_chapter(b, c):
                    pairs.append((c, int(row["verse"])))
        elif kind == KIND_CROSS:
            rows = self.bible.get_cross(
                b,
                int(ref.chapter),
                int(ref.v_start or 1),
                int(getattr(ref, "end_chapter", ref.chapter) or ref.chapter),
                int(ref.v_end or 1),
            )
            for row in rows:
                pairs.append((int(row["chapter"]), int(row["verse"])))
        else:
            out.status = NOT_SUPPORTED
            out.meta["reason"] = "按经节取注解不支持该书卷总览"
            return out

        requested = len(pairs)
        if requested > max_verses:
            pairs = pairs[:max_verses]
            out.meta["truncated"] = True
            out.meta["requested_verses"] = requested
            out.meta["returned_verses"] = len(pairs)

        for ch, v in pairs:
            for i, fn in enumerate(self.bible.footnotes(b, ch, v)):
                out.blocks.append(
                    {
                        "index": "bible_data",
                        "order": ch * 100000 + v * 1000 + int(fn.get("num") or i),
                        "chapter": ch,
                        "verse": v,
                        "note_no": fn.get("num"),
                        "text": fn.get("zh") or "",
                        "text_en": fn.get("en") or "",
                    }
                )
        out.blocks.sort(key=lambda b: b["order"])
        if not out.blocks:
            out.status = NOT_FOUND
            out.meta["missing"] = f"{ref.label()} 无脚注"
        return out

