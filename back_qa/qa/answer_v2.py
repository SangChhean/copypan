# -*- coding: utf-8 -*-
"""
3.0 问答 v2.3 生成加强（只用于「一般问题」这条路）：

1. 先排提纲，再写：第一次调用只出写作提纲（JSON：模板、总标题、核心要点用哪几段、各小标题及其段号），
   程序核对段号；第二次调用按提纲写。提纲失败就退回一次写成。
2. 按题型套模板：定义 / 预表 / 人物 / 经文解释 / 生活应用论证链 / 比较 / 一般问题 / 核实说法。
3. 引文由程序落实：模型写「原文」〔P3〕，程序把「」内的字换成该段里真正的原文（找不到就去掉「」），
   〔P3〕换成按出处排的编号；同一出处沿用同一编号。
4. 引用书目由程序按段落的出处信息生成，编号连续、不跳号，模型不再写书目。

流式：CitationRewriter 边收边改，一处引文收齐（」之后的〔P..〕也到了）才一起发出。
"""
from __future__ import annotations

import difflib
import json
import logging
import os
import re
from typing import Any

logger = logging.getLogger("qa")

PLAN_ON = os.environ.get("QA_V2_PLAN", "1") != "0"
PLAN_EFFORT = os.environ.get("QA_V2_PLAN_EFFORT", "medium")
PLAN_MAX_TOKENS = int(os.environ.get("QA_V2_PLAN_MAX_TOKENS", "12000"))
WRITE_EFFORT = os.environ.get("QA_V2_WRITE_EFFORT", "medium")        # 有提纲时写作的思考强度
QUOTE_FIX_MIN = float(os.environ.get("QA_V2_QUOTE_FIX_MIN", "0.75"))  # 引文与原文相似度低于此值就不当引文
MAX_SECTIONS = 6

TEMPLATES = ("定义", "预表", "人物", "经文解释", "生活应用", "比较", "核实说法", "一般问题")
_SHAPE_DEFAULT_TEMPLATE = {
    "term": "定义", "question": "一般问题", "verify": "核实说法", "compare": "比较", "practice": "生活应用",
}

# ---------------------------------------------------------------------------
# 段落编号与出处
# ---------------------------------------------------------------------------


def source_label(p: dict) -> str:
    """书目里的一条出处：source_zh 去掉「第…段/节」与外层括号；没有就用 书名，篇题。"""
    sz = (p.get("source_zh") or "").strip()
    sz = re.sub(r"，第[零一二三四五六七八九十百千\d]+[段节].*$", "", sz).strip()
    sz = sz.strip("（）()").strip()
    if sz:
        return sz
    book = (p.get("book_title") or "").strip()
    mt = (p.get("message_title") or "").strip()
    return f"{book}，{mt}" if book and mt else (book or mt or "职事信息")


def passages_block(passages: list[dict]) -> str:
    lines = []
    for i, p in enumerate(passages, 1):
        lines.append(f"[P{i}]（来源：{source_label(p)}）\n{(p.get('text') or '').strip()}")
    return "\n---\n".join(lines)


# ---------------------------------------------------------------------------
# 引文对齐
# ---------------------------------------------------------------------------

_NPUNCT = re.compile(r"[\s　，。、：:；;“”\"‘’'（）()《》〈〉「」『』—\-–·？?！!,.…\[\]【】]")


def _norm_map(text: str) -> tuple[str, list[int]]:
    """去标点空白后的文字，及每个字在原文中的位置。"""
    chars, pos = [], []
    for i, ch in enumerate(text or ""):
        if not _NPUNCT.match(ch):
            chars.append(ch)
            pos.append(i)
    return "".join(chars), pos


_CLAUSE_END = "。！？；"
_CLAUSE_ANY = "。！？；，：、"


