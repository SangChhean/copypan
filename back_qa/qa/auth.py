# -*- coding: utf-8 -*-
"""QA 用户与鉴权数据层（SQLite + JWT）。"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import bcrypt
from jose import JWTError, jwt

DB_PATH = Path(__file__).resolve().parent / "qa_users.db"
JWT_ALGORITHM = "HS256"
TOKEN_EXPIRE_DAYS = 7

# 每日限额：功能 → (今日次数列, 上限列)。提问沿用原有两列。上限 -1 = 不限，0 = 禁用
USAGE_COLUMNS = {
    "qa": ("daily_count", "daily_limit"),
    "tts": ("tts_count", "tts_limit"),
    "asr": ("asr_count", "asr_limit"),
    "translate_en": ("translate_en_count", "translate_en_limit"),
}

JWT_SECRET = os.environ.get("QA_JWT_SECRET", "").strip()
if not JWT_SECRET:
    raise RuntimeError("未配置 QA_JWT_SECRET")

def _hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def _verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """初始化数据库与表结构（不存在则创建）。"""
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                hashed_password TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS invite_codes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL UNIQUE,
                used INTEGER NOT NULL DEFAULT 0,
                used_by TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id TEXT NOT NULL,
                username TEXT,
                question TEXT,
                answer TEXT,
                rating INTEGER NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        existing = {
            row[1]
            for row in conn.execute("PRAGMA table_info(users)").fetchall()
        }
        for col, definition in [
            ("daily_count", "INTEGER NOT NULL DEFAULT 0"),
            ("daily_date", "TEXT NOT NULL DEFAULT '2000-01-01'"),
        ]:
            if col not in existing:
                conn.execute(f"ALTER TABLE users ADD COLUMN {col} {definition}")
        conn.commit()

        # 迁移：daily_limit（v3.3）
        try:
            conn.execute("ALTER TABLE users ADD COLUMN daily_limit INTEGER NOT NULL DEFAULT 3")
            conn.commit()
        except Exception:
            pass  # 字段已存在时忽略

        # 迁移：朗读、语音输入、英文翻译的次数与上限（默认不限）
        existing = {row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
        for feature, (count_col, limit_col) in USAGE_COLUMNS.items():
            if feature == "qa":
                continue
            for col, default in ((count_col, 0), (limit_col, -1)):
                if col not in existing:
                    conn.execute(f"ALTER TABLE users ADD COLUMN {col} INTEGER NOT NULL DEFAULT {default}")
        conn.commit()


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def check_and_increment_daily_usage(username: str, feature: str = "qa") -> dict:
    """
    检查并递增某项功能的每日用量。上限 -1 = 不限（仍计次数），0 = 禁用。
    返回 {"allowed": True/False, "used": int, "limit": int}
    跨天（UTC）自动重置计数；检查与递增在同一个写事务里，并发时不会超额。
    """
    count_col, limit_col = USAGE_COLUMNS[feature]
    today = _today()
    conn = _connect()
    conn.isolation_level = None  # 自己管理事务
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            f"SELECT {count_col}, {limit_col}, daily_date FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        if not row:
            return {"allowed": False, "used": 0, "limit": 0}
        count, limit, date_str = row
        if date_str != today:
            count = 0
        if limit != -1 and count >= limit:
            return {"allowed": False, "used": count, "limit": limit}

        if date_str != today:
            # 各项共用 daily_date，换日时一起归零
            zeros = ", ".join(f"{c} = 0" for c, _ in USAGE_COLUMNS.values())
            conn.execute(f"UPDATE users SET {zeros}, daily_date = ? WHERE username = ?", (today, username))
        conn.execute(f"UPDATE users SET {count_col} = ? WHERE username = ?", (count + 1, username))
        conn.execute("COMMIT")
        return {"allowed": True, "used": count + 1, "limit": limit}
    finally:
        conn.close()  # 没有 COMMIT 的事务随之回滚


def get_all_usage(username: str) -> dict | None:
    """各项功能的今日已用与上限；用户不存在返回 None。"""
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    fresh = row["daily_date"] == _today()
    return {
        feature: {"used": row[count_col] if fresh else 0, "limit": row[limit_col]}
        for feature, (count_col, limit_col) in USAGE_COLUMNS.items()
    }


def get_daily_usage(username: str) -> dict:
    """只查询当日提问用量，不递增。"""
    usage = get_all_usage(username)
    return usage["qa"] if usage else {"used": 0, "limit": 0}


def create_invite_code(code: str) -> bool:
    code = (code or "").strip()
    if not code:
        return False
    try:
        with _connect() as conn:
            conn.execute("INSERT INTO invite_codes(code, used) VALUES(?, 0)", (code,))
            conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def use_invite_code(code: str, username: str) -> bool:
    code = (code or "").strip()
    username = (username or "").strip()
    if not code or not username:
        return False
    with _connect() as conn:
        cur = conn.execute(
            """
            UPDATE invite_codes
            SET used = 1, used_by = ?
            WHERE code = ? AND used = 0
            """,
            (username, code),
        )
        conn.commit()
        return cur.rowcount > 0


def create_user(username: str, password: str, daily_limit: int = 3) -> bool:
    username = (username or "").strip()
    password = password or ""
    if not username or not password:
        return False
    hashed = _hash_password(password)
    try:
        with _connect() as conn:
            conn.execute(
                "INSERT INTO users(username, hashed_password, daily_limit) VALUES(?, ?, ?)",
                (username, hashed, daily_limit),
            )
            conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def set_user_daily_limit(username: str, daily_limit: int) -> bool:
    """设置指定用户的每日问答上限。"""
    with _connect() as conn:
        cur = conn.execute(
            "UPDATE users SET daily_limit = ? WHERE username = ?",
            (daily_limit, username),
        )
        conn.commit()
        return cur.rowcount > 0


def set_user_limits(username: str, limits: dict[str, int]) -> bool:
    """一次设置多项上限；一条 UPDATE，全部成功或全部不改。"""
    sets = ", ".join(f"{USAGE_COLUMNS[feature][1]} = ?" for feature in limits)
    with _connect() as conn:
        cur = conn.execute(f"UPDATE users SET {sets} WHERE username = ?", (*limits.values(), username))
        conn.commit()
        return cur.rowcount > 0


def verify_user(username: str, password: str) -> bool:
    username = (username or "").strip()
    password = password or ""
    if not username or not password:
        return False
    with _connect() as conn:
        row = conn.execute(
            "SELECT hashed_password FROM users WHERE username = ?",
            (username,),
        ).fetchone()
    if not row:
        return False
    return _verify_password(password, row["hashed_password"])


def create_token(username: str) -> str:
    username = (username or "").strip()
    if not username:
        raise ValueError("username 不能为空")
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": username,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(days=TOKEN_EXPIRE_DAYS)).timestamp()),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def verify_token(token: str) -> str | None:
    token = (token or "").strip()
    if not token:
        return None
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        sub = payload.get("sub")
        return str(sub) if isinstance(sub, str) and sub.strip() else None
    except JWTError:
        return None


def list_users() -> list[dict]:
    """用户列表，附今日提问次数与上限。"""
    today = _today()
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT id, username, created_at, daily_limit AS qa_limit,
                   CASE WHEN daily_date = ? THEN daily_count ELSE 0 END AS qa_used
            FROM users
            ORDER BY id DESC
            """,
            (today,),
        ).fetchall()
    return [dict(row) for row in rows]


