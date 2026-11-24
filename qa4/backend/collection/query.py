# -*- coding: utf-8 -*-
"""汇集查询：书名/篇题字面包含、书名命中整本、按 id 去重、七组排序。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from collection.catalog import GROUP_LABELS, get_catalog
from collection.title_strip import strip_fixed_title_words

TIP_NEED_TOPIC = "请输入具体的主题"
TIP_MODEL_NEED_TOPIC = "没能从问题里确定汇集的主题，请换成「汇集某某」的问法"
TIP_ZERO = "书名和篇题中没有找到「{topic}」。"


@dataclass
class CollectionItem:
    id: str
    kind: str
    group: int
    book_title: str
    message_title: str
    message_number: int
    path: str
    match_book: bool = False
    match_title: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "group": self.group,
            "book_title": self.book_title,
            "message_title": self.message_title,
            "message_number": self.message_number,
            "path": self.path,
            "match_book": self.match_book,
            "match_title": self.match_title,
        }


@dataclass
class CollectionGroup:
    group: int
    label: str
    count: int
    items: list[CollectionItem] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "group": self.group,
            "label": self.label,
            "count": self.count,
            "items": [i.as_dict() for i in self.items],
        }


@dataclass
class CollectionResult:
    topic: str
    strip_fixed: bool
    total: int
    groups: list[CollectionGroup] = field(default_factory=list)
    tip: str = ""
    need_topic: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "topic": self.topic,
            "strip_fixed": self.strip_fixed,
            "total": self.total,
            "groups": [g.as_dict() for g in self.groups],
            "group_counts": {g.group: g.count for g in self.groups},
            "tip": self.tip,
            "need_topic": self.need_topic,
        }


def query_collection(
    topic: str,
    *,
    strip_fixed: Optional[bool] = None,
    catalog: Optional[list[dict[str, Any]]] = None,
) -> CollectionResult:
    """主题词字面包含匹配书名/篇题；书名命中则该书全部篇列入。

    主题剥除固定字眼后为空 → tip=请输入具体的主题，不列清单。
    零命中 → tip=书名和篇题中没有找到「X」。，total=0。
    """
    from collection.title_strip import STRIP_FIXED_TITLE_WORDS

    t = (topic or "").strip()
    use_strip = STRIP_FIXED_TITLE_WORDS if strip_fixed is None else bool(strip_fixed)
    rows = catalog if catalog is not None else get_catalog()

    # 主题为空，或主题本身只是固定字眼 → 请输入具体的主题
    if not t or (
        use_strip and not strip_fixed_title_words(t, enabled=True).strip()
    ):
        return CollectionResult(
            topic=t,
            strip_fixed=use_strip,
            total=0,
            groups=[],
            tip=TIP_NEED_TOPIC,
            need_topic=True,
        )

    # 1) 书名命中的 (kind, book_title)
    hit_books: set[tuple[str, str]] = set()
    title_hit_ids: set[str] = set()
    for r in rows:
        bt = str(r.get("book_title") or "")
        mt = str(r.get("message_title") or "")
        match_bt = strip_fixed_title_words(bt, enabled=use_strip)
        if t and t in match_bt:
            hit_books.add((str(r.get("kind") or ""), bt))
        if t and mt and t in mt:
            title_hit_ids.add(str(r.get("id") or ""))

    # 2) 收录：书名命中整本 ∪ 篇题命中
    selected: dict[str, CollectionItem] = {}
    for r in rows:
        rid = str(r.get("id") or "")
        kind = str(r.get("kind") or "")
        bt = str(r.get("book_title") or "")
        mt = str(r.get("message_title") or "")
        in_book = (kind, bt) in hit_books
        in_title = rid in title_hit_ids
        if not in_book and not in_title:
            continue
        if rid in selected:
            if in_book:
                selected[rid].match_book = True
            if in_title:
                selected[rid].match_title = True
            continue
        selected[rid] = CollectionItem(
            id=rid,
            kind=kind,
            group=int(r.get("group") or 0),
            book_title=bt,
            message_title=mt,
            message_number=int(r.get("message_number") or 0),
            path=str(r.get("path") or ""),
            match_book=in_book,
            match_title=in_title,
        )

    # 3) 按 catalog 原 sort 顺序（rows 已排序）输出
    order = {str(r.get("id") or ""): i for i, r in enumerate(rows)}
    items = sorted(selected.values(), key=lambda it: (it.group, order.get(it.id, 10**9), it.id))

    by_g: dict[int, list[CollectionItem]] = {i: [] for i in range(1, 8)}
    for it in items:
        if 1 <= it.group <= 7:
            by_g[it.group].append(it)

    groups: list[CollectionGroup] = []
    for g in range(1, 8):
        lst = by_g[g]
        if not lst:
            continue
        groups.append(
            CollectionGroup(
                group=g,
                label=GROUP_LABELS.get(g, f"组{g}"),
                count=len(lst),
                items=lst,
            )
        )
    tip = ""
    if not items:
        tip = TIP_ZERO.format(topic=t) if t else TIP_NEED_TOPIC
    return CollectionResult(
        topic=t,
        strip_fixed=use_strip,
        total=len(items),
        groups=groups,
        tip=tip,
        need_topic=False,
    )


def books_summary_counts(result: CollectionResult) -> tuple[dict[int, int], int]:
    """返回 (g1..g7 本数字典, 合计本数)；书键=kind+book_title。"""
    by_g: dict[int, int] = {i: 0 for i in range(1, 8)}
    total = 0
    for g in result.groups or []:
        keys = {(it.kind, it.book_title) for it in g.items}
        n = len(keys)
        if 1 <= int(g.group) <= 7:
            by_g[int(g.group)] = n
        total += n
    return by_g, total


def query_collection_topics(
    topics: list[str],
    *,
    strip_fixed: Optional[bool] = None,
    catalog: Optional[list[dict[str, Any]]] = None,
) -> CollectionResult:
    """多主题合并查询：按篇 id 去重；topic 字段写成 A」「B 供卡片标题。"""
    from collection.parse import format_collection_topic_field

    cleaned = [str(t).strip() for t in (topics or []) if str(t).strip()]
    topic_field = format_collection_topic_field(cleaned)
    if not cleaned:
        return CollectionResult(
            topic="",
            strip_fixed=True if strip_fixed is None else bool(strip_fixed),
            total=0,
            groups=[],
            tip=TIP_MODEL_NEED_TOPIC,
            need_topic=True,
        )

    from collection.title_strip import STRIP_FIXED_TITLE_WORDS

    use_strip = STRIP_FIXED_TITLE_WORDS if strip_fixed is None else bool(strip_fixed)
    rows = catalog if catalog is not None else get_catalog()
    selected: dict[str, CollectionItem] = {}
    order = {str(r.get("id") or ""): i for i, r in enumerate(rows)}

    for t in cleaned:
        part = query_collection(t, strip_fixed=use_strip, catalog=rows)
        if part.need_topic:
            continue
        for g in part.groups:
            for it in g.items:
                prev = selected.get(it.id)
                if prev is None:
                    selected[it.id] = it
                else:
                    prev.match_book = prev.match_book or it.match_book
                    prev.match_title = prev.match_title or it.match_title

    items = sorted(
        selected.values(),
        key=lambda it: (it.group, order.get(it.id, 10**9), it.id),
    )
    by_g: dict[int, list[CollectionItem]] = {i: [] for i in range(1, 8)}
    for it in items:
        if 1 <= it.group <= 7:
            by_g[it.group].append(it)
    groups: list[CollectionGroup] = []
    for g in range(1, 8):
        lst = by_g[g]
        if not lst:
            continue
        groups.append(
            CollectionGroup(
                group=g,
                label=GROUP_LABELS.get(g, f"组{g}"),
                count=len(lst),
                items=lst,
            )
        )
    tip = ""
    if not items:
        tip = TIP_ZERO.format(topic=topic_field)
    return CollectionResult(
        topic=topic_field,
        strip_fixed=use_strip,
        total=len(items),
        groups=groups,
        tip=tip,
        need_topic=False,
    )
