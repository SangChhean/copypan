# -*- coding: utf-8 -*-
"""
费用记录（问答站、全备供应共用代码，数据各自独立），与 Redis 监控、用户数据库互不影响。

- configure()：各站启动时设置自己的数据库路径、功能列表和中文名称；没有设置时什么都不记
- track()：路由里包住一次用户操作（一条 usage_requests），并放好上下文
- attach()：同一次操作的后续步骤（如另一个请求里的排版），只放上下文，不另算一次
- _sink()：各付费调用上报到这里，换算费用后写 usage_calls
- startup()：启动时执行，定下「开始统计时间」并导入 Redis 里以前的记录
- month_summary() / month_csv()：费用页

写库在单独的线程里进行；失败只写日志。不保存问题、答案、音频或任何用户输入的文字。
这里没有删除记录的函数，是有意的。
"""
from __future__ import annotations

import atexit
import contextlib
import csv
import hashlib
import io
import json
import logging
import queue
import re
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Iterator

from back_qa.qa.usage_pricing import claude_units, compute_cost, find_price, get_field, int_field
from back_shared import usage_context

logger = logging.getLogger("qa")

DB_PATH: Path | None = None
FEATURES: dict[str, str] = {}  # 功能 → 费用页与 CSV 里的名称；提问一律叫 "qa"


def configure(db_path: Path, features: dict[str, str]) -> None:
    global DB_PATH, FEATURES
    DB_PATH, FEATURES = Path(db_path), dict(features)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS usage_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT NOT NULL,
    ts TEXT NOT NULL,
    username TEXT NOT NULL,
    feature TEXT NOT NULL,
    cache_hit INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_usage_requests_ts ON usage_requests(ts);
CREATE TABLE IF NOT EXISTS usage_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT NOT NULL,
    ts TEXT NOT NULL,
    username TEXT NOT NULL,
    feature TEXT NOT NULL,
    step TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    characters INTEGER,
    usage_detail TEXT,
    cost_usd REAL,
    no_price INTEGER NOT NULL DEFAULT 0,
    estimated INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_usage_calls_ts ON usage_calls(ts);
CREATE TABLE IF NOT EXISTS usage_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    request_id TEXT NOT NULL,
    cache_hit INTEGER NOT NULL DEFAULT 0,
    total_cost_usd REAL NOT NULL DEFAULT 0,
    username TEXT,
    UNIQUE(ts, request_id, cache_hit)
);
CREATE TABLE IF NOT EXISTS usage_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(_SCHEMA)
    return conn


