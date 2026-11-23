# -*- coding: utf-8 -*-
"""生命读经本地 HTML（read_life_v2）：解析、书号映射、白名单展示 HTML。

文件：life_{书号}-{篇号}.json（内容为 HTML）。不写 ES。
"""

from __future__ import annotations

import html as html_lib
import re
from dataclasses import dataclass, field
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Optional

# 合卷生命读经：bible_data 分上下卷，HTML 书号用上卷号
_COMBINED_BOOK_NO = {
    "撒母耳记": 9,
    "列王纪": 11,
    "历代志": 13,
}

_STYLE_RE = re.compile(r"text-align\s*:\s*([^;]+)", re.I)
_WEIGHT_RE = re.compile(r"font-weight\s*:\s*([^;]+)", re.I)

_LEVEL_PATTERNS: list[tuple[int, re.Pattern[str]]] = [
    (1, re.compile(r"^[壹贰叁肆伍陆柒捌玖拾百千〇零貳参]+[　\s]")),
    (2, re.compile(r"^[一二三四五六七八九十百千]+[　\s]")),
    (3, re.compile(r"^[0-9０-９]+[　\s]")),
    (3, re.compile(r"^[（(][一二三四五六七八九十百千]+[)）]")),
    (4, re.compile(r"^[a-zａ-ｚ]+[　\s]", re.I)),
]


@dataclass
class LifeSegment:
    kind: str  # title | outline | body
    text: str
    level: int = 0  # outline: 0–4；title/body 忽略


@dataclass
class LifeMessage:
    book_title: str
    message_title: str
    message_number: int
    book_no: int
    segments: list[LifeSegment] = field(default_factory=list)
    source_file: str = ""
    error: str = ""  # 非空表示失败（如没有这一篇）

    @property
    def ok(self) -> bool:
        return not self.error and bool(self.segments or self.message_title)


def canonical_life_book_title(book_title: str) -> str:
    """雅歌书生命读经 → 雅歌生命读经。"""
    t = (book_title or "").strip()
    if t.startswith("雅歌书"):
        return "雅歌" + t[len("雅歌书") :]
    return t


def life_base_name(book_title: str) -> str:
    """罗马书生命读经 → 罗马书；雅歌书… → 雅歌。"""
    t = canonical_life_book_title(book_title)
    if t.endswith("生命读经"):
        t = t[: -len("生命读经")]
    return t.strip()


def book_no_for_life_title(book_title: str) -> Optional[int]:
    """书名→书号：bible BOOK_MAP/STD2IDX；合卷特例；雅歌书按雅歌。"""
    base = life_base_name(book_title)
    if base == "雅歌书":
        base = "雅歌"
    if base in _COMBINED_BOOK_NO:
        return _COMBINED_BOOK_NO[base]
    from scripture.vendor_get_vers_v21 import BOOK_MAP, STD2IDX

    std = BOOK_MAP.get(base)
    if not std:
        # 别名表（雅歌书 等）
        try:
            from scripture.ref_enhance import _load_aliases

            for alias, target in _load_aliases()[0]:
                if alias == base:
                    std = BOOK_MAP.get(target) or BOOK_MAP.get(alias)
                    if not std and target:
                        base2 = target
                        std = BOOK_MAP.get(base2)
                    break
        except Exception:
            pass
    if not std:
        return None
    return STD2IDX.get(std)


def outline_level(text: str) -> int:
    """行首编号层级；无编号 → 0。"""
    t = (text or "").strip()
    if not t:
        return 0
    for level, rx in _LEVEL_PATTERNS:
        if rx.search(t):
            return level
    return 0


def default_life_html_dir(data_dir: Optional[Path] = None) -> Path:
    if data_dir is None:
        from config.settings import get_settings

        data_dir = get_settings().data_dir
    return Path(data_dir) / "zhi_shi_html" / "read_life_v2"


def resolve_life_html_dir(
    *,
    life_html_dir: Optional[Path] = None,
    data_dir: Optional[Path] = None,
) -> Path:
    if life_html_dir is not None:
        return Path(life_html_dir)
    try:
        from config.settings import get_settings

        s = get_settings()
        override = getattr(s, "life_html_dir", None)
        if override:
            return Path(override)
        return default_life_html_dir(Path(s.data_dir))
    except Exception:
        return default_life_html_dir(data_dir)


