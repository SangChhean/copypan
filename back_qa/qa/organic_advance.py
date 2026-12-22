# -*- coding: utf-8 -*-
"""
「生机关联的进展」识别与输出。

资料：back_qa/qa_data/organic_advance.json（list，每条 name=词条、title=文章名、content=整篇纲目）。
一个 name 只对应一篇 title；同一 title 可以有多个 name（如「帐幕」「圣殿」→「帐幕与殿」）。

写法统一（_normalize，问题与词条都先这样处理再匹配）：
  简体化 → 删空格/引号/书名号/括号/破折号/间隔号（句读标点保留）
  → 之→的、藉→借、惟→唯、祂→他 → 删掉所有「的」。
  所以「基督的身体」「基督身体」「基督之身体」「《基督的身体》」等同。

默认与相关（仅中文）：
  命中词条所属的文章 = 默认；
  命中词条（统一写法后）≥ 2 字时，其他文章的标题或任一词条包含它 → 相关；
  相关超过 MAX_RELATED 篇说明词条太宽泛，只给默认；单字词条不加相关。
  prefilter 返回 groups（每个命中词条一组），交给 Haiku 每组最多选一篇。

两个条件都满足才输出纲目（拿不准一律走正常问答）：
  1. 问题里有触发词，且不是只有触发词（prefilter）；
  2. 有「问进展」的语义：Haiku 须从问题中摘出表达问进展的原话，由程序核查（judge / check_evidence）。
修改触发词、提示词或识别逻辑后，必须跑 back_qa/scripts/check_organic_advance_live.py 的固定测试集。

对外：
- prefilter(question)                   本地关键词预筛（零成本）
- judge(question, pre, call_llm)        Haiku 语义判断（失败一律返回 None，调用方照原流程）
- format_articles(titles, ...)          按 markdown 段落格式输出纲目原文
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Awaitable, Callable

from back_qa.qa.translation_service import to_simplified, to_traditional

logger = logging.getLogger("qa")

DATA_PATH = Path(__file__).resolve().parents[1] / "qa_data" / "organic_advance.json"

MAX_ARTICLES = 3
MAX_RELATED = 7
JUDGE_TIMEOUT_S = float(os.environ.get("QA_ORGANIC_JUDGE_TIMEOUT", "8"))
JUDGE_MAX_TOKENS = 400
# 这个判断打开思考（最省档位）：固定测试集各跑两遍，打开 75/75、75/75，关闭 73/75、74/75；
# 平均约慢 0.6 秒。设为 0 可关闭。其他用 Haiku 的步骤不受影响
JUDGE_THINKING = os.environ.get("QA_ORGANIC_JUDGE_THINKING", "1") != "0"
JUDGE_THINKING_MAX_TOKENS = 4000  # 含思考；按实际用量计费
JUDGE_THINKING_KWARGS = {"extra_body": {
    "thinking": {"type": "adaptive"}, "output_config": {"effort": "low"},
}}
TRUNCATED_NOTE = "（本次最多输出 3 篇，其余词条请分开提问。）"

# 先显示简要、可展开完整内容：正文里插入两个看不见的标记（前端据此折叠；英文字符，转繁体不变）
OA_MORE_MARK = "<!--OA_MORE-->"  # 截断处：简要部分之后、展开部分之前
OA_END_MARK = "<!--OA_END-->"    # 这篇正文最后
BRIEF_CHARS = 1500               # 简要部分最多字数（正文纯文字，含换行，不含标题行）
MIN_REST_CHARS = 300             # 截断后剩余不足此数 → 不截断

# 词条的排除词：词条的这一处落在任一排除词之内时，这一处不算命中（排除词同样先统一写法）
TERM_EXCLUDE: dict[str, list[str]] = {
    "信": ["信息", "相信", "书信", "信徒"],
    "约": ["新约", "旧约", "约翰", "约壹", "约贰", "约叁", "约伯", "约书亚", "约拿", "约珥", "约瑟", "约柜", "约但"],
    # 「在职事中的进展」「职事信息中」只是说范围，不是问「新约的职事」
    #（「新约的职事」「时代的职事」是更长的词条，会先占位，不受影响）
    "职事": ["在职事中", "在职事里", "在职事上", "职事中", "职事里", "职事信息"],
    # 「在主的恢复中」同理只是说范围（「主恢复的道路」等更长的词条先占位，不受影响）
    "主的恢复": ["在主的恢复中", "在主的恢复里", "主的恢复中", "主的恢复里"],
    "恢复": ["在恢复中", "恢复中", "恢复里"],
}

# 这些词条紧跟在别的词条后面时只是在说前一个主题（「那灵的启示」「复活的真理」问的是那灵、复活），
# 不另立一组；单独出现、或属于更长的词条（「神圣的启示」）时照常命中
FOLLOWER_TERMS: list[str] = ["启示", "真理"]

# Haiku 摘中文证据时偶尔会在开头多加的虚词；比对前去掉（只去这几个，不放宽其他字）
EVIDENCE_LEADING: list[str] = ["关于", "对于", "在", "对"]

# 证据里 Haiku 会互换的问法；只在「允许漏字」的比对里统一成同一个词
_HOW_RE = re.compile("怎样|怎么|如何")
MIN_REST_RELAXED = 2  # 靠「允许漏字」通过的证据，去掉触发词和中性词后至少剩几个字

# 「〈书卷〉的结晶意义」问的是那一卷书，不是「圣经的结晶意义」这项真理
BOOK_CONTENT_TERM = "结晶意义"
_BOOKS = (
    "创世记 出埃及记 利未记 民数记 申命记 约书亚记 士师记 路得记 撒母耳记上 撒母耳记下 撒母耳记 列王纪上 列王纪下 列王纪 "
    "历代志上 历代志下 历代志 以斯拉记 尼希米记 以斯帖记 约伯记 诗篇 箴言 传道书 雅歌 以赛亚书 耶利米书 耶利米哀歌 "
    "以西结书 但以理书 何西阿书 约珥书 阿摩司书 俄巴底亚书 约拿书 弥迦书 那鸿书 哈巴谷书 西番雅书 哈该书 撒迦利亚书 玛拉基书 "
    "马太福音 马可福音 路加福音 约翰福音 使徒行传 罗马书 哥林多前书 哥林多后书 哥林多书 加拉太书 以弗所书 腓立比书 歌罗西书 "
    "帖撒罗尼迦前书 帖撒罗尼迦后书 帖撒罗尼迦书 提摩太前书 提摩太后书 提摩太书 提多书 腓利门书 希伯来书 雅各书 "
    "彼得前书 彼得后书 彼得书 约翰一书 约翰二书 约翰三书 约翰壹书 约翰贰书 约翰叁书 约翰书信 犹大书 启示录"
).split()
# 两个字以上的简称
_BOOK_ABBRS = (
    "撒上 撒下 王上 王下 代上 代下 林前 林后 帖前 帖后 提前 提后 彼前 彼后 约壹 约贰 约叁 约一 约二 约三 哀歌 行传"
).split()
# 单字简称容易是别的词的一部分，前面须是句首、标点或下列虚词
_BOOK_CHARS = "创出利民申书士得拉尼斯伯诗箴传歌赛耶哀结但何珥摩俄拿弥鸿哈番该亚玛太可路约徒罗加弗腓西多门来雅犹启"
_BOOK_CHAR_BEFORE = "，。？！；：、,.?!;:在对和与及从到论讲于"

# 证据核查（check_evidence）用的名单，可随时补充；比对前统一写法，先去长词再去短词。
# 证据去掉触发词、以下两份名单、年份和标点之后没有剩余 → 这句话没有在问进展。
# 问方法、定义、身份、介绍、意义、出处、内容的说法
NON_PROGRESSION: list[str] = [
    "如何作", "怎样作", "怎么作", "如何做", "怎样做", "怎么做",
    "如何成为", "怎样成为", "怎么成为", "如何才能", "怎样才能", "怎么才能",
    "什么是", "是什么", "是什么意思", "什么意思", "是谁", "介绍", "谈谈",
    "有什么意义", "有何意义", "意义", "有什么重要", "有什么重要性", "重要性",
    "哪里说到", "哪里讲到", "在哪里", "哪里", "哪本书", "哪篇信息", "出处", "说到", "讲到",
    "如何讲", "怎样讲", "怎么讲", "如何说", "怎样说", "怎么说", "讲了什么", "说了什么", "讲什么", "说什么",
]
# 只表示范围、人物或时间，本身不表示进展
NEUTRAL: list[str] = [
    "倪柝声弟兄", "李常受弟兄", "倪柝声", "李常受", "倪弟兄", "李弟兄",
    "倪文集", "李文集", "文集", "职事信息", "职事", "信息",
    "早期", "晚期", "早年", "晚年", "第一阶段", "第二阶段", "第三阶段", "第四阶段", "高峰阶段",
    "请", "一下", "关于", "对于", "在", "中", "里", "和", "与", "及", "对", "吗", "呢",
]

# 证据里出现任一就判无效：问的是历史、生平或近况，不是职事中的看见如何推进（宁可走正常问答）
EVIDENCE_BLOCK: list[str] = ["历史", "一生", "生平", "近几年", "最近", "这几年"]
EVIDENCE_BLOCK_EN: list[str] = ["history", "life story", "biography", "recently", "in recent years"]

# Haiku 判断的「是什么在发展」（progression_subject）：只有这一类才可能是进展
PROGRESSION_SUBJECT = "职事中的看见"

# 英文：只表示范围、人物的词（整词匹配、不区分大小写，先长后短；所有格 's 一并去掉）
NEUTRAL_EN: list[str] = [
    "in the ministry", "the ministry", "ministry",
    "Watchman Nee", "Witness Lee", "Brother Nee", "Brother Lee", "Nee", "Lee",
    "of", "the", "in", "on", "about", "and", "to", "from", "a", "an", "please", "truth",
]
# 英文：问定义、方法、身份、介绍、意义、出处的说法（匹配方式同上）
NON_PROGRESSION_EN: list[str] = [
    "what is", "what are", "what does", "what do", "mean", "meaning",
    "how can i", "how can we", "how do i", "how do we", "how to", "how should", "can i", "be", "become",
    "where does", "where do", "where is", "where", "which book", "which message",
    "who is", "who are", "introduce", "tell me about",
    "talk about", "talks about", "say about", "says about", "speak about",
    "importance", "important", "significance",
]
_EVIDENCE_STRIP_EN_RE = re.compile(
    r"\b(?:"
    + "|".join(
        re.escape(w.lower()) for w in sorted([*NEUTRAL_EN, *NON_PROGRESSION_EN], key=len, reverse=True)
    )
    + r")\b(?:'s\b)?"
)

# 句读标点（写法统一时保留，判断「有没有剩余文字」时去掉）与空白
_PUNCT_SPACE_RE = re.compile(r"[，。？！；：、,.?!;:\s]+")
_YEAR_RE = re.compile(r"\d{2,4}年?")

# 中日韩文字（含扩展 A、兼容汉字、假名、谚文）
_CJK_RE = re.compile(r"[㐀-䶿一-鿿豈-﫿぀-ヿ가-힯]")


_STRIP_CHARS = (
    " \u3000"
    "「」『』《》〈〉"
    "\u201c\u201d\u2018\u2019\"'"
    "（）()【】[]"
    "\u2014\u2013-\u2010"
    "\u00b7\u2022\u30fb"
)
_STRIP_TABLE = {ord(c): None for c in _STRIP_CHARS}
_REPLACE_TABLE = {ord("之"): "的", ord("藉"): "借", ord("惟"): "唯", ord("祂"): "他"}


def _unify_quotes(s: str) -> str:
    """
    双引号 → 「」，单引号 ‘ ’ → 『』（不成对的也换）。
    问题交给 Haiku 之前先换：Haiku 照抄原话时会把 “ ” 写成 "，使 JSON 损坏。
    英文的撇号（God’s、overcomers’）不是引号，保留。
    """
    s = s or ""
    out: list[str] = []
    straight_open = False
    single_open = False
    for i, c in enumerate(s):
        if c == '"':
            straight_open = not straight_open
            c = "「" if straight_open else "」"
        elif c == "\u201c":
            c = "「"
        elif c == "\u201d":
            c = "」"
        elif c == "\u2018":
            single_open = True
            c = "『"
        elif c == "\u2019":
            after_latin = i > 0 and s[i - 1].isascii() and s[i - 1].isalnum()
            before_latin = i + 1 < len(s) and s[i + 1].isascii() and s[i + 1].isalnum()
            if not after_latin or (single_open and not before_latin):
                single_open = False
                c = "』"
        out.append(c)
    return "".join(out)


def _normalize_en(s: str) -> str:
    """英文比对用：去引号、统一撇号、小写、合并空白。"""
    t = re.sub("[「」『』]", "", _unify_quotes(s)).replace("\u2019", "'")
    return " ".join(t.lower().split())


def _words_en(s: str) -> set[str]:
    """英文问题 / 证据里的词（小写、去标点；God's 算一个词）。"""
    return set(re.findall(r"[a-z0-9]+(?:'[a-z0-9]+)*", _normalize_en(s)))


