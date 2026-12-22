# -*- coding: utf-8 -*-
"""启动预热（后台线程）：把「第一次用到才加载」的东西提前加载好。

不预热时，重启后的第一个问题会在后端进程里同步加载诗歌目录、歌词索引、生命读经/节期别名表、
繁简转换、MCP 套件、大模型客户端等，期间同时进行的其他请求只能等待。
每一项各自 try，失败只记日志，不影响服务。
"""

from __future__ import annotations

import logging
import time
from typing import Any

logger = logging.getLogger("qa4.warmup")

# 覆盖规则层各分支的样例问题（只跑规则，不调大模型）
_SAMPLES = (
    "约3:16",
    "约3:16的注解",
    "罗马书生命读经第1篇",
    "2020年夏季训练纲目第1篇",
    "诗歌第1首",
    "生命相关的注解",
)


def warmup(deps: Any) -> None:
    t0 = time.perf_counter()
    done: list[str] = []

    def step(name: str, fn) -> None:
        t = time.perf_counter()
        try:
            fn()
            done.append(f"{name} {time.perf_counter() - t:.1f}s")
        except Exception as e:  # noqa: BLE001
            logger.warning("warmup %s 失败: %s", name, type(e).__name__)

    def _catalog() -> None:
        from hymn.catalog import get_catalog

        get_catalog().ensure_loaded()

    def _lyrics() -> None:
        from hymn.lyrics import get_lyrics_index

        get_lyrics_index()

    def _rules() -> None:
        from pipeline.step03_rules import apply_rule_plan

        for q in _SAMPLES:
            apply_rule_plan(q, q, deps, bible=getattr(deps, "bible", None))

    def _advance() -> None:
        from advance.parse import match_advance_question

        match_advance_question("神的经纶的进展")

    def _mcp() -> None:
        import mcp.shared.memory  # noqa: F401

        from mcp_tools import server  # noqa: F401

    def _llm() -> None:
        getter = getattr(getattr(deps, "llm", None), "_get", None)
        if callable(getter):
            getter()

    step("诗歌目录", _catalog)
    step("歌词索引", _lyrics)
    step("规则表", _rules)
    step("进展", _advance)
    step("MCP", _mcp)
    step("大模型客户端", _llm)
    logger.info("预热完成 %.1fs：%s", time.perf_counter() - t0, "；".join(done))
