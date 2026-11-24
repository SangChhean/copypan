# -*- coding: utf-8 -*-
"""第 3 步规则前置：生命读经取篇 → 经文出处 → 诗歌首数 → 歌词查找；截获则跳过 Haiku。"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from hymn.catalog import SERIES_TO_ES, get_catalog
from hymn.numbers import fullwidth_digits, parse_hymn_number
from hymn.parse import SERIES_LABEL, HymnRef, HymnRefList, format_hymn_refs, parse_hymn_refs
from pipeline.schemas import Locator, Plan, QType, SubQuestion
from scripture.ref_enhance import traditional_to_simplified

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
_QA4_ROOT = _BACKEND_ROOT.parent
_REPO_ROOT = _QA4_ROOT.parent
_DEFAULT_LEXICON_PATH = _REPO_ROOT / "docs" / "panai4_graph" / "2373个词条（已确定一一对应为concept节点）.txt"
_LIFE_ALIASES_PATH = _BACKEND_ROOT / "config" / "life_book_aliases.json"
_FEAST_ALIASES_PATH = _BACKEND_ROOT / "config" / "feast_aliases.json"
_CN_YEAR_DIGIT = {
    "〇": "0",
    "零": "0",
    "一": "1",
    "二": "2",
    "三": "3",
    "四": "4",
    "五": "5",
    "六": "6",
    "七": "7",
    "八": "8",
    "九": "9",
}
_YEAR_ARABIC_RE = re.compile(r"(?P<y>19\d{2}|20\d{2})\s*年?")
_YEAR_CN_RE = re.compile(r"(?P<y>[〇零一二三四五六七八九]{4})\s*年")
_YEAR_SHORT_RE = re.compile(r"(?<!\d)(?P<y>\d{2})\s*年")
_LIFE_NUM = r"[0-9０-９〇零一二三四五六七八九十百千两廿卅]+"
# 篇号写法（按优先序）：第N篇/章/课 → N篇/章/课 → 第N → 生命读经N
_LIFE_MSG_RES: tuple[re.Pattern[str], ...] = (
    re.compile(rf"第\s*({_LIFE_NUM})\s*[篇章课]"),
    re.compile(rf"(?<![0-9〇零一二三四五六七八九十百千两廿卅第])({_LIFE_NUM})\s*[篇章课]"),
    re.compile(rf"第\s*({_LIFE_NUM})(?!\s*[章节课首号卷册页行句])"),
    re.compile(rf"生命读经\s*({_LIFE_NUM})(?!\s*[章节课首号卷册页行句])"),
)
_LIFE_RANGE_RE = re.compile(
    rf"第?\s*{_LIFE_NUM}\s*[~\-～至到]\s*{_LIFE_NUM}\s*[篇章课]?"
)


@dataclass
class RuleOutcome:
    """规则前置结果。"""

    plan: Optional[Plan] = None
    skip_llm: bool = False
    early_done: bool = False  # 本轮结束（歌词 too_*/choose）
    rule_hits: list[dict[str, Any]] = field(default_factory=list)
    lyrics_status: Optional[str] = None
    choose_candidates: list[dict[str, Any]] = field(default_factory=list)
    answer_text: str = ""
    awaiting_choice: bool = False


def _cfg(deps: Any) -> dict[str, Any]:
    return dict(getattr(deps, "cfg", None) or {})


def _norm_name(text: str) -> str:
    """词条/诗名比对用：繁简、去标点空白（与歌词 normalize 口径一致，不去提示词）。"""
    from hymn.lyrics import normalize_lyric_text

    return normalize_lyric_text(text or "", strip_hints=False)


@lru_cache(maxsize=4)
def _load_lexicon_norm_names(path_str: str) -> frozenset[str]:
    p = Path(path_str)
    if not p.is_file():
        return frozenset()
    names: set[str] = set()
    for line in p.read_text(encoding="utf-8").splitlines():
        t = line.strip()
        if not t or t.startswith("#"):
            continue
        n = _norm_name(t)
        if n:
            names.add(n)
    return frozenset(names)


def lexicon_norm_names(deps: Any = None, cfg: Optional[dict[str, Any]] = None) -> frozenset[str]:
    """规范化词条名集合；deps.lexicon_norm_names 可注入（单测）。"""
    if deps is not None:
        injected = getattr(deps, "lexicon_norm_names", None)
        if injected is not None:
            return frozenset(injected)
    c = cfg if cfg is not None else (_cfg(deps) if deps is not None else {})
    path = c.get("lexicon_names_path") or str(_DEFAULT_LEXICON_PATH)
    return _load_lexicon_norm_names(str(path))


_CN_NUM = set("零〇一二三四五六七八九十百千万两廿卅")
_SERIES_WORDS = [
    "补充本诗歌",
    "大本诗歌",
    "儿童诗歌",
    "诗歌附",
    "补充本",
    "大本",
    "诗歌",
    "附",
]
_LATIN_REF = re.compile(r"[A-Za-z][A-Za-z.\s]*\d+(?:\s*[:：.]\s*\d+)?")


def _clean_residual(s: str) -> str:
    out: list[str] = []
    for ch in s:
        if ch.isspace() or unicodedata.category(ch).startswith(("Z", "P")):
            continue
        out.append(ch)
    return "".join(out)


def _strip_fragments(text: str, fragments: list[str], request_words: list[str]) -> str:
    s = traditional_to_simplified(text or "")
    # 稳定排序：等长时按字符串，避免 set 哈希序导致剩余字数抖动
    for frag in sorted({f for f in fragments if f}, key=lambda x: (-len(x), x)):
        s = s.replace(frag, "")
        s = s.replace(traditional_to_simplified(frag), "")
    for w in sorted([x for x in request_words if x], key=lambda x: (-len(x), x)):
        s = s.replace(w, "")
    return s


def _strip_hymn_structural(s: str) -> str:
    """去掉系列词、第/首/号、阿拉伯与中文数字（出处外壳）。"""
    t = traditional_to_simplified(s or "")
    for w in _SERIES_WORDS:
        t = t.replace(w, "")
    for w in ("第", "首", "号", "NO.", "No.", "no.", "#", "NO", "No", "no"):
        t = t.replace(w, "")
    t = re.sub(r"\d+", "", t)
    t = "".join(ch for ch in t if ch not in _CN_NUM)
    return t


def _strip_scripture_structural(s: str) -> str:
    """去掉英文书卷+章节及残留数字。"""
    t = _LATIN_REF.sub("", s or "")
    t = re.sub(r"\d+", "", t)
    t = "".join(ch for ch in t if ch not in _CN_NUM)
    return t


def _strip_life_structural(s: str) -> str:
    """去掉生命读经外壳：生命读经、的/之、第/篇章课、数字。"""
    t = traditional_to_simplified(s or "")
    t = t.replace("生命读经", "")
    for w in ("的", "之", "第", "篇", "章", "课"):
        t = t.replace(w, "")
    t = re.sub(r"\d+", "", t)
    t = "".join(ch for ch in t if ch not in _CN_NUM)
    return t


def _has_block_keyword(text: str, keywords: list[str]) -> bool:
    s = traditional_to_simplified(text or "")
    return any(k and k in s for k in keywords)


def is_pure_citation(
    text: str,
    fragments: list[str],
    *,
    request_words: list[str],
    block_keywords: list[str],
    residual_max: int,
    kind: str = "scripture",
) -> bool:
    if _has_block_keyword(text, block_keywords):
        return False
    residual = _strip_fragments(text, fragments, request_words)
    if kind == "hymn":
        residual = _strip_hymn_structural(residual)
    elif kind == "life":
        residual = _strip_life_structural(residual)
    elif kind == "notes":
        # 与经文同源外壳，另去掉「的/之/注/条」连接（「约三16的注解」「约三16注1」）
        residual = _strip_scripture_structural(residual)
        for w in ("的", "之", "注", "条"):
            residual = residual.replace(w, "")
    else:
        residual = _strip_scripture_structural(residual)
    residual = _clean_residual(residual)
    return len(residual) <= int(residual_max)


@lru_cache(maxsize=1)
def _load_life_aliases() -> tuple[list[tuple[str, str]], frozenset[str]]:
    """别名→全称（life_books 键）；按别名长度降序。

    表由 retrieval.life_alias_table 自 BOOK_MAP + life_books 生成（含 66 标准简称）。
    """
    from retrieval.life_alias_table import load_built_pairs

    return load_built_pairs()


def life_ambiguous_aliases() -> frozenset[str]:
    return _load_life_aliases()[1]


def _filter_dominated_alias_hits(hits: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """去掉被更长命中别名包含的短别名（避免「约」误伤「约壹」、「书」误伤「罗马书」）。"""
    if len(hits) <= 1:
        return hits
    kept: list[tuple[str, str]] = []
    for a, c in hits:
        dominated = False
        for b, c2 in hits:
            if a == b:
                continue
            if a in b and c != c2:
                dominated = True
                break
            # 同 canon 时短别名可留作 hit_aliases；不影响 canons 唯一性
        if not dominated:
            kept.append((a, c))
    return kept


_AMB_CONTINUE = (
    "福音",
    "书",
    "记",
    "纪",
    "哀歌",
    "前书",
    "后书",
    "前",
    "后",
    "一书",
    "二书",
    "三书",
    "壹书",
    "贰书",
    "叁书",
)


def _find_ambiguous_life_bare(s: str, amb: frozenset[str]) -> Optional[str]:
    """若歧义裸名占用书名槽，返回该裸名；否则 None。"""
    for name in sorted(amb, key=len, reverse=True):
        # 「约翰生命读经…」
        if f"{name}生命读经" in s:
            return name
        # 「生命读经约翰…」但「生命读经约翰福音」不算
        key = f"生命读经{name}"
        start = 0
        while True:
            i = s.find(key, start)
            if i < 0:
                break
            rest = s[i + len(key) :]
            if not any(rest.startswith(sfx) for sfx in _AMB_CONTINUE):
                return name
            start = i + 1
    return None


def _ambiguous_life_book_slot(s: str, amb: frozenset[str]) -> bool:
    """歧义裸名是否占用书名位置（未写成更长消歧形式）。"""
    return _find_ambiguous_life_bare(s, amb) is not None


# 歧义裸名 → (展示名, life_books 全称)；展示名按用户常用写法（壹贰叁）
_LIFE_AMB_OPTIONS: dict[str, list[tuple[str, str]]] = {
    "约翰": [
        ("约翰福音", "约翰福音生命读经"),
        ("约翰壹书", "约翰一书生命读经"),
        ("约翰贰书", "约翰二书生命读经"),
        ("约翰叁书", "约翰三书生命读经"),
    ],
    "哥林多": [
        ("哥林多前书", "哥林多前书生命读经"),
        ("哥林多后书", "哥林多后书生命读经"),
    ],
    "帖撒罗尼迦": [
        ("帖撒罗尼迦前书", "帖撒罗尼迦前书生命读经"),
        ("帖撒罗尼迦后书", "帖撒罗尼迦后书生命读经"),
    ],
    "提摩太": [
        ("提摩太前书", "提摩太前书生命读经"),
        ("提摩太后书", "提摩太后书生命读经"),
    ],
    "彼得": [
        ("彼得前书", "彼得前书生命读经"),
        ("彼得后书", "彼得后书生命读经"),
    ],
    "耶利米": [
        ("耶利米书", "耶利米书生命读经"),
        ("耶利米哀歌", "耶利米哀歌生命读经"),
    ],
    "林": [
        ("哥林多前书", "哥林多前书生命读经"),
        ("哥林多后书", "哥林多后书生命读经"),
    ],
}


def _life_titles_available() -> set[str]:
    try:
        from retrieval.life_alias_table import _load_life_titles

        return _load_life_titles()
    except Exception:
        return set()


def resolve_life_ambiguous(question: str, *, deps: Any = None) -> Optional[dict[str, Any]]:
    """歧义书名 +「生命读经」→ 选项提示（不调模型；只列有生命读经数据的卷）。

    返回 dict：bare / options(display) / message / message_number(可选)
    """
    del deps  # 预留与 ftta 同签名
    s = _normalize_life_question(question)
    if "生命读经" not in s:
        return None
    _, amb = _load_life_aliases()
    bare = _find_ambiguous_life_bare(s, amb)
    if not bare:
        return None
    opts_raw = _LIFE_AMB_OPTIONS.get(bare) or []
    titles = _life_titles_available()
    opts: list[str] = []
    for display, canon in opts_raw:
        if titles and canon not in titles:
            continue
        opts.append(display)
    if not opts:
        # 无 life_books 索引时仍按表给出（测试/缺文件）
        opts = [d for d, _ in opts_raw]
    if not opts:
        return None
    parsed = _parse_life_message_number(s)
    msg_n = int(parsed[0]) if parsed else None
    suggestions: list[str] = []
    for display in opts:
        if msg_n is not None:
            suggestions.append(f"{display}生命读经第{msg_n}篇")
        else:
            suggestions.append(f"{display}生命读经")
    quoted = " / ".join(f"「{x}」" for x in suggestions)
    return {
        "status": "ask",
        "bare": bare,
        "options": opts,
        "suggestions": suggestions,
        "message_number": msg_n,
        "message": f"「{bare}」对应多卷生命读经，请指明：{quoted}",
    }


def _life_book_slots(s: str) -> tuple[str, str]:
    """取「生命读经」前后书名槽（去的/之）。"""
    i = s.find("生命读经")
    if i < 0:
        return "", ""
    left = s[max(0, i - 16) : i]
    right = s[i + len("生命读经") : i + len("生命读经") + 16]
    if left.endswith("的") or left.endswith("之"):
        left = left[:-1]
    if right.startswith("的") or right.startswith("之"):
        right = right[1:]
    return left, right


def _alias_in_life_book_slot(s: str, alias: str) -> bool:
    """别名须落在生命读经前缀后缀槽，避免「调出」误吃「出」。"""
    if not alias:
        return False
    left, right = _life_book_slots(s)
    if left.endswith(alias):
        return True
    if right.startswith(alias):
        return True
    # 全称别名含「生命读经」时整段已在 s 中（书名槽扩到含标记）
    if alias.endswith("生命读经") and alias in s:
        return True
    return False


def _life_to_simplified(text: str) -> str:
    """仅 life_rule：繁→简。优先 OpenCC t2s（覆盖讀/經）；不可用则退回 t2s_chars 词表。"""
    s = text or ""
    if not s:
        return s
    try:
        from opencc import OpenCC

        return OpenCC("t2s").convert(s)
    except Exception:
        try:
            import zhconv

            return zhconv.convert(s, "zh-cn")
        except Exception:
            return traditional_to_simplified(s)


def _normalize_life_question(question: str) -> str:
    """life_rule 专用：繁转简、去空白、全角数字；的/之 连接收束。"""
    s = _life_to_simplified(question or "")
    s = fullwidth_digits(s)
    # 空格/全角空白可有可无
    s = re.sub(r"[\s\u3000]+", "", s)
    for a, b in (
        ("的生命读经", "生命读经"),
        ("之生命读经", "生命读经"),
        ("生命读经的", "生命读经"),
        ("生命读经之", "生命读经"),
    ):
        s = s.replace(a, b)
    return s


def _parse_life_message_number(s: str) -> Optional[tuple[int, str]]:
    """从已规范化问句解析篇号；范围写法不命中。返回 (号, 命中原文)。"""
    if _LIFE_RANGE_RE.search(s):
        return None
    for rx in _LIFE_MSG_RES:
        m = rx.search(s)
        if not m:
            continue
        num = parse_hymn_number(m.group(1))
        if num is None or num < 1:
            continue
        return int(num), m.group(0)
    return None


def _life_order_ok(s: str, book_alias: str, msg_raw: str) -> bool:
    """两种顺序：书名…生命读经…篇号，或 生命读经…书名…篇号（的/空格已在 normalize 去掉）。"""
    if not book_alias or not msg_raw or "生命读经" not in s:
        return False
    i_life = s.find("生命读经")
    i_book = s.find(book_alias)
    i_msg = s.find(msg_raw)
    if i_life < 0 or i_book < 0 or i_msg < 0:
        return False
    # 「书名生命读经11」：篇号正则吃掉「生命读经11」，起点与生命读经相同
    if msg_raw.startswith("生命读经"):
        return i_book < i_life == i_msg
    # 书名…生命读经…篇号 或 生命读经…书名…篇号
    if i_book < i_life < i_msg:
        return True
    if i_life < i_book < i_msg:
        return True
    return False


def match_life_locator(question: str) -> Optional[tuple[str, int, list[str]]]:
    """识别「生命读经 + 唯一书名别名 + 篇号」（两种语序）。

    返回 (book_title 全称, message_number, 命中别名列表)；不命中 / 歧义 / 无篇号 → None。
    """
    s = _normalize_life_question(question)
    if "生命读经" not in s:
        return None
    pairs, amb = _load_life_aliases()
    # 歧义裸名作为书名槽（紧贴生命读经，且未再接 福音/书/记/前后…）→ 不命中
    if _ambiguous_life_book_slot(s, amb):
        return None
    parsed = _parse_life_message_number(s)
    if not parsed:
        return None
    num, msg_raw = parsed
    # 优先用「不含生命读经」的书名别名做语序判断（全称别名会与标记重叠）
    raw_hits: list[tuple[str, str]] = []
    for alias, canon in pairs:
        if not _alias_in_life_book_slot(s, alias):
            continue
        raw_hits.append((alias, canon))
    hits = _filter_dominated_alias_hits(raw_hits)
    hit_aliases: list[str] = [a for a, _ in hits]
    canons: set[str] = {c for _, c in hits}
    best_alias_by_canon: dict[str, str] = {}
    for alias, canon in hits:
        prev = best_alias_by_canon.get(canon, "")
        prefer = not alias.endswith("生命读经")
        prev_prefer = bool(prev) and not prev.endswith("生命读经")
        if not prev or (prefer and not prev_prefer) or (prefer == prev_prefer and len(alias) > len(prev)):
            best_alias_by_canon[canon] = alias
    if len(canons) != 1:
        return None
    canon = next(iter(canons))
    book_alias = best_alias_by_canon.get(canon) or ""
    if not _life_order_ok(s, book_alias, msg_raw):
        return None
    return canon, int(num), hit_aliases


def _life_fragments(question: str, book_title: str, message_number: int, aliases: list[str]) -> list[str]:
    frags = [
        "生命读经",
        "的生命读经",
        "之生命读经",
        "生命读经的",
        "生命读经之",
        book_title,
        f"第{message_number}篇",
        f"第{message_number}章",
        f"{message_number}篇",
        f"第{message_number}",
    ]
    base = book_title[: -len("生命读经")] if book_title.endswith("生命读经") else book_title
    if base:
        frags.append(base)
    frags.extend(aliases)
    s = _normalize_life_question(question)
    parsed = _parse_life_message_number(s)
    if parsed:
        frags.append(parsed[1])
    return frags


def _plan_life(question: str, book_title: str, message_number: int) -> Plan:
    return Plan(
        main_type=QType.生命读经.value,
        source="life_rule",
        complex=False,
        subquestions=[SubQuestion(text=question, qtype=QType.生命读经.value)],
        understanding=f"规则识别生命读经：{book_title}第{message_number}篇",
        locator=Locator(book_title=book_title, message_number=int(message_number)),
    )


@lru_cache(maxsize=1)
def _load_feast_aliases() -> tuple[list[tuple[str, str]], frozenset[str]]:
    raw = json.loads(_FEAST_ALIASES_PATH.read_text(encoding="utf-8"))
    pairs = [(str(k), str(v)) for k, v in (raw.get("aliases") or {}).items() if k and v]
    pairs.sort(key=lambda kv: (-len(kv[0]), kv[0]))
    amb = frozenset(str(x).strip() for x in (raw.get("ambiguous") or []) if str(x).strip())
    return pairs, amb


def _cn_year_to_int(s: str) -> Optional[int]:
    digits = "".join(_CN_YEAR_DIGIT.get(ch, "") for ch in s)
    if len(digits) != 4 or not digits.isdigit():
        return None
    n = int(digits)
    return n if 1900 <= n <= 2099 else None


def _parse_feast_year(s: str) -> Optional[tuple[int, str]]:
    m = _YEAR_ARABIC_RE.search(s)
    if m:
        return int(m.group("y")), m.group(0)
    m = _YEAR_CN_RE.search(s)
    if m:
        n = _cn_year_to_int(m.group("y"))
        if n is not None:
            return n, m.group(0)
    m = _YEAR_SHORT_RE.search(s)
    if m:
        yy = int(m.group("y"))
        n = 1900 + yy if yy >= 90 else 2000 + yy
        return n, m.group(0)
    return None


def _feasts_rows(deps: Any) -> list[dict[str, Any]]:
    rows = getattr(deps, "feasts", None) if deps is not None else None
    if rows is not None:
        return list(rows)
    try:
        from config.settings import get_settings

        p = Path(get_settings().lookup_dir) / "feasts.json"
        if p.is_file():
            return list(json.loads(p.read_text(encoding="utf-8")))
    except Exception:
        pass
    return []


_FTTA_AMBIGUOUS = "全时间训练"


def _ftta_rows_for_year(deps: Any, year: int) -> list[dict[str, Any]]:
    """兼容旧测试：仍可从 feasts.json 列出该年全时间行。

    歧义「全时间训练」主路径已改走 reading_json 索引（见 resolve_ftta_ambiguous）。
    """
    return [
        r
        for r in _feasts_rows(deps)
        if int(r.get("year") or 0) == int(year)
        and _FTTA_AMBIGUOUS in str(r.get("name") or "")
    ]


def _ftta_season_phrase(name: str) -> str:
    """春季/秋季（按场名）；例外年无春/秋字样则空串。"""
    n = str(name or "")
    if "春" in n:
        return "春季"
    if "秋" in n:
        return "秋季"
    return ""


def _ftta_rows_from_reading_json(year: int, deps: Any = None) -> list[dict[str, Any]]:
    """从 reading_json feasts 索引取该年全时间场；目录不可用时回退 feasts.json。"""
    root = None
    try:
        root = getattr(deps, "reading_json_dir", None) if deps is not None else None
    except Exception:
        root = None
    try:
        from retrieval.reading_json import (
            ReadingJsonError,
            conference_code_to_month_code,
            ftta_conferences_for_year,
        )

        confs = ftta_conferences_for_year(int(year), root=root)
        rows: list[dict[str, Any]] = []
        for c in confs:
            mc = conference_code_to_month_code(c.conference_code) or "08"
            rows.append(
                {
                    "year": int(year),
                    "month_code": mc,
                    "name": c.conference_name,
                    "conference_code": c.conference_code,
                }
            )
        return rows
    except ReadingJsonError:
        return _ftta_rows_for_year(deps, year)
    except Exception:
        return _ftta_rows_for_year(deps, year)


def resolve_ftta_ambiguous(
    question: str,
    *,
    deps: Any = None,
) -> Optional[dict[str, Any]]:
    """仅歧义别名「全时间训练」（无春/秋/安那翰等明确别名）按 reading_json 索引判断。

    返回 dict：
      ok → year/month_code/feast_name/message_number/aliases/scope_note
      ask → year/message（两场请指明）
      none → year/message（该年无全时间）
    其它歧义或不含本别名 → None。
    """
    s = _normalize_life_question(question)
    if _FTTA_AMBIGUOUS not in s:
        return None
    pairs, _amb = _load_feast_aliases()
    # 已命中任一明确别名 → 走常规 match_feast_locator，不在此处理
    if any(alias and alias in s for alias, _suffix in pairs):
        return None
    year_hit = _parse_feast_year(s)
    if not year_hit:
        return None
    year, _year_raw = year_hit
    parsed = _parse_life_message_number(s)
    if not parsed:
        return None
    msg_n, _msg_raw = parsed
    rows = _ftta_rows_from_reading_json(year, deps)
    if len(rows) == 0:
        return {
            "status": "none",
            "year": int(year),
            "message": f"没有 {year} 年的全时间训练",
        }
    if len(rows) >= 2:
        # 场名取自数据（不靠月码推断）；展示时去掉「N年」前缀；春优先于秋
        def _disp(r: dict[str, Any]) -> str:
            name = str(r.get("name") or "").strip()
            prefix = f"{year}年"
            if name.startswith(prefix):
                name = name[len(prefix) :]
            return name

        def _season_key(r: dict[str, Any]) -> tuple[int, str]:
            name = str(r.get("name") or "")
            if "春" in name:
                return (0, name)
            if "秋" in name:
                return (1, name)
            return (2, name)

        names = [_disp(r) for r in sorted(rows, key=_season_key) if _disp(r)]
        quoted = "」「".join(names)
        return {
            "status": "ask",
            "year": int(year),
            "message": f"{year}年全时间训练有「{quoted}」两场，请指明",
            "feast_names": names,
        }
    row = rows[0]
    mc = str(row.get("month_code") or "").zfill(2)
    name = str(row.get("name") or "")
    season = _ftta_season_phrase(name)
    if season:
        scope_note = f"该年全时间训练只有{season}一场"
    else:
        scope_note = "该年全时间训练只有一场"
    return {
        "status": "ok",
        "year": int(year),
        "month_code": mc,
        "feast_name": name,
        "message_number": int(msg_n),
        "aliases": [_FTTA_AMBIGUOUS],
        "scope_note": scope_note,
        "conference_code": row.get("conference_code"),
    }


def match_feast_locator(
    question: str,
    *,
    deps: Any = None,
) -> Optional[tuple[int, str, str, int, list[str]]]:
    """识别「年 + 特会别名 + 篇号」。

    返回 (year, month_code, feast_name, message_number, aliases)；歧义/无篇号 → None。
    歧义「全时间训练」的数据判断见 resolve_ftta_ambiguous（本函数仍返回 None）。
    """
    s = _normalize_life_question(question)  # 复用繁转简与去空白
    year_hit = _parse_feast_year(s)
    if not year_hit:
        return None
    year, year_raw = year_hit
    parsed = _parse_life_message_number(s)
    if not parsed:
        return None
    msg_n, msg_raw = parsed
    pairs, amb = _load_feast_aliases()
    # 歧义词出现且无更长明确别名覆盖时不命中
    hit_aliases: list[str] = []
    suffixes: set[str] = set()
    for alias, suffix in pairs:
        if alias and alias in s:
            hit_aliases.append(alias)
            suffixes.add(suffix)
    if not suffixes:
        # 仅歧义词 → 不命中（全时间训练由 resolve_ftta_ambiguous 单独处理）
        if any(a and a in s for a in amb):
            return None
        return None
    if len(suffixes) != 1:
        return None
    suffix = next(iter(suffixes))
    # 「全时间训练」等歧义：若没命中更长明确别名则上面已无 suffix；若短歧义与明确别名并存，以明确为准
    rows = [
        r
        for r in _feasts_rows(deps)
        if int(r.get("year") or 0) == int(year) and suffix in str(r.get("name") or "")
    ]
    if len(rows) != 1:
        return None
    row = rows[0]
    mc = str(row.get("month_code") or "").zfill(2)
    name = str(row.get("name") or "")
    # 篇号须在年与场名标记之后（宽松：篇号出现即可，因已去空白）
    if s.find(msg_raw) < 0:
        return None
    return int(year), mc, name, int(msg_n), hit_aliases


def _feast_fragments(
    question: str,
    year: int,
    feast_name: str,
    message_number: int,
    aliases: list[str],
) -> list[str]:
    frags = [
        feast_name,
        f"{year}年",
        str(year),
        f"第{message_number}篇",
        f"第{message_number}章",
        f"{message_number}篇",
        "纲目",
        "特会",
        "训练",
    ]
    frags.extend(aliases)
    # 中文年写法
    for ch in "〇零一二三四五六七八九":
        frags.append(ch)
    s = _normalize_life_question(question)
    yh = _parse_feast_year(s)
    if yh:
        frags.append(yh[1])
    parsed = _parse_life_message_number(s)
    if parsed:
        frags.append(parsed[1])
    return frags


def _plan_feast(
    question: str,
    year: int,
    month_code: str,
    feast_name: str,
    message_number: int,
    *,
    scope_note: str = "",
) -> Plan:
    understanding = f"规则识别节期纲目：{feast_name}第{message_number}篇"
    if scope_note:
        understanding = f"{understanding}（{scope_note}）"
    return Plan(
        main_type=QType.节期纲目.value,
        source="feast_rule",
        complex=False,
        subquestions=[SubQuestion(text=question, qtype=QType.节期纲目.value)],
        understanding=understanding,
        locator=Locator(
            feast_year=int(year),
            feast_month=str(month_code).zfill(2),
            message_number=int(message_number),
        ),
    )


_NOTE_MARKERS = ("注解", "注释", "脚注")
# 单条：注N / 注释N / 脚注N / 第N条注解（N 阿拉伯或中文）；「注」后不得接「解」以免吞「注解」
_NOTE_NUM_TOKEN = r"[0-9０-９〇零一二三四五六七八九十百两廿卅]+"
_NOTE_NUM_RE = re.compile(
    rf"(?:"
    rf"第\s*(?P<a>{_NOTE_NUM_TOKEN})\s*条注解"
    rf"|注释\s*(?P<b>{_NOTE_NUM_TOKEN})"
    rf"|脚注\s*(?P<c>{_NOTE_NUM_TOKEN})"
    rf"|注\s*(?P<d>{_NOTE_NUM_TOKEN})(?!解)"
    rf")"
)


def _parse_note_num_token(raw: str) -> Optional[int]:
    from hymn.numbers import parse_hymn_number

    n = parse_hymn_number(raw or "")
    if n is None or n < 1:
        return None
    return int(n)


def _is_single_verse_ref(ref: Any) -> bool:
    from scripture.normalize import KIND_VERSE

    if getattr(ref, "kind", None) != KIND_VERSE:
        return False
    vs = int(getattr(ref, "v_start", 0) or 0)
    ve = int(getattr(ref, "v_end", vs) or vs or 0)
    if vs <= 0:
        return False
    return vs == ve


def match_single_note(
    question: str, *, bible: Any = None
) -> Optional[tuple[list[Any], int, str]]:
    """单节 + 注N → (refs, note_num, matched_span)；多节/范围或不含注N → None。"""
    s = traditional_to_simplified(question or "")
    m = _NOTE_NUM_RE.search(s)
    if not m:
        return None
    raw = m.group("a") or m.group("b") or m.group("c") or m.group("d") or ""
    note_num = _parse_note_num_token(raw)
    if note_num is None:
        return None
    from scripture.normalize import parse_refs

    try:
        refs = parse_refs(question, bible=bible, validate=bible is not None)
    except Exception:
        refs = []
    if not refs or len(refs) != 1:
        return None
    if not _is_single_verse_ref(refs[0]):
        return None
    return refs, note_num, m.group(0)


def match_notes_refs(question: str, *, bible: Any = None) -> Optional[list[Any]]:
    """含注解/注释/脚注 + 可解析经节 → refs；否则 None。"""
    s = traditional_to_simplified(question or "")
    if not any(m in s for m in _NOTE_MARKERS):
        return None
    from scripture.normalize import parse_refs

    try:
        refs = parse_refs(question, bible=bible, validate=bible is not None)
    except Exception:
        refs = []
    return refs or None


def _plan_notes(
    question: str, labels: list[str], *, note_num: Optional[int] = None
) -> Plan:
    joined = "；".join(labels)
    understanding = f"规则识别注解：{joined}"
    if note_num is not None:
        understanding = f"规则识别注解：{joined} 注{note_num}"
    return Plan(
        main_type=QType.注解.value,
        source="notes_rule",
        complex=False,
        subquestions=[SubQuestion(text=question, qtype=QType.注解.value)],
        understanding=understanding,
        locator=Locator(scripture=joined, note_num=note_num),
    )


# 话题注解：无经节出处、无书卷限定；整句锚定，避免「约翰福音里关于…」误入
_TOPIC_TAIL = (
    r"(?:都)?(?:有什么|有哪些|有没有|有吗|有多少|讲了什么|怎么说)"
)
_TOPIC_NOTE_RES: tuple[re.Pattern[str], ...] = (
    # 与/和/跟/同 X 相关|有关 的注解
    re.compile(
        r"^(?:与|和|跟|同)(?P<topic>.+?)(?:相关|有关)的(?:注解|注释|脚注)\s*$"
    ),
    # X相关的注解 / X有关的注解
    re.compile(r"^(?P<topic>.+?)(?:相关|有关)的(?:注解|注释|脚注)\s*$"),
    # 对于X的注解
    re.compile(r"^对于(?P<topic>.+?)的(?:注解|注释|脚注)\s*$"),
    # 关于/有关/讲到…X的注解
    re.compile(r"^(?:关于|有关|讲到|论到|提到)(?P<topic>.+?)的(?:注解|注释|脚注)\s*$"),
    # 关于X有什么注解
    re.compile(r"^(?:关于|有关)(?P<topic>.+?)有什么(?:注解|注释|脚注)\s*$"),
    # X的注解有什么/有哪些/…
    re.compile(rf"^(?P<topic>.+?)的(?:注解|注释|脚注){_TOPIC_TAIL}\s*$"),
    # 逗号式：生命，注解有什么 / 召会，注释有哪些
    re.compile(rf"^(?P<topic>.+?)[，,](?:注解|注释|脚注){_TOPIC_TAIL}\s*$"),
    # X方面的注解（须在「X的注解」裸匹配之前）
    re.compile(r"^(?P<topic>.+?)方面的(?:注解|注释|脚注)\s*$"),
    # 注解里（关于）X / 注解中X
    re.compile(
        r"^(?:注解|注释|脚注)(?:里|中)(?:关于|有关|讲到|论到|提到)?(?P<topic>.+?)\s*$"
    ),
    # 查/找/看/给我 X的注解
    re.compile(
        r"^(?:请)?(?:查|找|看|给我|给我看|帮我找|帮我查|帮我看)(?P<topic>.+?)的(?:注解|注释|脚注)\s*$"
    ),
    # 圣经注解中/里（关于）X
    re.compile(
        r"^圣经(?:的)?(?:注解|注释|脚注)(?:里|中)(?:关于|有关|讲到|论到|提到)?(?P<topic>.+?)\s*$"
    ),
    # X的注解（无口语尾巴；放最后以免吞掉「方面的/给我」等）
    re.compile(r"^(?P<topic>.+?)的(?:注解|注释|脚注)\s*$"),
)


# 书卷限定：「约翰福音里…」「罗马书中…」；不含「圣经里」（经+里）
_BOOK_QUALIFIER_RE = re.compile(r"(?:福音|书|记|志|诗篇)(?:里|中|上|里面)")


def match_topic_notes(
    question: str, *, bible: Any = None
) -> Optional[dict[str, Any]]:
    """话题注解句式 → {topic}（已清理）；不命中返回 None。

    不吞「约三16的注解」；带书卷限定（如「约翰福音里关于神的爱的注解」）本版不识别。
    """
    from retrieval.topic_notes import clean_topic

    s = traditional_to_simplified(question or "").strip()
    if not s:
        return None
    if not any(m in s for m in _NOTE_MARKERS):
        return None
    # 书卷限定整句不入话题注解
    if _BOOK_QUALIFIER_RE.search(s):
        return None
    for pat in _TOPIC_NOTE_RES:
        m = pat.match(s)
        if not m:
            continue
        raw_topic = (m.group("topic") or "").strip(" 　的了呢吗？?，,。.")
        topic = clean_topic(raw_topic)
        if not topic or topic in _NOTE_MARKERS:
            continue
        # 「注解是什么」类：话题无实质
        if topic in {"是什么", "什么", "什么意思", "意思", "圣经"} or topic.endswith("是什么"):
            continue
        # 话题本身若是经节出处，交给经节注解规则
        try:
            from scripture.normalize import KIND_BOOK, parse_refs

            t_refs = parse_refs(topic, bible=bible, validate=False)
        except Exception:
            t_refs = []
        if t_refs and any(getattr(r, "kind", None) != KIND_BOOK for r in t_refs):
            continue
        return {
            "topic": topic,
            "book_label": None,
            "book_no": None,
            "span": m.group(0),
        }
    return None


def _plan_topic_notes(
    question: str,
    topic: str,
    *,
    book_label: Optional[str] = None,
    book_no: Optional[int] = None,
) -> Plan:
    from retrieval.topic_notes import clean_topic

    _ = book_label, book_no
    topic = clean_topic(topic) or (topic or "").strip()
    understanding = f"规则识别话题注解：{topic}"
    return Plan(
        main_type=QType.注解.value,
        source="topic_notes_rule",
        complex=False,
        subquestions=[SubQuestion(text=question, qtype=QType.注解.value)],
        understanding=understanding,
        locator=Locator(note_topic=topic),
    )


def _scripture_fragments(text: str, refs: list[Any]) -> list[str]:
    """只收出处片段，不含整句（否则「纯出处」恒真）。

    不用「书名后 N 字」滑动窗：会吞掉「这两处…有什么关系」等实质问句，
    且等长 frag 的 set 序曾导致剩余字数随进程抖动。
    """
    frags: list[str] = []
    for r in refs:
        raw = getattr(r, "raw", None)
        if raw:
            frags.append(str(raw))
            frags.append(traditional_to_simplified(str(raw)))
        try:
            lab = r.label()
            if lab:
                frags.append(str(lab))
                frags.append(traditional_to_simplified(str(lab)))
        except Exception:
            pass
    return frags


def _hymn_fragments(text: str, refs: HymnRefList) -> list[str]:
    frags: list[str] = []
    for r in refs:
        n = int(r.number)
        lab = SERIES_LABEL.get(r.series, r.series)
        frags.extend(
            [
                f"诗歌第{n}首",
                f"诗歌{n}首",
                f"诗歌第{n}",
                f"诗歌{n}",
                f"大本第{n}首",
                f"大本{n}",
                f"补充本第{n}首",
                f"补充本诗歌第{n}首",
                f"补充本{n}",
                f"诗歌附{n}",
                f"第{n}首诗歌",
                f"第{n}号诗歌",
                f"{lab}{n}",
                f"{lab} {n}",
                f"诗{n}首",
                f"诗第{n}首",
            ]
        )
    return frags


def _plan_scripture(question: str, labels: list[str]) -> Plan:
    joined = "；".join(labels)
    return Plan(
        main_type=QType.经文.value,
        source="scripture_rule",
        complex=False,
        subquestions=[SubQuestion(text=question, qtype=QType.经文.value)],
        understanding=f"规则识别经文出处：{joined}",
        locator=Locator(scripture=joined),
    )


def _scripture_book_display(bible: Any, book_no: int, fallback: str = "") -> str:
    try:
        name = str(bible.book_name(int(book_no)) or "").strip()
        if name:
            return name
    except Exception:
        pass
    return str(fallback or "").strip() or f"第{book_no}卷"


def scripture_oob_message(ref: Any, bible: Any) -> Optional[str]:
    """书名+章节能解析、但章/节超出 bible_data 时返回提示文案；合法则 None。

    措辞对齐注解越界：「X 只有 N …，没有第 M …」。
    """
    if bible is None or ref is None:
        return None
    from scripture.normalize import (
        KIND_BOOK,
        KIND_CHAPTER,
        KIND_CHAPTER_RANGE,
        KIND_CROSS,
        KIND_VERSE,
    )

    kind = getattr(ref, "kind", None) or ""
    book_no = int(getattr(ref, "book_no", 0) or 0)
    if book_no <= 0:
        return None
    book = _scripture_book_display(bible, book_no, getattr(ref, "book", "") or "")
    n_ch = int(bible.chapter_count(book_no) or 0)

    if kind == KIND_BOOK:
        return None

    if kind in {KIND_CHAPTER, KIND_CHAPTER_RANGE}:
        ch = int(getattr(ref, "chapter", 0) or 0)
        end_ch = int(getattr(ref, "end_chapter", ch) or ch)
        bad = ch if not bible.chapter_exists(book_no, ch) else (
            end_ch if (end_ch != ch and not bible.chapter_exists(book_no, end_ch)) else None
        )
        if bad is not None:
            return f"{book}只有{n_ch}章，没有第{bad}章"
        return None

    if kind == KIND_CROSS:
        ch1 = int(getattr(ref, "chapter", 0) or 0)
        ch2 = int(getattr(ref, "end_chapter", ch1) or ch1)
        v1 = int(getattr(ref, "v_start", 0) or 0)
        v2 = int(getattr(ref, "v_end", 0) or 0)
        if not bible.chapter_exists(book_no, ch1):
            return f"{book}只有{n_ch}章，没有第{ch1}章"
        if not bible.chapter_exists(book_no, ch2):
            return f"{book}只有{n_ch}章，没有第{ch2}章"
        if not bible.verse_exists(book_no, ch1, v1):
            vc = int(bible.verse_count(book_no, ch1) or 0)
            return f"{book}第{ch1}章只有{vc}节，没有第{v1}节"
        if not bible.verse_exists(book_no, ch2, v2):
            vc = int(bible.verse_count(book_no, ch2) or 0)
            return f"{book}第{ch2}章只有{vc}节，没有第{v2}节"
        return None

    # verse_range / 其它按节
    ch = int(getattr(ref, "chapter", 0) or 0)
    v1 = int(getattr(ref, "v_start", 0) or 0)
    v2 = int(getattr(ref, "v_end", v1) or v1)
    if not bible.chapter_exists(book_no, ch):
        return f"{book}只有{n_ch}章，没有第{ch}章"
    vc = int(bible.verse_count(book_no, ch) or 0)
    if v1 > 0 and not bible.verse_exists(book_no, ch, v1):
        return f"{book}第{ch}章只有{vc}节，没有第{v1}节"
    if v2 > 0 and v2 != v1 and not bible.verse_exists(book_no, ch, v2):
        return f"{book}第{ch}章只有{vc}节，没有第{v2}节"
    return None


def _plan_hymn(question: str, refs: HymnRefList) -> Plan:
    first = refs[0]
    hrefs = [
        {
            "series": r.series,
            "number": int(r.number),
            "fallback": bool(r.fallback),
            "exists": bool(r.exists),
            "explicit_series": bool(r.explicit_series),
        }
        for r in refs
    ]
    notes: list[str] = []
    if refs.truncated:
        notes.append("识别到的首数较多，已按上限截断。")
    for r in refs:
        if r.fallback:
            notes.append(f"大本没有第{r.number}首，显示的是补充本第{r.number}首。")
    understanding = f"规则识别诗歌首数：{format_hymn_refs(refs)}"
    if notes:
        understanding += "；" + "；".join(notes)
    return Plan(
        main_type=QType.诗歌.value,
        source="hymn_rule",
        complex=False,
        subquestions=[SubQuestion(text=question, qtype=QType.诗歌.value)],
        understanding=understanding,
        locator=Locator(hymn_series=first.series, hymn_number=int(first.number)),
        hymn_refs=hrefs,
    )


def _plan_lyrics_single(question: str, match: dict[str, Any]) -> Plan:
    series = match.get("series_code") or match.get("series") or "big"
    # find_lyrics 返回 ES 名在 series、逻辑码在 series_code
    from hymn.catalog import ES_TO_SERIES

    if series in ES_TO_SERIES:
        logical = ES_TO_SERIES[series]
    elif series in SERIES_TO_ES:
        logical = series
    else:
        logical = "big"
    num = int(match.get("hymn_number") or 0)
    return Plan(
        main_type=QType.诗歌.value,
        source="lyrics_rule",
        complex=False,
        subquestions=[SubQuestion(text=question, qtype=QType.诗歌.value)],
        understanding=(
            f"按歌词匹配：{SERIES_LABEL.get(logical, logical)}第{num}首"
        ),
        locator=Locator(hymn_series=logical, hymn_number=num),
        hymn_refs=[
            {
                "series": logical,
                "number": num,
                "fallback": False,
                "exists": True,
                "explicit_series": True,
                "from_lyrics": True,
            }
        ],
    )


def _candidate_row(m: dict[str, Any]) -> dict[str, Any]:
    from hymn.catalog import ES_TO_SERIES

    series = m.get("series_code") or m.get("series") or ""
    if series in ES_TO_SERIES:
        logical = ES_TO_SERIES[series]
        series_zh = SERIES_TO_ES.get(logical, series)
    elif series in SERIES_TO_ES:
        logical = series
        series_zh = SERIES_TO_ES[series]
    else:
        logical = series
        series_zh = series
    snip = str(m.get("snippet") or "")
    return {
        "series": logical,
        "series_zh": series_zh,
        "hymn_number": int(m.get("hymn_number") or 0),
        "name": str(m.get("name") or ""),
        "unit_label": str(m.get("unit_label") or ""),
        "snippet": snip[:60],
        "snippet_len": len(snip),
        "match_type": m.get("match_type"),
    }


def apply_rule_plan(
    question_for_refs: str,
    question_orig: str,
    deps: Any,
    *,
    bible: Any = None,
) -> RuleOutcome:
    """生命读经 / 节期纲目 → 经文 → 诗歌首数 → 歌词。返回是否短路 / 早退。"""
    cfg = _cfg(deps)
    out = RuleOutcome()
    if not bool(cfg.get("rule_preplan_enabled", True)):
        return out

    request_words = list(cfg.get("rule_request_words") or [])
    block_keywords = list(cfg.get("rule_block_keywords") or [])
    residual_max = int(cfg.get("rule_pure_residual_max", 4))
    bible = bible if bible is not None else getattr(deps, "bible", None)

    # ---- 0 生命读经（须含「生命读经」+唯一书名+篇号；先于经文以免书名被经文规则吞掉）----
    # 汇集放在生命读经/节期/注解/经文/诗歌之后，避免抢占已有定向通道。
    life_hit = match_life_locator(question_for_refs)
    if life_hit:
        book_title, msg_n, aliases = life_hit
        out.rule_hits.append(
            {
                "kind": "life",
                "book_title": book_title,
                "message_number": msg_n,
                "aliases": aliases,
            }
        )
        frags = _life_fragments(question_for_refs, book_title, msg_n, aliases)
        # block 表含「生命读经」是挡经文纯出处；此处去掉以免永远不纯
        life_blocks = [k for k in block_keywords if k != "生命读经"]
        # 纯度检查用与匹配相同的规范化串（含 OpenCC 繁转简、去空白）
        norm_q = _normalize_life_question(question_for_refs)
        if is_pure_citation(
            norm_q,
            frags,
            request_words=request_words,
            block_keywords=life_blocks,
            residual_max=residual_max,
            kind="life",
        ):
            out.plan = _plan_life(question_for_refs, book_title, msg_n)
            out.skip_llm = True
            return out

    # ---- 0a 生命读经歧义书名（约翰/哥林多/…）→ 选项提示，不走默认题型 ----
    life_amb = resolve_life_ambiguous(question_for_refs, deps=deps)
    if life_amb:
        bare = str(life_amb.get("bare") or "")
        out.rule_hits.append(
            {
                "kind": "life_ambiguous",
                "bare": bare,
                "options": list(life_amb.get("options") or []),
                "message_number": life_amb.get("message_number"),
            }
        )
        out.plan = Plan(
            main_type=QType.生命读经.value,
            source="life_rule",
            complex=False,
            subquestions=[
                SubQuestion(text=question_for_refs, qtype=QType.生命读经.value)
            ],
            understanding=str(life_amb["message"]),
        )
        out.skip_llm = True
        out.early_done = True
        out.answer_text = str(life_amb["message"])
        return out

    # ---- 0b 节期纲目（年 + 特会别名 + 篇号）----
    feast_hit = match_feast_locator(question_for_refs, deps=deps)
    if feast_hit:
        year, mc, fname, msg_n, aliases = feast_hit
        out.rule_hits.append(
            {
                "kind": "feast",
                "feast_year": year,
                "feast_month": mc,
                "feast_name": fname,
                "message_number": msg_n,
                "aliases": aliases,
            }
        )
        frags = _feast_fragments(question_for_refs, year, fname, msg_n, aliases)
        feast_blocks = [k for k in block_keywords if k not in {"节期", "纲目", "特会"}]
        norm_q = _normalize_life_question(question_for_refs)
        if is_pure_citation(
            norm_q,
            frags,
            request_words=request_words,
            block_keywords=feast_blocks,
            residual_max=residual_max,
            kind="life",  # 复用去第/篇/数字外壳
        ):
            out.plan = _plan_feast(question_for_refs, year, mc, fname, msg_n)
            out.skip_llm = True
            return out

    # ---- 0b' 歧义「全时间训练」：按 feasts.json 该年场数判断 ----
    ftta = resolve_ftta_ambiguous(question_for_refs, deps=deps)
    if ftta:
        year = int(ftta["year"])
        if ftta["status"] in {"ask", "none"}:
            out.rule_hits.append(
                {"kind": "feast_ftta_ambiguous", "year": year, "status": ftta["status"]}
            )
            out.plan = Plan(
                main_type=QType.节期纲目.value,
                source="feast_rule",
                complex=False,
                subquestions=[
                    SubQuestion(text=question_for_refs, qtype=QType.节期纲目.value)
                ],
                understanding=str(ftta["message"]),
            )
            out.skip_llm = True
            out.early_done = True
            out.answer_text = str(ftta["message"])
            return out
        if ftta["status"] == "ok":
            mc = str(ftta["month_code"])
            fname = str(ftta["feast_name"])
            msg_n = int(ftta["message_number"])
            aliases = list(ftta.get("aliases") or [])
            scope_note = str(ftta.get("scope_note") or "")
            out.rule_hits.append(
                {
                    "kind": "feast",
                    "feast_year": year,
                    "feast_month": mc,
                    "feast_name": fname,
                    "message_number": msg_n,
                    "aliases": aliases,
                    "ftta_ambiguous": True,
                    "scope_note": scope_note,
                }
            )
            frags = _feast_fragments(question_for_refs, year, fname, msg_n, aliases)
            frags.append(_FTTA_AMBIGUOUS)
            feast_blocks = [k for k in block_keywords if k not in {"节期", "纲目", "特会"}]
            norm_q = _normalize_life_question(question_for_refs)
            if is_pure_citation(
                norm_q,
                frags,
                request_words=request_words,
                block_keywords=feast_blocks,
                residual_max=residual_max,
                kind="life",
            ):
                out.plan = _plan_feast(
                    question_for_refs,
                    year,
                    mc,
                    fname,
                    msg_n,
                    scope_note=scope_note,
                )
                out.skip_llm = True
                return out

    # ---- 0c 注解：话题注解（无经节套话）→ 单节注N → 注解+经节；纯经节仍归经文 ----
    topic_hit = match_topic_notes(question_for_refs, bible=bible)
    if topic_hit:
        topic = str(topic_hit["topic"])
        book_label = topic_hit.get("book_label")
        book_no = topic_hit.get("book_no")
        out.rule_hits.append(
            {
                "kind": "topic_notes",
                "topic": topic,
                "book_label": book_label,
                "book_no": book_no,
            }
        )
        out.plan = _plan_topic_notes(
            question_for_refs,
            topic,
            book_label=book_label,
            book_no=book_no,
        )
        out.skip_llm = True
        return out

    single_note = match_single_note(question_for_refs, bible=bible)
    if single_note:
        note_refs, note_num, note_span = single_note
        labels = [r.label() for r in note_refs]
        out.rule_hits.append(
            {
                "kind": "notes",
                "labels": labels,
                "n": len(note_refs),
                "note_num": note_num,
            }
        )
        frags = (
            _scripture_fragments(question_for_refs, note_refs)
            + list(_NOTE_MARKERS)
            + [note_span, f"注{note_num}", f"注释{note_num}", f"脚注{note_num}", f"第{note_num}条注解"]
        )
        note_blocks = [k for k in block_keywords if k not in _NOTE_MARKERS]
        if is_pure_citation(
            question_for_refs,
            frags,
            request_words=request_words,
            block_keywords=note_blocks,
            residual_max=residual_max,
            kind="notes",
        ):
            ref0 = note_refs[0]
            if bible is not None:
                try:
                    fns = bible.footnotes(
                        int(ref0.book_no),
                        int(ref0.chapter),
                        int(ref0.v_start),
                    )
                except Exception:
                    fns = []
                total = len(fns or [])
                if note_num > total:
                    out.plan = _plan_notes(question_for_refs, labels, note_num=note_num)
                    out.skip_llm = True
                    out.early_done = True
                    out.answer_text = f"{labels[0]} 只有 {total} 条注解，没有第{note_num}条"
                    return out
            out.plan = _plan_notes(question_for_refs, labels, note_num=note_num)
            out.skip_llm = True
            return out

    note_refs = match_notes_refs(question_for_refs, bible=bible)
    if note_refs:
        labels = [r.label() for r in note_refs]
        out.rule_hits.append({"kind": "notes", "labels": labels, "n": len(note_refs)})
        frags = _scripture_fragments(question_for_refs, note_refs) + list(_NOTE_MARKERS)
        note_blocks = [k for k in block_keywords if k not in _NOTE_MARKERS]
        if is_pure_citation(
            question_for_refs,
            frags,
            request_words=request_words,
            block_keywords=note_blocks,
            residual_max=residual_max,
            kind="notes",
        ):
            out.plan = _plan_notes(question_for_refs, labels)
            out.skip_llm = True
            return out

    # ---- 1 经文 ----
    from scripture.normalize import parse_refs, preprocess_ref_text

    # 先无校验解析：识别书名+章节；再对纯出处做越界提示（避免 validate 滤掉后掉进默认检索）
    try:
        s_refs_raw = parse_refs(question_for_refs, bible=bible, validate=False)
    except Exception:
        s_refs_raw = []
    try:
        s_refs = parse_refs(question_for_refs, bible=bible, validate=bible is not None)
    except Exception:
        s_refs = []
    if s_refs_raw or s_refs:
        use_refs = s_refs or s_refs_raw
        labels = [r.label() for r in use_refs]
        hit = {"kind": "scripture", "labels": labels, "n": len(use_refs)}
        out.rule_hits.append(hit)
        frags = _scripture_fragments(question_for_refs, use_refs)
        # 纯度：原文与 preprocess 后各试一次（「第30章」→「三十章」）
        norm_q = preprocess_ref_text(question_for_refs)
        pure = is_pure_citation(
            question_for_refs,
            frags,
            request_words=request_words,
            block_keywords=block_keywords,
            residual_max=residual_max,
            kind="scripture",
        ) or (
            norm_q != question_for_refs
            and is_pure_citation(
                norm_q,
                frags,
                request_words=request_words,
                block_keywords=block_keywords,
                residual_max=residual_max,
                kind="scripture",
            )
        )
        if pure:
            if bible is not None and s_refs_raw:
                for r in s_refs_raw:
                    tip = scripture_oob_message(r, bible)
                    if tip:
                        out.rule_hits.append(
                            {
                                "kind": "scripture_oob",
                                "label": r.label(),
                                "message": tip,
                            }
                        )
                        out.plan = _plan_scripture(question_for_refs, [r.label()])
                        out.skip_llm = True
                        out.early_done = True
                        out.answer_text = tip
                        return out
            if s_refs:
                out.plan = _plan_scripture(question_for_refs, [r.label() for r in s_refs])
                out.skip_llm = True
                return out
            # 无 bible 无法校验、且无合法 refs：不在此早退
            if bible is None and s_refs_raw:
                out.plan = _plan_scripture(question_for_refs, labels)
                out.skip_llm = True
                return out

    # ---- 2 诗歌首数 ----
    cat = get_catalog()
    try:
        cat.ensure_loaded()
    except Exception:
        pass
    try:
        h_refs = parse_hymn_refs(question_for_refs, catalog=cat)
    except Exception:
        h_refs = HymnRefList()
    if h_refs:
        out.rule_hits.append(
            {
                "kind": "hymn",
                "formatted": format_hymn_refs(h_refs),
                "n": len(h_refs),
                "truncated": bool(h_refs.truncated),
            }
        )
        frags = _hymn_fragments(question_for_refs, h_refs)
        if is_pure_citation(
            question_for_refs,
            frags,
            request_words=request_words,
            block_keywords=block_keywords,
            residual_max=residual_max,
            kind="hymn",
        ):
            out.plan = _plan_hymn(question_for_refs, h_refs)
            out.skip_llm = True
            return out

    # ---- 2b 汇集（主题书名/篇题列表；跳过模型；晚于生命读经/节期/经文/诗歌）----
    from collection.parse import match_collection_question

    coll_topic = match_collection_question(question_for_refs)
    # None=非汇集；""=汇集但主题空（提示请输入具体主题）
    if coll_topic is not None:
        out.rule_hits.append({"kind": "collection", "topic": coll_topic})
        tip_u = (
            f"规则识别汇集主题：{coll_topic}"
            if coll_topic
            else "规则识别汇集，主题为空"
        )
        out.plan = Plan(
            main_type=QType.汇集.value,
            source="collection_rule",
            complex=False,
            subquestions=[SubQuestion(text=question_for_refs, qtype=QType.汇集.value)],
            understanding=tip_u,
            locator=Locator(collection_topic=coll_topic),
        )
        out.skip_llm = True
        return out

    # ---- 2c 进展（A 正向 / B 剥修饰语 / C 问题中篇题；晚于汇集；零命中不短路）----
    from advance.parse import match_advance_question
    from advance.query import resolve_advance

    adv_topic = match_advance_question(question_for_refs)
    if adv_topic:
        adv_res = resolve_advance(
            question_for_refs,
            adv_topic,
            lookups=getattr(deps, "lookups", None) if deps else None,
        )
        if adv_res.hits:
            tip = adv_res.tip or (
                f"按篇题匹配：{adv_res.topic}"
                if adv_res.match_path != "C"
                else "问题中出现的篇题"
            )
            out.rule_hits.append(
                {
                    "kind": "advance",
                    "topic": adv_res.topic or adv_topic,
                    "hits": len(adv_res.hits),
                    "mode": adv_res.mode,
                    "match_path": adv_res.match_path,
                }
            )
            out.plan = Plan(
                main_type=QType.发展.value,
                source="advance_rule",
                complex=False,
                subquestions=[
                    SubQuestion(text=question_for_refs, qtype=QType.发展.value)
                ],
                understanding=tip,
                locator=Locator(advance_topic=adv_res.topic or adv_topic),
            )
            out.skip_llm = True
            return out

    # ---- 3 歌词（用原始输入）----
    # 非纯出处已命中经文/诗歌时：仅当「强档提示 + find_lyrics=found」才改走歌词；
    # too_short / too_common / not_found 仍交模型（保留 rule_hits）。
    q_lyrics = question_orig or question_for_refs
    lyrics_idx = getattr(deps, "lyrics_index", None)

    if out.rule_hits:
        from hymn.lyrics import find_lyrics, _first_hint_in, _hint_lists

        strong, _weak = _hint_lists()
        if _first_hint_in(q_lyrics, strong) is None:
            return out
        try:
            found = find_lyrics(q_lyrics, index=lyrics_idx) if lyrics_idx is not None else find_lyrics(q_lyrics)
        except Exception:
            return out
        status = str(found.get("status") or "not_found")
        matches = list(found.get("matches") or [])
        if status != "found" or not matches:
            # 不采纳歌词路径
            out.rule_hits.append(
                {"kind": "lyrics_skip", "status": status, "total": found.get("total"), "n_matches": len(matches)}
            )
            return out
        return _apply_lyrics_found(out, cfg, q_lyrics, status, matches)

    return _run_lyrics_primary(out, cfg, q_lyrics, cat, bible, lyrics_idx, deps)


def _apply_lyrics_found(
    out: RuleOutcome,
    cfg: dict[str, Any],
    q_lyrics: str,
    status: str,
    matches: list[dict[str, Any]],
) -> RuleOutcome:
    out.lyrics_status = status if len(matches) == 1 else "found_multi"
    out.rule_hits.append({"kind": "lyrics", "status": out.lyrics_status, "total": len(matches), "n_matches": len(matches)})
    if len(matches) == 1:
        out.plan = _plan_lyrics_single(q_lyrics, matches[0])
        out.skip_llm = True
        return out
    cands = [_candidate_row(m) for m in matches]
    out.early_done = True
    out.skip_llm = True
    out.awaiting_choice = True
    out.choose_candidates = cands
    lines = [str(cfg.get("lyrics_choose_preamble") or "找到多首可能的诗歌：")]
    for i, c in enumerate(cands, 1):
        lines.append(
            f"{i}. {c.get('series_zh') or c.get('series')} 第{c.get('hymn_number')}首"
            f"　{c.get('name') or ''}　「{c.get('snippet') or ''}」"
        )
    out.answer_text = "\n".join(lines)
    out.plan = Plan(
        main_type=QType.默认.value,
        source="lyrics_rule",
        understanding="歌词命中多首，待选择",
        subquestions=[SubQuestion(text=q_lyrics, qtype=QType.默认.value)],
    )
    return out


def _run_lyrics_primary(
    out: RuleOutcome,
    cfg: dict[str, Any],
    q_lyrics: str,
    cat: Any,
    bible: Any,
    lyrics_idx: Any,
    deps: Any = None,
) -> RuleOutcome:
    """无经文/诗歌命中时的歌词主路径（含 too_short / too_common）。"""
    from hymn.lyrics import (
        find_lyrics,
        lyric_intent,
        normalize_lyric_text,
        _cfg as _lyrics_cfg,
        _first_hint_in,
        _hint_lists,
    )

    stripped = normalize_lyric_text(q_lyrics, strip_hints=True)
    min_q = int((_lyrics_cfg() or {}).get("min_query_chars", 4))
    # 与 find_lyrics 一致：去提示后过短 → too_short（不调模型、不记 lyrics_rule 命中）
    if len(stripped) < min_q:
        out.lyrics_status = "too_short"
        out.early_done = True
        out.skip_llm = True
        out.answer_text = str(cfg.get("lyrics_too_short_message") or "请多给几个字。")
        # source 不用 lyrics_rule，避免格式负例短串被计为歌词命中
        out.plan = Plan(
            main_type=QType.默认.value,
            source="lyrics_too_short",
            understanding="歌词查询过短",
            subquestions=[SubQuestion(text=q_lyrics, qtype=QType.默认.value)],
        )
        return out

    try:
        intent = lyric_intent(q_lyrics, catalog=cat, bible=bible, index=lyrics_idx)
    except TypeError:
        try:
            intent = lyric_intent(q_lyrics, catalog=cat, bible=bible)
        except Exception:
            intent = False
    except Exception:
        intent = False

    try:
        found = find_lyrics(q_lyrics, index=lyrics_idx) if lyrics_idx is not None else find_lyrics(q_lyrics)
    except Exception:
        found = {"status": "not_found", "matches": [], "total": 0}
    status = str(found.get("status") or "not_found")
    matches = list(found.get("matches") or [])

    # intent 未覆盖「纯诗名」：title 命中可走歌词；若整句等于词条名且无强档提示 → 交模型
    if not intent:
        title_ms = [m for m in matches if str(m.get("match_type") or "") == "title"]
        exact = [m for m in title_ms if float(m.get("score") or 0) >= 1.0]
        use = exact or title_ms
        if status in {"found", "too_common"} and use:
            strong, _weak = _hint_lists()
            has_strong = _first_hint_in(q_lyrics, strong) is not None
            q_norm = _norm_name(stripped) if stripped else _norm_name(q_lyrics)
            lex = lexicon_norm_names(deps, cfg)
            if (q_norm in lex or _norm_name(q_lyrics) in lex) and not has_strong:
                return out
            return _apply_lyrics_found(out, cfg, q_lyrics, status, use)
        return out

    out.lyrics_status = status
    out.rule_hits.append({"kind": "lyrics", "status": status, "total": found.get("total"), "n_matches": len(matches)})

    if status == "too_short":
        out.early_done = True
        out.skip_llm = True
        out.answer_text = str(cfg.get("lyrics_too_short_message") or "请多给几个字。")
        out.plan = Plan(
            main_type=QType.默认.value,
            source="lyrics_rule",
            understanding="歌词查询过短",
            subquestions=[SubQuestion(text=q_lyrics, qtype=QType.默认.value)],
        )
        return out

    if status == "too_common":
        out.early_done = True
        out.skip_llm = True
        out.answer_text = str(cfg.get("lyrics_too_common_message") or "命中太多，请再补几个字。")
        out.plan = Plan(
            main_type=QType.默认.value,
            source="lyrics_rule",
            understanding="歌词命中过多",
            subquestions=[SubQuestion(text=q_lyrics, qtype=QType.默认.value)],
        )
        return out

    if status == "found" and matches:
        return _apply_lyrics_found(out, cfg, q_lyrics, status, matches)

    out.lyrics_status = "not_found"
    return out