def _normalize(s: str) -> str:
    """写法统一：简体化 → 删符号 → 之/藉/惟/祂 换字 → 删「的」。"""
    t = to_simplified(s or "")
    t = t.translate(_STRIP_TABLE)
    t = t.translate(_REPLACE_TABLE)
    return t.replace("的", "")


# ---------------------------------------------------------------------------
# 资料加载（模块加载时读入一次）
# ---------------------------------------------------------------------------

def _load_entries(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"organic_advance 资料格式错误（应为 list）：{path}")
    out: list[dict] = []
    for item in data:
        name = str(item.get("name", "")).strip()
        title = str(item.get("title", "")).strip()
        content = str(item.get("content", ""))
        if name and title and content.strip():
            out.append({"name": name, "title": title, "content": content})
    return out


ENTRIES: list[dict] = _load_entries(DATA_PATH)

# title → content（同一 title 的 content 相同，取首条）；保持资料顺序
TITLE_CONTENT: dict[str, str] = {}
# title → 对应的全部 name（资料顺序）
TITLE_NAMES: dict[str, list[str]] = {}
# name → 对应的全部 title（资料顺序）
NAME_TITLES: dict[str, list[str]] = {}
for _e in ENTRIES:
    TITLE_CONTENT.setdefault(_e["title"], _e["content"])
    _names = TITLE_NAMES.setdefault(_e["title"], [])
    if _e["name"] not in _names:
        _names.append(_e["name"])
    _titles = NAME_TITLES.setdefault(_e["name"], [])
    if _e["title"] not in _titles:
        _titles.append(_e["title"])