def feedback_usernames() -> dict[str, str]:
    """有反馈的 request_id → 用户名（给以前的费用记录补上用户）。"""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT request_id, username FROM feedback WHERE request_id != '' AND username != '' ORDER BY id"
        ).fetchall()
    return {row["request_id"]: row["username"] for row in rows}


def delete_user(username: str) -> bool:
    """删除用户，不存在返回 False。"""
    with _connect() as conn:
        cur = conn.execute("DELETE FROM users WHERE username = ?", (username,))
        conn.commit()
        return cur.rowcount > 0


def list_invite_codes() -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT id, code, used, used_by, created_at
            FROM invite_codes
            ORDER BY id DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]


def insert_feedback(request_id: str, username: str, question: str, answer: str, rating: int) -> None:
    """写入一条反馈记录"""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO feedback(request_id, username, question, answer, rating, created_at)
            VALUES(?, ?, ?, ?, ?, ?)
            """,
            (request_id, username, question, answer, int(rating), now),
        )
        conn.commit()


def get_feedback_stats() -> dict:
    """返回反馈统计与最近 20 条差评记录。"""
    with _connect() as conn:
        up = conn.execute(
            "SELECT COUNT(1) AS c FROM feedback WHERE rating = 1"
        ).fetchone()
        down = conn.execute(
            "SELECT COUNT(1) AS c FROM feedback WHERE rating = -1"
        ).fetchone()
        rows = conn.execute(
            """
            SELECT request_id, username, question, answer, created_at
            FROM feedback
            WHERE rating = -1
            ORDER BY id DESC
            LIMIT 20
            """
        ).fetchall()

    thumbs_up = int((up or {}).get("c", 0)) if isinstance(up, dict) else int(up["c"] if up else 0)
    thumbs_down = int((down or {}).get("c", 0)) if isinstance(down, dict) else int(down["c"] if down else 0)
    total = thumbs_up + thumbs_down
    rate = round(thumbs_up / total, 4) if total else 0.0
    recent_down = [dict(row) for row in rows]
    return {
        "thumbs_up": thumbs_up,
        "thumbs_down": thumbs_down,
        "rate": rate,
        "recent_down": recent_down,
    }


# 模块加载即确保表存在（满足“启动时自动建表”）
init_db()

