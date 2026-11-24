# -*- coding: utf-8 -*-
"""本机调试跟踪：QA4_DEBUG_TRACE=1 时向控制台打印 [TRACE] 摘要。

默认关闭；关闭时无任何额外输出、行为不变。
不得打印密钥、地址、完整提示词或完整回答。
"""

from __future__ import annotations

import os
import re
import sys
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Optional

_ENABLED_CACHE: Optional[bool] = None
_CURRENT: ContextVar[Optional["DebugTrace"]] = ContextVar("qa4_debug_trace", default=None)

_STEP_PURPOSE = {
    "step2": "改写",
    "step3": "step3 分类",
    "step4": "第1层取词",
    "step5": "推荐词",
    "step7": "材料把关",
    "step8": "回答",
    "translate": "翻译",
}

_RULE_SOURCES = {
    "scripture_rule": "scripture_rule",
    "notes_rule": "notes_rule",
    "topic_notes_rule": "topic_notes_rule",
    "topic_notes_model": "topic_notes_model",
    "life_rule": "life_rule",
    "feast_rule": "feast_rule",
    "hymn_rule": "hymn_rule",
    "lyrics_rule": "lyrics_rule",
    "collection_rule": "collection_rule",
    "advance_rule": "advance_rule",
}

# 输出安全：若误混入密钥样式则替换
_SECRETISH = re.compile(
    r"(?i)(sk-[a-z0-9]{8,}|api[_-]?key\s*[:=]\s*\S+|Bearer\s+[A-Za-z0-9._\-]{8,}|"
    r"password\s*[:=]\s*\S+|QA4_[A-Z0-9_]*SECRET\s*[:=]\s*\S+)"
)


def debug_trace_enabled() -> bool:
    """环境变量 QA4_DEBUG_TRACE；默认关。测试可 clear_enabled_cache。"""
    global _ENABLED_CACHE
    if _ENABLED_CACHE is not None:
        return _ENABLED_CACHE
    raw = (os.environ.get("QA4_DEBUG_TRACE") or "0").strip().lower()
    _ENABLED_CACHE = raw in {"1", "true", "yes", "on"}
    return _ENABLED_CACHE


def clear_enabled_cache() -> None:
    global _ENABLED_CACHE
    _ENABLED_CACHE = None


def set_enabled_for_tests(on: Optional[bool]) -> None:
    """测试：True/False 强制；None 恢复读环境。"""
    global _ENABLED_CACHE
    _ENABLED_CACHE = on


@dataclass
class DebugTrace:
    llm_calls: list[dict[str, Any]] = field(default_factory=list)

    def add_llm(self, record: dict[str, Any]) -> None:
        if not isinstance(record, dict):
            return
        # 只留安全字段副本
        usage = dict(record.get("usage") or {})
        self.llm_calls.append(
            {
                "step": str(record.get("step") or ""),
                "role": str(record.get("role") or ""),
                "request_model": str(record.get("request_model") or ""),
                "response_model": str(record.get("response_model") or "") or None,
                "usage": {
                    "input_tokens": usage.get("input_tokens") or usage.get("input"),
                    "output_tokens": usage.get("output_tokens") or usage.get("output"),
                    "cache_read_input_tokens": usage.get("cache_read_input_tokens"),
                    "cache_creation_input_tokens": usage.get("cache_creation_input_tokens"),
                },
                "elapsed_s": record.get("elapsed_s"),
                "ok": record.get("ok", True),
            }
        )


def begin_request() -> Optional[DebugTrace]:
    if not debug_trace_enabled():
        return None
    tr = DebugTrace()
    _CURRENT.set(tr)
    return tr


def end_request() -> None:
    _CURRENT.set(None)


def current_trace() -> Optional[DebugTrace]:
    return _CURRENT.get()


def on_llm_usage(record: dict[str, Any]) -> None:
    """挂在 LLM 客户端 usage 出口：唯一模型调用记账点。"""
    if not debug_trace_enabled():
        return
    tr = _CURRENT.get()
    if tr is None:
        return
    try:
        tr.add_llm(record)
    except Exception:
        pass


def _truncate(s: str, n: int = 80) -> str:
    s = (s or "").replace("\n", " ").strip()
    if len(s) <= n:
        return s
    return s[: n - 1] + "…"


def _safe(s: str) -> str:
    return _SECRETISH.sub("[已屏蔽]", str(s or ""))


def _purpose(step: str) -> str:
    return _STEP_PURPOSE.get(step, step or "未知")


