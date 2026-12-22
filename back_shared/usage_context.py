# -*- coding: utf-8 -*-
"""
付费调用的用量上报口（只有「谁在用」这层，不含价格与数据库）。

问答站的路由先用 activate() 放好上下文（用户名、功能、request_id、接收函数），
各服务商的调用处用 begin_call() 开一笔、拿到返回后 done()。
没有上下文时（back_cn、脚本）begin_call() 返回 NULL_CALL，什么都不做。

begin_call() 在调用开始时就记住上下文：流式回答中途断开后，生成器可能在别的
任务里被收尾，那时 contextvar 已经不是原来那次请求的了。
"""
from __future__ import annotations

import contextlib
import logging
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Callable, Iterator

logger = logging.getLogger("qa")

# 粗估 token：汉字等每字 1.3，其他约 3.5 个字符 1 个。只在流式中断、拿不到输出用量时使用
_CJK_TOKENS = 1.3
_OTHER_CHARS_PER_TOKEN = 3.5


def is_cjk(ch: str) -> bool:
    return "\u3400" <= ch <= "\u9fff" or "\uf900" <= ch <= "\ufaff" or ch >= "\U00020000"


class UsageContext:
    """一次用户操作。cache_hit 由服务层标记，路由收尾时读取。"""

    __slots__ = ("request_id", "username", "feature", "sink", "cache_hit", "rejected")

    def __init__(self, request_id: str, username: str, feature: str, sink: Callable[..., None]):
        self.request_id = request_id
        self.username = username
        self.feature = feature
        self.sink = sink
        self.cache_hit = False
        self.rejected = False  # 超限被拒：不算一次操作


_context: ContextVar[UsageContext | None] = ContextVar("qa_usage_context", default=None)
_step: ContextVar[str] = ContextVar("qa_usage_step", default="")


def current() -> UsageContext | None:
    return _context.get()


def _reset(var: ContextVar, token: Any) -> None:
    try:
        var.reset(token)
    except ValueError:
        pass  # 生成器在另一个任务里被收尾：那边本来就没有这个值


@contextlib.contextmanager
def activate(ctx: UsageContext) -> Iterator[UsageContext]:
    token = _context.set(ctx)
    try:
        yield ctx
    finally:
        _reset(_context, token)


@contextlib.contextmanager
def step(name: str) -> Iterator[None]:
    """给这一段里的调用标上步骤名。"""
    token = _step.set(name)
    try:
        yield
    finally:
        _reset(_step, token)


def mark_cache_hit() -> None:
    ctx = _context.get()
    if ctx is not None:
        ctx.cache_hit = True


class Call:
    """一次付费调用；done / fail / interrupted 只有第一次有效，且绝不抛错。"""

    active = True

    def __init__(self, ctx: UsageContext, provider: str, model: str, step_name: str):
        self._ctx = ctx
        self._provider = provider
        self._model = model
        self._step = step_name
        self._closed = False
        self._out_tokens = 0.0

    def _emit(self, *, usage: Any, status: str, model: str | None = None, **extra: Any) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._ctx.sink(
                ctx=self._ctx, ts=datetime.now(timezone.utc), step=self._step,
                provider=self._provider, model=model or self._model,
                usage=usage, status=status, **extra,
            )
        except Exception as e:
            logger.warning("[usage] 记录失败 provider=%s: %s", self._provider, type(e).__name__)

    def done(self, usage: Any, model: str | None = None, estimated: bool = False) -> None:
        self._emit(usage=usage, status="ok", model=model, estimated=estimated)

    def fail(self, status: str = "failed") -> None:
        self._emit(usage=None, status=status)

    def add_output(self, text: str) -> None:
        """流式：只累计估算的 token 数，不保留文字。"""
        cjk = sum(1 for c in text if is_cjk(c))
        self._out_tokens += cjk * _CJK_TOKENS + (len(text) - cjk) / _OTHER_CHARS_PER_TOKEN

    def interrupted(self, stream: Any) -> None:
        """流式没有正常结束：用已收到的输入用量，输出按已收到的文字估算。已 done 时不做事。"""
        if self._closed:
            return
        message = None
        try:
            message = getattr(stream, "current_message_snapshot", None)
        except Exception:
            pass  # 还没收到第一个事件
        usage = getattr(message, "usage", None)
        self._emit(
            usage=usage, status="interrupted" if usage is not None else "failed",
            model=getattr(message, "model", None), estimated=True,
            min_output_tokens=round(self._out_tokens),
        )


class _NullCall:
    active = False

    def done(self, *a: Any, **kw: Any) -> None: ...
    def fail(self, *a: Any, **kw: Any) -> None: ...
    def add_output(self, *a: Any, **kw: Any) -> None: ...
    def interrupted(self, *a: Any, **kw: Any) -> None: ...


NULL_CALL = _NullCall()


def begin_call(provider: str, model: str, step_name: str = "") -> Call | _NullCall:
    ctx = _context.get()
    if ctx is None:
        return NULL_CALL
    return Call(ctx, provider, model, step_name or _step.get() or "other")
