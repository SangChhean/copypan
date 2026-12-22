# -*- coding: utf-8 -*-
"""
费用上报（只为全备供应而设）。

全备供应会直接调用这里的纲目制作、纲目翻译；它在路由里放好上下文后，下面的调用才会被记录。
aipansearch 没有上下文，或者根本找不到 back_shared 时，begin_call() 返回空对象，什么都不做。
"""
from __future__ import annotations

from typing import Any


class _NullCall:
    active = False

    def done(self, *a: Any, **kw: Any) -> None: ...
    def fail(self, *a: Any, **kw: Any) -> None: ...


try:
    from back_shared.usage_context import begin_call, mark_cache_hit
except Exception:  # back_shared 不在路径上，或版本不合
    def begin_call(*a: Any, **kw: Any) -> Any:
        return _NullCall()

    def mark_cache_hit() -> None: ...
