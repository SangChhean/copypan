# -*- coding: utf-8 -*-
"""一般问答 MCP 路径：引文由程序落实（做法沿用 3.0 问答 v2.3 answer_v2.CitationRewriter，复制进 qa4 单独使用）。

模型写：「原文」〔P3〕  → 程序在 P3（找不到再到其他段）里找到真正的原文，换成 「原文」[n]
模型写：……。〔P3〕     → 不是引文的出处标记，挂成 [n]
n 按出处排：同一出处同一编号，编号按第一次出现的先后连续；书目（citations）由程序生成，模型不写。
找不到原文的「」：去掉「」只留文字、不标编号，并记一笔。
"""

from __future__ import annotations

import difflib
import re
from typing import Any, Callable, Optional

QUOTE_FIX_MIN = 0.75  # 引文与原文相似度低于此值就不当引文

# ---------------------------------------------------------------- 引文对齐

_NPUNCT = re.compile(r"[\s　，。、：:；;“”\"‘’'（）()《》〈〉「」『』—\-–·？?！!,.…\[\]【】]")


def _norm_map(text: str) -> tuple[str, list[int]]:
    chars, pos = [], []
    for i, ch in enumerate(text or ""):
        if not _NPUNCT.match(ch):
            chars.append(ch)
            pos.append(i)
    return "".join(chars), pos


_CLAUSE_END = "。！？；"
_CLAUSE_ANY = "。！？；，：、"


def _balance(text: str, i: int, j: int) -> int:
    seg = text[i:j]
    for o, c in (("（", "）"), ("(", ")"), ("「", "」"), ("『", "』"), ("“", "”"), ("‘", "’")):
        if seg.count(o) > seg.count(c):
            k = text[j:j + 8].find(c)
            if k >= 0:
                j = j + k + 1
                seg = text[i:j]
    return j


def _balance_start(text: str, i: int, j: int) -> int:
    """片段里有右引号、右括号而没有对应的左边（引文从引号里面开始）时，往前补上那个左引号、左括号。"""
    seg = text[i:j]
    for o, c in (("（", "）"), ("(", ")"), ("“", "”"), ("‘", "’"), ("『", "』")):
        if seg.count(c) > seg.count(o):
            k = text[max(0, i - 8):i].rfind(o)
            if k >= 0:
                i = max(0, i - 8) + k
                seg = text[i:j]
    return i


def _snap(text: str, a: int, b: int) -> tuple[int, int]:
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
    j = _balance(text, i, j)
    return _balance_start(text, i, j), j


def align_quote(quote: str, text: str) -> tuple[str, float]:
    """在原文 text 里找与 quote 最接近的一段，返回 (原文片段, 相似度)。逐字包含时相似度 1。"""
    nq, _ = _norm_map(quote)
    nt, pos = _norm_map(text)
    if len(nq) < 2 or not nt:
        return "", 0.0
    k = nt.find(nq)
    if k >= 0:
        a, b = pos[k], pos[k + len(nq) - 1] + 1
        b = _balance(text, a, b)
        a = _balance_start(text, a, b)
        return text[a:b].strip(), 1.0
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
    m = _OUTLINE_NO.match(frag or "")
    if m and len(frag) - m.end() >= 6:
        return frag[m.end():]
    return frag


# ---------------------------------------------------------------- 流式改写

_MARK_RE = re.compile(r"^[〔\[【（(]\s*[Pp]\s*(\d+)(?:\s*[、,，;；~～\-]\s*[Pp]?\s*(\d+))*\s*[〕\]】）)]$")
_MARK_OPEN = "〔[【（("
_PUNCT_BEFORE_NUM = "。！？；」"
_PENDING_ATTACH = "。！？；"


