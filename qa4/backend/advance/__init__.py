# -*- coding: utf-8 -*-
"""进展：篇题/别名字面匹配 → 纲目原文（不连图谱、不调模型）。"""

from advance.parse import (
    ADVANCE_TOPIC_MODIFIERS,
    extract_advance_topic,
    match_advance_question,
    strip_advance_modifiers,
)
from advance.query import get_entry, query_advance, query_advance_reverse, resolve_advance

__all__ = [
    "ADVANCE_TOPIC_MODIFIERS",
    "extract_advance_topic",
    "get_entry",
    "match_advance_question",
    "query_advance",
    "query_advance_reverse",
    "resolve_advance",
    "strip_advance_modifiers",
]
