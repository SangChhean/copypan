# -*- coding: utf-8 -*-
"""PanAI 4.0 问答 · 一般问答 MCP 工具（查资料用）。

由大模型（Opus 5.5）自己决定查什么、查几次；每个工具把查到的原文按段编号 [P n] 交给大模型。
编号与原文存在本次请求的 Materials 里，写回答时由程序按编号把「」里的字换成真正的原文、生成出处。

工具（每次请求新建一个 FastMCP 服务，工具都绑定在这一次请求的 Materials 上）：
1. get_definition      取定义：真理词典 3a+3b 全文（按出处分段编号）
2. get_devine_argument 取辩证资料：72 篇清单在工具说明里，挑篇取完整纲目
3. search_ministry     检索职事原文：可限定作者、年代、来源、书名、必须同时出现的词；篇题/小节题命中优先；短段接邻段
4. get_term_relations  查词与词的关系：图谱直接关系 + 一步中转，只当线索
5. get_scripture       取经文与恢复本注解（作材料，不是定向直出）

额度：每题检索原文累计约 5 万字（定义、辩证资料、经文不计）；超出后工具只回说明。
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
from dataclasses import dataclass, field
from typing import Any, Optional

from mcp.server.fastmcp import FastMCP

logger = logging.getLogger("qa4.mcp_general")

# ------------------------------------------------------------------ 材料登记


@dataclass
class Material:
    pid: int
    text: str
    label: str  # 出处（一行），如「李常受文集一九九四至一九九七年第二册，……，第三篇」
    book_title: str = ""
    message_title: str = ""
    index: str = ""
    kind: str = "原文"  # 原文 | 定义 | 辩证 | 经文 | 注解
    location: dict[str, Any] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class Materials:
    """一次请求查到的全部材料；P 编号从 1 起，不重复。"""

    items: list[Material] = field(default_factory=list)
    keys: dict[str, int] = field(default_factory=dict)
    retrieved_chars: int = 0
    char_budget: int = 50000
    calls: list[dict[str, Any]] = field(default_factory=list)
    progress: list[str] = field(default_factory=list)  # 进度行（编排器取走后清空）

    def add(self, key: str, text: str, label: str, **kw: Any) -> tuple[int, bool]:
        """返回 (pid, 是否新加)。"""
        if key in self.keys:
            return self.keys[key], False
        pid = len(self.items) + 1
        label = re.sub(r"[：:]\s*（", "（", label or "").strip()
        self.items.append(Material(pid=pid, text=text, label=label, **kw))
        self.keys[key] = pid
        return pid, True

    def get(self, pid: int) -> Optional[Material]:
        if 1 <= pid <= len(self.items):
            return self.items[pid - 1]
        return None


def _fmt(m: Material) -> str:
    return f"[P{m.pid}]（{m.label}）\n{m.text.strip()}"


# ------------------------------------------------------------------ 出处切分（3a/3b、辩证纲目）

_TRAIL_SRC = re.compile(r"[：:]?\s*（((?:[^（）]|（[^（）]*）)*)）\s*$")
_ONLY_SRC = re.compile(r"^\s*（((?:[^（）]|（[^（）]*）)*)）\s*$")


def split_source(line: str) -> tuple[str, str]:
    """「正文（出处）」→ (正文, 出处)；没有出处返回 (原行, "")。"""
    m = _TRAIL_SRC.search(line or "")
    if not m:
        return line, ""
    src = m.group(1).strip()
    # 只把像出处的括号当出处（书名/训练/恢复本），避免把正文里的括号拆掉
    if not re.search(r"[，,]|文集|训练|特会|恢复本|生命读经|圣经|信息|篇|章|册|注|课|题|系列|总论", src):
        return line, ""
    return line[: m.start()].rstrip(" 　—-："), src


def src_book_message(src: str) -> tuple[str, str]:
    s = (src or "").strip()
    if not s:
        return "", ""
    parts = [x.strip() for x in re.split(r"[，,]", s, maxsplit=1)]
    if len(parts) == 2:
        return parts[0], parts[1]
    return s, ""


def group_outline(text: str, fallback_label: str) -> tuple[str, list[tuple[str, str]]]:
    """纲目文字按行切；每行定出处，相邻同出处的行并成一段。返回 (读经行, [(段文字, 出处)])。

    行尾带（出处）的用自己的；没有的，先看后面紧接的单独一行出处，再沿用上一行的出处。
    """
    reading = ""
    rows: list[list[str]] = []  # [正文, 出处]
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("读经") and not reading and not rows:
            reading = line
            continue
        m = _ONLY_SRC.match(line)
        if m:  # 单独一行出处：给前面还没有出处的行
            src = m.group(1).strip()
            for r in reversed(rows):
                if r[1]:
                    break
                r[1] = src
            continue
        body, src = split_source(line)
        rows.append([body, src])
    last = ""
    for r in rows:
        if r[1]:
            last = r[1]
        else:
            r[1] = last
    groups: list[tuple[list[str], str]] = []
    for body, src in rows:
        if groups and groups[-1][1] == src and sum(len(x) for x in groups[-1][0]) < 900:
            groups[-1][0].append(body)
        else:
            groups.append(([body], src))
    out = [("\n".join(lines), src or fallback_label) for lines, src in groups if "".join(lines).strip()]
    return reading, out


# ------------------------------------------------------------------ 图谱关系中文名

REL_ZH = {
    "SUPPORTED_BY": "经文根据",
    "EXPERIENCES_ENJOYS": "经历、享受",
    "PRACTICED_AS": "实行为",
    "LEADS_TO": "带进",
    "EXPRESSES": "彰显",
    "DISPENSED_INTO": "分赐到",
    "BY_MEANS_OF": "凭借",
    "REVEALS": "启示",
    "CO_WITH": "同着",
    "INDWELLS": "内住",
    "EQUIVALENT_TO": "等同",
    "CAUSES": "使得",
    "IN": "在……里",
    "UNITED_WITH": "联结",
    "SPREADS": "扩展",
    "OPPOSES_CONTRASTS_WITH": "相对、对比",
    "OUT_OF": "出于",
    "TYPIFIES": "预表",
    "LOCATED_IN": "位于",
    "PROCESSED_THROUGH": "经过过程",
    "CONTAINS": "包含",
    "BECOMES": "成为",
    "BUILT_INTO": "建造到",
    "MINGLED_WITH": "调和",
    "COINHERES_WITH": "互相内住",
    "IS_A": "是一种",
    "SIMULTANEOUS_WITH": "同时",
    "EMBODIED_IN_REALIZED_AS": "具体化身、实化为",
    "CONSUMMATED_IN": "终极完成于",
    "INCORPORATED_WITH": "组成",
}
_CLASS_RELS = ["BELONGS_TO_TRUNK", "OF_BRANCH_DIRECTLY", "OF_BRANCH_INDIRECTLY", "GRAFTING", "SUPPORTED_BY"]


# ------------------------------------------------------------------ 辩证资料清单（进程内缓存）

_DEVINE_LOCK = threading.Lock()
_DEVINE_CATALOG: Optional[list[dict[str, Any]]] = None


def devine_catalog(deps: Any) -> list[dict[str, Any]]:
    """[{no, title, description, outline, terms}]，按 title 去重；进程内只读一次图谱。"""
    global _DEVINE_CATALOG
    if _DEVINE_CATALOG is not None:
        return _DEVINE_CATALOG
    with _DEVINE_LOCK:
        if _DEVINE_CATALOG is not None:
            return _DEVINE_CATALOG
        try:
            from pipeline.deps import _devine_content_key
        except Exception:  # pragma: no cover - 离线测试
            return []

        rows: list[dict[str, Any]] = []
        neo = getattr(getattr(deps, "devine", None), "neo4j", None)
        if neo is not None:
            try:
                rows = neo.truth_points_with_devine()
            except Exception as e:  # pragma: no cover
                logger.warning("辩证清单读取失败: %s", type(e).__name__)
        by_title: dict[str, dict[str, Any]] = {}
        order: list[str] = []
        for r in rows:
            _k, p = _devine_content_key(r.get("devine_argument"))
            title = str(p.get("title") or "").strip()
            if not title:
                continue
            if title not in by_title:
                by_title[title] = {
                    "title": title,
                    "description": str(p.get("description") or "").strip(),
                    "outline": str(p.get("outline") or p.get("content") or "").strip(),
                    "terms": [],
                }
                order.append(title)
            nm = str(r.get("name") or "")
            if nm and nm not in by_title[title]["terms"]:
                by_title[title]["terms"].append(nm)
        cat = []
        for i, t in enumerate(order, 1):
            d = by_title[t]
            d["no"] = i
            cat.append(d)
        _DEVINE_CATALOG = cat
        return cat


def devine_catalog_text(cat: list[dict[str, Any]]) -> str:
    lines = []
    for d in cat:
        terms = "、".join(d["terms"][:6])
        desc = f"：{d['description']}" if d["description"] else ""
        lines.append(f"#{d['no']} {d['title']}{desc}（词条：{terms}）")
    return "\n".join(lines)


# ------------------------------------------------------------------ 来源 → 索引

SOURCE_INDICES = {
    "倪柝声文集": ["text_cwwn"],
    "李常受文集": ["text_cwwl"],
    "生命读经": ["text_life"],
    "节期纲目": ["outline_feasts"],
    "新约总论等": ["text_others"],
    "圣经真理题库": ["map_note"],
}
TEXT_INDICES = ["text_cwwl", "text_cwwn", "text_life", "text_others", "outline_feasts", "map_note"]


def _passage_label(p: Any) -> tuple[str, str, str]:
    """检索段 → (出处一行, 书名, 篇题)。"""
    loc = dict(getattr(p, "location", None) or {})
    src = str(loc.get("source_zh") or "").strip()
    src = re.sub(r"，第[零一二三四五六七八九十百千\d]+[段节].*$", "", src).strip().strip("（）()").strip()
    book = str(getattr(p, "book_title", "") or "").strip()
    msg = str(getattr(p, "message_title", "") or "").strip()
    msg = re.sub(r"\s*--.*$", "", msg).strip()  # 倪文集篇题后面常带「--书名」
    if msg and (msg == book or msg in book):
        msg = ""
    if getattr(p, "index", "") == "outline_feasts" and msg and not re.match(r"^第", msg):
        mn = loc.get("message_number")
        if mn:
            msg = f"第{mn}篇　{msg}"
    label = src or (f"{book}，{msg}" if book and msg else (book or msg or "职事信息"))
    return label, book, msg


def _norm_key(text: str) -> str:
    return re.sub(r"\s+", "", text or "")[:200]


# ------------------------------------------------------------------ 工具实现（同步函数，放线程里跑）


class GeneralTools:
    def __init__(self, deps: Any, mats: Materials, *, per_call: int = 10) -> None:
        self.deps = deps
        self.mats = mats
        self.per_call = per_call
        self.question = ""
        self._skeleton_given: set[str] = set()
        self._alias: Optional[dict[str, str]] = None

    # ---------------- 取定义 ----------------
    def _alias_map(self) -> dict[str, str]:
        if self._alias is not None:
            return self._alias
        amap: dict[str, str] = {}
        try:
            for t in self.deps.definitions.titles():
                amap[t] = t
                m = re.match(r"^(.+?)（(.+?)）$", t)
                if m:
                    amap.setdefault(m.group(1), t)
                    amap.setdefault(m.group(2), t)
        except Exception:
            pass
        self._alias = amap
        return amap

    def _resolve_term(self, term: str) -> Optional[str]:
        t = (term or "").strip().strip("「」“”\"'")
        if not t:
            return None
        amap = self._alias_map()
        if t in amap:
            return amap[t]
        r = self.deps.definitions.resolve(t)
        return amap.get(r) or (r if self.deps.definitions.get(r) else None)

    def _candidates(self, term: str, n: int = 8) -> list[str]:
        t = (term or "").strip()
        if not t:
            return []
        titles = list(self._alias_map().values())
        seen: list[str] = []
        for x in titles:
            if (t in x or (len(x) >= 2 and x in t)) and x not in seen:
                seen.append(x)
        seen.sort(key=lambda x: (abs(len(x) - len(t)), len(x)))
        return seen[:n]

    # 大点（壹、贰、叁……）切块
    _TOP = re.compile(r"^[壹贰叁肆伍陆柒捌玖拾]+[　 ]")
    _CN_NUM = "壹贰叁肆伍陆柒捌玖拾"

    def _blocks(self, txt: str) -> tuple[str, list[tuple[str, str]]]:
        """3a/3b 文字 → (读经行, [(大点编号如「贰」, 这一大点的全部行)])。大点前的零散行归「前言」。"""
        reading = ""
        blocks: list[list[Any]] = []
        for raw in (txt or "").splitlines():
            line = raw.strip()
            if not line:
                continue
            if line.startswith("读经") and not reading and not blocks:
                reading = line
                continue
            m = self._TOP.match(line)
            if m:
                blocks.append([line[: m.end()].strip(), [raw]])
            elif blocks:
                blocks[-1][1].append(raw)
            else:
                blocks.append(["前言", [raw]])
        return reading, [(b[0], "\n".join(b[1])) for b in blocks]

    @staticmethod
    def _bigrams(text: str) -> set[str]:
        t = re.sub(r"[^\u4e00-\u9fff]", "", text or "")
        return {t[i:i + 2] for i in range(len(t) - 1)}

    _STOP_BI = {"什么", "怎样", "怎么", "如何", "为什", "么是", "是什", "有什", "关系", "之间", "我们", "这个", "那个", "就是",
                "可以", "还是", "到底", "意思", "职事", "里面", "的定", "定义"}

    def _score(self, block: str, focus_bi: set[str], other_terms: list[str]) -> float:
        b = self._bigrams(block)
        sc = float(len(b & focus_bi))
        for t in other_terms:
            if t and t in block:
                sc += 6.0
        return sc

    def get_definition(
        self,
        terms: list[str],
        focus: Optional[str] = None,
        sections: Optional[list[str]] = None,
        full: bool = False,
    ) -> str:
        cfg = getattr(self.deps, "cfg", None) or {}
        full_limit = int(cfg.get("mcp_definition_full_chars", 8000))
        part_budget = int(cfg.get("mcp_definition_part_chars", 4000))
        names: list[str] = []
        out: list[str] = []
        for term in (terms or [])[:4]:
            name = self._resolve_term(term)
            if not name:
                cands = self._candidates(term)
                if cands:
                    out.append(f"「{term}」不是真理词典的词条。名字相近的词条：{'、'.join(cands)}。需要的话请用这些名字再取。")
                else:
                    out.append(f"「{term}」不是真理词典的词条，也没有名字相近的词条；请改用 search_ministry 检索原文。")
                continue
            names.append(name)
        focus_text = f"{self.question}\n{focus or ''}"
        want = {str(x).strip().replace("－", "-") for x in (sections or []) if str(x).strip()}
        for name in names:
            row = self.deps.definitions.get(name) or {}
            cols = [(tag, str(row.get(col) or "").strip()) for col, tag in (("content_3a", "3a"), ("content_3b", "3b"))]
            cols = [(tag, txt) for tag, txt in cols if txt]
            total = sum(len(t) for _, t in cols)
            others = [n for n in names if n != name]
            own_bi = self._bigrams(name)
            focus_bi = (self._bigrams(focus_text) - own_bi) - self._STOP_BI
            give_all = full or total <= full_limit
            # 选块
            chosen: dict[str, set[int]] = {}
            skeleton: list[str] = []
            blocks_by_tag: dict[str, tuple[str, list[tuple[str, str]]]] = {}
            for tag, txt in cols:
                reading, blocks = self._blocks(txt)
                blocks_by_tag[tag] = (reading, blocks)
                for bi, (no, body) in enumerate(blocks):
                    first = body.splitlines()[0].strip()
                    head, _src = split_source(first)
                    skeleton.append(f"{tag}-{no}　{head[len(no):].strip()[:70]}")
            if give_all:
                for tag, (_r, blocks) in blocks_by_tag.items():
                    chosen[tag] = set(range(len(blocks)))
            elif want:
                for tag, (_r, blocks) in blocks_by_tag.items():
                    chosen[tag] = {i for i, (no, _b) in enumerate(blocks) if f"{tag}-{no}" in want}
            else:
                scored = []
                for tag, (_r, blocks) in blocks_by_tag.items():
                    for i, (no, body) in enumerate(blocks):
                        scored.append((self._score(body, focus_bi, others), tag, i, len(body)))
                scored.sort(key=lambda x: -x[0])
                used = 0
                for k, (sc, tag, i, ln) in enumerate(scored):
                    if k >= 2 and (sc <= 0 or used + ln > part_budget):
                        continue
                    chosen.setdefault(tag, set()).add(i)
                    used += ln
                    if used >= part_budget and k >= 1:
                        break
            n_given = sum(len(v) for v in chosen.values())
            n_all = sum(len(b) for _r, b in blocks_by_tag.values())
            head_line = f"=== 「{name}」的定义（真理词典 3a、3b，共约 {total} 字）==="
            parts_out: list[str] = [head_line]
            if not give_all and name in self._skeleton_given:
                parts_out.append("（骨架先前已给过）")
            elif not give_all:
                self._skeleton_given.add(name)
                parts_out.append(
                    f"（定义较长，这里先给全部大点的骨架，和与问题最相关的 {n_given}/{n_all} 个大点全文。"
                    f"还需要别的大点，请再调用 get_definition，sections 填骨架里的编号如 [\"3a-贰\"]；需要全文填 full=true。）"
                )
                parts_out.append("【骨架】\n" + "\n".join(skeleton))
            for tag, (reading, blocks) in blocks_by_tag.items():
                idxs = sorted(chosen.get(tag) or [])
                if not idxs:
                    continue
                parts_out.append(f"--- {tag} ---")
                if reading:
                    parts_out.append(reading)
                for bi in idxs:
                    no, body = blocks[bi]
                    _rd, groups = group_outline(body, f"真理词典「{name}」{tag}")
                    for gi, (gbody, src) in enumerate(groups):
                        book, msg = src_book_message(src)
                        pid, new = self.mats.add(
                            f"def:{name}:{tag}:{bi}:{gi}", gbody, src, book_title=book, message_title=msg,
                            index="definition", kind="定义", meta={"term": name, "col": tag, "block": no},
                        )
                        parts_out.append(_fmt(self.mats.get(pid)) if new else f"[P{pid}]（已给过）")
            out.append("\n".join(parts_out))
        return "\n\n".join(out) or "没有给词条名。"

    # ---------------- 取辩证资料 ----------------
    def get_devine_argument(self, numbers: list[int]) -> str:
        cat = devine_catalog(self.deps)
        if not cat:
            return "辩证资料目前不可用，请改用 search_ministry。"
        by_no = {d["no"]: d for d in cat}
        out: list[str] = []
        for no in (numbers or [])[:3]:
            try:
                d = by_no.get(int(no))
            except Exception:
                d = None
            if not d:
                out.append(f"没有 #{no} 这一篇。")
                continue
            label0 = f"辩证资料《{d['title']}》"
            reading, groups = group_outline(d["outline"], label0)
            parts_out = [f"=== #{d['no']} {d['title']} ===", f"论点：{d['description']}"]
            if reading:
                parts_out.append(reading)
            for i, (body, src) in enumerate(groups):
                book, msg = src_book_message(src) if src != label0 else (label0, "")
                pid, new = self.mats.add(
                    f"dev:{d['no']}:{i}", body, src, book_title=book, message_title=msg, index="devine", kind="辩证",
                    meta={"devine_title": d["title"]},
                )
                parts_out.append(_fmt(self.mats.get(pid)) if new else f"[P{pid}]（已给过）")
            out.append("\n".join(parts_out))
        return "\n\n".join(out) or "没有给篇号。"

    # ---------------- 查词与词的关系 ----------------
    def get_term_relations(self, term: str, other: Optional[str] = None) -> str:
        neo = getattr(getattr(self.deps, "devine", None), "neo4j", None)
        drv = getattr(neo, "_driver", None)
        if drv is None:
            return "图谱目前不可用。"
        a = self._resolve_term(term) or (term or "").strip()
        b = (self._resolve_term(other) or (other or "").strip()) if other else ""
        from neo4j import READ_ACCESS

        def rel_line(src: str, rel: str, dst: str) -> str:
            return f"{src} —{REL_ZH.get(rel, rel)}→ {dst}"

        lines: list[str] = []
        with drv.session(default_access_mode=READ_ACCESS) as ss:
            if not b:
                rows = list(
                    ss.run(
                        "MATCH (x:Truth_Point {name:$a})-[r]-(y:Truth_Point) WHERE NOT type(r) IN $cls "
                        "RETURN type(r) AS rel, startNode(r).name AS s, endNode(r).name AS e LIMIT 300",
                        a=a,
                        cls=_CLASS_RELS,
                    )
                )
                if not rows:
                    return f"图谱里「{a}」没有语义关系（或不是词条）。"
                groups: dict[str, list[str]] = {}
                for r in rows:
                    groups.setdefault(REL_ZH.get(r["rel"], r["rel"]), []).append(
                        f"{r['s']}→{r['e']}"
                    )
                lines.append(f"「{a}」的直接关系（共 {len(rows)} 条，只当查找线索，不是原文）：")
                for k, v in groups.items():
                    lines.append(f"- {k}：{'；'.join(v[:25])}" + ("……" if len(v) > 25 else ""))
                return "\n".join(lines)
            direct = list(
                ss.run(
                    "MATCH (x:Truth_Point {name:$a})-[r]-(y:Truth_Point {name:$b}) WHERE NOT type(r) IN $cls "
                    "RETURN type(r) AS rel, startNode(r).name AS s, endNode(r).name AS e",
                    a=a,
                    b=b,
                    cls=_CLASS_RELS,
                )
            )
            hop = list(
                ss.run(
                    "MATCH (x:Truth_Point {name:$a})-[r1]-(m:Truth_Point)-[r2]-(y:Truth_Point {name:$b}) "
                    "WHERE NOT type(r1) IN $cls AND NOT type(r2) IN $cls AND m.name <> $a AND m.name <> $b "
                    "RETURN m.name AS m, type(r1) AS r1, startNode(r1).name AS s1, endNode(r1).name AS e1, "
                    "type(r2) AS r2, startNode(r2).name AS s2, endNode(r2).name AS e2 LIMIT 30",
                    a=a,
                    b=b,
                    cls=_CLASS_RELS,
                )
            )
        lines.append(f"「{a}」与「{b}」的关系（只当查找线索，不是原文）：")
        if direct:
            lines.append("直接关系：" + "；".join(rel_line(r["s"], r["rel"], r["e"]) for r in direct))
        else:
            lines.append("直接关系：没有。")
        if hop:
            lines.append("经一个词中转：")
            for r in hop[:20]:
                lines.append(f"- 经「{r['m']}」：{rel_line(r['s1'], r['r1'], r['e1'])}；{rel_line(r['s2'], r['r2'], r['e2'])}")
        else:
            lines.append("经一个词中转：没有。")
        return "\n".join(lines)

    # ---------------- 取经文与注解 ----------------
    def get_scripture(self, reference: str, with_notes: bool = True) -> str:
        bible = getattr(self.deps, "bible", None)
        if bible is None:
            return "经文资料不可用。"
        from scripture.normalize import parse_refs

        try:
            refs = parse_refs(reference or "", bible=bible)
        except Exception:
            refs = []
        if not refs:
            return f"「{reference}」无法识别为经节，请用「书卷简称+章:节」写法，如「提前5:19-20」。"
        verses: list[dict[str, Any]] = []
        for r in refs:
            try:
                if r.v_start and r.chapter_end and r.chapter_end != r.chapter:
                    verses += bible.get_cross(r.book_no, r.chapter, r.v_start, r.chapter_end, r.v_end)
                elif r.v_start:
                    verses += bible.get_range(r.book_no, r.chapter, r.v_start, r.v_end or r.v_start)
                elif r.chapter:
                    verses += bible.get_chapter(r.book_no, r.chapter)
            except Exception:
                continue
            if len(verses) > 40:
                break
        verses = verses[:40]
        if not verses:
            return f"没有取到「{reference}」的经文。"
        out: list[str] = []
        for v in verses:
            ref = str(v.get("ref_gb") or "")
            txt = str(v.get("text_gb_plain") or "").strip()
            pid, new = self.mats.add(
                f"verse:{ref}", txt, f"恢复本圣经，{ref}", book_title="恢复本圣经", message_title=ref, index="bible", kind="经文"
            )
            out.append(_fmt(self.mats.get(pid)) if new else f"[P{pid}]（已给过）")
            if with_notes and len(verses) <= 12:
                for fn in v.get("footnotes") or []:
                    zh = str(fn.get("zh") or "").strip()
                    if not zh:
                        continue
                    lab = f"恢复本圣经，{ref}注{fn.get('num')}"
                    pid2, new2 = self.mats.add(
                        f"note:{ref}:{fn.get('num')}", zh, lab, book_title="恢复本圣经", message_title=f"{ref}注{fn.get('num')}",
                        index="bible_note", kind="注解",
                    )
                    out.append(_fmt(self.mats.get(pid2)) if new2 else f"[P{pid2}]（已给过）")
        return "\n\n".join(out)

    # ---------------- 检索职事原文 ----------------
    async def search_ministry(
        self,
        query: str,
        key_terms: Optional[list[str]] = None,
        must_include: Optional[list[str]] = None,
        author: Optional[str] = None,
        year_from: Optional[int] = None,
        year_to: Optional[int] = None,
        sources: Optional[list[str]] = None,
        book_title: Optional[str] = None,
        count: Optional[int] = None,
    ) -> str:
        if self.mats.retrieved_chars >= self.mats.char_budget:
            return "本题检索的原文已达上限（约 5 万字），请就已有材料回答，不要再检索。"
        q = (query or "").strip()
        if not q:
            return "缺少查询句。"
        n_want = max(3, min(int(count or self.per_call), 15))
        must = [w.strip() for w in (must_include or []) if w and w.strip()][:4]
        keys = [w.strip() for w in (key_terms or []) if w and w.strip()][:3]
        au = (author or "").strip()
        au = "倪柝声" if au.startswith("倪") else ("李常受" if au.startswith("李") else "")
        yr = None
        if year_from or year_to:
            y1 = int(year_from or 1932)
            y2 = int(year_to or 1997)
            yr = (min(y1, y2), max(y1, y2))
            if au == "倪柝声":
                return "倪柝声文集没有年代资料，不能按年代查倪柝声弟兄的信息；请去掉年代再查。"
        idx: list[str] = []
        for s in sources or []:
            idx += SOURCE_INDICES.get(str(s).strip(), [])
        idx = list(dict.fromkeys(idx)) or None
        bt = (book_title or "").strip()

        from retrieval.service import to_passage
        from retrieval.types import SubQuestionSpec

        notes: list[str] = []
        picked: list[Any] = []

        # 1) 篇题 / 小节题命中（关键词，优先）
        title_words = keys or must
        if title_words and not bt:
            try:
                picked += await self._title_hits(title_words, idx, au)
            except Exception as e:
                logger.warning("篇题检索失败: %s", type(e).__name__)

        # 2) 一般检索（BM25 + 向量 → 融合 → 精排）
        if bt:
            picked += await self._book_hits(q, bt, idx, must, n_want * 2)
        else:
            spec = SubQuestionSpec(
                query=q,
                qtype="默认",
                words=keys,
                layer1_words=list(dict.fromkeys(keys + must)),
                author=au or None,
                year_range=yr,
                original_question="",
                cap=n_want * 3,
                scope_override=idx,
            )
            res = await self.deps.retrieval.retrieve(spec)
            if res.none_flag:
                notes.append(f"按所给限定查不到（{res.none_flag}）。")
            picked += list(res.passages or [])

        # 3) 必须同时出现的词：过滤；不够再用字面查找补
        if must:
            def _has_all(p: Any) -> bool:
                t = str(getattr(p, "text", "") or "")
                return all(w in t for w in must)

            picked = [p for p in picked if _has_all(p)]
            if len(picked) < n_want:
                try:
                    picked += await self._phrase_hits(q, must, idx, au, n_want * 2)
                except Exception as e:
                    logger.warning("字面检索失败: %s", type(e).__name__)
            if not picked:
                notes.append(f"职事原文里没有找到同一段同时出现「{'」「'.join(must)}」的段落。")

        # 去重、取新段
        out: list[str] = []
        fresh: list[Any] = []
        seen_ids: set[str] = set()
        already = 0
        for p in picked:
            pid_key = f"ps:{getattr(p, 'id', '')}" if getattr(p, "id", "") else f"pt:{_norm_key(p.text)}"
            if pid_key in seen_ids:
                continue
            seen_ids.add(pid_key)
            if pid_key in self.mats.keys:
                already += 1
                continue
            fresh.append((pid_key, p))
            if len(fresh) >= n_want:
                break

        # 4) 邻段补足：太短的段接上同一篇前后段
        try:
            await self._extend_neighbors([p for _, p in fresh[:6]])
        except Exception as e:
            logger.warning("邻段补足失败: %s", type(e).__name__)

        for key, p in fresh:
            label, book, msg = _passage_label(p)
            text = str(getattr(p, "text", "") or "")
            pid, new = self.mats.add(
                key, text, label, book_title=book, message_title=msg, index=str(getattr(p, "index", "")),
                kind="原文", location=dict(getattr(p, "location", None) or {}), meta=dict(getattr(p, "meta", None) or {}),
            )
            if new:
                self.mats.retrieved_chars += len(text)
                out.append(_fmt(self.mats.get(pid)))
        head = f"找到 {len(out)} 段新的原文" + (f"（另有 {already} 段先前已给过，没有重复列出）" if already > 0 else "") + "。"
        if not out:
            head = "没有找到新的原文。"
        tail = f"（本题已用检索额度约 {self.mats.retrieved_chars} / {self.mats.char_budget} 字）"
        return "\n".join([head] + notes + ["", "\n\n".join(out), tail]).strip()

    # --- 检索子路 ---
    def _es(self) -> Any:
        return getattr(self.deps.retrieval, "es", None)

    async def _raw(self, lg: str, body: dict[str, Any]) -> list[dict[str, Any]]:
        from retrieval.es_search import run_search

        es = self._es()
        if es is None:
            return []
        return await run_search(es, lg, body)

    def _author_filter(self, lg: str, au: str) -> Optional[list[dict[str, Any]]]:
        """作者限定：返回 None 表示该索引不在作者范围内。"""
        if not au:
            return []
        from retrieval.config import retrieval_cfg

        allowed = (retrieval_cfg().get("author_rules") or {}).get(au) or []
        if lg not in allowed:
            return None
        return [{"term": {"author": au}}] if lg != "text_cwwn" else []

    async def _title_hits(self, words: list[str], idx: Optional[list[str]], au: str) -> list[Any]:
        from retrieval.config import source_fields
        from retrieval.service import to_passage

        out: list[Any] = []
        for lg in idx or TEXT_INDICES:
            af = self._author_filter(lg, au)
            if af is None:
                continue
            should = []
            for w in words:
                for f in ("message_title", "section_title"):
                    should.append({"match_phrase": {f: w}})
                    should.append({"wildcard": {f"{f}.keyword": f"*{w}*"}})
                    should.append({"wildcard": {f: f"*{w}*"}})
            body = {
                "size": 6,
                "query": {"bool": {"should": should, "minimum_should_match": 1, "filter": af or [],
                                   "must": [{"match": {"text": {"query": " ".join(words)}}}]}},
                "_source": source_fields(lg),
            }
            hits = await self._raw(lg, body)
            # 同一篇最多 2 段
            per_msg: dict[str, int] = {}
            for h in hits:
                mk = str(h.get("message_key") or h.get("message_title") or "")
                if per_msg.get(mk, 0) >= 2:
                    continue
                per_msg[mk] = per_msg.get(mk, 0) + 1
                h["_route"] = "篇题"
                out.append(to_passage(h))
        return out[:6]

    async def _phrase_hits(self, q: str, must: list[str], idx: Optional[list[str]], au: str, size: int) -> list[Any]:
        from retrieval.config import source_fields
        from retrieval.service import to_passage

        out: list[Any] = []
        for lg in idx or TEXT_INDICES:
            af = self._author_filter(lg, au)
            if af is None:
                continue
            body = {
                "size": max(4, size // 3),
                "query": {"bool": {"must": [{"match_phrase": {"text": w}} for w in must],
                                   "should": [{"match": {"text": q}}], "filter": af or []}},
                "_source": source_fields(lg),
            }
            for h in await self._raw(lg, body):
                h["_route"] = "字面"
                out.append(to_passage(h))
        out.sort(key=lambda p: -float(getattr(p, "score", 0) or 0))
        return out[:size]

    async def _book_hits(self, q: str, bt: str, idx: Optional[list[str]], must: list[str], size: int) -> list[Any]:
        from retrieval.config import source_fields
        from retrieval.service import to_passage

        out: list[Any] = []
        # 书名的存法不一：文集是「李常受文集一九八一年第二册，历史与启示」（册名＋书名），生命读经是「罗马书生命读经」，
        # 节期是「1997年感恩节特会」；用户可能只给册名或只给书名，也可能写「记／纪」不同。全部用包含匹配。
        variants = list(dict.fromkeys([bt, bt.replace("记", "纪"), bt.replace("纪", "记")]))
        should: list[dict[str, Any]] = []
        for v in variants:
            should += [
                {"term": {"book_title.keyword": v}},
                {"wildcard": {"book_title.keyword": f"*{v}*"}},
                {"wildcard": {"book_title": f"*{v}*"}},
                {"match_phrase": {"book_title": v}},
            ]
        for lg in idx or TEXT_INDICES:
            flt = {"bool": {"should": should, "minimum_should_match": 1}}
            body = {
                "size": size,
                "query": {"bool": {"must": [{"match": {"text": q}}] + [{"match_phrase": {"text": w}} for w in must],
                                   "filter": [flt]}},
                "_source": source_fields(lg),
            }
            for h in await self._raw(lg, body):
                h["_route"] = "书名"
                out.append(to_passage(h))
        out.sort(key=lambda p: -float(getattr(p, "score", 0) or 0))
        return out[:size]

    async def _extend_neighbors(self, passages: list[Any], min_chars: int = 220, side: int = 300) -> None:
        """太短的段：接上同一篇紧挨的前后段（各不超过 side 字），不跨篇。"""
        from retrieval.config import source_fields

        for p in passages:
            text = str(getattr(p, "text", "") or "")
            mk = (getattr(p, "meta", None) or {}).get("message_key")
            lg = str(getattr(p, "index", "") or "")
            if len(text) >= min_chars or not mk or lg not in TEXT_INDICES:
                continue
            body = {"size": 400, "query": {"term": {"message_key": mk}}, "_source": source_fields(lg)}
            hits = await self._raw(lg, body)
            if not hits:
                continue

            def order(h: dict[str, Any]) -> int:
                for k in ("chunk_index",):
                    if h.get(k) is not None:
                        try:
                            return int(h[k])
                        except Exception:
                            pass
                m = re.search(r"(\d+)$", str(h.get("chunk_id") or h.get("_id") or ""))
                return int(m.group(1)) if m else 0

            hits.sort(key=order)
            texts = [str(h.get("text") or "") for h in hits]
            try:
                i = texts.index(text)
            except ValueError:
                continue
            prev = texts[i - 1][-side:] if i > 0 else ""
            nxt = texts[i + 1][:side] if i + 1 < len(texts) else ""
            if prev:
                k = max(prev.find("。"), prev.find("；"))
                prev = prev[k + 1:] if 0 <= k < len(prev) - 10 else prev
            if nxt:
                k = max(nxt.rfind("。"), nxt.rfind("；"))
                nxt = nxt[: k + 1] if k > 10 else nxt
            p.text = "\n".join(x for x in (prev.strip(), text, nxt.strip()) if x)


# ------------------------------------------------------------------ 进度文字


def progress_text(name: str, args: dict[str, Any]) -> str:
    if name == "get_definition":
        ts = [str(x) for x in (args.get("terms") or [])][:3]
        return f"正在查「{'」「'.join(ts)}」的定义…" if ts else "正在查定义…"
    if name == "get_devine_argument":
        return "正在查辩证资料…"
    if name == "get_term_relations":
        a, b = args.get("term"), args.get("other")
        return f"正在查「{a}」与「{b}」的关系…" if b else f"正在查「{a}」的相关真理…"
    if name == "get_scripture":
        return f"正在取{args.get('reference') or ''}的经文和注解…"
    if name == "search_ministry":
        au = str(args.get("author") or "")
        who = "倪柝声弟兄" if au.startswith("倪") else ("李常受弟兄" if au.startswith("李") else "")
        yf, yt = args.get("year_from"), args.get("year_to")
        when = f"{yf}–{yt} 年" if yf and yt else (f"{yf or yt} 年" if (yf or yt) else "")
        srcs = "、".join(str(s) for s in (args.get("sources") or []))
        if args.get("book_title"):
            return f"正在查找《{args.get('book_title')}》…"
        if who or when:
            return f"正在查找{who}{when}的信息…"
        if srcs:
            return f"正在查找{srcs}…"
        return "正在查找职事原文…"
    return "正在查资料…"


# ------------------------------------------------------------------ 建服务


def build_server(deps: Any, mats: Materials, *, per_call: int = 10, with_targeted: bool = False) -> tuple[FastMCP, GeneralTools]:
    """每次请求新建：工具绑定这一次的 Materials。

    with_targeted：同时挂上第一类 6 个定向工具（生命读经、节期纲目、经文、经文注解、按主题找注解、诗歌），
    让大模型一次判断：要的是整理过的资料就直接调定向工具，否则查资料写回答。
    """
    gt = GeneralTools(deps, mats, per_call=per_call)
    srv = FastMCP("panai-qa4-general")
    cat = devine_catalog(deps)
    cat_text = devine_catalog_text(cat) if cat else "（辩证资料目前不可用）"

    @srv.tool()
    async def get_definition(
        terms: list[str],
        focus: Optional[str] = None,
        sections: Optional[list[str]] = None,
        full: bool = False,
    ) -> str:
        """取真理词典词条的定义（3a、3b，按出处分段编号 [P n]）。

        用于：问某个真理、某个词的意义、内容，或比较、关联类问题要先知道各词的定义。
        terms：词条名，一次 1–4 个，如 ["神的经纶"]、["魂","灵"]。括号词条两个名字都可以（如「晨兴」）。
        focus：这次最关心的方面（一句话，如「神的经纶与基督的身体的关系」），用来挑出最相关的部分。
        定义不长（约 8000 字以内）的给全文；长的先给全部大点的骨架和最相关的几个大点全文，
        需要别的大点时再取一次，sections 填骨架里的编号（如 ["3a-贰","3b-壹"]），要全文填 full=true。
        不是词条时会给名字相近的词条，可再取。定义不计入检索额度。
        """
        return await asyncio.to_thread(gt.get_definition, list(terms or []), focus, sections, bool(full))

    @srv.tool(description=(
        "取辩证资料（真理辩证、防火墙）的完整纲目，按出处分段编号 [P n]。\n"
        "用于：问题涉及对某个真理的误解、质疑、是否、对错、界限（如「是不是」「是否涉及」「会不会」）。\n"
        "numbers：下面清单里的篇号，一次 1–3 个，如 [10]。先从清单里挑最对题的篇，优先用这些资料，不够再检索原文。\n"
        "清单（#篇号 标题：论点（挂的词条））：\n" + cat_text
    ))
    async def get_devine_argument(numbers: list[int]) -> str:
        return await asyncio.to_thread(gt.get_devine_argument, list(numbers or []))

    @srv.tool()
    async def search_ministry(
        query: str,
        key_terms: Optional[list[str]] = None,
        must_include: Optional[list[str]] = None,
        author: Optional[str] = None,
        year_from: Optional[int] = None,
        year_to: Optional[int] = None,
        sources: Optional[list[str]] = None,
        book_title: Optional[str] = None,
        count: Optional[int] = None,
    ) -> str:
        """检索职事原文（倪柝声文集、李常受文集、生命读经、节期纲目、新约总论等、圣经真理题库），返回带编号 [P n] 和出处的段落。

        query：一句完整的查询句，写出要找的意思（如「为什么要呼求主的名」），不要只写一个词。
          同一题可换不同角度多查几次（每次换说法、换重点），每次返回的都是新的段落。
        key_terms：这句的关键词（1–3 个，如 ["呼求主名"]），会优先找篇题、小节题里有这些词的篇，并加重这些词。
        must_include：必须在同一段里同时出现的词（如找两个真理的关系时 ["基督的身体","新耶路撒冷"]，找出处时填原话里的关键词组）。
        author：「倪柝声」或「李常受」，用户限定作者时才填。
        year_from / year_to：年代限定（只对李常受文集有效），如 1990 年代 → 1990、1997。
        sources：只查某几类资料，取值：倪柝声文集、李常受文集、生命读经、节期纲目、新约总论等、圣经真理题库。
        book_title：只查某一本书，填书名或册名，如「罗马书生命读经」「历史与启示」「李常受文集一九八一年第二册」「1997年感恩节特会」「真理课程」。
          资料里文集的书名存成「李常受文集一九八一年第二册，历史与启示」，填其中一部分即可。
        count：要几段，默认 10，最多 15。
        """
        args = dict(query=query, key_terms=key_terms, must_include=must_include, author=author, year_from=year_from,
                    year_to=year_to, sources=sources, book_title=book_title, count=count)
        return await gt.search_ministry(**args)

    @srv.tool()
    async def get_term_relations(term: str, other: Optional[str] = None) -> str:
        """查知识图谱里词与词的关系（只当找资料的线索，不是原文，回答里不能引用）。

        只给 term：列出这个词的直接关系（按关系种类分组）。
        给 term 和 other：列出两词的直接关系，以及经一个词中转的关系。
        用于：内在关联、两个真理有什么关系一类问题，先看线索，再用 search_ministry（must_include 两个词）找原文。
        """
        return await asyncio.to_thread(gt.get_term_relations, term, other)

    @srv.tool()
    async def get_scripture(reference: str, with_notes: bool = True) -> str:
        """取恢复本经文和该节的恢复本注解，作为回答材料（编号 [P n]）。

        用于：用户引了某节经文、问经文的意思，或回答需要经文根据。
        reference：经节出处，如「提前5:19-20」「约15:5」「罗8:28」。一次最多 40 节；超过 12 节时不附注解。
        with_notes：是否附注解，默认附。
        """
        return await asyncio.to_thread(gt.get_scripture, reference, bool(with_notes))

    if with_targeted:
        from mcp_tools import server as tserver

        tserver.bind_deps(deps)
        for name in tserver.TOOL_NAMES:
            fn = getattr(tserver, name)
            srv.add_tool(fn, name=name, description=fn.__doc__ or "")
    return srv, gt


GENERAL_TOOL_NAMES = ("get_definition", "get_devine_argument", "search_ministry", "get_term_relations", "get_scripture")
