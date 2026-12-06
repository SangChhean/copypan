# -*- coding: utf-8 -*-
"""进展 title → 倪/李文集书名候选（只匹配书名）。

用法（仓库根或任意 cwd）：
  python qa4/scripts/build_advance_books.py init
  python qa4/scripts/build_advance_books.py init --force
  python qa4/scripts/build_advance_books.py run

- init：83 个不重复 title → keywords_by_title.csv + name_to_title.csv
- run：读 keywords_by_title.csv + collection_catalog.jsonl（仅 cwwn/cwwl）
  → candidates/<序号. 题目.docx>（拼音序）+ candidates_txt/ 同名 txt + summary.csv

依赖（仅本工具）：qa4/scripts/requirements-tools.txt（python-docx、pypinyin）。
不读生命读经/节期纲目；不写 advance/ 与 collection/；不动旧 keywords.csv。
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

_AND_SPLIT_RE = re.compile(r"[+＋]")
# 排除词抹掉后的占位，避免前后字相连造成假命中
EXCLUDE_PLACEHOLDER = "｜"

_TOOLS = Path(__file__).resolve().parent
_QA4 = _TOOLS.parent
_BACKEND = _QA4 / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from collection.catalog import GROUP_LABELS  # noqa: E402
from collection.title_strip import strip_fixed_title_words  # noqa: E402

ALLOWED_KINDS = frozenset({"cwwn", "cwwl"})
STAGE_GROUPS = (1, 2, 3, 4, 5, 6)

ADVANCE_ENTRIES = _QA4 / "data" / "advance" / "advance_entries.json"
COLLECTION_CATALOG = _QA4 / "data" / "collection" / "collection_catalog.jsonl"
OUT_DIR = _QA4 / "data" / "advance_books"
KEYWORDS_BY_TITLE_CSV = OUT_DIR / "keywords_by_title.csv"
NAME_TO_TITLE_CSV = OUT_DIR / "name_to_title.csv"
CANDIDATES_DIR = OUT_DIR / "candidates"
CANDIDATES_TXT_DIR = OUT_DIR / "candidates_txt"
SUMMARY_CSV = OUT_DIR / "summary.csv"

FONT_KAI = "方正楷体简体"
FONT_SONG = "方正书宋简体"
STAGE_CN_NUM = ("壹", "贰", "叁", "肆", "伍", "陆")
NOTE_FONT_COLOR = "7F7F7F"
NOTE_LEFT_TWIPS = 1418
NOTE_SIZE_PT = 10.5

# 篇题含任一词即视为说明类（从该书第一篇起连续取，遇非说明类即停）
NOTE_TITLE_MARKERS = (
    "出版说明",
    "出版者",
    "编者",
    "序言",
    "介言",
    "说明",
    "前言",
    "引言",
    "导言",
    "序",
)

READING_DATA_DIR = _QA4 / "data"

KEYWORDS_FIELDS = ("title", "对应name", "关键词", "同义词", "排除词")
NAME_TO_TITLE_FIELDS = ("name", "title", "title数")


def join_dunhao(parts: Iterable[str]) -> str:
    out: list[str] = []
    for p in parts:
        s = str(p or "").strip()
        if s and s not in out:
            out.append(s)
    return "、".join(out)


def split_dunhao(raw: str) -> list[str]:
    """按顿号「、」拆词；去空白、去空段、保序去重。"""
    parts: list[str] = []
    for p in str(raw or "").split("、"):
        s = p.strip()
        if s and s not in parts:
            parts.append(s)
    return parts


def names_for_entry(title: str, aliases: list[str]) -> list[str]:
    """一条资料的 name 列表：aliases 除 title 外的项；若无则 title 本身。"""
    extras = [a for a in aliases if a != title]
    return extras if extras else ([title] if title else [])


def build_title_rows(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按文件出现顺序得到 83 个不重复 title 行。"""
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for e in entries:
        title = str(e.get("title") or "").strip()
        if not title or title in seen:
            continue
        seen.add(title)
        aliases = [str(a).strip() for a in (e.get("aliases") or []) if str(a).strip()]
        names = names_for_entry(title, aliases)
        name_alias: list[str] = []
        for x in list(names) + aliases:
            if x and x not in name_alias:
                name_alias.append(x)
        keywords = join_dunhao([title] + names)
        rows.append(
            {
                "title": title,
                "对应name": join_dunhao(name_alias),
                "关键词": keywords,
                "同义词": "",
                "排除词": "",
                "_names": names,
            }
        )
    return rows


