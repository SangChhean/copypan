# -*- coding: utf-8 -*-
"""问「与某主题有关联的经节」：直接列出恢复本经文，每节附 1~2 句注解或职事原话说明。

不走第 5/7/8 步，不调模型写文章；只用第 4 步取出的明说的词作主题词。

关联规则：
- 问题有多个主题词 → 经节必须同时与全部主题词有关；只有一个 → 与该词有关即可。
- 「有关」须由同一个证据单位覆盖全部主题词：
  经文本身 / 该节恢复本注解里的同一句 / 引到该节的同一句职事原话（含纲目点）/ 图谱与 3a 读经对每个词都指向该节。
排序：经文本身含全部主题词最前，其次按证据多少；同分按圣经卷章节顺序。不设条数上限。
输出：每节标题下直接是「经文」；注解/职事说明默认不显示（cfg.verse_list_show_explanation=true 时显示 1~2 句）。
主题词：「得胜与工作」这类按与、和、跟、及、顿号拆成多个词。
"""

from __future__ import annotations

import asyncio

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Optional

from pipeline.context import RequestContext
from pipeline.schemas import Answer, Passage

logger = logging.getLogger("qa4.verse_list")

DEFAULT_KEYWORDS = ["经节", "经文", "哪几节", "哪些经", "圣经根据", "经文根据"]
# 主题词里要剔除的问法用语
STOP_TERMS = {
    "经节", "经文", "圣经", "关联", "有关", "相关", "有关联", "出处", "根据", "经文根据", "圣经根据",
    "经节出处", "经文出处", "列出", "哪些", "哪几节", "请列出",
}
_SPLIT_TERMS = re.compile(r"[\s、，,；;和与跟及]+")
_OPEN = "（(「“『【〔"
_CLOSE = "）)」”』】〕"
_ENDS = "。！？；\n"

SCORE = {"经文": 10, "职事": 4, "注解": 3, "图谱": 3}


@dataclass
class Evidence:
    kind: str  # 经文 | 注解 | 职事 | 图谱
    text: str = ""
    passage: Any = None  # 职事段落（retrieval Passage）
    note_num: Optional[int] = None


@dataclass
class Cand:
    key: tuple
    rows: list[dict[str, Any]]
    book_no: int
    evid: list[Evidence] = field(default_factory=list)

    def score(self) -> int:
        s = 0
        seen_m: set[str] = set()
        kinds = set()
        for e in self.evid:
            if e.kind == "职事":
                pid = getattr(e.passage, "id", "") or e.text
                if pid in seen_m:
                    continue
                seen_m.add(pid)
                s += SCORE["职事"]
            elif e.kind not in kinds:
                s += SCORE[e.kind]
                kinds.add(e.kind)
        return s


# ---------------- 触发与主题词 ----------------
def wants_verse_list(ctx: RequestContext, cfg: dict[str, Any]) -> bool:
    plan = ctx.plan
    if plan is None or plan.complex:
        return False
    if (plan.source or "").endswith("_rule"):
        return False
    if (plan.main_type or "") not in {"真理", "汇集"}:
        return False
    kws = cfg.get("verse_list_keywords") or DEFAULT_KEYWORDS
    text = f"{ctx.question_orig or ''} {ctx.question or ''}"
    return any(k and k in text for k in kws)


_QUOTES = re.compile(r"[“”\"'‘’「」『』《》〈〉]")
_CONNECT = re.compile(r"[与和跟及、，,/／]+")


def _split_term(w: str) -> list[str]:
    """「得胜与工作」→「得胜」「工作」；「灵与生命」→「灵」「生命」。
    各段都是单字（如「神与人」）时不拆，否则会匹配到大量经节。"""
    w = _QUOTES.sub("", str(w or "")).strip()
    parts = [x.strip() for x in _CONNECT.split(w) if x.strip()]
    if len(parts) >= 2 and max(len(x) for x in parts) >= 2:
        return parts
    return [w] if w else []


def _clean_terms(words: list[str]) -> list[str]:
    out: list[str] = []
    flat: list[str] = []
    for w in words:
        flat.extend(_split_term(w))
    for w in flat:
        w = str(w or "").strip()
        if not w or w in STOP_TERMS:
            continue
        if any(s in w for s in ("经节", "经文")):
            continue
        if w not in out:
            out.append(w)
    # 一个词包含另一个词时留较短的（「得胜者」「得胜」→「得胜」）
    return [w for w in out if not any(o != w and o in w for o in out)]