ALL_TITLES: list[str] = list(TITLE_CONTENT.keys())

# 统一写法后的词条 → titles（资料顺序）；→ 第一个原词条（作 group 的 term）
NORM_NAME_TITLES: dict[str, list[str]] = {}
NORM_NAME_TERM: dict[str, str] = {}
for _e in ENTRIES:
    _n = _normalize(_e["name"])
    if not _n:
        continue
    NORM_NAME_TERM.setdefault(_n, _e["name"])
    _ts = NORM_NAME_TITLES.setdefault(_n, [])
    if _e["title"] not in _ts:
        _ts.append(_e["title"])

# 每篇文章用于找「相关」的统一写法：标题 + 全部词条
_TITLE_NORM_KEYS: dict[str, list[str]] = {
    t: [_normalize(t)] + [_normalize(n) for n in TITLE_NAMES.get(t, [])] for t in ALL_TITLES
}

# 按长度从长到短，长度相同按资料顺序
_NAMES_BY_LEN: list[str] = sorted(NORM_NAME_TITLES.keys(), key=len, reverse=True)

# 排除词表也统一写法
_TERM_EXCLUDE_NORM: dict[str, list[str]] = {
    _normalize(k): [_normalize(w) for w in v] for k, v in TERM_EXCLUDE.items()
}