@contextlib.contextmanager
def _db() -> Iterator[sqlite3.Connection]:
    """提交并关闭（sqlite3 自带的 with 只提交、不关闭）。"""
    conn = _connect()
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def _iso(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# 写入线程
# ---------------------------------------------------------------------------

_queue: "queue.Queue[Any]" = queue.Queue(maxsize=20000)
_writer: threading.Thread | None = None
_writer_lock = threading.Lock()


def _write_batch(rows: list[tuple[str, dict[str, Any]]]) -> None:
    with _db() as conn:
        for table, row in rows:
            cols = ", ".join(row)
            marks = ", ".join(f":{c}" for c in row)
            conn.execute(f"INSERT INTO {table}({cols}) VALUES({marks})", row)


def _writer_loop() -> None:
    while True:
        items = [_queue.get()]
        with contextlib.suppress(queue.Empty):
            while len(items) < 500:
                items.append(_queue.get_nowait())
        rows = [i for i in items if not isinstance(i, threading.Event)]
        if rows:
            try:
                _write_batch(rows)
            except Exception as e:
                logger.error("[usage] 写入失败，丢失 %d 条: %s", len(rows), e)
        for i in items:
            if isinstance(i, threading.Event):
                i.set()


def _enqueue(item: Any) -> None:
    global _writer
    if _writer is None or not _writer.is_alive():
        with _writer_lock:
            if _writer is None or not _writer.is_alive():
                _writer = threading.Thread(target=_writer_loop, name="qa-usage-writer", daemon=True)
                _writer.start()
    try:
        _queue.put_nowait(item)
    except queue.Full:
        logger.error("[usage] 写入队列已满，丢失 1 条")


def flush(timeout: float = 5.0) -> bool:
    """等已排队的记录写完（查询前、关闭时、测试用）。会阻塞，不要在事件循环里直接调用。"""
    if _writer is None:
        return True
    done = threading.Event()
    _enqueue(done)
    return done.wait(timeout)


atexit.register(flush)


# ---------------------------------------------------------------------------
# 记录
# ---------------------------------------------------------------------------

@contextlib.contextmanager
def attach(username: str, feature: str, request_id: str) -> Iterator[usage_context.UsageContext]:
    """放好费用上下文，不另算一次操作。没有 configure() 时只返回对象，调用不会被记录。"""
    ctx = usage_context.UsageContext(request_id, username, feature, _sink)
    if DB_PATH is None:
        yield ctx
        return
    with usage_context.activate(ctx):
        yield ctx


@contextlib.contextmanager
def track(username: str, feature: str, request_id: str) -> Iterator[usage_context.UsageContext]:
    """
    包住一次用户操作。结束时写一条 usage_requests（缓存命中也算一次）。
    SSE / 流式响应要在生成器内部使用：生成器跑在另一个任务里。
    """
    ts = datetime.now(timezone.utc)
    ctx = None
    try:
        with attach(username, feature, request_id) as ctx:
            yield ctx
    finally:
        if DB_PATH is not None and ctx is not None and not ctx.rejected:
            _enqueue(("usage_requests", {
                "request_id": request_id, "ts": _iso(ts), "username": username,
                "feature": feature, "cache_hit": int(ctx.cache_hit),
            }))


async def track_stream(
    username: str, feature: str, request_id: str, chunks: AsyncIterator[bytes],
) -> AsyncIterator[bytes]:
    """流式响应：在生成器里放好费用上下文（响应在另一个任务里发送）。"""
    with track(username, feature, request_id):
        async for chunk in chunks:
            yield chunk


def json_or_empty(resp: Any) -> dict:
    try:
        data = resp.json()
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def record_minimax(call: Any, data: dict, text: str) -> None:
    """MiniMax 出错时也可能返回 200；有计费字符数或有音频才算收费。"""
    billed = (data.get("extra_info") or {}).get("usage_characters")
    if billed:
        call.done({"characters": billed})
    elif (data.get("data") or {}).get("audio"):
        # 官方计法：一个中文字算 2 个字符，其他算 1 个
        call.done({"characters": sum(2 if usage_context.is_cjk(c) else 1 for c in text)}, estimated=True)


def _gemini_units(usage: Any) -> dict[str, int]:
    cached = int_field(usage, "cached_content_token_count", "cachedContentTokenCount")
    prompt = int_field(usage, "prompt_token_count", "promptTokenCount")
    return {
        "input": max(prompt - cached, 0),
        "cache_read": cached,
        "output": int_field(usage, "candidates_token_count", "candidatesTokenCount")
        + int_field(usage, "thoughts_token_count", "thoughtsTokenCount"),
    }


def _is_openai_text(usage: Any) -> bool:
    """Chat / Responses 的用量字段；语音转写用的是 input_token_details（单数）。"""
    return get_field(usage, "prompt_tokens", "input_tokens_details") is not None


def _chat_units(usage: Any) -> dict[str, int]:
    prompt = int_field(usage, "prompt_tokens", "input_tokens")
    cached = int_field(get_field(usage, "prompt_tokens_details", "input_tokens_details"), "cached_tokens")
    return {
        "input": max(prompt - cached, 0),
        "cache_read": cached,
        "output": int_field(usage, "completion_tokens", "output_tokens"),
    }


def _openai_units(usage: Any) -> dict[str, int]:
    if _is_openai_text(usage):
        return _chat_units(usage)
    detail = get_field(usage, "input_token_details")
    audio = int_field(detail, "audio_tokens")
    if detail is None:
        audio = int_field(usage, "input_tokens")  # 没有细分时按音频计（见 _sink，标为估算）
    return {
        "input": max(int_field(usage, "input_tokens") - audio, 0),
        "audio_input": audio,
        "output": int_field(usage, "output_tokens"),
    }


_UNITS = {
    "claude": claude_units,
    "gemini": _gemini_units,
    "openai": _openai_units,
    "deepseek": _chat_units,
    "openrouter": lambda u: {"input": int_field(u, "prompt_tokens", "total_tokens")},
    "jina": lambda u: {"input": int_field(u, "total_tokens")},
    "minimax": lambda u: {"characters": int_field(u, "characters")},
    "elevenlabs": lambda u: {"characters": int_field(u, "characters")},
}


def _sink(*, ctx: usage_context.UsageContext, ts: datetime, step: str, provider: str, model: str,
          usage: Any, status: str, estimated: bool = False, min_output_tokens: int = 0) -> None:
    row: dict[str, Any] = {
        "request_id": ctx.request_id, "ts": _iso(ts), "username": ctx.username,
        "feature": ctx.feature, "step": step, "provider": provider, "model": str(model or ""),
        "input_tokens": None, "output_tokens": None, "characters": None, "usage_detail": None,
        "cost_usd": None, "no_price": 0, "estimated": 0, "status": status,
    }
    units = _UNITS[provider](usage) if usage is not None else {}
    if min_output_tokens:
        units["output"] = max(units.get("output", 0), min_output_tokens)
    billed = get_field(usage, "cost") if provider == "openrouter" and usage is not None else None
    if any(units.values()) or billed is not None:
        if "characters" in units:
            row["characters"] = units["characters"]
        else:
            row["input_tokens"] = sum(v for k, v in units.items() if k != "output")
            row["output_tokens"] = units.get("output", 0)
        row["usage_detail"] = json.dumps({k: v for k, v in units.items() if v})
        if isinstance(billed, (int, float)):
            row["cost_usd"] = float(billed)
        else:
            row["cost_usd"] = compute_cost(find_price(provider, row["model"], ts), units)
        row["no_price"] = int(row["cost_usd"] is None)
        if provider == "openai" and get_field(usage, "input_token_details") is None and not _is_openai_text(usage):
            estimated = True
        row["estimated"] = int(estimated)
    elif status == "ok":
        row["status"] = "no_usage"
    _enqueue(("usage_calls", row))


# ---------------------------------------------------------------------------
# 启动：开始统计时间 + 导入以前的记录
# ---------------------------------------------------------------------------

def _get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM usage_meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def startup(redis_client: Any, monitor_key: str, usernames: dict[str, str]) -> None:
    """
    可重复执行。usernames：feedback 表里的 request_id → 用户名。
    Redis 不可用或读取失败时不标记完成，下次启动再导入。
    """
    try:
        with _db() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO usage_meta(key, value) VALUES('start_at', ?)",
                (_iso(datetime.now(timezone.utc)),),
            )
            start_at = _get_meta(conn, "start_at")
            imported = _get_meta(conn, "history_imported_at")
        if imported:
            return
        if redis_client is None:
            logger.warning("[usage] Redis 不可用，以前的记录留待下次启动导入")
            return
        raws = redis_client.lrange(monitor_key, 0, -1)
        rows = _history_rows(raws, start_at or "", usernames)
        with _db() as conn:
            before = conn.total_changes
            conn.executemany(
                "INSERT OR IGNORE INTO usage_history(ts, request_id, cache_hit, total_cost_usd, username)"
                " VALUES(?, ?, ?, ?, ?)", rows,
            )
            added = conn.total_changes - before
            conn.execute(
                "INSERT OR REPLACE INTO usage_meta(key, value) VALUES('history_imported_at', ?)",
                (_iso(datetime.now(timezone.utc)),),
            )
            months = conn.execute(
                "SELECT substr(ts, 1, 7) AS m, COUNT(*) AS n, SUM(total_cost_usd) AS usd"
                " FROM usage_history GROUP BY m ORDER BY m"
            ).fetchall()
        logger.info("[usage] 导入以前的记录 %d 条（读到 %d 条，开始统计时间 %s）", added, len(raws), start_at)
        for m in months:
            logger.info("[usage]   %s：%d 次，$%.4f", m["m"], m["n"], m["usd"])
    except Exception as e:
        logger.error("[usage] 初始化或导入失败（不影响使用，下次启动再试）: %s", e)