def build_name_to_title(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """87 个 name → title 列表（文件顺序）。"""
    name_to_titles: dict[str, list[str]] = {}
    order: list[str] = []
    for e in entries:
        title = str(e.get("title") or "").strip()
        if not title:
            continue
        aliases = [str(a).strip() for a in (e.get("aliases") or []) if str(a).strip()]
        for name in names_for_entry(title, aliases):
            if name not in name_to_titles:
                name_to_titles[name] = []
                order.append(name)
            if title not in name_to_titles[name]:
                name_to_titles[name].append(title)
    rows = []
    for name in order:
        titles = name_to_titles[name]
        rows.append(
            {
                "name": name,
                "title": join_dunhao(titles),
                "title数": len(titles),
            }
        )
    return rows


def cmd_init(
    *,
    entries_path: Path = ADVANCE_ENTRIES,
    keywords_path: Path = KEYWORDS_BY_TITLE_CSV,
    name_map_path: Path = NAME_TO_TITLE_CSV,
    force: bool = False,
) -> int:
    if not entries_path.is_file():
        print(f"找不到 {entries_path}", file=sys.stderr)
        return 2
    if keywords_path.is_file() and not force:
        print(
            f"已存在 {keywords_path}，拒绝覆盖。若确认重生成请加 --force。",
            file=sys.stderr,
        )
        return 2
    entries = json.loads(entries_path.read_text(encoding="utf-8"))
    if not isinstance(entries, list):
        print("advance_entries.json 顶层不是数组", file=sys.stderr)
        return 2

    title_rows = build_title_rows(entries)
    name_rows = build_name_to_title(entries)
    keywords_path.parent.mkdir(parents=True, exist_ok=True)

    with keywords_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(KEYWORDS_FIELDS))
        w.writeheader()
        for r in title_rows:
            w.writerow({k: r[k] for k in KEYWORDS_FIELDS})

    with name_map_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(NAME_TO_TITLE_FIELDS))
        w.writeheader()
        w.writerows(name_rows)

    print(f"wrote {keywords_path} n={len(title_rows)}")
    print(f"wrote {name_map_path} n={len(name_rows)}")
    return 0


def load_keywords_by_title(path: Path = KEYWORDS_BY_TITLE_CSV) -> list[dict[str, Any]]:
    if not path.is_file():
        raise FileNotFoundError(f"缺少关键词表：{path}（先跑 init）")
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            title = (row.get("title") or "").strip()
            if not title:
                continue
            kw_terms = split_dunhao(row.get("关键词") or "")
            syn_terms = split_dunhao(row.get("同义词") or "")
            # 旧表无「排除词」列 → DictReader 得 None，按空处理
            excl_terms = split_dunhao(row.get("排除词") or "")
            if not kw_terms:
                kw_terms = [title]
            rows.append(
                {
                    "title": title,
                    "对应name": (row.get("对应name") or "").strip(),
                    "关键词": kw_terms,
                    "同义词": syn_terms,
                    "排除词": excl_terms,
                    "关键词_raw": (row.get("关键词") or "").strip(),
                    "同义词_raw": (row.get("同义词") or "").strip(),
                    "排除词_raw": (row.get("排除词") or "").strip(),
                }
            )
    return rows


def load_ni_li_rows(catalog_path: Path = COLLECTION_CATALOG) -> list[dict[str, Any]]:
    if not catalog_path.is_file():
        raise FileNotFoundError(f"找不到汇集篇目表：{catalog_path}")
    rows: list[dict[str, Any]] = []
    with catalog_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            if str(r.get("kind") or "") not in ALLOWED_KINDS:
                continue
            g = int(r.get("group") or 0)
            if g not in STAGE_GROUPS:
                continue
            rows.append(r)
    rows.sort(key=lambda r: (str(r.get("sort") or ""), str(r.get("id") or "")))
    return rows


def split_and_words(group: str) -> list[str]:
    """组内按 + / ＋ 拆成「且」词；去两端空白，空词忽略。"""
    words: list[str] = []
    for p in _AND_SPLIT_RE.split(str(group or "")):
        s = p.strip()
        if s and s not in words:
            words.append(s)
    return words