_BOOK_NAMES_NORM: list[str] = sorted(
    {_normalize(n) for n in [*_BOOKS, *_BOOK_ABBRS]}
    # 去掉末尾的「福音、书、记」也是常用说法：约翰、以弗所、创世
    | {re.sub("(?:福音|书|记)$", "", _normalize(n)) for n in _BOOKS},
    key=len, reverse=True,
)
_BOOK_CONTENT_NORM = _normalize(BOOK_CONTENT_TERM)


def _book_before(text: str, pos: int) -> int:
    """text[:pos] 以圣经书卷名（或简称）结尾时返回它的长度，否则 0。"""
    head = text[:pos]
    for name in _BOOK_NAMES_NORM:
        if head.endswith(name):
            return len(name)
    if head and head[-1] in _BOOK_CHARS and (len(head) == 1 or head[-2] in _BOOK_CHAR_BEFORE):
        return 1
    return 0


def _in_excluded_word(text: str, pos: int, term: str) -> bool:
    """text[pos:pos+len(term)] 这一处词条是否整个落在 TERM_EXCLUDE[term] 的某个排除词之内。"""
    end = pos + len(term)
    for word in _TERM_EXCLUDE_NORM.get(term, []):
        start = 0
        while True:
            w = text.find(word, start)
            if w < 0 or w > pos:
                break
            if w <= pos and end <= w + len(word):
                return True
            start = w + 1
    return False