_TS_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")


def _history_rows(raws: list[Any], start_at: str, usernames: dict[str, str]) -> list[tuple]:
    rows = []
    for raw in raws:
        try:
            rec = json.loads(raw)
            ts = str(rec.get("ts") or "")
            if not _TS_RE.fullmatch(ts) or ts >= start_at:
                continue
            rid = str(rec.get("request_id") or "")
            if not rid:
                data = raw if isinstance(raw, bytes) else str(raw).encode("utf-8")
                rid = "sha1:" + hashlib.sha1(data).hexdigest()
            rows.append((ts, rid, int(bool(rec.get("cache_hit"))),
                         float(rec.get("total_cost_usd") or 0), usernames.get(rid)))
        except (ValueError, TypeError, AttributeError):
            continue  # 坏记录跳过
    return rows


# ---------------------------------------------------------------------------
# 费用页
# ---------------------------------------------------------------------------

def month_range(month: str) -> tuple[str, str]:
    """'2026-12' → 这个月（UTC）的起止时间，含起不含止。格式不对抛 ValueError。"""
    if not re.fullmatch(r"20\d{2}-(?:0[1-9]|1[0-2])", month):
        raise ValueError("month 格式应为 YYYY-MM")
    year, mon = int(month[:4]), int(month[5:])
    nxt = f"{year + 1}-01" if mon == 12 else f"{year}-{mon + 1:02d}"
    return f"{month}-01T00:00:00Z", f"{nxt}-01T00:00:00Z"