def group_matches_stripped(stripped: str, group: str) -> bool:
    """一组是否命中：无加号则单词语字面包含；有加号则组内词须全部出现（不要求顺序）。"""
    words = split_and_words(group)
    if not words:
        return False
    return all(w in stripped for w in words)


def erase_exclude_words(stripped: str, exclude_words: Iterable[str]) -> tuple[str, list[str]]:
    """在已剥固定词的书名上抹掉排除词（长的先抹），用 ｜ 替换。

    返回 (抹后文本, 实际被抹掉过的排除词保序列表)。
    """
    text = str(stripped or "")
    # 长的先抹，避免短词先吃掉长词的一部分
    ordered = sorted(
        (str(w).strip() for w in exclude_words if str(w).strip()),
        key=lambda w: (-len(w), w),
    )
    erased: list[str] = []
    for w in ordered:
        if w in text:
            text = text.replace(w, EXCLUDE_PLACEHOLDER)
            if w not in erased:
                erased.append(w)
    return text, erased


def match_groups_on_text(text: str, groups: Iterable[str]) -> list[str]:
    """在给定文本上匹配顿号组；返回命中的组原文。"""
    hits: list[str] = []
    for group in groups:
        g = str(group or "").strip()
        if not g:
            continue
        if group_matches_stripped(text, g) and g not in hits:
            hits.append(g)
    return hits


def match_terms_in_book_title(
    book_title: str,
    groups: Iterable[str],
    *,
    exclude_words: Optional[Iterable[str]] = None,
) -> list[str]:
    """顿号组为「或」；组内 +/＋ 为「且」。

    剥除固定词 →（可选）抹排除词 → 匹配。
    返回命中的组原文（保序去重），如「基督+那灵」。
    """
    stripped = strip_fixed_title_words(book_title)
    text, _ = erase_exclude_words(stripped, exclude_words or [])
    return match_groups_on_text(text, groups)


def display_keyword_synonym(kw_raw: str, syn_raw: str) -> str:
    """关键词与同义词原样，两列之间用顿号连接。"""
    parts: list[str] = []
    k = str(kw_raw or "").strip()
    s = str(syn_raw or "").strip()
    if k:
        parts.append(k)
    if s:
        parts.append(s)
    return "、".join(parts)


@dataclass
class BookNote:
    """一书开头连续说明类篇中的一篇。"""

    message_title: str
    paragraphs: list[str] = field(default_factory=list)

    @property
    def char_count(self) -> int:
        return sum(len(p) for p in self.paragraphs)

    @property
    def txt_body(self) -> str:
        """段落之间用空格连接。"""
        return " ".join(self.paragraphs)


@dataclass
class BookHit:
    book_title: str
    kind: str
    group: int
    match_terms: list[str]
    messages: list[dict[str, str]] = field(default_factory=list)
    notes: list[BookNote] = field(default_factory=list)

    @property
    def has_notes(self) -> bool:
        return bool(self.notes)

    @property
    def notes_char_count(self) -> int:
        return sum(n.char_count for n in self.notes)


@dataclass
class BlockedBook:
    """不抹排除词会命中、抹了就不命中。"""

    book_title: str
    erased_words: list[str]


def is_note_message_title(title: str) -> bool:
    t = str(title or "")
    return any(w in t for w in NOTE_TITLE_MARKERS)


