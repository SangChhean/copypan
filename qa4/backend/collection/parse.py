# -*- coding: utf-8 -*-
"""汇集触发与主题词抽取（规则层，不调模型）。

- 问句含「汇集」（位置不限）→ 候选汇集；经文类 / 疑问句式排除。
- 「要清单」说法：须同时有主题 + 篇章/位置类线索（见 _LIST_CLUE_RX）；与汇集同入口，只算一次。
- 主题：去掉汇集(+一下/一些)、客套、有关类、所有类、结尾「的真理」等；清单线索残余一并剥除。
- 汇集空主题仍触发（提示输入主题）；要清单取不到主题或 >30 字不触发。
- 生命读经/节期/注解/经文/诗歌识别优先（由 step03 调用顺序保证）。
"""
from __future__ import annotations

import re
from typing import Optional

_TOPIC_MAX_LEN = 30

# 模型判汇集时：第1层取词中剔除的泛词（集中常量；可增删）
COLLECTION_GENERIC_WORDS: frozenset[str] = frozenset(
    {
        "真理",
        "内容",
        "信息",
        "篇章",
        "方面",
        "话",
        "资料",
        "要点",
        "职事",
        "职事信息",
        "篇目",
        "相关",
        "有关",
        "关于",
    }
)
_COLLECTION_TOPIC_MAX = 3

_QUESTION_START = re.compile(r"^(?:什么是|为什么|怎么|如何)")

# 较长客套优先
_COURTESY = re.compile(
    r"(?:请你|请把|帮我|麻烦|我想|我要|能否|可以|请|把)"
)
_HUIJI = re.compile(r"汇集(?:一下|一些)?")
_ABOUT = re.compile(r"(?:有关|关于|相关|方面)")
_ALL = re.compile(r"(?:所有|全部|一切)")
_TAIL_DE_KIND = re.compile(
    r"的(?:真理|篇章|信息|内容|资料|要点|话|职事信息|职事|篇目)$"
)

_PUNCT_EDGE = "\"'“”「」『』《》【】（）()[]{}.,，。、；;：:！!？?…—-· \t\n\r"

# ---- 要清单：篇章类 / 位置类线索（须命中其一，且能抽出主题）----
# 不纳入：「X的真理/资料有哪些」「X方面的信息」等（无线索或仅「有哪些」无篇章/篇目）。
_LIST_CLUE_RX: tuple[re.Pattern[str], ...] = (
    re.compile(r"所有篇章"),
    re.compile(r"全部篇章"),
    re.compile(r"所有篇目"),
    re.compile(r"全部篇目"),
    re.compile(r"篇章列出来"),
    re.compile(r"篇目列出来"),
    re.compile(r"列出.{0,24}(?:的)?(?:篇章|篇目)"),
    re.compile(r"(?:篇章|篇目).{0,8}列(?:出来)?"),
    re.compile(r"有哪些.{0,24}(?:的)?(?:篇章|篇目)"),
    re.compile(r"(?:篇章|篇目).{0,8}有哪些"),
    re.compile(r"哪些篇"),
    re.compile(r"在哪些书里"),
    re.compile(r"在哪些信息里"),
    re.compile(r"在哪些篇里"),
    re.compile(r"都在哪些书"),
)

# 主题抽取时剥除的清单说法残余（不另写主题函数；先剥再走 extract_collection_topic）
_LIST_PHRASE_STRIP = re.compile(
    r"(?:所有篇章|全部篇章|所有篇目|全部篇目|篇章列出来|篇目列出来|"
    r"列出来|列出|有哪些|哪些篇章|哪些篇目|哪些篇|"
    r"在哪些书里|在哪些信息里|在哪些篇里|都在哪些书里|都在哪些书|"
    r"讲到|说到|论到|提到|篇章|篇目)"
)

# 要清单额外排除（「是什么 / 关系 / 请解释」等；开头疑问仍用 _QUESTION_START）
_LIST_EXCLUDE = re.compile(
    r"(?:是什么|的关系|与.+?的关系|和.+?的关系|请解释|解释一下)"
)


