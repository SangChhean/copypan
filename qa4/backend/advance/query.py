# -*- coding: utf-8 -*-
"""进展匹配：A 正向 / B 剥修饰语正向 / C 问题中出现篇题（最长优先）。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

from advance.catalog import get_by_id, get_entries, load_layer1_lexicon_names
from advance.co_bring import get_co_bring, lookup_co_bring, order_co_bring_titles
from advance.parse import (
    iter_modifier_stages,
    strip_question_frame,
    strip_question_tail,
)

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


def _entries_by_title(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for e in rows:
        title = str(e.get("title") or "").strip()
        if title and title not in out:
            out[title] = e
    return out


def _hit_from_entry(e: dict[str, Any], *, exact: bool = True) -> AdvanceHit:
    title = str(e.get("title") or "")
    aliases = [str(a) for a in (e.get("aliases") or []) if str(a).strip()]
    return AdvanceHit(
        id=str(e.get("id") or ""),
        title=title,
        aliases=aliases,
        exact=exact,
        matched_key=title,
    )


def _merge_co_bring(
    auto: AdvanceQueryResult,
    topic: str,
    rows: list[dict[str, Any]],
    *,
    mapping: Optional[dict[str, tuple[str, ...]]] = None,
) -> AdvanceQueryResult:
    """表命中时：表成员（同名第一）∪ 自动命中中不在表内的篇（殿后）。只一层。"""
    bring = lookup_co_bring(topic, mapping=mapping)
    if not bring:
        return auto
    by_title = _entries_by_title(rows)
    title_set = set(by_title)
    ordered = order_co_bring_titles(topic, bring, title_set=title_set)
    table_hits: list[AdvanceHit] = []
    table_titles: set[str] = set()
    for t in ordered:
        e = by_title.get(t)
        if not e:
            continue
        table_hits.append(_hit_from_entry(e, exact=True))
        table_titles.add(t)
    if not table_hits:
        return auto
    extras = [h for h in (auto.hits or []) if h.title not in table_titles]
    seen_ids: set[str] = set()
    merged: list[AdvanceHit] = []
    for h in table_hits + extras:
        eid = h.id or ""
        if eid and eid in seen_ids:
            continue
        if eid:
            seen_ids.add(eid)
        merged.append(h)
    return AdvanceQueryResult(
        topic=auto.topic or topic,
        hits=merged,
        mode=_mode_of(merged),
        match_path=auto.match_path or "A",
        tip=auto.tip or f"按篇题匹配：{topic}",
        used_de_norm=auto.used_de_norm,
    )



# ── K：关键词锚定（口语长句）────────────────────────────────────────
# 口语里噪声是开放的，列不完；主题却来自封闭词表（篇题/别名/「同时带出」提问词）。
# 所以反过来：在问句里找「篇题出现的位置」，再用少量规则排除「范围词」（主恢复/召会/职事
# 在「在召会历史中」「主恢复的进展」里是范围，不是主题）和「X的认识」里的「认识」。
_K_SCOPE_WORDS = frozenset({"主恢复", "主的恢复", "恢复", "召会", "教会", "职事"})
_K_BOUNDARY_L = frozenset("，,。？?！!、；;：: 　对关于讲说谈问到请的在和与及里中下看读想听道")
_K_BOUNDARY_R = frozenset("，,。？?！!、；;：: 　的这那在从是怎有到吗呢吧啊和与及")
_K_SHORT_L = frozenset("，,。？?！!、；;：: 　对关于讲说谈问到请的在和与及里中下看读想听道于理奇我解查找述过得知了帮让给把被从按就是有要先再也都还该")
_K_SHORT_R = frozenset("，,。？?！!、；;：: 　的这那在从是怎有到吗呢吧啊和与及进发最比历一方各不对很上还也都就才又更其它他并只可能应该会将后以之时来现")
_K_SPAN_BAD = re.compile(r"[，,。？?！!、；;：:\s]")


def _k_trigger_pos(question: str) -> int:
    q = question or ""
    pos = [q.rfind(w) for w in ("进展", "发展")]
    pos = [p for p in pos if p >= 0]
    return max(pos) if pos else len(q) // 2


def key_anchored_spans(
    question: str, rows: list[dict[str, Any]], cobring_words: Sequence[str]
) -> list[tuple[int, int, str, bool]]:
    """问句里所有「篇题/别名/提问词（精确）或篇题子串（简称）」出现的位置。

    返回 (起, 止, 原文, 是否精确)。2 字以上；单字篇题（信、约）须两侧是功能字。
    """
    q = question or ""
    n = len(q)
    exact_norm: set[str] = set()
    title_norm: list[str] = []
    for e in rows:
        for k in _entry_keys(e):
            kn = strip_de_particle(k)
            if kn:
                exact_norm.add(kn)
                title_norm.append(kn)
    for w in cobring_words:
        wn = strip_de_particle(w)
        if wn:
            exact_norm.add(wn)
    out: list[tuple[int, int, str, bool]] = []
    for i in range(n):
        for j in range(i + 1, min(n, i + 20) + 1):
            s = q[i:j]
            if _K_SPAN_BAD.search(s):
                break
            sn = strip_de_particle(s)
            if not sn or s[0] == "的" or s[-1] == "的":
                continue
            if len(sn) == 1:
                if sn in exact_norm and len(s) == 1:
                    left = q[i - 1] if i > 0 else "，"
                    right = q[j] if j < n else "，"
                    if (left in _K_BOUNDARY_L or left in _K_SHORT_L) and (
                        right in _K_BOUNDARY_R or right in _K_SHORT_R
                    ):
                        out.append((i, j, s, True))
                continue
            if sn in exact_norm:
                out.append((i, j, s, True))
            elif any(sn in kn for kn in title_norm):
                out.append((i, j, s, False))
    return out


# 短词（去「的」后 ≤2 字，如 工作/身体/生命/建造）在长句里极易是日常用语（「我的工作进展」
# 「身体恢复」）。须同时满足：问句里有教训语境，或紧跟「(的)进展/发展」、且前面不是「我的/他的…」。
_K_DOMAIN_CUE = re.compile(
    r"信息|职事|主恢复|主的恢复|倪柝声|李常受|倪弟兄|李弟兄|节期|纲目|已过|真理|启示|亮光|"
    r"召会|教会|圣徒|恢复里|恢复中|文集"
)
_K_POSSESSIVE = ("我的", "你的", "他的", "她的", "它的", "我们的", "你们的", "他们的", "大家的",
                 "弟兄的", "姊妹的", "这座", "那座", "今天的", "昨天的", "最近", "公司的", "项目的")
_K_LOCATIVE = ("里面", "里", "当中", "之中", "中", "历史", "信息", "这一路", "期间")
# 覆盖词条 = 这些动作修饰 + 本词时，不拒绝本词（配搭事奉→事奉）
_K_COVER_OK_PREFIX = ("配搭", "同心配搭", "彼此配搭")
_K_PARTIAL_BLOCK = frozenset({"历史", "长老", "职分"})
_K_PARTIAL_EDGE = frozenset("是的在与和了有及而为之中里上下")


def _k_short_ok(q: str, sp: tuple[int, int, str, bool]) -> bool:
    """短词（去「的」后 ≤2 字）在长句里必须是一个独立的词：两侧是标点/功能字，
    且前面不是「我的/他的/这座…」。挡掉「建造工程」「身体恢复」「信仰生活」「我的工作进展」。"""
    if len(strip_de_particle(sp[2])) > 2:
        return True
    s, e = sp[0], sp[1]
    if q[max(0, s - 4) : s].endswith(_K_POSSESSIVE):
        return False
    left = q[s - 1] if s > 0 else "，"
    right = q[e] if e < len(q) else "，"
    if q[max(0, s - 2) : s] in _K_COVER_OK_PREFIX:
        left = "，"  # 「配搭事奉」：配搭是动作修饰，事奉仍是独立的词
    if left in _K_SHORT_L and right in _K_SHORT_R:
        return True
    # 两侧不是功能字时，要有教训语境才认（语境词不能是这个词本身）
    ctx = q[:s] + "\x00" * (e - s) + q[e:]
    return bool(_K_DOMAIN_CUE.search(ctx))


def pick_key_topics(
    question: str,
    rows: list[dict[str, Any]],
    cobring_words: Sequence[str],
    lexicon_names: Sequence[str] = (),
) -> list[str]:
    """从问句里选出主题词（可能多个）；无则空。

    1. 找出篇题/别名/提问词（精确）与篇题子串（简称）出现的位置；
    2. 去掉「X的认识」里的认识、「这个/这一项/的 + 真理」里的真理（修饰语，不是主题）、
       「我是新人」「发展历史」里的新人/历史；
    3. 范围词（主恢复/召会/职事…）：后面紧跟「里/中/上/历史」是纯范围，直接去掉；
       其余范围词在还有别的候选时去掉，只剩范围词时取离「进展/发展」最近的一个；
    4. 有精确候选就只用精确（可多个，取并集）；没有才用简称（最长、同长取靠前）。
    """
    q = question or ""
    spans = key_anchored_spans(q, rows, cobring_words)
    if not spans:
        return []
    # 与 C 同一道关：更长的非篇题词条覆盖了这个词（敌基督/基督教/大聚会…）→ 拒绝
    adv_keys = _advance_key_set(rows)
    def _covered(text: str) -> bool:
        if not c_key_rejected_by_covering(q, text, lexicon_names, adv_keys):
            return False
        # 覆盖词条只是「词+的」（如词条「实际的」覆盖「实际」）不算另一个词
        longest = longest_covering_lexicon(q, text, lexicon_names)
        ln, tn = strip_de_particle(longest), strip_de_particle(text)
        if ln == tn:
            return False
        # 「配搭事奉」只是在「事奉」前加了动作修饰，问的仍是事奉，不算另一个词
        return not any(ln == p + tn for p in _K_COVER_OK_PREFIX)

    spans = [sp for sp in spans if not _covered(sp[2])]
    if not spans:
        return []

    def _drop(sp: tuple[int, int, str, bool]) -> bool:
        s, e, text, _ex = sp
        left = q[max(0, s - 3) : s]
        if text == "认识" and left.endswith("的"):
            return True
        if text == "真理" and (
            left.endswith(("这个", "这一项", "这项", "这些", "的")) or q[s - 1 : s] == "的"
        ):
            return len([x for x in spans if x[2] != "真理"]) > 0
        if text == "新人" and left.endswith("是"):
            return True
        if not _ex and text == "启示" and left.endswith(("这个", "的")):
            return True
        if text == "聚会" and re.match(r"^[里中上]?[要会将来也都就在常准备预打算想]{0,3}[讲谈说读提]", q[e:]):
            return True  # 「最近聚会讲到X」「聚会要讲X」里的聚会是动作，不是主题
        if not _ex and (text[0] in _K_PARTIAL_EDGE or text[-1] in _K_PARTIAL_EDGE):
            return True  # 简称不会以「是/的/与…」开头或结尾（如「召会是」）
        if not _ex and text in _K_PARTIAL_BLOCK:
            return True
        return False

    spans = [sp for sp in spans if not _drop(sp)]
    if not spans:
        return []
    # 贪心：精确优先、长者优先；不重叠
    spans.sort(key=lambda x: (-(x[1] - x[0]), not x[3], x[0]))
    chosen: list[tuple[int, int, str, bool]] = []
    for sp in spans:
        if all(sp[1] <= c[0] or sp[0] >= c[1] for c in chosen):
            chosen.append(sp)

    scope_norm = {strip_de_particle(w) for w in _K_SCOPE_WORDS}

    def _is_scope(sp: tuple[int, int, str, bool]) -> bool:
        return sp[3] and strip_de_particle(sp[2]) in scope_norm

    def _pure_scope(sp: tuple[int, int, str, bool]) -> bool:
        if not _is_scope(sp):
            return False
        after = q[sp[1] : sp[1] + 3]
        # 「主恢复在X上的进展」：主恢复是范围；「召会在主恢复里」的召会是主题，不算
        if (
            after.startswith("在")
            and strip_de_particle(sp[2]) in {"主恢复", "恢复"}
            and any(not _is_scope(o) for o in chosen if o is not sp)
        ):
            return True
        return after.startswith(_K_LOCATIVE)

    cand = [c for c in chosen if not _pure_scope(c)] or chosen
    non_scope = [c for c in cand if not _is_scope(c)]
    if non_scope:
        exact = [c for c in non_scope if c[3]]
        if exact:
            use = exact
        else:
            use = [sorted(non_scope, key=lambda c: (-(c[1] - c[0]), c[0]))[0]]
    else:
        use = cand
        if len(use) > 1:
            tp = _k_trigger_pos(q)
            use = [min(use, key=lambda c: abs(c[1] - tp))]
    use = [c for c in use if _k_short_ok(q, c)]
    use = sorted(use, key=lambda c: c[0])
    out: list[str] = []
    for c in use:
        if c[2] not in out:
            out.append(c[2])
    return out


def resolve_advance(
    question: str,
    topic: str,
    *,
    entries: Optional[list[dict[str, Any]]] = None,
    lexicon_names: Optional[Sequence[str]] = None,
    lookups: Any = None,
    co_bring: Optional[dict[str, tuple[str, ...]]] = None,
) -> AdvanceQueryResult:
    """A → A'（去口语框架/收尾）→ B（逐步剥修饰语正向）→ C（仅正向皆零命中）；
    再与「同时带出」表并集（只一层）。表按产出命中的那一步的主题查。"""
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
        return _merge_co_bring(a, t0, rows, mapping=co_bring)

    # A'：去口语框架/收尾/噪声后再正向（只在 A 零命中后；表按命中那一步的主题查）
    tf = strip_question_frame(t0)
    tt = strip_question_tail(tf)
    seen_a: set[str] = {t0}
    for cand in (tf, tt):
        if not cand or cand in seen_a:
            continue
        seen_a.add(cand)
        a2 = query_advance(cand, entries=rows)
        if a2.hits:
            a2.match_path = "A"
            a2.tip = f"按篇题匹配：{a2.topic}"
            return _merge_co_bring(a2, cand, rows, mapping=co_bring)

    # B：在去框架/收尾后的主题上逐步剥修饰语（每剥一步先试正向，不剥过头）
    base = tt or tf or t0
    for t1 in iter_modifier_stages(base):
        b = query_advance(t1, entries=rows)
        if b.hits:
            b.match_path = "B"
            b.tip = f"按篇题匹配：{b.topic}"
            # 表按剥修饰语后的主题 t1 查（口语句式里只有它是干净的）
            return _merge_co_bring(b, t1, rows, mapping=co_bring)

    # K：C 的关键词锚定版（口语长句：在问句里找篇题出现的位置，排除范围词；仍走覆盖拒绝）
    cb_words = tuple((co_bring if co_bring is not None else get_co_bring()).keys())
    ktopics = pick_key_topics(question, rows, cb_words, lex)
    if ktopics:
        merged: Optional[AdvanceQueryResult] = None
        for kt in ktopics:
            ka = query_advance(kt, entries=rows)
            if not ka.hits:
                continue
            ka = _merge_co_bring(ka, kt, rows, mapping=co_bring)
            if merged is None:
                merged = ka
            else:
                seen = {h.id for h in merged.hits}
                merged.hits += [h for h in ka.hits if h.id not in seen]
                merged.mode = _mode_of(merged.hits)
        if merged is not None and merged.hits:
            # K 是 C（问题中出现的篇题）的关键词锚定版：路径仍记 C，提示同 C
            merged.match_path = "C"
            merged.topic = "、".join(ktopics)
            merged.tip = "问题中出现的篇题：" + "、".join(h.title for h in merged.hits)
            return merged

    # C：仅当 A/B 正向零命中
    c = query_advance_reverse(
        question, topic=t0, entries=rows, lexicon_names=lex
    )
    return _merge_co_bring(c, t0, rows, mapping=co_bring)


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
