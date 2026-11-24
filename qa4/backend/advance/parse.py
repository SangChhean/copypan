# -*- coding: utf-8 -*-
"""进展触发与主题抽取（规则层，不调模型）。

- 含「进展」且不含「汇集」→ 候选；疑问开头 / 主题空 / 主题>30 → 不触发。
- 主题：复用汇集的礼貌词 / 有关关于相关方面 / 所有全部 剥除；再去进展字眼。
  不用汇集的「的真理/的话」等结尾剥除（进展篇题本身可含「神的话」等）。
- B 层修饰语：ADVANCE_TOPIC_MODIFIERS（在已抽出主题上剥除，不另写主题提取）。
"""
from __future__ import annotations

import re
from typing import Optional

from collection.parse import (
    _ABOUT,
    _ALL,
    _PUNCT_EDGE,
    _QUESTION_START,
)

_TOPIC_MAX_LEN = 30

# 较长优先；顺带剥句末「如何/怎样」（非开头疑问，开头仍由 _QUESTION_START 拦）
_ADVANCE_PHRASE = re.compile(
    r"(?:的进展情况|进展情况|的进展|进展)(?:如何|怎样|怎么样)?"
)
_TRAIL_ASK = re.compile(r"(?:是怎样的|如何|怎样|怎么样|呢|吗)+$")
# 汇集 _COURTESY 含「请」会把「请问」剩「问」；进展补剥
_ADVANCE_COURTESY = re.compile(
    r"(?:请问|请你|请把|请告诉我|告诉我|帮我|麻烦|我想|我要|能否|可以|请|把)"
)
_LOOK = re.compile(r"(?:看一下|看一看|看看)")

# B 层：固定修饰语（集中常量；在 extract_advance_topic 结果上再剥）
# 顺序：较长/较完整优先；「在…中/里/当中/之中」用非贪婪跨段
ADVANCE_TOPIC_MODIFIERS: tuple[re.Pattern[str], ...] = (
    re.compile(r"在.{0,48}?(?:当中|之中)"),
    re.compile(r"在.{0,48}?(?:中|里)"),
    re.compile(r"(?:有什么|有哪些|是怎样的|怎么样|如何|怎样)"),
    re.compile(r"在?(?:各个时期|不同时期)"),
    re.compile(r"(?:各个时期|不同时期|历来|一直|逐步|逐渐|一路)"),
)
_DANGLING = re.compile(r"^[在是的]+|[在是的]+$")


def extract_advance_topic(raw: str) -> str:
    """礼貌词/有关/所有 + 进展字眼；不剥「的话」类汇集结尾。"""
    s = (raw or "").strip()
    prev = None
    while prev != s:
        prev = s
        s = _ADVANCE_PHRASE.sub("", s)
        s = _ADVANCE_COURTESY.sub("", s)
        s = _LOOK.sub("", s)
        s = _ABOUT.sub("", s)
        s = _ALL.sub("", s)
        s = s.strip(_PUNCT_EDGE)
        s = re.sub(r"^的+|的+$", "", s).strip(_PUNCT_EDGE)
    s = _TRAIL_ASK.sub("", s).strip()
    s = re.sub(r"的+$", "", s).strip()
    return s.strip()


def strip_advance_modifiers(topic: str) -> str:
    """B 层：在已抽出主题上剥 ADVANCE_TOPIC_MODIFIERS。"""
    s = (topic or "").strip()
    prev = None
    while prev != s:
        prev = s
        for rx in ADVANCE_TOPIC_MODIFIERS:
            s = rx.sub("", s)
        s = _DANGLING.sub("", s)
        s = s.strip(_PUNCT_EDGE)
        s = re.sub(r"^的+|的+$", "", s).strip(_PUNCT_EDGE)
        s = s.strip()
    return s


def match_advance_question(question: str) -> Optional[str]:
    """命中进展且抽出非空主题 → 返回主题；否则 None（不触发，含空主题）。"""
    q0 = (question or "").strip()
    if not q0:
        return None
    if "汇集" in q0:
        return None
    if "进展" not in q0:
        return None
    if _QUESTION_START.match(q0):
        return None
    topic = extract_advance_topic(q0)
    if not topic:
        return None
    if len(topic) > _TOPIC_MAX_LEN:
        return None
    return topic
