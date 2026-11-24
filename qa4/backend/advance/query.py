# -*- coding: utf-8 -*-
"""进展匹配：A 正向 / B 剥修饰语正向 / C 问题中出现篇题（最长优先）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

from advance.catalog import get_by_id, get_entries, load_layer1_lexicon_names
from advance.parse import strip_advance_modifiers

# C：别名/篇题最短长度（仍可因接受条件被拒）
_REVERSE_MIN_LEN = 2


def strip_de_particle(text: str) -> str:
    """字面归一：去掉所有「的」。不做同义/模糊。"""
    return (text or "").replace("的", "")


def c_key_accepted(matched_key: str, topic: str) -> bool:
    """C 接受条件：命中词≥3；或≥2 且主题去「的」后长度 ≤ 命中词长+1。"""
    key = matched_key or ""
    if len(key) >= 3:
        return True
    if len(key) >= 2:
        tn = strip_de_particle(topic or "")
        if not tn:
            return False
        return len(tn) <= len(key) + 1
    return False


def longest_covering_lexicon(
    question: str, hit: str, lexicon_names: Sequence[str]
) -> str:
    """覆盖 hit 在问题中出现位置、且包含 hit 的最长词条；无则空串。"""
    q = question or ""
    h = hit or ""
    if not q or not h or h not in q:
        return ""
    starts: list[int] = []
    i = 0
    while True:
        j = q.find(h, i)
        if j < 0:
            break
        starts.append(j)
        i = j + 1
    # 含 h、出现在问句中、且不短于 h
    cands = [n for n in lexicon_names if n and h in n and len(n) >= len(h) and n in q]
    best = ""
    for s in starts:
        e = s + len(h)
        for n in cands:
            p = 0
            while True:
                p = q.find(n, p)
                if p < 0:
                    break
                if p <= s and p + len(n) >= e and len(n) > len(best):
                    best = n
                p += 1
    return best


def c_key_rejected_by_covering(
    question: str,
    hit: str,
    lexicon_names: Sequence[str],
    advance_keys: set[str],
) -> bool:
    """最长覆盖词条比 hit 长，且该词条不是任何篇题/别名 → 拒绝。"""
    if not lexicon_names:
        return False
    longest = longest_covering_lexicon(question, hit, lexicon_names)
    if not longest:
        return False
    return len(longest) > len(hit) and longest not in advance_keys


def c_key_passes_gates(
    question: str,
    key: str,
    topic: str,
    lexicon_names: Sequence[str],
    advance_keys: set[str],
) -> bool:
    """既有接受条件 +（无词条表时到此为止）；有词条表时再做最长覆盖拒绝。

    短命中若未过主题长度门，但词条表上该位置最长覆盖恰为自身，仍进入覆盖拒绝检查
    （长句嵌入篇题；与「更长非篇题覆盖则拒」成对）。
    """
    accepted = c_key_accepted(key, topic)
    if not accepted:
        if not lexicon_names or len(key) < 2:
            return False
        if longest_covering_lexicon(question, key, lexicon_names) != key:
            return False
    if c_key_rejected_by_covering(question, key, lexicon_names, advance_keys):
        return False
    return True


@dataclass
class AdvanceHit:
    id: str
    title: str
    aliases: list[str] = field(default_factory=list)
    exact: bool = False
    matched_key: str = ""

    def as_meta(self, *, include_body: bool = False) -> dict[str, Any]:
        out: dict[str, Any] = {"id": self.id, "title": self.title}
        if include_body:
            entry = get_by_id(self.id) or {}
            content = str(entry.get("content") or "")
            out["content"] = content
            # 繁体由 API/编排层补；此处先放原文，便于单测
            out["content_zh_tw"] = str(entry.get("content_zh_tw") or "")
            out["title_zh_tw"] = str(entry.get("title_zh_tw") or "")
        return out


@dataclass
class AdvanceQueryResult:
    topic: str
    hits: list[AdvanceHit] = field(default_factory=list)
    mode: str = "none"  # single | list | none
    # A=正向；B=剥修饰语后正向；C=问题中出现篇题；""=无
    match_path: str = ""
    tip: str = ""
    # 正向命中是否依赖去「的」归一（A/B）；仅报告/摸底用
    used_de_norm: bool = False

    def as_event_payload(self, *, include_body: bool = False) -> dict[str, Any]:
        tip = self.tip
        if not tip and self.hits:
            if self.match_path == "C":
                titles = [h.title for h in self.hits]
                tip = "问题中出现的篇题：" + "、".join(titles)
            else:
                tip = f"按篇题匹配：{self.topic}"
        return {
            "topic": self.topic,
            "tip": tip,
            "mode": self.mode,
            "match_path": self.match_path,
            "total": len(self.hits),
            "items": [h.as_meta(include_body=include_body) for h in self.hits],
        }


def _entry_keys(e: dict[str, Any]) -> list[str]:
    title = str(e.get("title") or "")
    aliases = [str(a) for a in (e.get("aliases") or []) if str(a).strip()]
    keys: list[str] = []
    if title:
        keys.append(title)
    for a in aliases:
        if a not in keys:
            keys.append(a)
    return keys


def _uniq_hits(hits: list[AdvanceHit]) -> list[AdvanceHit]:
    seen: set[str] = set()
    uniq: list[AdvanceHit] = []
    for h in hits:
        if h.id in seen:
            continue
        seen.add(h.id)
        uniq.append(h)
    return uniq


def _mode_of(hits: list[AdvanceHit]) -> str:
    if not hits:
        return "none"
    if len(hits) == 1:
        return "single"
    return "list"


def _raw_key_match(topic: str, key: str) -> tuple[bool, bool]:
    """不去「的」：exact / partial。"""
    t = topic or ""
    k = key or ""
    if not t or not k:
        return False, False
    return (k == t), (t in k)


def _norm_key_match(topic: str, key: str) -> tuple[bool, bool]:
    """去「的」后：exact / partial。"""
    tn = strip_de_particle(topic)
    kn = strip_de_particle(key)
    if not tn or not kn:
        return False, False
    return (kn == tn), (tn in kn)


def query_advance(
    topic: str,
    *,
    entries: Optional[list[dict[str, Any]]] = None,
) -> AdvanceQueryResult:
    """A：主题是 title 或别名的子串（双方去「的」后比较）；精确优先。

    提示行与 topic 字段仍用调用方原话主题；篇题原样。
    """
    t = (topic or "").strip()
    if not t:
        return AdvanceQueryResult(topic="", hits=[], mode="none", match_path="")
    rows = entries if entries is not None else get_entries()
    exact: list[AdvanceHit] = []
    partial: list[AdvanceHit] = []
    for e in rows:
        eid = str(e.get("id") or "")
        title = str(e.get("title") or "")
        aliases = [str(a) for a in (e.get("aliases") or []) if str(a).strip()]
        keys = _entry_keys(e)
        if not eid or not keys:
            continue
        hit_exact = False
        hit_partial = False
        matched_key = t
        for k in keys:
            n_ex, n_pa = _norm_key_match(t, k)
            if n_ex:
                hit_exact = True
                matched_key = k
                break
            if n_pa and not hit_partial:
                hit_partial = True
                matched_key = k
        if hit_exact:
            exact.append(
                AdvanceHit(
                    id=eid,
                    title=title,
                    aliases=aliases,
                    exact=True,
                    matched_key=matched_key,
                )
            )
        elif hit_partial:
            partial.append(
                AdvanceHit(
                    id=eid,
                    title=title,
                    aliases=aliases,
                    exact=False,
                    matched_key=matched_key,
                )
            )

    chosen = exact if exact else partial
    hits = _uniq_hits(chosen)
    used_de = False
    if hits:
        # 任一入选条在「不去的」下也匹配 → 不算仅靠归一；全部只能靠归一才标 True
        # 更直观：只要存在一条只能靠去「的」才匹配，则 used_de_norm=True（摸底用）
        for h in hits:
            e_keys: list[str] = []
            for e in rows:
                if str(e.get("id") or "") == h.id:
                    e_keys = _entry_keys(e)
                    break
            raw_ok = any(
                (_raw_key_match(t, k)[0] or _raw_key_match(t, k)[1]) for k in e_keys
            )
            if not raw_ok:
                used_de = True
                break

    path = "A" if hits else ""
    tip = f"按篇题匹配：{t}" if hits else ""
    return AdvanceQueryResult(
        topic=t,
        hits=hits,
        mode=_mode_of(hits),
        match_path=path,
        tip=tip,
        used_de_norm=used_de if hits else False,
    )


def _advance_key_set(rows: list[dict[str, Any]]) -> set[str]:
    keys: set[str] = set()
    for e in rows:
        for k in _entry_keys(e):
            if k:
                keys.add(k)
    return keys


def query_advance_reverse(
    question: str,
    *,
    topic: str = "",
    entries: Optional[list[dict[str, Any]]] = None,
    lexicon_names: Optional[Sequence[str]] = None,
) -> AdvanceQueryResult:
    """C：问题文本中出现的篇题/别名；最长优先；接受条件 + 最长词条覆盖拒绝。"""
    q = question or ""
    rows = entries if entries is not None else get_entries()
    lex = (
        tuple(lexicon_names)
        if lexicon_names is not None
        else load_layer1_lexicon_names()
    )
    adv_keys = _advance_key_set(rows)
    cands: list[tuple[str, dict[str, Any]]] = []
    for e in rows:
        for k in _entry_keys(e):
            if len(k) < _REVERSE_MIN_LEN:
                continue
            if k in q:
                cands.append((k, e))
    # 最长优先
    cands.sort(key=lambda x: (-len(x[0]), x[0]))
    kept_keys: list[str] = []
    hits: list[AdvanceHit] = []
    seen_ids: set[str] = set()
    for key, e in cands:
        if any(key != longer and key in longer for longer in kept_keys):
            continue
        if not c_key_passes_gates(q, key, topic, lex, adv_keys):
            continue
        eid = str(e.get("id") or "")
        if not eid or eid in seen_ids:
            if key not in kept_keys:
                kept_keys.append(key)
            continue
        kept_keys.append(key)
        seen_ids.add(eid)
        title = str(e.get("title") or "")
        aliases = [str(a) for a in (e.get("aliases") or []) if str(a).strip()]
        hits.append(
            AdvanceHit(
                id=eid,
                title=title,
                aliases=aliases,
                exact=(key == title or key in aliases),
                matched_key=key,
            )
        )

    tip = ""
    if hits:
        tip = "问题中出现的篇题：" + "、".join(h.title for h in hits)
    return AdvanceQueryResult(
        topic=topic or "",
        hits=hits,
        mode=_mode_of(hits),
        match_path="C" if hits else "",
        tip=tip,
        used_de_norm=False,
    )


def resolve_advance(
    question: str,
    topic: str,
    *,
    entries: Optional[list[dict[str, Any]]] = None,
    lexicon_names: Optional[Sequence[str]] = None,
    lookups: Any = None,
) -> AdvanceQueryResult:
    """A → B（剥修饰语正向）→ C（仅正向皆零命中；C 受接受条件 + 覆盖拒绝）。"""
    rows = entries if entries is not None else get_entries()
    t0 = (topic or "").strip()
    lex = (
        tuple(lexicon_names)
        if lexicon_names is not None
        else load_layer1_lexicon_names(lookups=lookups)
    )

    # A
    a = query_advance(t0, entries=rows)
    if a.hits:
        a.match_path = "A"
        a.tip = f"按篇题匹配：{a.topic}"
        return a

    # B
    t1 = strip_advance_modifiers(t0)
    if t1 and t1 != t0:
        b = query_advance(t1, entries=rows)
        if b.hits:
            b.match_path = "B"
            b.tip = f"按篇题匹配：{b.topic}"
            return b

    # C：仅当 A/B 正向零命中
    c = query_advance_reverse(
        question, topic=t0, entries=rows, lexicon_names=lex
    )
    return c


def get_entry(eid: str) -> Optional[dict[str, Any]]:
    return get_by_id(eid)


def enrich_hit_bodies(hits: list[AdvanceHit]) -> list[dict[str, Any]]:
    """为 SSE 下发正文（对齐注解：事件里带全文）。"""
    items: list[dict[str, Any]] = []
    try:
        from opencc import OpenCC

        cc = OpenCC("s2t")
    except Exception:
        cc = None

    def s2t(text: str) -> str:
        if not cc:
            return text
        try:
            return cc.convert(text)
        except Exception:
            return text

    for h in hits:
        entry = get_by_id(h.id) or {}
        content = str(entry.get("content") or "")
        title = h.title or str(entry.get("title") or "")
        items.append(
            {
                "id": h.id,
                "title": title,
                "title_zh_tw": s2t(title),
                "content": content,
                "content_zh_tw": s2t(content),
            }
        )
    return items
