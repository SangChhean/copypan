# -*- coding: utf-8 -*-
"""
价格表（公开价，美元），两站共用的唯一一处：费用记录、问答显示的单次费用（qa_service._calc_cost）、
小排材料的费用（back_cn/roundtable/pricing.py）都从这里取。aipansearch 自己的显示另有价格，不在此列。

每个模型一组价格，按生效日期（UTC，含当日 00:00）从早到晚排列；调用发生时取最近生效的一条。
单位：token 类为每百万 token，characters 为每百万字符。
改价时追加一条新的，不要改旧的，这样以前的调用仍按当时的价格解释。
表里没有的模型费用记为空（没有单价），不套用别的模型，也不当作 0。

核对日期：2026-12-22。
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

_CLAUDE = "https://platform.claude.com/docs/en/about-claude/pricing"
_GEMINI = "https://aistudio.google.com/docs/pricing"
_OPENAI = "https://developers.openai.com/api/docs/pricing"
_MINIMAX = "https://platform.minimax.io/docs/guides/pricing-paygo.md"
_ELEVEN = "https://elevenlabs.io/pricing/api"
_OPENROUTER = "https://openrouter.ai/qwen/qwen3-embedding-8b"
_JINA = "https://jina.ai/reranker/"

_START = "2026-01-01"


def _claude(inp: float, out: float, cache_read: float) -> dict[str, float]:
    return {"input": inp, "output": out, "cache_read": cache_read,
            "cache_write_5m": inp * 1.25, "cache_write_1h": inp * 2}


# (服务商, 模型) → [{from, source, 各项单价, note?, long?}]
# long：提示总长（含缓存）超过 over 个 token 时，整次改用 prices
PRICES: dict[tuple[str, str], list[dict[str, Any]]] = {
    ("claude", "claude-sonnet-5-5"): [{"from": _START, "source": _CLAUDE, **_claude(2, 10, 0.10)}],
    ("claude", "claude-sonnet-5-6"): [{"from": _START, "source": _CLAUDE, **_claude(2, 10, 0.10)}],
    # 官方注：上线时的优惠价 2/10 已成为标准价，原定 2026-09-01 涨到 3/15 取消
    ("claude", "claude-sonnet-5"): [{"from": _START, "source": _CLAUDE, **_claude(2, 10, 0.20)}],
    ("claude", "claude-sonnet-4-6"): [{"from": _START, "source": _CLAUDE, **_claude(3, 15, 0.30)}],
    ("claude", "claude-haiku-5-5"): [{
        "from": _START, "source": _CLAUDE, **_claude(0.10, 0.50, 0.01),
        "long": {"over": 100_000, "prices": _claude(0.50, 2.50, 0.05)},
    }],
    ("claude", "claude-haiku-4-5"): [{"from": _START, "source": _CLAUDE, **_claude(1, 5, 0.10)}],
    ("claude", "claude-opus-5-6"): [{"from": _START, "source": _CLAUDE, **_claude(4, 20, 0.20)}],
    ("claude", "claude-opus-5-5"): [{"from": _START, "source": _CLAUDE, **_claude(4, 20, 0.20)}],
    ("claude", "claude-opus-4-7"): [{"from": _START, "source": _CLAUDE, **_claude(5, 25, 0.50)}],
    ("claude", "claude-opus-4-6"): [{"from": _START, "source": _CLAUDE, **_claude(5, 25, 0.50)}],

    ("gemini", "gemini-3.5-flash"): [{
        "from": _START, "source": _GEMINI, "input": 1.5, "output": 9,
        "note": "官方价格页已不列；请求会被转到 gemini-3.6-flash，返回的 model_version 若是 3.6 就按 3.6 计",
    }],
    ("gemini", "gemini-3.6-flash"): [
        {"from": _START, "source": _GEMINI, "input": 0.75, "output": 3.75, "cache_read": 0.075},
        {"from": "2027-01-01", "source": _GEMINI, "input": 1.5, "output": 7.5, "cache_read": 0.15},
    ],
    ("gemini", "gemini-3.8-flash"): [
        {"from": _START, "source": _GEMINI, "input": 0.75, "output": 3.75, "cache_read": 0.075},
        {"from": "2027-01-01", "source": _GEMINI, "input": 1.5, "output": 7.5, "cache_read": 0.15},
    ],
    # gemini-2.5-pro（纲目翻译的备用模型）不列：官方价格页已没有它，2026-12-01 起自动转到
    # gemini-3.8-flash，返回的 model_version 是 3.8 就按 3.8 计，否则标「没有单价」
    ("gemini", "gemini-3.1-pro-preview"): [{
        "from": _START, "source": _GEMINI, "input": 2, "output": 12, "cache_read": 0.20,
        "long": {"over": 200_000, "prices": {"input": 4, "output": 18, "cache_read": 0.40}},
    }],
    ("gemini", "gemini-3.1-flash-tts-preview"): [
        {"from": _START, "source": _GEMINI, "input": 1, "output": 20},
    ],

    ("openai", "gpt-4o-transcribe"): [
        {"from": _START, "source": _OPENAI, "input": 2.5, "audio_input": 6, "output": 10},
    ],
    ("minimax", "speech-02-hd"): [{"from": _START, "source": _MINIMAX, "characters": 100}],
    ("elevenlabs", "eleven_v3"): [{"from": _START, "source": _ELEVEN, "characters": 80}],
    ("openrouter", "qwen/qwen3-embedding-8b"): [
        {"from": _START, "source": _OPENROUTER, "input": 0.01, "note": "返回 usage.cost 时以它为准"},
    ],
    ("jina", "jina-reranker-v3"): [
        {"from": _START, "source": _JINA, "input": 0.05, "note": "官网没有列出单价，沿用任务给出的数值"},
    ],
}

# 同一模型的日期/修订后缀：claude-haiku-4-5-20251001、gemini-3.6-flash-001
_REVISION = re.compile(r"-(?:20\d{6}|\d{3})$")


def find_price(provider: str, model: str, when: datetime) -> dict[str, Any] | None:
    """取 when 当时生效的单价；没有这个模型（或当时还没有价格）返回 None。"""
    name = (model or "").strip().lower().removeprefix("models/")
    entries = PRICES.get((provider, name)) or PRICES.get((provider, _REVISION.sub("", name)))
    if not entries:
        return None
    day = when.astimezone(timezone.utc).strftime("%Y-%m-%d")
    current = [e for e in entries if e["from"] <= day]
    return current[-1] if current else None


def compute_cost(price: dict[str, Any] | None, units: dict[str, int]) -> float | None:
    """units 的键与价格项同名。有用量的项缺单价时返回 None，不当作 0。"""
    if price is None:
        return None
    long = price.get("long")
    if long:
        prompt = sum(units.get(k, 0) for k in ("input", "cache_read", "cache_write_5m", "cache_write_1h"))
        if prompt > long["over"]:
            price = long["prices"]
    total = 0.0
    for key, amount in units.items():
        if not amount:
            continue
        if key not in price:
            return None
        total += amount * price[key] / 1_000_000
    return total


# ---------------------------------------------------------------------------
# 用量字段
# ---------------------------------------------------------------------------

def get_field(obj: Any, *names: str) -> Any:
    """从 SDK 对象或字典里取第一个有值的字段。"""
    for name in names:
        value = obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)
        if value is not None:
            return value
    return None


def int_field(obj: Any, *names: str) -> int:
    value = get_field(obj, *names) if obj is not None else None
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def claude_units(usage: Any) -> dict[str, int]:
    written = int_field(usage, "cache_creation_input_tokens")
    hour = int_field(get_field(usage, "cache_creation"), "ephemeral_1h_input_tokens")
    return {
        "input": int_field(usage, "input_tokens"),
        "cache_read": int_field(usage, "cache_read_input_tokens"),
        "cache_write_5m": max(written - hour, 0),
        "cache_write_1h": hour,
        "output": int_field(usage, "output_tokens"),
    }


def claude_cost(model: str, usage: Any) -> float | None:
    """按现在的单价算一次 Claude 调用的费用；没有单价返回 None。"""
    return compute_cost(find_price("claude", model, datetime.now(timezone.utc)), claude_units(usage))