# 证据核查时要去掉的词（统一写法后，长词在前）
_EVIDENCE_STRIP: list[str] = sorted(
    {_normalize(w) for w in [*NORM_NAME_TITLES, *NON_PROGRESSION, *NEUTRAL]} - {""},
    key=lambda w: (-len(w), w),
)


def _candidate(title: str) -> dict:
    return {"title": title, "names": list(TITLE_NAMES.get(title, []))}


def _related_titles(norm_term: str, defaults: list[str]) -> list[str]:
    """标题或任一词条（统一写法后）包含 norm_term 的其他文章；单字或超过 MAX_RELATED 篇 → []。"""
    if len(norm_term) < 2:
        return []
    related = [
        t for t in ALL_TITLES
        if t not in defaults and any(norm_term in k for k in _TITLE_NORM_KEYS[t])
    ]
    return related if len(related) <= MAX_RELATED else []


# ---------------------------------------------------------------------------
# 1. 预筛
# ---------------------------------------------------------------------------

def prefilter(question: str) -> dict | None:
    """
    本地预筛：
    - 无中日韩文字 → 视为英文：{"lang":"en","candidates": 全部文章}（不分组）
    - 中文：在统一写法后的问题中找词条（长词优先，同长度从左到右，已被覆盖的位置不再匹配）；
      无命中 → None；去掉词条和标点后没有剩余文字（只输入了词条，没有问什么）→ None；有 →
      {"lang":"zh","traditional":bool,
       "groups":[{"term":原词条,"default":[title],"related":[title,...]}],  # 按在问题中出现的先后
       "candidates":[{"title","names"}]}                                    # 各组 title 去重合并
    """
    q = question or ""
    if not _CJK_RE.search(q):
        return {"lang": "en", "candidates": [_candidate(t) for t in ALL_TITLES]}

    q_norm = _normalize(q)
    covered = [False] * len(q_norm)
    hits: list[tuple[int, str]] = []  # (位置, 统一写法后的词条)
    # 长词优先；同样长度的词条按在问题中的位置从左到右占位
    #（如「圣经结晶意义」：「圣经结晶」在左，先于「结晶意义」）
    for length in sorted({len(n) for n in _NAMES_BY_LEN}, reverse=True):
        found: list[tuple[int, str]] = []
        for name in _NAMES_BY_LEN:
            if len(name) != length:
                continue
            start = 0
            while True:
                pos = q_norm.find(name, start)
                if pos < 0:
                    break
                start = pos + 1
                if _in_excluded_word(q_norm, pos, name):
                    continue
                found.append((pos, name))
        found.sort(key=lambda h: h[0])  # sort 稳定：同一位置仍按资料顺序
        for pos, name in found:
            end = pos + len(name)
            if not any(covered[pos:end]):
                # 「以弗所书的结晶意义」不算命中；书卷名也占位，免得其中的「福音」「启示」被当成词条
                book = _book_before(q_norm, pos) if name == _BOOK_CONTENT_NORM else 0
                for i in range(pos - book, end):
                    covered[i] = True
                if not book:
                    hits.append((pos, name))

    if not hits:
        return None

    rest = "".join(c for c, used in zip(q_norm, covered) if not used)
    if not _PUNCT_SPACE_RE.sub("", rest):
        return None

    hits.sort(key=lambda h: h[0])
    followers = {_normalize(t) for t in FOLLOWER_TERMS}
    ends = {pos + len(norm) for pos, norm in hits if norm not in followers}
    hits = [(pos, norm) for pos, norm in hits if norm not in followers or pos not in ends]
    groups: list[dict] = []
    titles: list[str] = []
    for _pos, norm in hits:
        defaults = list(NORM_NAME_TITLES[norm])
        related = _related_titles(norm, defaults)
        groups.append({"term": NORM_NAME_TERM[norm], "default": defaults, "related": related})
        for t in defaults + related:
            if t not in titles:
                titles.append(t)

    return {
        "lang": "zh",
        "traditional": q != to_simplified(q),
        "groups": groups,
        "candidates": [_candidate(t) for t in titles],
    }