class CitationRewriter:
    """逐段喂入模型输出，吐出改写后的文字（见模块说明）。

    texts[i] / labels[i] 对应 P(i+1)；on_number(label, pid) 在一个出处第一次编号时回调。
    """

    def __init__(self, texts: list[str], labels: list[str]):
        self.texts = texts
        self.labels = labels
        self.num_of_label: dict[str, int] = {}
        self.first_pid_of_label: dict[str, int] = {}
        self.buf = ""
        self.out_last = ""
        self.pending_num = ""
        self.after_quote_punct = False
        self.need_period = False  # 模型的引文以句号结尾、落实后的原文没有：后面补一个句号
        self._quote_end = ""
        self.stopped = False
        self.stats: dict[str, Any] = {"total": 0, "exact": 0, "fixed": 0, "moved": 0, "unmatched": 0, "unmatched_examples": []}

    def _num_for(self, pid: int) -> str:
        if not (1 <= pid <= len(self.texts)):
            return ""
        lab = self.labels[pid - 1]
        if lab not in self.num_of_label:
            self.num_of_label[lab] = len(self.num_of_label) + 1
            self.first_pid_of_label[lab] = pid
        return f"[{self.num_of_label[lab]}]"

    def _resolve_quote(self, quote: str, pids: list[int]) -> str:
        self.stats["total"] += 1
        order = [p for p in pids if 1 <= p <= len(self.texts)]
        order += [i for i in range(1, len(self.texts) + 1) if i not in order]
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
        frag = _strip_outline_no(frag).rstrip("；，、：;,:")
        if frag and r >= QUOTE_FIX_MIN:
            if r >= 0.999:
                self.stats["exact"] += 1
            else:
                self.stats["fixed"] += 1
            if order and pids and pid != order[0]:
                self.stats["moved"] += 1
            q = quote.rstrip()
            self._quote_end = q[-1] if q and q[-1] in "。！？" and frag[-1:] not in "。！？" else ""
            return f"「{frag}」{self._num_for(pid)}"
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
        return quote

    def _emit(self, s: str) -> str:
        if not s:
            return ""
        if self.need_period:
            self.need_period = False
            if s[0] not in "。！？，；：、）)」』…—．.,;:!?":
                s = self._quote_end + s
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
        first = next((p for p in pids if 1 <= p <= len(self.texts)), 0)
        num = self._num_for(first) if first else ""
        if not num:
            return ""
        if self.out_last and self.out_last in _PUNCT_BEFORE_NUM:
            return self._emit(num)
        if self.out_last == "]":
            return ""
        self.pending_num = num
        return ""

    @staticmethod
    def _parse_mark(s: str) -> Optional[list[int]]:
        m = _MARK_RE.match(s)
        if not m:
            return None
        nums = [int(x) for x in re.findall(r"\d+", s)]
        # P3~5 → 3,4,5
        if re.search(r"[~～\-]", s) and len(nums) == 2 and nums[1] > nums[0] and nums[1] - nums[0] < 10:
            nums = list(range(nums[0], nums[1] + 1))
        return nums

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
        if self.need_period:
            self.need_period = False
            out += self._quote_end
        self.pending_num = ""
        return out

    def _drain(self, final: bool) -> str:
        out: list[str] = []
        while self.buf and not self.stopped:
            b = self.buf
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
                    break
                if stripped and stripped[0] in _MARK_OPEN:
                    close = -1
                    for i, c in enumerate(stripped[:20]):
                        if c in "〕]】）)":
                            close = i
                            break
                    if close < 0 and len(stripped) < 20 and not final:
                        break
                    if close >= 0:
                        parsed = self._parse_mark(stripped[:close + 1])
                        if parsed is not None:
                            pids = parsed
                            consumed = end + 1 + (len(rest) - len(stripped)) + close + 1
                if not pids and len(_norm_map(quote)[0]) < 10:
                    out.append(self._emit(b[:end + 1]))
                    self.buf = b[end + 1:]
                    continue
                self._quote_end = ""
                resolved = self._resolve_quote(quote, pids)
                out.append(self._emit(resolved))
                self.need_period = bool(self._quote_end)
                self.after_quote_punct = bool(re.search(r"([。！？])」(\[\d+\])?$", resolved))
                self.buf = b[consumed:]
                continue
            if ch == "【":
                if b.startswith("【引用书目】") or b.startswith("【出处】"):
                    self.stopped = True
                    self.buf = ""
                    break
                if len(b) < 6 and ("【引用书目】".startswith(b) or "【出处】".startswith(b)) and not final:
                    break
                close = b.find("】", 0, 14)
                if close > 0:
                    parsed = self._parse_mark(b[:close + 1])
                    if parsed is not None:
                        out.append(self._emit_mark(parsed))
                        self.buf = b[close + 1:]
                        continue
                elif len(b) < 14 and not final and re.match(r"^【\s*[Pp]?\s*\d*$", b):
                    break
                out.append(self._emit(ch))
                self.buf = b[1:]
                continue
            close = -1
            for i, c in enumerate(b[:20]):
                if c in "〕]":
                    close = i
                    break
            if close < 0:
                if len(b) < 20 and not final:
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