def _usd_for_call(call: dict[str, Any]) -> float:
    from core.pricing import est_usd_for_usage, load_prices

    model = call.get("request_model") or call.get("response_model")
    part, *_ = est_usd_for_usage(call.get("usage") or {}, model=model, prices=load_prices())
    return float(part or 0.0)


def _rule_label(ctx: Any) -> str:
    """只在真正短路（plan.source 为规则）时显示命中；部分 rule_hits 不算命中。"""
    plan = getattr(ctx, "plan", None)
    src = str(getattr(plan, "source", "") or "")
    st3 = (getattr(ctx, "steps", None) or {}).get("step3") or {}
    skip3 = bool(
        st3.get("skip_llm")
        or (getattr(ctx, "steps", None) or {}).get("step2", {}).get("reason") == "rule_short_circuit"
    )
    if src in _RULE_SOURCES:
        return f"{src}（跳过 step3 模型={'是' if skip3 else '否'}）"
    return "未命中"


def _path_lines(ctx: Any) -> list[str]:
    lines: list[str] = []
    plan = getattr(ctx, "plan", None)
    main = str(getattr(plan, "main_type", "") or "")
    src = str(getattr(plan, "source", "") or "")
    timings = dict(getattr(ctx, "timings_ms", None) or {})
    steps = dict(getattr(ctx, "steps", None) or {})
    targeted = getattr(ctx, "targeted", None) or {}
    meta = (targeted.get("meta") if isinstance(targeted, dict) else None) or {}
    match_mode = str(meta.get("match_mode") or "")
    loc = getattr(plan, "locator", None) if plan else None
    note_topic = str(getattr(loc, "note_topic", None) or "") if loc else ""

    def skip_reason(n: int) -> Optional[str]:
        st = steps.get(f"step{n}") or {}
        if st.get("skipped"):
            return str(st.get("reason") or "跳过")
        return None

    if getattr(ctx, "rule_early_done", False):
        lines.append("路径：规则早退（tip）")
    elif note_topic and match_mode:
        lines.append(f"路径：话题注解 {match_mode}")
        try:
            from retrieval.topic_notes import catalog_status

            st = catalog_status()
            if st.get("ready"):
                lines.append(
                    f"  索引：已就绪 messages={st.get('messages')} "
                    f"build_ms={st.get('build_ms')}"
                )
            else:
                lines.append(
                    f"  索引：{'预建中' if st.get('building') else '未就绪'}（请求会等待）"
                )
        except Exception:
            lines.append("  索引：状态未知")
    elif src == "collection_rule" or main == "汇集":
        lines.append("路径：汇集（书名/篇题列表）")
    elif src == "advance_rule" or main == "发展":
        lines.append("路径：进展（篇题纲目）")
    elif main in {"经文", "注解", "诗歌", "生命读经", "节期纲目"}:
        lines.append(f"路径：定向直出（{main}）")
    else:
        lines.append("路径：通用流程")

    targeted_mains = {"经文", "注解", "诗歌", "生命读经", "节期纲目"}
    for n, name in (
        (2, "改写"),
        (3, "计划"),
        (4, "词条"),
        (5, "推荐词"),
        (6, "检索"),
        (7, "排序/把关"),
        (8, "生成"),
    ):
        sr = skip_reason(n)
        ms = timings.get(f"step{n}")
        if sr:
            why = sr
            if why in {"跳过", "True", "true"}:
                why = "定向" if main in targeted_mains else "未执行"
            lines.append(f"  步骤{n} {name}：跳过：{why}")
        elif ms is not None:
            lines.append(f"  步骤{n} {name}：{ms}ms")
        elif n in {4, 5, 7} and main in targeted_mains:
            lines.append(f"  步骤{n} {name}：跳过：定向")
    return lines