def _balance(text: str, i: int, j: int) -> int:
    """收尾的括号/引号配平：区间里开了没关的，往后 8 字内找到就一并收进来。"""
    seg = text[i:j]
    for o, c in (("（", "）"), ("「", "」"), ("『", "』")):
        if seg.count(o) > seg.count(c):
            k = text[j:j + 8].find(c)
            if k >= 0:
                j = j + k + 1
                seg = text[i:j]
    return j


def _snap(text: str, a: int, b: int) -> tuple[int, int]:
    """把原文区间 [a,b) 往外略扩到分句边界（各不超过 8 字），不跨行。"""
    i = a
    for _ in range(8):
        if i <= 0 or text[i - 1] in _CLAUSE_ANY or text[i - 1] == "\n":
            break
        i -= 1
    else:
        i = a
    j = b
    if j < len(text) and text[j - 1] not in _CLAUSE_END:
        for k in range(j, min(len(text), j + 8)):
            if text[k] == "\n":
                break
            if text[k] in _CLAUSE_END:
                j = k + 1
                break
    return i, _balance(text, i, j)


def align_quote(quote: str, text: str) -> tuple[str, float]:
    """
    在原文 text 里找与 quote 最接近的一段，返回 (原文片段, 相似度)。逐字包含时相似度 1。
    """
    nq, _ = _norm_map(quote)
    nt, pos = _norm_map(text)
    if len(nq) < 2 or not nt:
        return "", 0.0
    k = nt.find(nq)
    if k >= 0:
        a, b = pos[k], pos[k + len(nq) - 1] + 1
        # 逐字包含：保持模型选的范围，只配平括号
        b = _balance(text, a, b)
        return text[a:b].strip(), 1.0
    # 近似：用 4 字片段投票找起点，再在起点附近比对
    g = 4 if len(nq) >= 8 else 2
    votes: dict[int, int] = {}
    for qi in range(0, len(nq) - g + 1):
        gram = nq[qi:qi + g]
        start = 0
        while True:
            t = nt.find(gram, start)
            if t < 0:
                break
            s0 = t - qi
            votes[s0] = votes.get(s0, 0) + 1
            start = t + 1
    if not votes:
        return "", 0.0
    best = ("", 0.0, 0, 0)
    L = len(nq)
    for s0, _v in sorted(votes.items(), key=lambda kv: -kv[1])[:4]:
        for dl in (0, -L // 10, L // 10, -L // 5, L // 5):
            a0 = max(0, s0)
            b0 = min(len(nt), s0 + L + dl)
            if b0 - a0 < max(2, L // 2):
                continue
            r = difflib.SequenceMatcher(None, nq, nt[a0:b0], autojunk=False).ratio()
            if r > best[1]:
                best = (nt[a0:b0], r, a0, b0)
    if best[1] <= 0:
        return "", 0.0
    a, b = pos[best[2]], pos[best[3] - 1] + 1
    a, b = _snap(text, a, b)
    return text[a:b].strip(), best[1]


_OUTLINE_NO = re.compile(
    r"^(?:[壹贰叁肆伍陆柒捌玖拾]+|[一二三四五六七八九十]{1,3}|\d{1,3}|[a-zA-Z])[　 、．.]\s*|^[（(][一二三四五六七八九十\d]{1,3}[)）][　 、．.]?\s*"
)


def _strip_outline_no(frag: str) -> str:
    """引文开头若是纲目编号（壹　/ 一　/ 1　/ a　/（一））就去掉；去掉后太短则保留原样。"""
    m = _OUTLINE_NO.match(frag or "")
    if m and len(frag) - m.end() >= 6:
        return frag[m.end():]
    return frag


# ---------------------------------------------------------------------------
# 流式改写：引文落实、编号、书目
# ---------------------------------------------------------------------------

_MARK_RE = re.compile(r"^[〔\[【（(]\s*[Pp]\s*(\d+)(?:\s*[、,，;；]\s*[Pp]?\s*(\d+))*\s*[〕\]】）)]$")
_MARK_OPEN = "〔[【（("
_PUNCT_BEFORE_NUM = "。！？；」"
_PENDING_ATTACH = "。！？；"


class CitationRewriter:
    """
    逐段喂入模型输出，吐出改写后的文字：
      「…」〔P3〕 → 「原文」3   （原文取自 P3；找不到就在别段找；都找不到去掉「」只留文字）
      …。〔P3〕   → …。3        （非引文的出处标记，挂在句末标点后）
      【引用书目】及以后 → 丢掉（finish() 时由程序补上书目）
    """

    def __init__(self, passages: list[dict]):
        self.passages = passages
        self.texts = [(p.get("text") or "") for p in passages]
        self.labels = [source_label(p) for p in passages]
        self.num_of_label: dict[str, int] = {}
        self.buf = ""          # 尚未决定怎么发的文字
        self.out_last = ""     # 已发出的最后一个字
        self.pending_num = ""  # 等句末标点再挂的编号
        self.after_quote_punct = False  # 刚发出的引文以句末标点结尾（后面模型再写的句号要去掉）
        self.stopped = False
        self.stats = {"total": 0, "exact": 0, "fixed": 0, "moved": 0, "unmatched": 0, "unmatched_examples": []}

    # ---- 编号 ----
    def _num_for(self, pid: int) -> str:
        if not (1 <= pid <= len(self.passages)):
            return ""
        lab = self.labels[pid - 1]
        if lab not in self.num_of_label:
            self.num_of_label[lab] = len(self.num_of_label) + 1
        return str(self.num_of_label[lab])

    def bibliography(self) -> list[str]:
        return [f"{n} {lab}" for lab, n in sorted(self.num_of_label.items(), key=lambda kv: kv[1])]

    # ---- 引文 ----
    def _resolve_quote(self, quote: str, pids: list[int]) -> str:
        self.stats["total"] += 1
        order = [p for p in pids if 1 <= p <= len(self.passages)]
        order += [i for i in range(1, len(self.passages) + 1) if i not in order]
        best = ("", 0.0, 0)
        for pid in order:
            frag, r = align_quote(quote, self.texts[pid - 1])
            if r > best[1]:
                best = (frag, r, pid)
            if r >= 0.999:
                break
        frag, r, pid = best
        if frag.startswith("「") and frag.endswith("」") and frag.count("「") == 1:
            frag = frag[1:-1]
        frag = _strip_outline_no(frag)
        if frag and r >= QUOTE_FIX_MIN:
            if r >= 0.999:
                self.stats["exact"] += 1
            else:
                self.stats["fixed"] += 1
            if order and pid != order[0] and pids:
                self.stats["moved"] += 1
            return f"「{frag}」{self._num_for(pid)}"
        # 试着按省略号拆开
        parts = [x for x in re.split(r"……|…|\.\.\.", quote) if len(_norm_map(x)[0]) >= 4]
        if len(parts) >= 2:
            pieces, last_pid = [], 0
            for part in parts:
                b2 = ("", 0.0, 0)
                for pid2 in order:
                    f2, r2 = align_quote(part, self.texts[pid2 - 1])
                    if r2 > b2[1]:
                        b2 = (f2, r2, pid2)
                if not b2[0] or b2[1] < QUOTE_FIX_MIN:
                    pieces = []
                    break
                pieces.append(f"「{b2[0]}」")
                last_pid = b2[2]
            if pieces:
                self.stats["fixed"] += 1
                return "……".join(pieces) + self._num_for(last_pid)
        self.stats["unmatched"] += 1
        if len(self.stats["unmatched_examples"]) < 10:
            self.stats["unmatched_examples"].append(quote[:60])
        return quote  # 去掉「」，只留文字，不标编号

    # ---- 输出 ----
    def _emit(self, s: str) -> str:
        if not s:
            return ""
        if self.after_quote_punct:
            self.after_quote_punct = False
            if s[0] in "。．":
                s = s[1:]
                if not s:
                    return ""
        if self.pending_num:
            out = []
            for ch in s:
                out.append(ch)
                if self.pending_num and ch in _PENDING_ATTACH:
                    out.append(self.pending_num)
                    self.pending_num = ""
                elif self.pending_num and ch == "\n":
                    self.pending_num = ""
            s = "".join(out)
        self.out_last = s[-1]
        return s

    def _emit_mark(self, pids: list[int]) -> str:
        first = next((p for p in pids if 1 <= p <= len(self.passages)), 0)
        num = self._num_for(first) if first else ""
        if not num:
            return ""
        if self.out_last and self.out_last in _PUNCT_BEFORE_NUM:
            return self._emit(num)
        if self.out_last and self.out_last.isdigit():
            return ""  # 已经挂了编号
        self.pending_num = num
        return ""

    @staticmethod
    def _parse_mark(s: str) -> list[int] | None:
        m = _MARK_RE.match(s)
        if not m:
            return None
        return [int(x) for x in re.findall(r"\d+", s)]

    def feed(self, text: str) -> str:
        if self.stopped or not text:
            return ""
        self.buf += text
        return self._drain(final=False)

    def finish(self) -> str:
        out = "" if self.stopped else self._drain(final=True)
        if self.buf:
            out += self._emit(self.buf)
            self.buf = ""
        self.pending_num = ""
        return out

    def _drain(self, final: bool) -> str:
        out: list[str] = []
        while self.buf and not self.stopped:
            b = self.buf
            # 找下一个特殊位置
            idx = len(b)
            for ch in "「〔[【":
                k = b.find(ch)
                if 0 <= k < idx:
                    idx = k
            if idx > 0:
                out.append(self._emit(b[:idx]))
                self.buf = b[idx:]
                continue
            ch = b[0]
            if ch == "「":
                # 找配对的 」（允许原文里嵌套「」）
                depth, end = 0, -1
                for i, c in enumerate(b):
                    if c == "「":
                        depth += 1
                    elif c == "」":
                        depth -= 1
                        if depth == 0:
                            end = i
                            break
                if end < 0:
                    if len(b) > 2500 or final:
                        out.append(self._emit(b))
                        self.buf = ""
                    break
                quote = b[1:end]
                rest = b[end + 1:]
                stripped = rest.lstrip(" 　")
                pids: list[int] = []
                consumed = end + 1
                if not stripped and not final:
                    break  # 等后面看有没有〔P..〕
                if stripped and stripped[0] in _MARK_OPEN:
                    close = -1
                    for i, c in enumerate(stripped[:16]):
                        if c in "〕]】）)":
                            close = i
                            break
                    if close < 0 and len(stripped) < 16 and not final:
                        break
                    if close >= 0:
                        parsed = self._parse_mark(stripped[:close + 1])
                        if parsed is not None:
                            pids = parsed
                            consumed = end + 1 + (len(rest) - len(stripped)) + close + 1
                if not pids and len(_norm_map(quote)[0]) < 10:
                    # 没标出处又很短的「」（多半是词语强调或篇题），原样发出
                    out.append(self._emit(b[:end + 1]))
                    self.buf = b[end + 1:]
                    continue
                resolved = self._resolve_quote(quote, pids)
                out.append(self._emit(resolved))
                m_end = re.search(r"([。！？])」\d*$", resolved)
                self.after_quote_punct = bool(m_end)
                self.buf = b[consumed:]
                continue
            if ch == "【":
                if b.startswith("【引用书目】"):
                    self.stopped = True
                    self.buf = ""
                    break
                if len(b) < 6 and "【引用书目】".startswith(b) and not final:
                    break
                # 可能是【P3】
                close = b.find("】", 0, 12)
                if close > 0:
                    parsed = self._parse_mark(b[:close + 1])
                    if parsed is not None:
                        out.append(self._emit_mark(parsed))
                        self.buf = b[close + 1:]
                        continue
                elif len(b) < 12 and not final and re.match(r"^【\s*[Pp]?\s*\d*$", b):
                    break
                out.append(self._emit(ch))
                self.buf = b[1:]
                continue
            # 〔 或 [
            closers = "〕]"
            close = -1
            for i, c in enumerate(b[:16]):
                if c in closers:
                    close = i
                    break
            if close < 0:
                if len(b) < 16 and not final:
                    break
                out.append(self._emit(ch))
                self.buf = b[1:]
                continue
            parsed = self._parse_mark(b[:close + 1])
            if parsed is not None:
                out.append(self._emit_mark(parsed))
                self.buf = b[close + 1:]
            else:
                out.append(self._emit(ch))
                self.buf = b[1:]
        return "".join(out)


def rewrite_full(raw: str, passages: list[dict]) -> tuple[str, list[str], dict]:
    """非流式：一次改写整篇。返回 (含【引用书目】的完整答案, 书目列表, 引文统计)。"""
    rw = CitationRewriter(passages)
    body = rw.feed(raw) + rw.finish()
    bib = rw.bibliography()
    full = body.rstrip()
    if bib:
        full += "\n\n【引用书目】\n" + "\n".join(bib)
    return full, bib, rw.stats


# ---------------------------------------------------------------------------
# 提纲
# ---------------------------------------------------------------------------


def _parse_plan(raw: str, n_passages: int) -> dict | None:
    from back_qa.qa.qa_service import _safe_parse_json

    data = _safe_parse_json(raw or "")
    if not isinstance(data, dict):
        return None

    def _pids(v) -> list[int]:
        out: list[int] = []
        for x in v if isinstance(v, list) else []:
            m = re.search(r"\d+", str(x))
            if m:
                n = int(m.group())
                if 1 <= n <= n_passages and n not in out:
                    out.append(n)
        return out

    sections = []
    for sec in data.get("sections") or []:
        if not isinstance(sec, dict):
            continue
        heading = str(sec.get("heading") or "").strip()
        pids = _pids(sec.get("pids"))
        if heading and pids:
            sections.append({"heading": heading[:40], "role": str(sec.get("role") or "").strip()[:120], "pids": pids})
    if not sections:
        return None
    core = data.get("core") if isinstance(data.get("core"), dict) else {}
    tpl = str(data.get("template") or "").strip()
    return {
        "template": tpl if tpl in TEMPLATES else "一般问题",
        "title": str(data.get("title") or "").strip()[:60],
        "core_claim": str(core.get("claim") or "").strip()[:200],
        "core_pids": _pids(core.get("pids")),
        "sections": sections[:MAX_SECTIONS],
        "unused": _pids(data.get("unused")),
    }


def render_plan(plan: dict) -> str:
    lines = [f"模板：{plan['template']}"]
    if plan.get("title"):
        lines.append(f"总标题：{plan['title']}")
    core_p = "、".join(f"P{x}" for x in plan.get("core_pids") or [])
    lines.append(f"【核心要点】要表达的结论：{plan.get('core_claim') or '（见各节）'}；引用：{core_p or '从各节中选最能概括的原句'}")
    for i, sec in enumerate(plan["sections"], 1):
        ps = "、".join(f"P{x}" for x in sec["pids"])
        role = f"（{sec['role']}）" if sec.get("role") else ""
        lines.append(f"第{i}节 **{sec['heading']}**{role}：用 {ps}")
    if plan.get("unused"):
        lines.append("不用的段：" + "、".join(f"P{x}" for x in plan["unused"]))
    return "\n".join(lines)


def _effort_kwargs(model: str, effort: str) -> dict | None:
    from back_qa.qa.qa_service import _is_new_gen_model

    if not _is_new_gen_model(model) or "haiku" in model:
        return None
    if effort in ("", "none", "off"):
        return {}
    return {"extra_body": {"thinking": {"type": "adaptive"}, "output_config": {"effort": effort}}}


async def make_plan(question: str, intent: str, shape: str, coverage_note: str,
                    passages: list[dict], history_context: str = "") -> tuple[dict | None, float, str]:
    """第一次调用：排提纲。返回 (提纲或 None, 费用, 原始输出)。"""
    from back_qa.qa.prompts import STEP4_V2_PLAN, STEP4_V2_TEMPLATES as T
    from back_qa.qa.qa_service import STEP4_MODEL, _call_llm, _calc_cost, _model_extra_kwargs

    prompt = STEP4_V2_PLAN.format(
        history_context=history_context or "",
        question=question,
        intent=intent or question,
        shape_template=_SHAPE_DEFAULT_TEMPLATE.get(shape or "", "一般问题"),
        coverage_note=coverage_note or "",
        passages=passages_block(passages),
        tpl_term=T["定义"], tpl_type=T["预表"], tpl_person=T["人物"], tpl_verse=T["经文解释"],
        tpl_practice=T["生活应用"], tpl_compare=T["比较"], tpl_verify=T["核实说法"], tpl_general=T["一般问题"],
    )
    kw = _effort_kwargs(STEP4_MODEL, PLAN_EFFORT)
    if kw is None:
        kw = _model_extra_kwargs(STEP4_MODEL, 0)
    try:
        raw, usage = await _call_llm(
            prompt, STEP4_MODEL, max_tokens=PLAN_MAX_TOKENS, extra_kwargs=kw,
            system="你是一位熟悉倪柝声、李常受职事著作的编辑，负责为回答排写作提纲。只输出 JSON。",
        )
    except Exception as e:
        logger.warning("[QA-v2] 排提纲失败，退回一次写成: %s", e)
        return None, 0.0, ""
    cost = _calc_cost(STEP4_MODEL, usage)
    plan = _parse_plan(raw, len(passages))
    if plan is None:
        logger.warning("[QA-v2] 提纲解析失败，退回一次写成，raw=%s", (raw or "")[:300])
    else:
        logger.info("[QA-v2] 提纲 模板=%s 节数=%d 用段=%s", plan["template"], len(plan["sections"]),
                    sorted({p for s in plan["sections"] for p in s["pids"]}))
    return plan, cost, raw


def build_write_prompt(question: str, intent: str, coverage_note: str, passages: list[dict], plan: dict | None,
                       greek_context: str = "", verse_context: str = "", graph_context: str = "",
                       firewall_instruction: str = "", history_context: str = "", shape: str = "") -> str:
    from back_qa.qa.prompts import STEP4_V2_WRITE, STEP4_V2_NO_PLAN, STEP4_V2_TEMPLATES

    if plan:
        tpl = plan["template"]
        plan_block = ("## 写作提纲（已排好，照着写）\n" + render_plan(plan)
                      + f"\n\n（「{tpl}」的骨架：{STEP4_V2_TEMPLATES.get(tpl, '')}）")
    else:
        tpl = _SHAPE_DEFAULT_TEMPLATE.get(shape or "", "一般问题")
        plan_block = STEP4_V2_NO_PLAN.format(template_name=tpl, template_guide=STEP4_V2_TEMPLATES.get(tpl, ""))
    return STEP4_V2_WRITE.format(
        history_context=history_context or "",
        question=question,
        intent=intent or question,
        coverage_note=coverage_note or "",
        passages=passages_block(passages),
        greek_context=greek_context or "",
        verse_context=verse_context or "",
        graph_context=graph_context or "",
        firewall_instruction=firewall_instruction or "",
        plan_block=plan_block,
        template_name=tpl,
    )


def write_kwargs(has_plan: bool) -> dict:
    """写作调用的模型参数：有提纲时思考强度降到 WRITE_EFFORT；无提纲时沿用 Step4 设定。"""
    from back_qa.qa.qa_service import STEP4_MODEL, _step4_extra_kwargs

    if not has_plan:
        return _step4_extra_kwargs()
    kw = _effort_kwargs(STEP4_MODEL, WRITE_EFFORT)
    return kw if kw is not None else _step4_extra_kwargs()


def plan_summary(plan: dict | None) -> Any:
    if not plan:
        return None
    return json.loads(json.dumps(plan, ensure_ascii=False))
