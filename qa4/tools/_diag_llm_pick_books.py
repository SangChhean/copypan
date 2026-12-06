# -*- coding: utf-8 -*-
"""Claude 盲挑书试验 v2（一次性全量书名；不改 build_advance_books）。

题目：读经之路、成全圣徒、召会生活。
每个题目 1 次调用，system 含全部 980 书名（cacheable）；不传 temperature。
输出目录：qa4/data/advance_books/llm_pick_v2/（不覆盖 llm_pick/）。

环境变量（不读 .env、不打印密钥）：
  QA4_ANTHROPIC_API_KEY（回退 CLAUDE_API_KEY）
  QA4_ANTHROPIC_BASE_URL（默认 https://api.anthropic.com）
  QA4_MODEL_SONNET（默认 claude-sonnet-5-5）

用法：
  python qa4/tools/_diag_llm_pick_books.py --self-check
  python qa4/tools/_diag_llm_pick_books.py --estimate
  python qa4/tools/_diag_llm_pick_books.py --run
  python qa4/tools/_diag_llm_pick_books.py --name-raw
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

_TOOLS = Path(__file__).resolve().parent
_QA4 = _TOOLS.parent
_BACKEND = _QA4 / "backend"
for p in (_BACKEND, _TOOLS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from collection.title_strip import strip_fixed_title_words  # noqa: E402
from core.llm_client import (  # noqa: E402
    extract_text_blocks,
    normalize_system,
    parse_json_loose,
    usage_to_dict,
)
from core.pricing import est_usd_for_usage, load_prices, model_rates, parse_usage_counts  # noqa: E402
import build_advance_books as bab  # noqa: E402

COLLECTION_CATALOG = _QA4 / "data" / "collection" / "collection_catalog.jsonl"
KEYWORDS_CSV = _QA4 / "data" / "advance_books" / "keywords_by_title.csv"
OUT_DIR = _QA4 / "data" / "advance_books" / "llm_pick_v2"
RAW_DIR = OUT_DIR / "raw"
NAMED_DIR = OUT_DIR / "named"
NOTE_PATH = _QA4 / "notes" / "survey_llm_pick_books_v2.md"
BOOKS_CHAT_TXT = OUT_DIR / "books_980_for_chat.txt"

DEFAULT_SONNET = "claude-sonnet-5-5"
DEFAULT_BASE = "https://api.anthropic.com"
# 召会生活可能挑 50~100 本；每条约 80~120 字 → 预留 8192 输出 token
MAX_TOKENS = 8192
TITLES = ("读经之路", "成全圣徒", "召会生活")

TOKEN_DIV = 1.5
# 估输出：偏保守按每题约 80 条 × ~100 字 ≈ 8000 字 → ~5300 token
EST_OUT_TOKENS_PER_CALL = 5300

INSTRUCTION_PROMPT = (
    "你是《主恢复启示的进展》词条的书目助手。给你一个词条题目和全部书名清单（编号｜书名），"
    "请挑出与该题目相关的书。把握度：高＝书名本身就是这个题目所讲的内容，或是它的同义、近义说法；"
    "中＝主题相关，但不是同一件事。不要因为书名里有同一个字或词（例如都含\"基督\"\"实行\"）就挑；"
    "书的类型相同（例如各卷书的\"结晶读经\"）也不算相关；只能挑清单里有的编号，不许编造；"
    "拿不准就不挑。理由用一句话，说明书名哪一部分对应题目的哪一层意思，不能只写\"含某词\"。"
    "只输出 JSON 数组：[{\"id\":编号,\"level\":\"高或中\",\"reason\":\"…\"}]。"
)


class MaxTokensTruncatedError(RuntimeError):
    """stop_reason=max_tokens：输出被截断，不可静默当成功。"""

    def __init__(self, title: str, raw_path: Path, stop_reason: str):
        self.title = title
        self.raw_path = raw_path
        self.stop_reason = stop_reason
        super().__init__(
            f"题目「{title}」stop_reason={stop_reason}（输出可能被截断）。"
            f"原始返回已保存：{raw_path}"
        )


@dataclass
class BookEntry:
    id: int
    book_title: str
    kind: str
    stripped: str

    @property
    def chat_line(self) -> str:
        return f"{self.id}｜{self.stripped}"


@dataclass
class PickItem:
    id: int
    level: str
    reason: str
    book_title: str = ""
    stripped: str = ""
    in_list: bool = True


def _env_key() -> str:
    return (
        (os.environ.get("QA4_ANTHROPIC_API_KEY") or "").strip()
        or (os.environ.get("CLAUDE_API_KEY") or "").strip()
    )


def _env_base() -> str:
    return (os.environ.get("QA4_ANTHROPIC_BASE_URL") or "").strip() or DEFAULT_BASE


def resolve_model() -> str:
    return (os.environ.get("QA4_MODEL_SONNET") or "").strip() or DEFAULT_SONNET


def est_tokens(chars: int) -> int:
    return int(chars / TOKEN_DIV) if chars else 0


def load_book_entries() -> list[BookEntry]:
    rows = bab.load_ni_li_rows(COLLECTION_CATALOG)
    order: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for r in rows:
        key = (str(r.get("kind") or ""), str(r.get("book_title") or ""))
        if key in seen:
            continue
        seen.add(key)
        order.append(key)
    out: list[BookEntry] = []
    for i, (kind, bt) in enumerate(order, start=1):
        out.append(
            BookEntry(
                id=i,
                book_title=bt,
                kind=kind,
                stripped=strip_fixed_title_words(bt),
            )
        )
    return out


def format_all_books_block(books: list[BookEntry]) -> str:
    lines = [f"【全部书名清单，共 {len(books)} 本，编号 1–{len(books)}】"]
    for b in books:
        lines.append(b.chat_line)
    return "\n".join(lines)


def user_message(title: str) -> str:
    return f"题目：{title}\n\n请按系统说明只输出 JSON。"


def write_books_chat_txt(books: list[BookEntry], path: Path = BOOKS_CHAT_TXT) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(b.chat_line for b in books) + "\n", encoding="utf-8")


def literal_hit_titles(title: str, catalog_rows: list[dict[str, Any]]) -> set[str]:
    rows = bab.load_keywords_by_title(KEYWORDS_CSV)
    row = next((r for r in rows if str(r.get("title") or "") == title), None)
    if row is None:
        raise SystemExit(f"keywords_by_title.csv 中无题目：{title}")
    res = bab.query_title(row, catalog_rows, seq=0)
    return {b.book_title for b in res.books}


def parse_picks(raw_text: str, books: list[BookEntry]) -> tuple[list[PickItem], list[int]]:
    by_id = {b.id: b for b in books}
    items: list[PickItem] = []
    bad: list[int] = []
    try:
        data = parse_json_loose(raw_text)
    except Exception:
        return [], []
    if not isinstance(data, list):
        return [], []
    for row in data:
        if not isinstance(row, dict):
            continue
        try:
            pid = int(row.get("id"))
        except (TypeError, ValueError):
            continue
        level = str(row.get("level") or "").strip()
        if level not in ("高", "中"):
            # 允许「高或中」被模型写成变体时尽量归一
            if "高" in level and "中" not in level:
                level = "高"
            elif "中" in level:
                level = "中"
            else:
                level = level or "?"
        reason = str(row.get("reason") or "").strip()
        if pid not in by_id:
            bad.append(pid)
            items.append(PickItem(id=pid, level=level, reason=reason, in_list=False))
            continue
        b = by_id[pid]
        items.append(
            PickItem(
                id=pid,
                level=level,
                reason=reason,
                book_title=b.book_title,
                stripped=b.stripped,
                in_list=True,
            )
        )
    return items, bad


def merge_picks(items: list[PickItem]) -> list[PickItem]:
    seen: set[int] = set()
    out: list[PickItem] = []
    for it in items:
        if not it.in_list or it.id in seen:
            continue
        seen.add(it.id)
        out.append(it)
    rank = {"高": 0, "中": 1}
    out.sort(key=lambda x: (rank.get(x.level, 9), x.id))
    return out


def full_prompt_for_report(*, title: str, book_block: str) -> str:
    return (
        "=== SYSTEM[0] 说明 ===\n"
        + INSTRUCTION_PROMPT
        + "\n\n=== SYSTEM[1] 书名清单（cacheable） ===\n"
        + book_block
        + "\n\n=== USER ===\n"
        + user_message(title)
        + "\n"
    )


def build_create_kwargs(
    *,
    model: str,
    title: str,
    book_block: str,
    max_tokens: int = MAX_TOKENS,
) -> dict[str, Any]:
    """与 LLMClient._build_kwargs 对齐：model / max_tokens / messages / system；无 temperature。"""
    system = normalize_system(
        [
            {"type": "text", "text": INSTRUCTION_PROMPT},
            {"type": "text", "text": book_block, "cacheable": True},
        ],
        default_ttl="5m",
    )
    kwargs: dict[str, Any] = {
        "model": model,
        "max_tokens": int(max_tokens),
        "messages": [{"role": "user", "content": user_message(title)}],
        "system": system,
    }
    kwargs.pop("temperature", None)
    return kwargs


def raw_response_path(title: str) -> Path:
    safe = re.sub(r'[<>:"/\\|?*]', "_", title)
    return OUT_DIR / "raw" / f"{safe}.txt"


def save_raw_response_text(title: str, text: str) -> Path:
    path = raw_response_path(title)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if text is not None else "", encoding="utf-8")
    return path


async def call_one(
    *,
    client: Any,
    model: str,
    title: str,
    book_block: str,
) -> tuple[str, dict[str, Any], float, Optional[str]]:
    """返回 (text, usage, elapsed_s, stop_reason)。"""
    kwargs = build_create_kwargs(model=model, title=title, book_block=book_block)
    t0 = time.perf_counter()
    resp = await client.messages.create(**kwargs)
    elapsed = time.perf_counter() - t0
    text, _ = extract_text_blocks(getattr(resp, "content", None))
    usage = usage_to_dict(getattr(resp, "usage", None))
    stop = getattr(resp, "stop_reason", None)
    return text, usage, elapsed, stop


def self_check_create_kwargs() -> None:
    import inspect

    from anthropic.resources.messages import AsyncMessages

    sig = inspect.signature(AsyncMessages.create)
    allowed = set(sig.parameters.keys()) - {"self"}
    sample_block = "【全部书名清单，共 1 本，编号 1–1】\n1｜试例书"
    kwargs = build_create_kwargs(
        model=DEFAULT_SONNET,
        title="读经之路",
        book_block=sample_block,
    )
    if "temperature" in kwargs:
        raise AssertionError("kwargs 不应含 temperature")
    unknown = sorted(set(kwargs.keys()) - allowed)
    if unknown:
        raise AssertionError(
            f"AsyncMessages.create 不接受：{unknown}；允许={sorted(allowed)}"
        )
    assert int(kwargs["max_tokens"]) >= 4096, "max_tokens 过小，不足覆盖大批量挑书输出"
    captured: dict[str, Any] = {}

    class _FakeMessages:
        async def create(self, **kw: Any) -> Any:
            captured.update(kw)

            class _Resp:
                content = [{"type": "text", "text": "[]"}]
                usage = {
                    "input_tokens": 1,
                    "output_tokens": 1,
                    "cache_creation_input_tokens": 0,
                    "cache_read_input_tokens": 0,
                }
                stop_reason = "end_turn"

            return _Resp()

    class _FakeClient:
        messages = _FakeMessages()

    async def _go() -> None:
        text, _usage, _e, stop = await call_one(
            client=_FakeClient(),
            model=DEFAULT_SONNET,
            title="读经之路",
            book_block=sample_block,
        )
        assert text == "[]"
        assert stop == "end_turn"
        assert "temperature" not in captured
        assert set(captured.keys()) <= allowed

    asyncio.run(_go())
    # max_tokens 截断路径：先落盘再抛错
    raw = save_raw_response_text("_selfcheck_trunc", '[{"id":1')
    try:
        raise MaxTokensTruncatedError("_selfcheck_trunc", raw, "max_tokens")
    except MaxTokensTruncatedError as e:
        assert e.raw_path.is_file()
        e.raw_path.unlink(missing_ok=True)
    print(
        f"self-check OK：kwargs={sorted(kwargs.keys())}；max_tokens={kwargs['max_tokens']}；无 temperature",
        flush=True,
    )


def estimate_report(
    *,
    books: list[BookEntry],
    book_block: str,
    titles: tuple[str, ...],
    model: str,
) -> dict[str, Any]:
    n_calls = len(titles)
    instr_tok = est_tokens(len(INSTRUCTION_PROMPT))
    list_tok = est_tokens(len(book_block))
    user_toks = [est_tokens(len(user_message(t))) for t in titles]
    # 首题：input≈instr+user，cache_write≈list；其后 cache_read≈list
    first_in = instr_tok + (user_toks[0] if user_toks else 0)
    rest_in = sum(instr_tok + u for u in user_toks[1:])
    total_in = first_in + rest_in
    total_cw = list_tok
    total_cr = list_tok * max(0, len(titles) - 1)
    total_out = n_calls * EST_OUT_TOKENS_PER_CALL
    prices = load_prices()
    rates = model_rates(prices, model)
    usd = None
    price_note = ""
    if rates and all(
        rates.get(k) is not None
        for k in ("input", "output", "cache_write_5m", "cache_read")
    ):
        usd = (
            total_in * float(rates["input"])
            + total_out * float(rates["output"])
            + total_cw * float(rates["cache_write_5m"])
            + total_cr * float(rates["cache_read"])
        ) / 1_000_000.0
        price_note = f"按 config/prices.json `{model}`"
    else:
        price_note = f"价格表无完整 `{model}` 单价，费用需自行核对"
    return {
        "model": model,
        "n_books": len(books),
        "n_titles": len(titles),
        "n_calls": n_calls,
        "list_chars": len(book_block),
        "list_tokens_est": list_tok,
        "max_tokens": MAX_TOKENS,
        "total_input_tokens_est": total_in,
        "total_cache_write_tokens_est": total_cw,
        "total_cache_read_tokens_est": total_cr,
        "total_output_tokens_est": total_out,
        "est_usd": usd,
        "price_note": price_note,
        "rates": rates,
    }


def write_title_csv(path: Path, picks: list[PickItem], literal: set[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(
            f, fieldnames=["编号", "书名", "把握度", "理由", "是否字面命中"]
        )
        w.writeheader()
        for it in picks:
            w.writerow(
                {
                    "编号": it.id,
                    "书名": it.book_title,
                    "把握度": it.level,
                    "理由": it.reason,
                    "是否字面命中": "是" if it.book_title in literal else "否",
                }
            )


def write_only_literal(
    path: Path,
    books: list[BookEntry],
    literal: set[str],
    claude_titles: set[str],
) -> None:
    by_title = {b.book_title: b for b in books}
    only = [by_title[bt] for bt in sorted(literal - claude_titles) if bt in by_title]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(f"{b.id}｜{b.book_title}" for b in only) + ("\n" if only else ""),
        encoding="utf-8",
    )


def write_compare_summary(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "题目",
        "字面命中数",
        "Claude挑数",
        "高总数",
        "两边都有",
        "仅字面",
        "仅Claude高",
        "仅Claude中",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def write_note(
    *,
    model: str,
    books: list[BookEntry],
    book_block: str,
    titles: tuple[str, ...],
    estimate: dict[str, Any],
    run_done: bool,
    compare_rows: list[dict[str, Any]],
    actual_usage: Optional[dict[str, Any]],
) -> None:
    lines: list[str] = []
    lines.append("# Claude 盲挑书试验 v2（一次性全量书名）")
    lines.append("")
    lines.append(f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}。")
    lines.append("探针：`qa4/tools/_diag_llm_pick_books.py`。")
    lines.append("输出：`qa4/data/advance_books/llm_pick_v2/`（不覆盖 `llm_pick/`）。")
    lines.append("**盲测**：user 只有题目本身；system = 说明 + 全部书名（cacheable）。")
    lines.append("")
    lines.append("## 0. 配置")
    lines.append("")
    lines.append(f"- 模型：`{model}`（`QA4_MODEL_SONNET`）")
    lines.append(
        "- 采样：不传 `temperature`（与 `llm_client` / 本机 anthropic 一致）。"
        "因此没有 temperature=0；同一输入多次运行结果可能略有差异。"
    )
    lines.append(f"- max_tokens：**{MAX_TOKENS}**（防 50~100 本输出被截断；若 `stop_reason=max_tokens` 会显式报错）")
    lines.append(f"- 书数 / 题目数 / 调用次数：{len(books)} / {len(titles)} / {estimate['n_calls']}（每题 1 次，不分批）")
    lines.append("- 密钥环境变量：`QA4_ANTHROPIC_API_KEY`（回退 `CLAUDE_API_KEY`）；本报告不含密钥")
    lines.append("")
    lines.append("## 0.1 实际发给模型的提示词（请核对）")
    lines.append("")
    lines.append("### SYSTEM 全文（说明 + 全部书名清单；三题共用，cacheable 书单）")
    lines.append("")
    lines.append("```")
    lines.append("=== SYSTEM[0] 说明 ===")
    lines.append(INSTRUCTION_PROMPT)
    lines.append("")
    lines.append("=== SYSTEM[1] 书名清单（cacheable） ===")
    lines.append(book_block)
    lines.append("```")
    lines.append("")
    lines.append("### USER 消息（每题一条）")
    lines.append("")
    for t in titles:
        lines.append("```")
        lines.append(user_message(t))
        lines.append("```")
        lines.append("")
    lines.append("## 0.2 费用估算（--estimate）")
    lines.append("")
    lines.append(f"- 总调用：**{estimate['n_calls']}**")
    lines.append(f"- 书单字符 / 估 token：{estimate['list_chars']} / {estimate['list_tokens_est']}")
    lines.append(f"- 估 input（非缓存）：{estimate['total_input_tokens_est']}")
    lines.append(f"- 估 cache_write：{estimate['total_cache_write_tokens_est']}")
    lines.append(f"- 估 cache_read：{estimate['total_cache_read_tokens_est']}")
    lines.append(f"- 估 output：{estimate['total_output_tokens_est']}（每呼约 {EST_OUT_TOKENS_PER_CALL}）")
    if estimate.get("est_usd") is not None:
        lines.append(f"- 估费用：~${estimate['est_usd']:.4f}（{estimate['price_note']}）")
    else:
        lines.append(f"- 估费用：无（{estimate['price_note']}）")
    lines.append("")
    if not run_done:
        lines.append("> 本次为 `--estimate`，未联网调用。")
        lines.append("")
    else:
        lines.append("## 1. 对照汇总")
        lines.append("")
        lines.append(
            "| 题目 | 字面 | Claude | 高总数 | 两边 | 仅字面 | 仅Claude高 | 仅Claude中 |"
        )
        lines.append("|------|------|--------|--------|------|--------|------------|------------|")
        for r in compare_rows:
            lines.append(
                f"| {r['题目']} | {r['字面命中数']} | {r['Claude挑数']} | {r['高总数']} | "
                f"{r['两边都有']} | {r['仅字面']} | {r['仅Claude高']} | {r['仅Claude中']} |"
            )
        lines.append("")
        if actual_usage:
            lines.append("## 2. 实际用量")
            lines.append("")
            lines.append(f"- 模型：`{actual_usage.get('model')}`")
            lines.append(f"- 调用次数：{actual_usage.get('n_calls')}")
            lines.append(
                f"- input={actual_usage.get('input')} output={actual_usage.get('output')} "
                f"cache_creation={actual_usage.get('cache_creation')} "
                f"cache_read={actual_usage.get('cache_read')}"
            )
            if actual_usage.get("usd") is not None:
                lines.append(f"- **合计费用（按 usage）：${actual_usage['usd']:.4f}**")
            else:
                lines.append(f"- 费用：无报价（{actual_usage.get('price_note')}）")
            lines.append("")
    lines.append("## 运行命令")
    lines.append("")
    lines.append("```powershell")
    lines.append('$env:QA4_ANTHROPIC_API_KEY = "在这里输入你的密钥"')
    lines.append('$env:QA4_MODEL_SONNET = "claude-sonnet-5-5"')
    lines.append("Set-Location G:\\copypan")
    lines.append("& G:\\copypan\\qa4\\backend\\.venv\\Scripts\\python.exe qa4\\tools\\_diag_llm_pick_books.py --self-check")
    lines.append("& G:\\copypan\\qa4\\backend\\.venv\\Scripts\\python.exe qa4\\tools\\_diag_llm_pick_books.py --estimate")
    lines.append("& G:\\copypan\\qa4\\backend\\.venv\\Scripts\\python.exe qa4\\tools\\_diag_llm_pick_books.py --run")
    lines.append("```")
    lines.append("")
    NOTE_PATH.parent.mkdir(parents=True, exist_ok=True)
    NOTE_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {NOTE_PATH}")


async def run_live(
    *,
    model: str,
    books: list[BookEntry],
    book_block: str,
    titles: tuple[str, ...],
) -> tuple[dict[str, list[PickItem]], dict[str, Any], dict[str, list[int]]]:
    key = _env_key()
    if not key:
        raise SystemExit("缺少 QA4_ANTHROPIC_API_KEY（或 CLAUDE_API_KEY）。不读 .env。")
    try:
        from anthropic import AsyncAnthropic
    except ImportError as e:
        raise SystemExit(f"需要 anthropic（backend venv）：{e}") from e

    client = AsyncAnthropic(api_key=key, base_url=_env_base())
    del key

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    results: dict[str, list[PickItem]] = {}
    bad_all: dict[str, list[int]] = {}
    usage_sum: dict[str, Any] = {
        "model": model,
        "n_calls": 0,
        "input": 0,
        "output": 0,
        "cache_creation": 0,
        "cache_read": 0,
        "usd": 0.0,
        "price_missing": False,
    }
    prices = load_prices()
    print(f"实际使用模型：{model}；max_tokens={MAX_TOKENS}", flush=True)

    for title in titles:
        print(f"call title={title}（全量 {len(books)} 本）…", flush=True)
        text, usage, elapsed, stop = await call_one(
            client=client,
            model=model,
            title=title,
            book_block=book_block,
        )
        raw_txt = save_raw_response_text(title, text)
        print(f"  raw → {raw_txt}；stop_reason={stop!r}", flush=True)

        meta_path = raw_txt.with_suffix(".json")
        meta_path.write_text(
            json.dumps(
                {
                    "title": title,
                    "model": model,
                    "max_tokens": MAX_TOKENS,
                    "stop_reason": stop,
                    "elapsed_s": round(elapsed, 3),
                    "usage": usage,
                    "user_message": user_message(title),
                    "raw_txt": str(raw_txt),
                    "response_text": text,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        if stop == "max_tokens":
            raise MaxTokensTruncatedError(title, raw_txt, str(stop))

        counts = parse_usage_counts(usage)
        print(
            f"  tokens input={counts['input']} output={counts['output']} "
            f"cache_write={counts['cache_creation']} cache_read={counts['cache_read']} "
            f"elapsed={elapsed:.1f}s",
            flush=True,
        )
        usage_sum["n_calls"] += 1
        usage_sum["input"] += counts["input"]
        usage_sum["output"] += counts["output"]
        usage_sum["cache_creation"] += counts["cache_creation"]
        usage_sum["cache_read"] += counts["cache_read"]
        usd, missing, _u, _h = est_usd_for_usage(usage, model=model, prices=prices)
        if missing:
            usage_sum["price_missing"] = True
        elif usd is not None:
            usage_sum["usd"] += usd

        picks, bad = parse_picks(text, books)
        results[title] = merge_picks(picks)
        bad_all[title] = sorted(set(bad))
        if bad:
            print(f"  WARNING 越界编号：{bad_all[title]}", flush=True)

    if usage_sum["price_missing"]:
        usage_sum["usd"] = None
        usage_sum["price_note"] = f"价格表缺 `{model}`，费用未计"
    else:
        usage_sum["usd"] = round(float(usage_sum["usd"]), 4)
        usage_sum["price_note"] = f"按 usage × prices.json `{model}`"

    print(
        "合计费用（按 usage）："
        + (f"${usage_sum['usd']:.4f}" if usage_sum["usd"] is not None else "无报价"),
        flush=True,
    )
    print(f"实际使用的模型名：{model}", flush=True)
    return results, usage_sum, bad_all


def load_id_to_book_from_chat(path: Path = BOOKS_CHAT_TXT) -> dict[int, str]:
    """读 books_980_for_chat.txt：每行「编号｜书名」。"""
    if not path.is_file():
        raise SystemExit(f"缺少书单：{path}")
    out: dict[int, str] = {}
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        s = line.strip()
        if not s:
            continue
        if "｜" not in s:
            raise SystemExit(f"书单第 {i} 行格式不对（需「编号｜书名」）：{s!r}")
        left, _, right = s.partition("｜")
        try:
            bid = int(left.strip())
        except ValueError as e:
            raise SystemExit(f"书单第 {i} 行编号非法：{s!r}") from e
        name = right.strip()
        if not name:
            raise SystemExit(f"书单第 {i} 行书名为空：{s!r}")
        if bid in out:
            raise SystemExit(f"书单编号重复：{bid}")
        out[bid] = name
    if not out:
        raise SystemExit(f"书单为空：{path}")
    return out


def format_named_json_array(rows: list[dict[str, Any]]) -> str:
    """与 raw 一致：`[` 换行，每对象一行，`]`；ensure_ascii=False。"""
    lines = ["["]
    for i, obj in enumerate(rows):
        # 固定键序：id → book → 其余原字段顺序（level、reason…）
        ordered: dict[str, Any] = {}
        if "id" in obj:
            ordered["id"] = obj["id"]
        ordered["book"] = obj["book"]
        for k, v in obj.items():
            if k in ("id", "book"):
                continue
            ordered[k] = v
        dump = json.dumps(ordered, ensure_ascii=False, separators=(",", ":"))
        if i < len(rows) - 1:
            dump += ","
        lines.append(dump)
    lines.append("]")
    return "\n".join(lines) + "\n"


def name_one_raw_file(
    raw_path: Path,
    *,
    id_to_book: dict[int, str],
    named_dir: Path = NAMED_DIR,
) -> tuple[Path, int]:
    """给一份 raw JSON 加 book 字段；缺 id 则报错列出。不改 raw。"""
    text = raw_path.read_text(encoding="utf-8")
    try:
        data = parse_json_loose(text)
    except Exception as e:
        raise SystemExit(f"无法解析 JSON：{raw_path}：{e}") from e
    if not isinstance(data, list):
        raise SystemExit(f"原始返回不是 JSON 数组：{raw_path}")

    missing: list[int] = []
    named_rows: list[dict[str, Any]] = []
    for i, row in enumerate(data):
        if not isinstance(row, dict):
            raise SystemExit(f"{raw_path.name} 第 {i} 项不是对象")
        if "id" not in row:
            raise SystemExit(f"{raw_path.name} 第 {i} 项缺少 id")
        try:
            bid = int(row["id"])
        except (TypeError, ValueError) as e:
            raise SystemExit(f"{raw_path.name} 第 {i} 项 id 非法：{row.get('id')!r}") from e
        if bid not in id_to_book:
            missing.append(bid)
            continue
        # 先记下；若有 missing 整文件失败，不写部分结果
        new_row = dict(row)
        new_row["book"] = id_to_book[bid]
        named_rows.append(new_row)

    if missing:
        miss_s = "、".join(str(x) for x in missing)
        raise SystemExit(
            f"{raw_path.name}：书单中找不到以下 id（不跳过、不编造）：{miss_s}"
        )

    named_dir.mkdir(parents=True, exist_ok=True)
    out_path = named_dir / raw_path.name
    out_path.write_text(format_named_json_array(named_rows), encoding="utf-8")
    return out_path, len(named_rows)


def cmd_name_raw(
    *,
    books_path: Path = BOOKS_CHAT_TXT,
    raw_dir: Path = RAW_DIR,
    named_dir: Path = NAMED_DIR,
    titles: tuple[str, ...] = TITLES,
) -> int:
    """只读 raw/ 与书单，写出 named/；不联网。"""
    id_to_book = load_id_to_book_from_chat(books_path)
    print(f"书单：{books_path}（{len(id_to_book)} 本）", flush=True)
    if not raw_dir.is_dir():
        raise SystemExit(f"缺少 raw 目录：{raw_dir}")

    # 优先按 TITLES 顺序；若还有其它 .txt 也处理
    wanted = [raw_dir / f"{t}.txt" for t in titles]
    extras = sorted(
        p for p in raw_dir.glob("*.txt") if p not in wanted and p.is_file()
    )
    paths = [p for p in wanted if p.is_file()] + extras
    missing_files = [p for p in wanted if not p.is_file()]
    if missing_files:
        raise SystemExit(
            "缺少原始返回文件：\n" + "\n".join(str(p) for p in missing_files)
        )

    counts: list[tuple[str, int, Path]] = []
    for raw_path in paths:
        out_path, n = name_one_raw_file(
            raw_path, id_to_book=id_to_book, named_dir=named_dir
        )
        counts.append((raw_path.name, n, out_path))
        print(f"  {raw_path.name} → {out_path}（{n} 条）", flush=True)

    # 追加进笔记末尾（若存在）
    report_lines = [
        "",
        "## --name-raw（给原始返回补书名）",
        "",
        "命令：",
        "",
        "```powershell",
        "Set-Location G:\\copypan",
        "& G:\\copypan\\qa4\\backend\\.venv\\Scripts\\python.exe qa4\\tools\\_diag_llm_pick_books.py --name-raw",
        "```",
        "",
        "条数：",
        "",
    ]
    for name, n, _out in counts:
        report_lines.append(f"- `{name}`：**{n}** 条 → `named/{name}`")
    report_lines.append("")
    if NOTE_PATH.is_file():
        prev = NOTE_PATH.read_text(encoding="utf-8")
        # 去掉旧的同节再追加
        marker = "## --name-raw（给原始返回补书名）"
        if marker in prev:
            prev = prev.split(marker)[0].rstrip() + "\n"
        NOTE_PATH.write_text(prev + "\n".join(report_lines), encoding="utf-8")
        print(f"updated {NOTE_PATH}", flush=True)
    else:
        NOTE_PATH.parent.mkdir(parents=True, exist_ok=True)
        NOTE_PATH.write_text("\n".join(report_lines).lstrip() + "\n", encoding="utf-8")
        print(f"wrote {NOTE_PATH}", flush=True)

    print("合计：", flush=True)
    for name, n, _out in counts:
        print(f"  {name}: {n}", flush=True)
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Claude 盲挑书试验 v2")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--estimate", action="store_true", help="不联网，只估算并写报告")
    g.add_argument("--run", action="store_true", help="真调 Claude（需密钥）")
    g.add_argument("--self-check", action="store_true", help="不联网：检查 create 参数")
    g.add_argument(
        "--name-raw",
        action="store_true",
        help="不联网：给 raw/*.txt 补 book 字段，写出 named/（不改 raw）",
    )
    args = p.parse_args(argv)

    if args.self_check:
        self_check_create_kwargs()
        return 0

    if args.name_raw:
        return cmd_name_raw()

    model = resolve_model()
    print(f"model={model} key_present={bool(_env_key())}", flush=True)

    books = load_book_entries()
    book_block = format_all_books_block(books)
    print(f"books={len(books)} book_block_chars={len(book_block)}", flush=True)
    write_books_chat_txt(books)
    print(f"wrote {BOOKS_CHAT_TXT}", flush=True)

    estimate = estimate_report(
        books=books, book_block=book_block, titles=TITLES, model=model
    )
    print(
        f"estimate calls={estimate['n_calls']} max_tokens={MAX_TOKENS} "
        f"in≈{estimate['total_input_tokens_est']} "
        f"cw≈{estimate['total_cache_write_tokens_est']} "
        f"cr≈{estimate['total_cache_read_tokens_est']} "
        f"out≈{estimate['total_output_tokens_est']} "
        f"usd≈{estimate.get('est_usd')}",
        flush=True,
    )
    print("--- USER（三题）---", flush=True)
    for t in TITLES:
        print(repr(user_message(t)), flush=True)
    print(f"--- SYSTEM 说明字数={len(INSTRUCTION_PROMPT)} ---", flush=True)
    print(INSTRUCTION_PROMPT, flush=True)

    compare_rows: list[dict[str, Any]] = []
    actual_usage: Optional[dict[str, Any]] = None

    if args.estimate:
        write_note(
            model=model,
            books=books,
            book_block=book_block,
            titles=TITLES,
            estimate=estimate,
            run_done=False,
            compare_rows=[],
            actual_usage=None,
        )
        return 0

    results, actual_usage, bad_all = asyncio.run(
        run_live(model=model, books=books, book_block=book_block, titles=TITLES)
    )
    catalog_rows = bab.load_ni_li_rows(COLLECTION_CATALOG)

    for title in TITLES:
        literal = literal_hit_titles(title, catalog_rows)
        picks = results[title]
        claude_set = {x.book_title for x in picks}
        both = literal & claude_set
        only_lit = literal - claude_set
        only_c_high = {x.book_title for x in picks if x.level == "高"} - literal
        only_c_mid = {x.book_title for x in picks if x.level == "中"} - literal
        n_high = sum(1 for x in picks if x.level == "高")

        write_title_csv(OUT_DIR / f"llm_pick_{title}.csv", picks, literal)
        write_only_literal(
            OUT_DIR / f"only_literal_{title}.txt", books, literal, claude_set
        )
        compare_rows.append(
            {
                "题目": title,
                "字面命中数": len(literal),
                "Claude挑数": len(picks),
                "高总数": n_high,
                "两边都有": len(both),
                "仅字面": len(only_lit),
                "仅Claude高": len(only_c_high),
                "仅Claude中": len(only_c_mid),
            }
        )
        if bad_all.get(title):
            print(f"WARNING {title} 越界：{bad_all[title]}", flush=True)
        print(
            f"{title}: literal={len(literal)} claude={len(picks)} high={n_high} "
            f"both={len(both)} only_lit={len(only_lit)} "
            f"only_c_high={len(only_c_high)} only_c_mid={len(only_c_mid)}",
            flush=True,
        )

    write_compare_summary(OUT_DIR / "compare_summary.csv", compare_rows)
    (OUT_DIR / "summary.json").write_text(
        json.dumps(
            {"model": model, "max_tokens": MAX_TOKENS, "usage": actual_usage, "compare": compare_rows},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    write_note(
        model=model,
        books=books,
        book_block=book_block,
        titles=TITLES,
        estimate=estimate,
        run_done=True,
        compare_rows=compare_rows,
        actual_usage=actual_usage,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