def month_summary(month: str, existing_users: set[str]) -> dict[str, Any]:
    period = month_range(month)
    flush()
    where = "WHERE ts >= ? AND ts < ?"
    with _db() as conn:
        start_at = _get_meta(conn, "start_at")
        counts = conn.execute(
            f"SELECT username, feature, COUNT(*) AS n FROM usage_requests {where} GROUP BY 1, 2", period
        ).fetchall()
        costs = conn.execute(
            f"SELECT username, feature, SUM(cost_usd) AS usd, SUM(no_price) AS no_price"
            f" FROM usage_calls {where} GROUP BY 1, 2", period
        ).fetchall()
        providers = conn.execute(
            f"SELECT provider, COUNT(*) AS calls, COALESCE(SUM(cost_usd), 0) AS cost_usd"
            f" FROM usage_calls {where} GROUP BY 1 ORDER BY 3 DESC, 1", period
        ).fetchall()
        flags = conn.execute(
            f"SELECT COALESCE(SUM(estimated), 0) AS estimated, COALESCE(SUM(no_price), 0) AS no_price,"
            f" COALESCE(SUM(cost_usd IS NULL AND no_price = 0), 0) AS no_usage FROM usage_calls {where}", period
        ).fetchone()
        unpriced = conn.execute(
            f"SELECT DISTINCT provider || ' / ' || model AS m FROM usage_calls {where} AND no_price = 1 ORDER BY 1",
            period,
        ).fetchall()
        history = conn.execute(
            f"SELECT username, COUNT(*) AS n, SUM(total_cost_usd) AS usd FROM usage_history {where}"
            f" GROUP BY username ORDER BY usd DESC, username", period
        ).fetchall()
        months = {r[0] for table in ("usage_requests", "usage_calls", "usage_history")
                  for r in conn.execute(f"SELECT DISTINCT substr(ts, 1, 7) FROM {table}")}

    users: dict[str, dict[str, Any]] = {}

    def cell(username: str, feature: str) -> dict[str, Any]:
        user = users.setdefault(username, {
            "username": username, "deleted": username not in existing_users,
            "features": {f: {"count": 0, "cost_usd": 0.0, "no_price": 0} for f in FEATURES},
        })
        return user["features"].setdefault(feature, {"count": 0, "cost_usd": 0.0, "no_price": 0})

    for r in counts:
        cell(r["username"], r["feature"])["count"] = r["n"]
    for r in costs:
        cell(r["username"], r["feature"]).update(cost_usd=r["usd"] or 0.0, no_price=r["no_price"])
    total = sum(p["cost_usd"] for p in providers)
    for user in users.values():
        user["total_usd"] = sum(f["cost_usd"] for f in user["features"].values())
        user["share"] = user["total_usd"] / total if total else 0.0

    return {
        "month": month,
        "features": [{"key": k, "label": v} for k, v in FEATURES.items()],
        "months": sorted(months | {month, _iso(datetime.now(timezone.utc))[:7]}, reverse=True),
        "start_at": start_at,
        "total_usd": total,
        "questions": sum(u["features"]["qa"]["count"] for u in users.values()),
        "users": sorted(users.values(), key=lambda u: (-u["total_usd"], u["username"])),
        "providers": [dict(p) for p in providers],
        "estimated_calls": flags["estimated"],
        "no_price_calls": flags["no_price"],
        "no_price_models": [r["m"] for r in unpriced],
        "no_usage_calls": flags["no_usage"],
        "history": {
            "count": sum(r["n"] for r in history),
            "cost_usd": sum(r["usd"] for r in history),
            "users": [{"username": r["username"], "count": r["n"], "cost_usd": r["usd"]}
                      for r in history if r["username"]],
        } if history else None,
    }


def _csv_text(value: str) -> str:
    """表格软件会把 = + - @ 开头的格子当公式执行，前面加单引号。"""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r", "\n") else value


def month_csv(month: str, existing_users: set[str]) -> str:
    """当月按用户汇总（上线后的记录），带 BOM，Excel 可直接打开。"""
    data = month_summary(month, existing_users)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["月份(UTC)", "用户名", "已删除",
                     *(f"{name}{kind}" for name in FEATURES.values() for kind in ("次数", "费用(美元)")),
                     "合计(美元)", "占比", "没有单价的调用"])
    for u in data["users"]:
        cells = [v for f in FEATURES for v in
                 (u["features"][f]["count"], f"{u['features'][f]['cost_usd']:.6f}")]
        writer.writerow([month, _csv_text(u["username"]), "是" if u["deleted"] else "",
                         *cells, f"{u['total_usd']:.6f}", f"{u['share']:.2%}",
                         sum(f["no_price"] for f in u["features"].values())])
    return "\ufeff" + out.getvalue()