def extract_collection_topic(raw: str) -> str:
    """从完整问句（或片段）抽取主题。"""
    s = (raw or "").strip()
    prev = None
    while prev != s:
        prev = s
        s = _HUIJI.sub("", s)
        s = _COURTESY.sub("", s)
        s = _ABOUT.sub("", s)
        s = _ALL.sub("", s)
        s = _TAIL_DE_KIND.sub("", s)
        s = s.strip(_PUNCT_EDGE)
        # 残余连接「的」夹在标点间
        s = re.sub(r"^的+|的+$", "", s).strip(_PUNCT_EDGE)
    return s.strip()


def _strip_list_phrases(raw: str) -> str:
    """去掉要清单线索字眼，再交给 extract_collection_topic。"""
    s = (raw or "").strip()
    prev = None
    while prev != s:
        prev = s
        s = _LIST_PHRASE_STRIP.sub("", s)
        s = s.strip(_PUNCT_EDGE)
        s = re.sub(r"^的+|的+$", "", s).strip(_PUNCT_EDGE)
    return s


def _has_list_clue(question: str) -> bool:
    return any(rx.search(question) for rx in _LIST_CLUE_RX)


def match_collection_list_question(question: str) -> Optional[str]:
    """要清单说法：命中返回非空主题；不命中或无主题返回 None。"""
    q0 = (question or "").strip()
    if not q0:
        return None
    if "经文" in q0:
        return None
    if _QUESTION_START.match(q0):
        return None
    if _LIST_EXCLUDE.search(q0):
        return None
    if not _has_list_clue(q0):
        return None

    topic = extract_collection_topic(_strip_list_phrases(q0))
    if not topic or len(topic) > _TOPIC_MAX_LEN:
        return None
    return topic


def match_collection_question(question: str) -> Optional[str]:
    """命中汇集或要清单返回主题；不命中返回 None。

    汇集："" 表示触发但需提示「请输入具体的主题」。
    要清单：必须抽出非空主题，否则不触发。
    同一句两边都可命中时只算一次（先汇集，再要清单）。
    """
    q0 = (question or "").strip()
    if not q0:
        return None
    if "经文" in q0:
        return None
    if _QUESTION_START.match(q0):
        return None

    if "汇集" in q0:
        topic = extract_collection_topic(q0)
        if len(topic) > _TOPIC_MAX_LEN:
            return None
        return topic

    return match_collection_list_question(q0)


def filter_collection_topics(
    words: list[str] | None,
    *,
    max_topics: int = _COLLECTION_TOPIC_MAX,
    generic: frozenset[str] | None = None,
) -> list[str]:
    """从第1层取词结果筛主题：复用 extract_collection_topic 去尾/客套、去泛词、保序去重、最多 max_topics 个。"""
    ban = COLLECTION_GENERIC_WORDS if generic is None else generic
    out: list[str] = []
    seen: set[str] = set()
    for raw in words or []:
        w = extract_collection_topic(str(raw or ""))
        if not w or w in ban or w in seen:
            continue
        seen.add(w)
        out.append(w)
        if len(out) >= max(1, int(max_topics)):
            break
    return out


def format_collection_topic_field(topics: list[str]) -> str:
    """卡片 topic 字段：单主题「A」；多主题存 A」「B，以便 UI 写成 汇集「A」「B」。"""
    cleaned = [str(t).strip() for t in (topics or []) if str(t).strip()]
    if not cleaned:
        return ""
    return "」「".join(cleaned)


def trigger_patterns_doc() -> list[str]:
    return [
        "contains 汇集 (anywhere)",
        "list-request clues: 所有/全部篇章|篇目、篇章列出来、列出…篇章/篇目、有哪些…篇章/篇目、哪些篇、在哪些书/信息/篇里、都在哪些书",
        "reject 经文 / 什么是|为什么|怎么|如何… / 是什么|的关系|请解释…",
        "not list-request: X的真理/资料有哪些、X方面的信息",
        f"topic max len={_TOPIC_MAX_LEN}",
        "empty topic → 汇集 still match (need_topic tip); 要清单 no match",
        f"model layer1 generic words={sorted(COLLECTION_GENERIC_WORDS)}",
        f"model layer1 max topics={_COLLECTION_TOPIC_MAX}",
    ]
