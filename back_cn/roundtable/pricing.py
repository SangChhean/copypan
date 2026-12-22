# -*- coding: utf-8 -*-
"""Claude Sonnet 5 计价（小排材料、职事书报追求材料）。单价在统一价格表 back_qa/qa/usage_pricing.py。"""
from __future__ import annotations

from typing import Any

from back_qa.qa.usage_pricing import claude_cost

MODEL = "claude-sonnet-5"


def calc_cost_usd(usage: dict[str, Any]) -> float:
    """根据 usage 字典计算美元费用。

    字段：input_tokens / output_tokens /
    cache_creation_input_tokens / cache_read_input_tokens
    """
    cost = claude_cost(MODEL, usage)
    if cost is None:
        raise RuntimeError(f"价格表里没有 {MODEL}")
    return cost