def extract_terms(ctx: RequestContext, cfg: dict[str, Any]) -> list[str]:
    words: list[str] = []
    for layer in ctx.layers or []:
        words.extend(list(getattr(layer, "layer1", None) or []))
    terms = _clean_terms(words)
    if terms:
        return terms
    q = ctx.question or ctx.question_orig or ""
    for k in sorted(cfg.get("verse_list_keywords") or DEFAULT_KEYWORDS, key=len, reverse=True):
        q = q.replace(k, " ")
    for s in ("有关联的", "有关的", "相关的", "关联的", "有关联", "有关", "相关", "关于", "请列出", "列出", "哪些", "的", "？", "?"):
        q = q.replace(s, " ")
    return _clean_terms([x for x in _SPLIT_TERMS.split(q) if x])


# ---------------- 工具 ----------------
def split_sentences(text: str) -> list[str]:
    """按句号等切句；括号、引号里的句号不切（职事常写「（腓三21。）」）。"""
    out: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in str(text or ""):
        buf.append(ch)
        if ch in _OPEN:
            depth += 1
        elif ch in _CLOSE:
            depth = max(0, depth - 1)
        elif ch in _ENDS and depth == 0:
            s = "".join(buf).strip()
            if s:
                out.append(s)
            buf = []
    s = "".join(buf).strip()
    if s:
        out.append(s)
    return out


def _has_all(text: str, terms: list[str]) -> bool:
    return bool(terms) and all(t in (text or "") for t in terms)


def _has_any(text: str, terms: list[str]) -> bool:
    return any(t in (text or "") for t in terms)


def _cn(n: int) -> str:
    from scripture.normalize import _int_to_cn_chapter

    return _int_to_cn_chapter(int(n))


def heading_of(rows: list[dict[str, Any]], book_name: str) -> str:
    a, b = rows[0], rows[-1]
    ca, va, cb, vb = int(a["chapter"]), int(a["verse"]), int(b["chapter"]), int(b["verse"])
    if len(rows) == 1:
        return f"{book_name}{_cn(ca)}章{_cn(va)}节"
    if ca == cb:
        return f"{book_name}{_cn(ca)}章{_cn(va)}至{_cn(vb)}节"
    return f"{book_name}{_cn(ca)}章{_cn(va)}节至{_cn(cb)}章{_cn(vb)}节"


def label_of(rows: list[dict[str, Any]]) -> str:
    a, b = rows[0], rows[-1]
    s = str(a.get("ref_gb") or "")
    if len(rows) == 1:
        return s
    if a.get("chapter") == b.get("chapter"):
        return f"{s}~{b.get('verse')}"
    tail = str(b.get("ref_gb") or "")
    abbr = str(a.get("abbr_gb") or "")
    return f"{s}~{tail[len(abbr):] if abbr and tail.startswith(abbr) else tail}"


def _plain(r: dict[str, Any]) -> str:
    return str(r.get("text_gb_plain") or r.get("text_gb") or "")


def _q(text: str) -> str:
    """放进「」前把内部的「」换成“”，避免截断引文。"""
    return str(text or "").replace("「", "“").replace("」", "”").strip()


# ---------------- 收集候选 ----------------
def _rows_for_ref(bible: Any, r: Any) -> list[dict[str, Any]]:
    from scripture.normalize import KIND_CROSS

    if r.kind == KIND_CROSS:
        return bible.get_cross(r.book_no, r.chapter, r.v_start, r.end_chapter, r.v_end)
    return bible.get_range(r.book_no, r.chapter, r.v_start, r.v_end)


def _add(cands: dict[tuple, Cand], key: tuple, rows: list[dict[str, Any]], ev: Evidence) -> None:
    rows = [x for x in rows if _plain(x)]
    if not rows:
        return
    c = cands.get(key)
    if c is None:
        c = cands[key] = Cand(key=key, rows=rows, book_no=int(rows[0].get("book") or key[0]))
    c.evid.append(ev)


def scan_bible(bible: Any, terms: list[str], cands: dict[tuple, Cand]) -> dict[str, int]:
    """经文本身、恢复本注解同时含全部主题词。"""
    n_text = n_note = 0
    for bd in bible.iter_books():
        for ch in sorted(bd.chapters):
            for vn in sorted(bd.chapters[ch]):
                raw = bd.chapters[ch][vn]
                text = _plain(raw)
                key = (bd.book_no, ch, vn, ch, vn)
                if _has_all(text, terms):
                    row = bible.get_verse(bd.book_no, ch, vn)
                    _add(cands, key, [row] if row else [], Evidence("经文"))
                    n_text += 1
                for fn in raw.get("footnotes") or []:
                    zh = str((fn or {}).get("zh") or "")
                    if not _has_all(zh, terms):
                        continue
                    # 注解常很长：全部主题词须在同一句里，说明也只取那一句
                    for s in split_sentences(zh):
                        if _has_all(s, terms):
                            row = bible.get_verse(bd.book_no, ch, vn)
                            _add(cands, key, [row] if row else [], Evidence("注解", text=s, note_num=fn.get("num")))
                            n_note += 1
                            break
    return {"text": n_text, "note": n_note}