def leading_note_rows(msgs_raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按篇顺序，从第一篇起连续取说明类；遇第一篇非说明类即停。"""
    out: list[dict[str, Any]] = []
    for m in msgs_raw:
        if is_note_message_title(str(m.get("message_title") or "")):
            out.append(m)
        else:
            break
    return out


def resolve_reading_json_path(
    rel_path: str, *, data_dir: Path = READING_DATA_DIR
) -> Path:
    """catalog.path（如 reading_json/cwwn/….json）→ qa4/data 下绝对路径。"""
    return Path(data_dir) / str(rel_path or "")


def load_note_paragraphs(json_path: Path) -> list[str]:
    """按块顺序取 type=text 的中文原文；跳过 title / heading / b_read 等。"""
    path = Path(json_path)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(data, dict):
        return []
    paras: list[str] = []
    for b in data.get("blocks") or []:
        if not isinstance(b, dict):
            continue
        if b.get("type") != "text":
            continue
        zh = b.get("zh")
        if zh is None:
            continue
        s = str(zh)
        if not s.strip():
            continue
        paras.append(s)
    return paras


def build_book_notes(
    msgs_raw: list[dict[str, Any]],
    *,
    data_dir: Path = READING_DATA_DIR,
) -> list[BookNote]:
    notes: list[BookNote] = []
    for m in leading_note_rows(msgs_raw):
        rel = str(m.get("path") or "")
        paras = load_note_paragraphs(resolve_reading_json_path(rel, data_dir=data_dir))
        notes.append(
            BookNote(
                message_title=str(m.get("message_title") or ""),
                paragraphs=paras,
            )
        )
    return notes


@dataclass
class TitleResult:
    seq: int
    title: str
    names_raw: str
    keyword_raw: str
    synonym_raw: str
    exclude_raw: str = ""
    books: list[BookHit] = field(default_factory=list)
    blocked: list[BlockedBook] = field(default_factory=list)

    @property
    def n_books(self) -> int:
        return len(self.books)

    @property
    def n_msgs(self) -> int:
        return sum(len(b.messages) for b in self.books)

    @property
    def n_blocked(self) -> int:
        return len(self.blocked)

    @property
    def terms_display(self) -> str:
        return display_keyword_synonym(self.keyword_raw, self.synonym_raw)


_RULE_DOUBLE = "═" * 40
_RULE_SINGLE = "─" * 40


def _or_none(s: str) -> str:
    t = str(s or "").strip()
    return t if t else "（无）"


def query_title(
    title_row: dict[str, Any],
    catalog_rows: list[dict[str, Any]],
    *,
    seq: int,
    data_dir: Path = READING_DATA_DIR,
) -> TitleResult:
    groups = list(title_row["关键词"]) + list(title_row["同义词"])
    exclude_words = list(title_row.get("排除词") or [])
    kw_raw = title_row.get("关键词_raw")
    syn_raw = title_row.get("同义词_raw")
    excl_raw = title_row.get("排除词_raw")
    if kw_raw is None:
        kw_raw = "、".join(title_row.get("关键词") or [])
    if syn_raw is None:
        syn_raw = "、".join(title_row.get("同义词") or [])
    if excl_raw is None:
        excl_raw = "、".join(exclude_words)

    by_book: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    book_order: list[tuple[str, str]] = []
    for r in catalog_rows:
        key = (str(r.get("kind") or ""), str(r.get("book_title") or ""))
        if key not in by_book:
            book_order.append(key)
        by_book[key].append(r)

    hits: list[BookHit] = []
    blocked: list[BlockedBook] = []
    for key in book_order:
        kind, bt = key
        stripped = strip_fixed_title_words(bt)
        before = match_groups_on_text(stripped, groups)
        erased_text, erased = erase_exclude_words(stripped, exclude_words)
        after = match_groups_on_text(erased_text, groups)
        if after:
            msgs_raw = by_book[key]
            group = int(msgs_raw[0].get("group") or 0)
            messages = [
                {
                    "id": str(m.get("id") or ""),
                    "message_title": str(m.get("message_title") or ""),
                }
                for m in msgs_raw
            ]
            hits.append(
                BookHit(
                    book_title=bt,
                    kind=kind,
                    group=group,
                    match_terms=after,
                    messages=messages,
                    notes=build_book_notes(msgs_raw, data_dir=data_dir),
                )
            )
        elif before:
            blocked.append(BlockedBook(book_title=bt, erased_words=list(erased)))

    hits.sort(key=lambda b: (b.group, book_order.index((b.kind, b.book_title))))
    order_bt = {bt: i for i, (_, bt) in enumerate(book_order)}
    blocked.sort(key=lambda b: order_bt.get(b.book_title, 10**9))

    return TitleResult(
        seq=seq,
        title=title_row["title"],
        names_raw=title_row.get("对应name") or "",
        keyword_raw=str(kw_raw or ""),
        synonym_raw=str(syn_raw or ""),
        exclude_raw=str(excl_raw or ""),
        books=hits,
        blocked=blocked,
    )


def format_candidate_text(result: TitleResult) -> str:
    """新版 candidates 正文（不含 BOM；写入时用 utf-8-sig）。"""
    lines: list[str] = []
    lines.append(_RULE_DOUBLE)
    lines.append(f"题目：{result.title}")
    lines.append(f"对应资料：{_or_none(result.names_raw)}")
    lines.append(f"关键词：{_or_none(result.keyword_raw)}")
    lines.append(f"同义词：{_or_none(result.synonym_raw)}")
    lines.append(f"排除词：{_or_none(result.exclude_raw)}")
    if result.n_books == 0:
        lines.append("没有命中")
    else:
        lines.append(f"命中 {result.n_books} 本书，{result.n_msgs} 篇")
    lines.append(_RULE_DOUBLE)
    lines.append("")  # 头后空行

    if result.n_books > 0:
        by_g: dict[int, list[BookHit]] = defaultdict(list)
        for b in result.books:
            by_g[b.group].append(b)

        stage_blocks: list[list[str]] = []
        for g in STAGE_GROUPS:
            books = by_g.get(g) or []
            if not books:
                continue
            label = GROUP_LABELS.get(g, f"组{g}")
            n_books = len(books)
            n_msgs = sum(len(b.messages) for b in books)
            block: list[str] = []
            block.append(f"【{label}】（{n_books} 本，{n_msgs} 篇）")
            block.append(_RULE_SINGLE)
            block.append("")  # 阶段头后空行，保证首本 ■ 前有空行
            for b in books:
                terms = "、".join(b.match_terms)
                block.append(f"■ {b.book_title}（{len(b.messages)}篇）｜{terms}")
                for note in b.notes:
                    block.append(f"    〔说明〕{note.message_title}：{note.txt_body}")
                for m in b.messages:
                    block.append(f"    · {m['message_title']}")
                block.append("")  # 每本书之后空一行
            stage_blocks.append(block)

        body: list[str] = []
        for i, block in enumerate(stage_blocks):
            if i > 0:
                body.append("")
            body.extend(block)
        lines.extend(body)

    # 审计段（零命中也要有）
    if lines and lines[-1] != "":
        lines.append("")
    lines.append("【被排除词挡掉的书】")
    if not result.blocked:
        lines.append("（无）")
    else:
        for b in result.blocked:
            erased = "、".join(b.erased_words) if b.erased_words else "（无）"
            lines.append(f"■ {b.book_title}｜{erased}")
    lines.append("")
    return "\n".join(lines)


def safe_filename(title: str) -> str:
    bad = '<>:"/\\|?*'
    s = title
    for ch in bad:
        s = s.replace(ch, "_")
    return s or "_empty"


def stage_book_counts(result: TitleResult) -> dict[int, int]:
    counts = {g: 0 for g in STAGE_GROUPS}
    for b in result.books:
        if b.group in counts:
            counts[b.group] += 1
    return counts


def appearing_stages(result: TitleResult) -> list[tuple[int, str, list[BookHit]]]:
    """按 STAGE_GROUPS 顺序，只保留本文档实际有书的阶段。"""
    by_g: dict[int, list[BookHit]] = defaultdict(list)
    for b in result.books:
        by_g[b.group].append(b)
    out: list[tuple[int, str, list[BookHit]]] = []
    for g in STAGE_GROUPS:
        books = by_g.get(g) or []
        if books:
            out.append((g, GROUP_LABELS.get(g, f"组{g}"), books))
    return out


def title_pinyin_key(title: str) -> tuple[str, str, str]:
    """拼音排序键：首字母、完整拼音（无声调小写）、原题。需 pypinyin。"""
    from pypinyin import Style, lazy_pinyin

    parts = lazy_pinyin(title or "", style=Style.NORMAL)
    full = "".join(parts).lower()
    first = full[:1] if full else ""
    return (first, full, title or "")


def sort_titles_by_pinyin(titles: list[str]) -> list[str]:
    return sorted(titles, key=title_pinyin_key)


def output_basename(seq: int, title: str) -> str:
    """不含扩展名：如「1. 成全圣徒」。"""
    return f"{seq}. {safe_filename(title)}"


def _set_run_font(
    run: Any,
    font_name: str,
    size_pt: float,
    *,
    bold: bool = False,
    color_hex: Optional[str] = None,
) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    run.bold = bold
    run.font.size = Pt(size_pt)
    run.font.name = font_name
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.get_or_add_rFonts()
    rFonts.set(qn("w:ascii"), font_name)
    rFonts.set(qn("w:hAnsi"), font_name)
    rFonts.set(qn("w:eastAsia"), font_name)
    rFonts.set(qn("w:cs"), font_name)
    # 去掉旧 lang 再加
    for old in rPr.findall(qn("w:lang")):
        rPr.remove(old)
    lang = OxmlElement("w:lang")
    lang.set(qn("w:eastAsia"), "zh-CN")
    rPr.append(lang)
    if color_hex:
        hx = color_hex.strip().lstrip("#")
        run.font.color.rgb = RGBColor(int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))


def _set_para_exact_18(
    paragraph: Any,
    *,
    left_twips: int = 0,
    hanging_twips: int = 0,
    space_before: int = 0,
    space_after: int = 0,
    align: Optional[str] = None,
) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.shared import Pt, Twips

    pf = paragraph.paragraph_format
    pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    pf.line_spacing = Pt(18)
    pf.space_before = Twips(space_before)
    pf.space_after = Twips(space_after)
    pf.left_indent = Twips(left_twips)
    # 悬挂：first_line 为负
    pf.first_line_indent = Twips(-hanging_twips) if hanging_twips else Twips(0)
    if align == "center":
        pf.alignment = WD_ALIGN_PARAGRAPH.CENTER
    elif align == "left":
        pf.alignment = WD_ALIGN_PARAGRAPH.LEFT


def _add_para(
    doc: Any,
    text: str,
    *,
    font_name: str,
    size_pt: float,
    bold: bool = False,
    left_twips: int = 0,
    hanging_twips: int = 0,
    space_before: int = 0,
    space_after: int = 0,
    align: Optional[str] = None,
    color_hex: Optional[str] = None,
) -> Any:
    p = doc.add_paragraph()
    _set_para_exact_18(
        p,
        left_twips=left_twips,
        hanging_twips=hanging_twips,
        space_before=space_before,
        space_after=space_after,
        align=align,
    )
    run = p.add_run(text)
    _set_run_font(run, font_name, size_pt, bold=bold, color_hex=color_hex)
    return p


def _set_table_thin_borders(table: Any) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    tbl = table._tbl
    tblPr = tbl.tblPr if tbl.tblPr is not None else OxmlElement("w:tblPr")
    if tbl.tblPr is None:
        tbl.insert(0, tblPr)
    for old in tblPr.findall(qn("w:tblBorders")):
        tblPr.remove(old)
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), "4")
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), "000000")
        borders.append(el)
    tblPr.append(borders)


def write_candidate_docx(result: TitleResult, path: Path) -> None:
    """按「成全圣徒」样张写 docx。需 python-docx。"""
    from docx import Document
    from docx.enum.text import WD_BREAK
    from docx.shared import Twips

    doc = Document()
    sec = doc.sections[0]
    sec.page_width = Twips(12240)
    sec.page_height = Twips(15840)
    sec.top_margin = Twips(1247)
    sec.right_margin = Twips(1247)
    sec.bottom_margin = Twips(1134)
    sec.left_margin = Twips(1247)

    # 文档标题：仅题目
    _add_para(
        doc,
        result.title,
        font_name=FONT_KAI,
        size_pt=15,
        bold=True,
        space_after=120,
        align="center",
    )

    if result.n_books == 0:
        _add_para(
            doc,
            "没有命中",
            font_name=FONT_SONG,
            size_pt=12,
            bold=False,
            space_before=0,
            space_after=0,
        )
    else:
        stages = appearing_stages(result)
        for i, (_g, label, books) in enumerate(stages):
            cn = STAGE_CN_NUM[i] if i < len(STAGE_CN_NUM) else str(i + 1)
            # 序号＋制表符＋阶段名
            _add_para(
                doc,
                f"{cn}\t{label}",
                font_name=FONT_KAI,
                size_pt=14,
                bold=True,
                left_twips=567,
                hanging_twips=567,
                space_before=80,
                space_after=80,
            )
            for b in books:
                _add_para(
                    doc,
                    b.book_title,
                    font_name=FONT_SONG,
                    size_pt=12,
                    bold=True,
                    left_twips=851,
                    space_before=120,
                    space_after=0,
                )
                for note in b.notes:
                    _add_para(
                        doc,
                        f"【说明：{note.message_title}】",
                        font_name=FONT_SONG,
                        size_pt=NOTE_SIZE_PT,
                        bold=False,
                        left_twips=NOTE_LEFT_TWIPS,
                        hanging_twips=0,
                        space_before=0,
                        space_after=0,
                        color_hex=NOTE_FONT_COLOR,
                    )
                    for para in note.paragraphs:
                        _add_para(
                            doc,
                            para,
                            font_name=FONT_SONG,
                            size_pt=NOTE_SIZE_PT,
                            bold=False,
                            left_twips=NOTE_LEFT_TWIPS,
                            hanging_twips=0,
                            space_before=0,
                            space_after=0,
                            color_hex=NOTE_FONT_COLOR,
                        )
                for m in b.messages:
                    _add_para(
                        doc,
                        m["message_title"],
                        font_name=FONT_SONG,
                        size_pt=12,
                        bold=False,
                        left_twips=1134,
                        hanging_twips=0,
                        space_before=0,
                        space_after=0,
                    )

    # 分页 → 审阅页
    p_break = doc.add_paragraph()
    _set_para_exact_18(p_break)
    run_br = p_break.add_run()
    run_br.add_break(WD_BREAK.PAGE)

    _add_para(
        doc,
        "审阅信息（不要复制）",
        font_name=FONT_KAI,
        size_pt=12,
        bold=True,
        space_after=80,
    )
    for label, raw in (
        ("关键词", result.keyword_raw),
        ("同义词", result.synonym_raw),
        ("排除词", result.exclude_raw),
    ):
        _add_para(
            doc,
            f"{label}：{_or_none(raw)}",
            font_name=FONT_SONG,
            size_pt=10.5,
            bold=False,
        )
    _add_para(
        doc,
        f"命中 {result.n_books} 本书，{result.n_msgs} 篇",
        font_name=FONT_SONG,
        size_pt=10.5,
        bold=False,
    )

    # 四列表格：书名、篇数、命中词、说明
    table = doc.add_table(rows=1, cols=4)
    _set_table_thin_borders(table)
    hdr = table.rows[0].cells
    for cell, text in zip(hdr, ("书名", "篇数", "命中词", "说明")):
        cell.text = ""
        p = cell.paragraphs[0]
        _set_para_exact_18(p)
        run = p.add_run(text)
        _set_run_font(run, FONT_SONG, 10.5, bold=True)
    for b in result.books:
        row = table.add_row().cells
        vals = (
            b.book_title,
            str(len(b.messages)),
            "、".join(b.match_terms),
            "有" if b.has_notes else "无",
        )
        for cell, text in zip(row, vals):
            cell.text = ""
            p = cell.paragraphs[0]
            _set_para_exact_18(p)
            run = p.add_run(text)
            _set_run_font(run, FONT_SONG, 10.5, bold=False)

    _add_para(
        doc,
        "被排除词挡掉的书",
        font_name=FONT_SONG,
        size_pt=10.5,
        bold=True,
        space_before=120,
    )
    if not result.blocked:
        _add_para(doc, "（无）", font_name=FONT_SONG, size_pt=10.5)
    else:
        for b in result.blocked:
            erased = "、".join(b.erased_words) if b.erased_words else "（无）"
            _add_para(
                doc,
                f"{b.book_title}｜{erased}",
                font_name=FONT_SONG,
                size_pt=10.5,
            )

    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))


def _clear_dir_files(dir_path: Path) -> None:
    if not dir_path.is_dir():
        return
    for old in dir_path.iterdir():
        if old.is_file():
            old.unlink()


def iter_hit_books(results: list[TitleResult]) -> list[BookHit]:
    books: list[BookHit] = []
    for r in results:
        books.extend(r.books)
    return books


def dedupe_books_by_title(books: list[BookHit]) -> list[BookHit]:
    """按书名去重，保留首次出现。"""
    seen: set[str] = set()
    out: list[BookHit] = []
    for b in books:
        if b.book_title in seen:
            continue
        seen.add(b.book_title)
        out.append(b)
    return out


def print_notes_summary(results: list[TitleResult]) -> None:
    books = dedupe_books_by_title(iter_hit_books(results))
    with_notes = [b for b in books if b.has_notes]
    without_notes = [b for b in books if not b.has_notes]
    over800 = [b for b in with_notes if b.notes_char_count > 800]
    print(f"有说明的书数={len(with_notes)}（按书名去重）")
    print(f"没有说明的书数={len(without_notes)}（按书名去重）")
    print(f"说明正文超过800字的书数={len(over800)}（按书名去重）")
    top5 = sorted(with_notes, key=lambda b: (-b.notes_char_count, b.book_title))[:5]
    print("最长的 5 份说明（按书名去重）：")
    if not top5:
        print("  （无）")
    else:
        for b in top5:
            print(f"  {b.book_title}\t字数={b.notes_char_count}")
    print("没有说明的书（前 10 本，按书名去重）：")
    if not without_notes:
        print("  （无）")
    else:
        for b in without_notes[:10]:
            print(f"  {b.book_title}")


def cmd_run(
    *,
    keywords_path: Path = KEYWORDS_BY_TITLE_CSV,
    catalog_path: Path = COLLECTION_CATALOG,
    candidates_dir: Path = CANDIDATES_DIR,
    candidates_txt_dir: Path = CANDIDATES_TXT_DIR,
    summary_path: Path = SUMMARY_CSV,
    data_dir: Path = READING_DATA_DIR,
) -> int:
    try:
        import docx  # noqa: F401
        import pypinyin  # noqa: F401
    except ImportError as e:
        print(
            "缺少 python-docx 或 pypinyin。请安装 qa4/scripts/requirements-tools.txt 中的依赖。",
            file=sys.stderr,
        )
        print(f"详情：{e}", file=sys.stderr)
        return 2

    keywords = load_keywords_by_title(keywords_path)
    catalog_rows = load_ni_li_rows(catalog_path)
    candidates_dir.mkdir(parents=True, exist_ok=True)
    candidates_txt_dir.mkdir(parents=True, exist_ok=True)
    _clear_dir_files(candidates_dir)
    _clear_dir_files(candidates_txt_dir)

    # 先按 keywords 行查询（seq 占位），再按拼音重编号
    raw_results: list[TitleResult] = []
    for row in keywords:
        raw_results.append(query_title(row, catalog_rows, seq=0, data_dir=data_dir))

    ordered_titles = sort_titles_by_pinyin([r.title for r in raw_results])
    by_title = {r.title: r for r in raw_results}
    results: list[TitleResult] = []
    for i, title in enumerate(ordered_titles, start=1):
        r = by_title[title]
        r.seq = i
        results.append(r)

    stage_headers = [GROUP_LABELS[g] for g in STAGE_GROUPS]
    summary_fields = [
        "序号",
        "title",
        "文件名",
        "命中书数",
        "篇数",
        "挡掉书数",
        *stage_headers,
    ]

    with summary_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=summary_fields)
        w.writeheader()
        for res in results:
            base = output_basename(res.seq, res.title)
            fname_docx = f"{base}.docx"
            fname_txt = f"{base}.txt"
            write_candidate_docx(res, candidates_dir / fname_docx)
            (candidates_txt_dir / fname_txt).write_text(
                format_candidate_text(res), encoding="utf-8-sig"
            )
            sc = stage_book_counts(res)
            row_out: dict[str, Any] = {
                "序号": str(res.seq),
                "title": res.title,
                "文件名": fname_docx,
                "命中书数": res.n_books,
                "篇数": res.n_msgs,
                "挡掉书数": res.n_blocked,
            }
            for g in STAGE_GROUPS:
                row_out[GROUP_LABELS[g]] = sc[g]
            w.writerow(row_out)

    n = len(results)
    n_hit = sum(1 for r in results if r.n_books > 0)
    n_zero = n - n_hit
    top5 = sorted(results, key=lambda r: (-r.n_books, r.seq))[:5]
    print(f"title总数={n}")
    print(f"有命中的数={n_hit}")
    print(f"零命中的数={n_zero}")
    print("命中书数最多的前 5 个 title：")
    for r in top5:
        print(f"  {r.seq}. {r.title}\t书={r.n_books}\t篇={r.n_msgs}\t挡={r.n_blocked}")
    print_notes_summary(results)
    print(f"candidates → {candidates_dir}")
    print(f"candidates_txt → {candidates_txt_dir}")
    print(f"summary → {summary_path}")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description="进展 title 书名候选构建")
    sub = p.add_subparsers(dest="cmd", required=True)
    p_init = sub.add_parser("init", help="生成 keywords_by_title.csv 与 name_to_title.csv")
    p_init.add_argument(
        "--force",
        action="store_true",
        help="覆盖已存在的 keywords_by_title.csv",
    )
    sub.add_parser("run", help="按 title 关键词匹配倪/李文集书名并输出候选")
    args = p.parse_args(argv)
    if args.cmd == "init":
        return cmd_init(force=bool(args.force))
    if args.cmd == "run":
        return cmd_run()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