def format_request_trace(ctx: Any, done: Optional[dict[str, Any]] = None) -> str:
    """生成多行 [TRACE] 文本（不含密钥）。"""
    tr = _CURRENT.get() or DebugTrace()
    done = done or {}
    qmeta = {}
    try:
        qmeta = ctx.qmeta() if hasattr(ctx, "qmeta") else {}
    except Exception:
        qmeta = {}
    lang = qmeta.get("lang") or qmeta.get("language") or "zh"
    rid = str(getattr(ctx, "request_id", "") or "")[:12]
    q_orig = _truncate(str(getattr(ctx, "question_orig", "") or ""), 80)
    q_now = _truncate(str(getattr(ctx, "question", "") or ""), 80)

    lines: list[str] = []
    lines.append(f"[TRACE] 请求 id={rid} 语言={lang}")
    lines.append(f"[TRACE] 原问题：{q_orig}")
    lines.append(f"[TRACE] 规则层：{_rule_label(ctx)}")

    # 改写
    st2 = (getattr(ctx, "steps", None) or {}).get("step2") or {}
    veto = st2.get("guard_veto")
    if veto:
        lines.append(f"[TRACE] 改写被守卫否决：{veto}")
    elif st2.get("skipped") or not getattr(ctx, "history", None):
        lines.append("[TRACE] 改写：未改写")
    elif q_now and q_now != _truncate(str(getattr(ctx, "question_orig", "") or ""), 80):
        lines.append(f"[TRACE] 改写：{q_orig} → {q_now}")
    else:
        # 有历史且跑了 step2，但结果相同
        if "step2" in (getattr(ctx, "tokens", None) or {}):
            lines.append("[TRACE] 改写：已调用（结果与原句相同）")
        else:
            lines.append("[TRACE] 改写：未改写")

    plan = getattr(ctx, "plan", None)
    main = str(getattr(plan, "main_type", "") or "-")
    src = str(getattr(plan, "source", "") or "-")
    src_label = "规则" if src.endswith("_rule") or src == "topic_notes_rule" else (
        "模型" if src in {"model", "topic_notes_model"} else src
    )
    lines.append(f"[TRACE] 题型：{main}（来源={src_label}/{src}）")

    calls = list(tr.llm_calls)
    # 若 ContextVar 空但 ctx.tokens 有（例如只走了 note_llm），作补充
    if not calls and getattr(ctx, "tokens", None):
        for step, usage in (ctx.tokens or {}).items():
            models = (ctx.models or {}).get(step) or {}
            calls.append(
                {
                    "step": step,
                    "role": "",
                    "request_model": models.get("request_model") or "",
                    "response_model": models.get("response_model"),
                    "usage": dict(usage or {}),
                    "elapsed_s": None,
                    "ok": True,
                }
            )

    if not calls:
        lines.append("[TRACE] 模型调用：0 次")
    else:
        lines.append(f"[TRACE] 模型调用：{len(calls)} 次")
        for i, c in enumerate(calls, 1):
            model = c.get("request_model") or c.get("response_model") or "-"
            usage = c.get("usage") or {}
            tin = usage.get("input_tokens") if usage.get("input_tokens") is not None else usage.get("input")
            tout = usage.get("output_tokens") if usage.get("output_tokens") is not None else usage.get("output")
            tin = tin if tin is not None else "?"
            tout = tout if tout is not None else "?"
            cw = usage.get("cache_creation_input_tokens")
            if cw is None:
                cw = usage.get("cache_creation")
            if isinstance(cw, dict):
                cw = cw.get("ephemeral_5m_input_tokens")
            cr = usage.get("cache_read_input_tokens")
            if cr is None:
                cr = usage.get("cache_read")
            usd = _usd_for_call(c)
            el = c.get("elapsed_s")
            el_s = f"{float(el):.2f}s" if el is not None else "-"
            cache_s = ""
            if cw not in (None, 0, "0") or cr not in (None, 0, "0"):
                cache_s = f" cache_w={cw or 0} cache_r={cr or 0}"
            lines.append(
                f"[TRACE]   #{i} 用途={_purpose(str(c.get('step') or ''))} "
                f"模型={model} in={tin} out={tout}{cache_s} 费用=${usd:.4f} 耗时={el_s}"
            )

    for pl in _path_lines(ctx):
        lines.append(f"[TRACE] {pl}" if not pl.startswith("  ") else f"[TRACE]{pl}")

    total_ms = int(done.get("elapsed_ms") or (ctx.elapsed_ms() if hasattr(ctx, "elapsed_ms") else 0))
    cost = done.get("cost")
    if isinstance(cost, dict):
        cost_v = cost.get("total_usd") or cost.get("usd") or 0
    else:
        cost_v = cost if cost is not None else 0
    tip = bool(done.get("tip_only"))
    deg = bool(done.get("degraded") or getattr(ctx, "degraded", False))
    reasons = list(done.get("degraded_reasons") or getattr(ctx, "degraded_reasons", None) or [])
    deg_s = f"是（{';'.join(str(x) for x in reasons)}）" if deg and reasons else ("是" if deg else "否")
    lines.append(
        f"[TRACE] 结尾：总耗时={total_ms}ms 总费用=${float(cost_v or 0):.4f} "
        f"tip_only={'是' if tip else '否'} 降级={deg_s}"
    )
    return _safe("\n".join(lines))


def print_request_trace(ctx: Any, done: Optional[dict[str, Any]] = None) -> None:
    if not debug_trace_enabled():
        return
    try:
        text = format_request_trace(ctx, done)
        print(text, file=sys.stderr, flush=True)
    except Exception:
        pass