def scan_ministry(passages: list[Any], terms: list[str], bible: Any, cands: dict[tuple, Cand]) -> int:
    """职事段落（含纲目）里同时含全部主题词、且引到经节的句子。"""
    from scripture.normalize import KIND_CROSS, KIND_VERSE, parse_refs

    n = 0
    for p in passages:
        if getattr(p, "index", "") in {"map_note", "bible", "bible_data"}:
            continue  # 注解由本地恢复本数据处理
        for s in split_sentences(getattr(p, "text", "") or ""):
            if not _has_all(s, terms):
                continue
            try:
                refs = parse_refs(s, bible=bible)
            except Exception:
                continue
            for r in refs:
                if r.kind not in (KIND_VERSE, KIND_CROSS):
                    continue
                _add(cands, r.key(), _rows_for_ref(bible, r), Evidence("职事", text=s, passage=p))
                n += 1
    return n


def scan_graph(reverse: Any, terms: list[str], bible: Any, cands: dict[tuple, Cand]) -> int:
    """图谱 SUPPORTED_BY 与 3a 读经：每个主题词都指向的经节。"""
    from scripture.normalize import KIND_CROSS, KIND_VERSE, reading_line_of

    if reverse is None:
        return 0
    per_term: list[dict[tuple, Any]] = []
    for t in terms:
        found: dict[tuple, Any] = {}
        raws: list[str] = []
        if getattr(reverse, "graph", None) is not None:
            raws.extend(reverse.graph.supported_by(t) or [])
        if getattr(reverse, "definitions", None) is not None:
            line = reading_line_of(reverse.definitions.content_3a(t))
            if line:
                raws.append(line)
        for raw in raws:
            for r in reverse._parse(raw):
                if r.kind in (KIND_VERSE, KIND_CROSS):
                    found.setdefault(r.key(), r)
        per_term.append(found)
    if not per_term:
        return 0
    common = set(per_term[0])
    for f in per_term[1:]:
        common &= set(f)
    for k in common:
        _add(cands, k, _rows_for_ref(bible, per_term[0][k]), Evidence("图谱"))
    return len(common)


# ---------------- 说明句 ----------------
def explanations(c: Cand, terms: list[str]) -> list[Evidence]:
    """每节 1~2 句：先职事（含全部主题词），再注解（含全部 → 含任一）。"""
    ministry = sorted(
        [e for e in c.evid if e.kind == "职事" and 12 <= len(e.text) <= 220],
        key=lambda e: len(e.text),
    )
    notes_all = [e for e in c.evid if e.kind == "注解"]
    notes_any: list[Evidence] = []
    row = c.rows[0]
    if len(c.rows) == 1:
        for fn in row.get("footnotes") or []:
            zh = str((fn or {}).get("zh") or "")
            if not zh or any(e.note_num == fn.get("num") for e in notes_all):
                continue
            for s in split_sentences(zh):
                if _has_any(s, terms) and len(s) <= 220:
                    notes_any.append(Evidence("注解", text=s, note_num=fn.get("num")))
                    break
    ordered: list[Evidence] = []
    seen: set[str] = set()
    for e in ministry + notes_all + notes_any:
        if e.text in seen:
            continue
        seen.add(e.text)
        ordered.append(e)
    if not ordered:
        return []
    out = [ordered[0]]
    if len(ordered[0].text) < 60 and len(ordered) > 1:
        out.append(ordered[1])
    return out


