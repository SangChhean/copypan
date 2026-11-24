# -*- coding: utf-8 -*-
"""书名固定字眼剥除（集中配置；可一键关闭）。

STRIP_FIXED_TITLE_WORDS=True 时，主题只与剥除后的书名剩余部分做字面包含；
篇题不剥除。Srey 确认清单前可改本文件常量。
"""
from __future__ import annotations

import re

# 一键关闭：False 时书名整串参与匹配
STRIP_FIXED_TITLE_WORDS = True

# 剥除规则（按顺序反复应用直到不变）。依据实际书名写法（阶段二汇报清单）。
_FIXED_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"李常受文集"),
    re.compile(r"倪柝声文集"),
    re.compile(r"生命读经"),
    # 第N辑 / 第N册（中文数字或阿拉伯数字）
    re.compile(r"第[一二三四五六七八九十百零〇\d]+辑"),
    re.compile(r"第[一二三四五六七八九十百零〇\d]+册"),
    # 中文年份段：一九七〇年 / 一九三二至一九四九年 / 一九九四至一九九七年
    re.compile(
        r"一[九零〇O0-9]{1,3}(?:至一[九零〇O0-9]{1,3})?年"
    ),
    # 阿拉伯数字年份（节期书名如 2020年夏训）
    re.compile(r"(?:19|20)\d{2}年"),
    # 残余分隔
    re.compile(r"^[，,\s]+|[，,\s]+$"),
]


def strip_fixed_title_words(book_title: str, *, enabled: bool | None = None) -> str:
    """返回供匹配用的书名剩余；enabled 默认读 STRIP_FIXED_TITLE_WORDS。"""
    use = STRIP_FIXED_TITLE_WORDS if enabled is None else bool(enabled)
    s = str(book_title or "")
    if not use:
        return s
    prev = None
    while prev != s:
        prev = s
        for rx in _FIXED_PATTERNS:
            s = rx.sub("", s)
        s = s.strip("，, \t")
    return s


def strip_patterns_doc() -> list[str]:
    """汇报用：规则原文列表。"""
    return [p.pattern for p in _FIXED_PATTERNS]