# ---------------------------------------------------------------------------
# 2. Haiku 判断
# ---------------------------------------------------------------------------

CallLLM = Callable[..., Awaitable[tuple[str, Any]]]


def _format_candidates(candidates: list[dict], groups: list[dict] | None = None) -> str:
    """中文有 groups 时按词条分组列出（默认篇标「（默认）」）；否则逐篇列出 title（词条）。"""
    if groups:
        blocks = []
        for g in groups:
            lines = [f"词条「{g['term']}」："]
            lines += [f"- {t}（默认）" for t in g.get("default") or []]
            lines += [f"- {t}" for t in g.get("related") or []]
            blocks.append("\n".join(lines))
        return "\n\n".join(blocks)
    lines = []
    for c in candidates:
        names = "、".join(c.get("names") or [])
        lines.append(f"- {c['title']}（{names}）" if names else f"- {c['title']}")
    return "\n".join(lines)


def check_subject(subject: Any) -> str:
    """核查 Haiku 判断的「是什么在发展」。有效 → ""；无效 → 原因。"""
    if isinstance(subject, str) and subject.strip() == PROGRESSION_SUBJECT:
        return ""
    return f"发展的主体不是「{PROGRESSION_SUBJECT}」：{subject!r}"


def _contains_loosely(text: str, part: str) -> bool:
    """part 的每个字是否都按顺序出现在 text 里（可漏字；「怎样、怎么、如何」视为相同；不看标点）。都须已统一写法。"""
    chars = iter(_HOW_RE.sub("如何", text))
    return all(c in chars for c in _PUNCT_SPACE_RE.sub("", _HOW_RE.sub("如何", part)))


# 「这项真理」「这个启示」是指代前面的主题，其中的「真理」「启示」不算词条
_POINTER_RE = re.compile("[这那该此][一项个些种方面]*(?:" + "|".join(FOLLOWER_TERMS) + ")")
_SENTENCE_RE = re.compile(r"[。？！；?!;\r\n]+")


def _drop_remaining_titles(titles: list[str], question: str, evidence: str, remaining: str,
                           groups: list[dict]) -> list[str]:
    """
    混合题：某个词条只出现在证据所在句以外、且出现在 remaining 里 → 它属于其他问题，去掉为它选的篇。
    找不到证据在哪一句，或那一句里没有任何词条（用「它、这项真理」等指代）时，原样返回。
    """
    sentences = [s for s in (_normalize(p) for p in _SENTENCE_RE.split(question)) if s]
    ev = _PUNCT_SPACE_RE.sub("", _normalize(evidence))
    asked = [s for s in sentences if ev in _PUNCT_SPACE_RE.sub("", s)] \
        or [s for s in sentences if _contains_loosely(s, ev)]
    if not ev or not asked:
        return titles
    named = [_POINTER_RE.sub(" ", s) for s in asked]
    if not any(_normalize(g["term"]) in s for g in groups for s in named):
        return titles
    rem = _normalize(remaining)
    dropped, kept = [], []
    for g in groups:
        term = _normalize(g["term"])
        (dropped if term in rem and not any(term in s for s in asked) else kept).append(g)
    drop_default = {t for g in dropped for t in g["default"]}
    drop_related = {t for g in dropped for t in g["related"]}
    keep_default = {t for g in kept for t in g["default"]}
    keep_any = keep_default | {t for g in kept for t in g["related"]}
    # 同一篇可能同时在两组里：是要去掉那组的默认篇就去掉，除非也是保留组的默认篇
    return [
        t for t in titles
        if not (t in drop_default and t not in keep_default) and not (t in drop_related and t not in keep_any)
    ]