# ---------------- 组装回答 ----------------
def compose(cands: list[Cand], terms: list[str], bible: Any, *, show_explanation: bool = False) -> tuple[str, list[Passage]]:
    tag = "".join(f"「{t}」" for t in terms)
    both = "都" if len(terms) > 1 else ""
    lines = [f"## 与{tag}{both}有关联的经节", f"共找到 {len(cands)} 处。"]
    passages: list[Passage] = []
    by_id: dict[str, int] = {}

    def num_for(pid: str, make) -> int:
        if pid in by_id:
            return by_id[pid]
        p = make()
        p.number = len(passages) + 1
        passages.append(p)
        by_id[pid] = p.number
        return p.number

    for c in cands:
        label = label_of(c.rows)
        book_name = str(c.rows[0].get("name_gb") or c.rows[0].get("book_name") or "")
        vtext = "".join(_plain(x) for x in c.rows)
        n_v = num_for(
            f"bible_verse:{label}",
            lambda: Passage(
                id=f"bible_verse:{label}", index="bible_data", book_title="恢复本圣经", message_title=label,
                location={"ref": label, "kind": "verse_list"}, text=vtext, route="verse_list",
            ),
        )
        lines.append("")
        lines.append(f"### {heading_of(c.rows, book_name)}")
        if not show_explanation:
            # 只列经文：不标 [n]，不出书目；经文段落仍送去做引文核对
            lines.append(f"「{_q(vtext)}」")
            continue
        lines.append(f"经文原文：「{_q(vtext)}」[{n_v}]")
        for e in explanations(c, terms):
            if e.kind == "职事":
                p = e.passage
                pid = str(getattr(p, "id", "") or "")
                n = num_for(
                    pid,
                    lambda p=p, pid=pid: Passage(
                        id=pid, index=getattr(p, "index", ""), book_title=getattr(p, "book_title", ""),
                        message_title=getattr(p, "message_title", ""), location=dict(getattr(p, "location", {}) or {}),
                        text=getattr(p, "text", "") or "", route=getattr(p, "route", "main"), meta=dict(getattr(p, "meta", {}) or {}),
                    ),
                )
                lines.append(f"职事：「{_q(e.text)}」[{n}]")
            else:
                nlabel = f"{str(c.rows[0].get('ref_gb') or label)}注{e.note_num}"
                full = next(
                    (str(fn.get("zh") or "") for fn in (c.rows[0].get("footnotes") or []) if fn.get("num") == e.note_num),
                    "",
                ) or e.text
                n = num_for(
                    f"bible_note:{nlabel}",
                    lambda full=full, nlabel=nlabel: Passage(
                        id=f"bible_note:{nlabel}", index="bible_note", book_title="恢复本圣经", message_title=nlabel,
                        location={"ref": nlabel, "kind": "verse_list_note"}, text=full, route="verse_list",
                    ),
                )
                lines.append(f"注解：「{_q(e.text)}」[{n}]")
    return "\n".join(lines), passages


def rank(cands: dict[tuple, Cand]) -> list[Cand]:
    return sorted(cands.values(), key=lambda c: (-c.score(), c.key))


# ---------------- 主流程 ----------------
async def run(ctx: RequestContext, deps: Any) -> None:
    from pipeline.step08_answer import finalize
    from retrieval.types import SubQuestionSpec

    cfg = deps.cfg or {}
    terms = extract_terms(ctx, cfg)
    ctx.record(6, verse_list=True, terms=terms)
    if not terms or deps.bible is None:
        ctx.answer = Answer(text="没有识别出要找经节的主题词，请换个问法，例如「与得胜有关联的经节」。", not_found=True,
                            premise_note=ctx.plan.understanding if ctx.plan else "")
        ctx.not_found = True
        return
    cands: dict[tuple, Cand] = {}
    counts: dict[str, Any] = {}
    try:
        counts["bible"] = await asyncio.to_thread(scan_bible, deps.bible, terms, cands)
    except Exception as e:
        counts["bible_error"] = type(e).__name__
    try:
        res = await deps.retrieval.retrieve(
            SubQuestionSpec(
                query=" ".join(terms), qtype="真理", layer1_words=list(terms),
                original_question=ctx.question_orig, cap=int(cfg.get("verse_list_ministry_cap", 100)),
                author=ctx.plan.author() if ctx.plan else None, year_range=ctx.plan.year_range() if ctx.plan else None,
            )
        )
        counts["ministry_passages"] = len(res.passages)
        counts["ministry_sentences"] = await asyncio.to_thread(scan_ministry, res.passages, terms, deps.bible, cands)
    except Exception as e:
        counts["ministry_error"] = type(e).__name__
    try:
        counts["graph"] = await asyncio.to_thread(scan_graph, getattr(deps, "reverse", None), terms, deps.bible, cands)
    except Exception as e:
        counts["graph_error"] = type(e).__name__
    ranked = rank(cands)
    ctx.record(6, verse_list_counts=counts, verse_list_total=len(ranked),
               verse_list_labels=[label_of(c.rows) for c in ranked[:80]])
    if not ranked:
        tag = "".join(f"「{t}」" for t in terms)
        both = "同时与" if len(terms) > 1 else "与"
        ctx.answer = Answer(text=f"没有找到{both}{tag}有关联的经节。", not_found=True,
                            premise_note=ctx.plan.understanding if ctx.plan else "")
        ctx.not_found = True
        return
    text, passages = compose(ranked, terms, deps.bible, show_explanation=bool(cfg.get("verse_list_show_explanation", False)))
    ctx.passages = passages
    ctx.answer = finalize(ctx, deps, text, passages)