def life_file_path(html_dir: Path, book_no: int, message_number: int) -> Path:
    return Path(html_dir) / f"life_{int(book_no)}-{int(message_number)}.json"


class _LifeHtmlParser(HTMLParser):
    """解析 h3 / 居中加粗纲目 div / 两端对齐正文 div。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.segments: list[LifeSegment] = []
        self._tag: Optional[str] = None
        self._kind: Optional[str] = None  # title | outline | body
        self._buf: list[str] = []
        self._h3_count = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        tag = tag.lower()
        ad = {k.lower(): (v or "") for k, v in attrs}
        if tag == "h3":
            self._flush()
            self._tag = "h3"
            self._kind = "title"
            self._buf = []
            return
        if tag == "div":
            style = ad.get("style", "").lower().replace(" ", "")
            align = ""
            wm = _WEIGHT_RE.search(ad.get("style", ""))
            am = _STYLE_RE.search(ad.get("style", ""))
            if am:
                align = am.group(1).strip().lower()
            weight = (wm.group(1).strip().lower() if wm else "")
            # 容忍去空格后的 style
            if "text-align:center" in style and "font-weight:bold" in style:
                self._flush()
                self._tag = "div"
                self._kind = "outline"
                self._buf = []
            elif "text-align:justify" in style or align == "justify":
                self._flush()
                self._tag = "div"
                self._kind = "body"
                self._buf = []
            elif align == "center" and ("bold" in weight or "font-weight:bold" in style):
                self._flush()
                self._tag = "div"
                self._kind = "outline"
                self._buf = []

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in ("h3", "div") and self._tag == tag:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._kind:
            self._buf.append(data)

    def _flush(self) -> None:
        if not self._kind:
            self._tag = None
            self._buf = []
            return
        text = "".join(self._buf).strip()
        kind = self._kind
        self._tag = None
        self._kind = None
        self._buf = []
        if not text:
            return
        if kind == "title":
            self._h3_count += 1
            # 第一篇 h3 常为书名，第二为篇题；都保留，load 时再区分
            self.segments.append(LifeSegment(kind="title", text=text, level=0))
        elif kind == "outline":
            self.segments.append(
                LifeSegment(kind="outline", text=text, level=outline_level(text))
            )
        else:
            self.segments.append(LifeSegment(kind="body", text=text, level=0))


def parse_life_html(raw_html: str) -> list[LifeSegment]:
    p = _LifeHtmlParser()
    p.feed(raw_html or "")
    p.close()
    return p.segments


def escape_text(s: str) -> str:
    return html_lib.escape(s or "", quote=True)


_DUJING_LINE_RE = re.compile(r"^(读经|讀經)(\s*[:：].*)?$", re.S)
_DUJING_SPLIT_RE = re.compile(r"^(读经|讀經)\s*[:：]?\s*(.*)$", re.S)


def _is_dujing_line(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return False
    if t in {"读经", "讀經"}:
        return True
    return bool(_DUJING_LINE_RE.match(t))


def is_empty_dujing_line(text: str) -> bool:
    """仅「读经」/「读经：」/空白后缀 → 空读经行（不展示、不送模型）。"""
    raw = (text or "").strip()
    m = _DUJING_SPLIT_RE.match(raw)
    if not m:
        return False
    return not (m.group(2) or "").strip()


def drop_empty_dujing_segments(segments: list[LifeSegment]) -> list[LifeSegment]:
    return [s for s in segments if not (s.kind == "body" and is_empty_dujing_line(s.text))]


def render_display_html(segments: list[LifeSegment], *, message_title: str = "") -> str:
    """白名单标签：h3/div/span + 固定 class；全部文字转义。

    有经文的「读经：…」用 hanging-indent；空读经行不输出。
    """
    parts: list[str] = []
    title = (message_title or "").strip()
    if not title:
        for s in segments:
            if s.kind == "title":
                title = s.text
                break
    if title:
        parts.append(f'<h3 class="life-title">{escape_text(title)}</h3>')
    for s in segments:
        if s.kind == "title":
            continue
        if s.kind == "outline":
            lv = int(s.level or 0)
            parts.append(
                f'<div class="outline level{lv}">{escape_text(s.text)}</div>'
            )
        elif s.kind == "body":
            if is_empty_dujing_line(s.text):
                continue
            if _is_dujing_line(s.text):
                raw = (s.text or "").strip()
                m = _DUJING_SPLIT_RE.match(raw)
                if m and (m.group(2) or "").strip():
                    label, rest = m.group(1), m.group(2).strip()
                    parts.append(
                        f'<div class="hanging-indent">'
                        f'<span class="dujing-label">{escape_text(label)}：</span>'
                        f"{escape_text(rest)}</div>"
                    )
                else:
                    continue
            else:
                parts.append(f'<div class="body">{escape_text(s.text)}</div>')
    return "\n".join(parts)


def _life_books_index(life_books: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for row in life_books or []:
        t = canonical_life_book_title(str(row.get("book_title") or ""))
        if t:
            out[t] = row
    return out


def load_life_message(
    book_title: str,
    message_number: int,
    *,
    life_books: Optional[list[dict[str, Any]]] = None,
    html_dir: Optional[Path] = None,
    data_dir: Optional[Path] = None,
) -> LifeMessage:
    """读取并解析一篇；失败时 error 说明（如「没有这一篇」）。"""
    canon = canonical_life_book_title(book_title)
    mn = int(message_number)
    bno = book_no_for_life_title(canon)
    msg = LifeMessage(
        book_title=canon,
        message_title="",
        message_number=mn,
        book_no=int(bno or 0),
    )
    if bno is None:
        msg.error = "没有这一篇"
        return msg

    if life_books is not None:
        idx = _life_books_index(life_books)
        row = idx.get(canon)
        if row is None:
            msg.error = "没有这一篇"
            return msg
        mc = int(row.get("message_count") or 0)
        if mc > 0 and (mn < 1 or mn > mc):
            msg.error = "没有这一篇"
            return msg

    directory = resolve_life_html_dir(life_html_dir=html_dir, data_dir=data_dir)
    path = life_file_path(directory, bno, mn)
    msg.source_file = path.name
    if not path.is_file():
        msg.error = "没有这一篇"
        return msg

    raw = path.read_text(encoding="utf-8")
    segs = parse_life_html(raw)
    titles = [s for s in segs if s.kind == "title"]
    # 篇题：第二个 h3，若无则第一个
    if len(titles) >= 2:
        msg.message_title = titles[1].text
        # 书名 h3 与篇题 h3：segments 里保留篇题作 title，去掉书名行以免重复
        book_h3 = titles[0].text
        filtered: list[LifeSegment] = []
        seen_msg_title = False
        for s in segs:
            if s.kind == "title":
                if s.text == book_h3 and not seen_msg_title and s.text != msg.message_title:
                    continue
                if s.text == msg.message_title and not seen_msg_title:
                    filtered.append(LifeSegment(kind="title", text=s.text, level=0))
                    seen_msg_title = True
                    continue
                if not seen_msg_title:
                    filtered.append(s)
                    seen_msg_title = True
                continue
            filtered.append(s)
        segs = filtered
    elif titles:
        msg.message_title = titles[0].text

    msg.segments = drop_empty_dujing_segments(segs)
    if not msg.segments:
        msg.error = "没有这一篇"
    return msg


def message_to_block(msg: LifeMessage) -> dict[str, Any]:
    """定向 blocks 单块：含 html + segments（供模型/核对）。"""
    segs_live = drop_empty_dujing_segments(msg.segments)
    html = render_display_html(segs_live, message_title=msg.message_title)
    segs = [
        {"kind": s.kind, "text": s.text, "level": s.level}
        for s in segs_live
    ]
    return {
        "index": "life_html",
        "id": f"life_{msg.book_no}-{msg.message_number}",
        "order": 0,
        "book_title": msg.book_title,
        "message_title": msg.message_title,
        "message_number": msg.message_number,
        "book_no": msg.book_no,
        "html": html,
        "text": "",  # 展示走 html；纯文本见 segments
        "segments": segs,
        "source": "html",
        "source_file": msg.source_file,
    }