def check_evidence(question: str, evidence: Any, lang: str = "zh") -> str:
    """
    核查 Haiku 摘出的「问进展」原话。有效 → ""；无效 → 原因。
    - 必须是非空字符串，且出现在用户问题里（中文按统一写法做子串比对，不通过时再按顺序逐字比对、允许漏字；
      英文看每个词是否都在问题里，不要求连续——Haiku 摘英文时偶尔会颠倒词序）；
    - 不可含 EVIDENCE_BLOCK / EVIDENCE_BLOCK_EN 的词（问历史、生平、近况）；
    - 中文：去掉触发词、NON_PROGRESSION、NEUTRAL、年份和标点后必须还有剩余文字；
    - 英文：去掉 NEUTRAL_EN、NON_PROGRESSION_EN 后必须还有剩余的字母或数字。
    """
    if not isinstance(evidence, str) or not evidence.strip():
        return "没有证据"

    if lang == "en":
        ev = _normalize_en(evidence)
        words = _words_en(evidence)
        if not words:
            return "没有证据"
        if not words <= _words_en(question):
            return "证据不在问题里"
        for word in EVIDENCE_BLOCK_EN:
            if re.search(rf"\b{re.escape(word)}\b", ev):
                return f"证据含「{word}」"
        if not re.search(r"[a-z0-9]", _EVIDENCE_STRIP_EN_RE.sub(" ", ev)):
            return "证据没有问进展的意思"
        return ""

    ev = _normalize(evidence)
    if not _PUNCT_SPACE_RE.sub("", ev):
        return "没有证据"
    q_norm = _normalize(question)
    relaxed = False
    if ev not in q_norm:
        lead = next((w for w in EVIDENCE_LEADING if ev.startswith(w)), "")
        if lead and ev[len(lead):] and ev[len(lead):] in q_norm:
            ev = ev[len(lead):]
        elif _contains_loosely(q_norm, ev):
            relaxed = True
        else:
            return "证据不在问题里"

    for word in EVIDENCE_BLOCK:
        if _normalize(word) in ev:
            return f"证据含「{word}」"

    # 用空格占位，免得去掉一个词后前后的字拼成别的词
    rest = ev
    for word in _EVIDENCE_STRIP:
        rest = rest.replace(word, " ")
    rest = _YEAR_RE.sub(" ", rest)
    if len(_PUNCT_SPACE_RE.sub("", rest)) < (MIN_REST_RELAXED if relaxed else 1):
        return "证据没有问进展的意思"
    return ""


async def judge(question: str, pre: dict, call_llm: CallLLM) -> dict | None:
    """
    用 Haiku 判断是否在问「在职事中的进展」。
    返回 {"titles","remaining","truncated","evidence","usage","lang","traditional"}；
    不是进展问题、证据核查不通过、或任何异常 / 解析失败 / 超时 → None（调用方照原流程）。
    """
    try:
        from back_qa.qa.prompts import ORGANIC_ADVANCE_DETECTION
        from back_qa.qa.qa_service import STEP3_MODEL, _safe_parse_json

        candidates = list((pre or {}).get("candidates") or [])
        if not candidates:
            return None
        allowed = {c["title"] for c in candidates}

        prompt = ORGANIC_ADVANCE_DETECTION.format(
            candidates=_format_candidates(candidates, pre.get("groups")),
            question=_unify_quotes(question),
        )
        raw, usage = await asyncio.wait_for(
            call_llm(prompt, STEP3_MODEL, 0, JUDGE_THINKING_MAX_TOKENS, extra_kwargs=JUDGE_THINKING_KWARGS)
            if JUDGE_THINKING else call_llm(prompt, STEP3_MODEL, 0, JUDGE_MAX_TOKENS),
            timeout=JUDGE_TIMEOUT_S,
        )

        parsed = _safe_parse_json(raw or "")
        if not parsed:
            logger.warning("[QA] 进展判断 JSON 解析失败，raw=%s", (raw or "")[:200])
            return None

        if parsed.get("is_progression") is not True:
            return None

        reason = check_subject(parsed.get("progression_subject"))
        if reason:
            logger.info("[QA] 进展判断 不是进展：%s question=%s", reason, question[:80])
            return None

        evidence = parsed.get("progression_evidence")
        reason = check_evidence(question, evidence, pre.get("lang", "zh"))
        if reason:
            logger.info("[QA] 进展判断 证据无效：%s evidence=%r question=%s", reason, evidence, question[:80])
            return None
        evidence = evidence.strip()

        raw_titles = parsed.get("titles") or []
        if not isinstance(raw_titles, list):
            logger.warning("[QA] 进展判断 titles 不是数组：%r", raw_titles)
            return None
        titles: list[str] = []
        for t in raw_titles:
            t = str(t).strip()
            if t in allowed and t not in titles:
                titles.append(t)
        groups = (pre or {}).get("groups") or []
        if raw_titles and not titles and len(groups) == 1:
            titles = list(groups[0]["default"])
            logger.info("[QA] 进展判断 选的篇不在候选里：%r，改用默认篇 %s", raw_titles, titles)
        if not titles:
            return None

        remaining = parsed.get("remaining_question") or ""
        remaining = str(remaining).strip() if isinstance(remaining, str) else ""
        if remaining and groups:
            chosen = titles
            titles = _drop_remaining_titles(chosen, question, evidence, remaining, groups)
            if titles != chosen:
                logger.info("[QA] 进展判断 混合题去掉其他问题的篇：%s → %s", chosen, titles)
            if not titles:
                return None

        truncated = len(titles) > MAX_ARTICLES
        titles = titles[:MAX_ARTICLES]

        logger.info(
            "[QA] 进展判断命中 titles=%s evidence=%s truncated=%s remaining=%s",
            titles, evidence, truncated, remaining[:80],
        )
        return {
            "titles": titles,
            "remaining": remaining,
            "truncated": truncated,
            "evidence": evidence,
            "usage": usage,
            "lang": pre.get("lang", "zh"),
            "traditional": bool(pre.get("traditional", False)),
        }
    except asyncio.TimeoutError:
        logger.warning("[QA] 进展判断超时（%ss），照原流程", JUDGE_TIMEOUT_S)
        return None
    except Exception as e:
        logger.warning("[QA] 进展判断失败，照原流程: %s", e)
        return None


# ---------------------------------------------------------------------------
# 3. 输出格式
# ---------------------------------------------------------------------------

# 纲目要点行：「一　」「二十三　」……（「壹　」阶段标题、信息出处、「第一篇　」目录行都不是）
_POINT_LINE_RE = re.compile(r"[一二三四五六七八九十百]+\u3000")


def _brief_line_count(lines: list[str]) -> int:
    """
    简要部分取前几行；0 = 不截断。
    不超过 BRIEF_CHARS 的最后一整行处截断，再往前退到最近的要点行；一个要点行都没有则不退。
    """
    total = 0
    cut = 0
    for i, ln in enumerate(lines):
        total += len(ln) + 1
        if total > BRIEF_CHARS:
            break
        cut = i + 1
    cut = max(cut, 1)  # 第一行就超过上限时也不切断行

    for i in range(cut, 0, -1):
        if _POINT_LINE_RE.match(lines[i - 1]):
            cut = i
            break

    rest = sum(len(ln) + 1 for ln in lines[cut:])
    return cut if rest >= MIN_REST_CHARS else 0


def _format_one(title: str) -> str:
    content = TITLE_CONTENT[title]
    lines = [ln.rstrip() for ln in content.splitlines()]
    lines = [ln for ln in lines if ln.strip()]
    cut = _brief_line_count(lines)
    if cut:
        lines = [*lines[:cut], OA_MORE_MARK, *lines[cut:], OA_END_MARK]
    body = "\n\n".join(lines)
    return f"### 【生机关联的进展】{title}\n\n{body}"


def format_articles(titles: list[str], traditional: bool = False, truncated: bool = False) -> str:
    """
    纲目原文转 markdown：每篇标题行 + 各行以空行分隔；多篇以 "---" 分隔。
    较长的篇各带一对 OA_MORE_MARK / OA_END_MARK，供前端先显示简要、可展开完整内容。
    traditional=True 时整段转繁体；truncated=True 时末尾加提示。
    """
    parts = [_format_one(t) for t in titles if t in TITLE_CONTENT]
    text = "\n\n---\n\n".join(parts)
    if truncated:
        text = f"{text}\n\n{TRUNCATED_NOTE}" if text else TRUNCATED_NOTE
    if traditional and text:
        text = to_traditional(text)
    return text
