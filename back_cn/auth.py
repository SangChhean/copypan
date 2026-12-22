# -*- coding: utf-8 -*-
"""CN 站用户与鉴权数据层（SQLite + JWT），与 back_qa 用户体系隔离。"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator
from zoneinfo import ZoneInfo

import bcrypt
from fastapi import Request
from jose import JWTError, jwt

DB_PATH = Path(__file__).resolve().parent / "cn_users.db"
JWT_ALGORITHM = "HS256"
TOKEN_EXPIRE_DAYS = 7
# 登录失效（无 token / 无效 / 过期）统一的 401 文案，get_current_user 与管理员鉴权共用
UNAUTHORIZED_DETAIL = "未登录或 token 无效或已过期"

FEATURES = (
    "outline",
    "translate",
    "qa",
    "burden",
    "asr",
    "roundtable",
    "ministry_pursuit",
    "es_search",
    "tts",
    "translate_en",
    "outline_en",
)

FEATURE_LABELS: dict[str, str] = {
    "outline": "纲目制作",
    "translate": "纲目翻译",
    "qa": "职事问答",
    "burden": "负担说明",
    "asr": "语音转写",
    "roundtable": "小排材料制作",
    "ministry_pursuit": "职事书报追求材料制作",
    "es_search": "职事信息搜寻",
    "tts": "朗读",
    "translate_en": "问答英文翻译",
    "outline_en": "纲目英译",
}

JWT_SECRET = os.environ.get("CN_JWT_SECRET", "").strip()
if not JWT_SECRET:
    raise RuntimeError("未配置 CN_JWT_SECRET")


def _default_limits() -> dict[str, int]:
    return {
        "outline": int(os.getenv("CN_DAILY_LIMIT_OUTLINE", "3")),
        "translate": int(os.getenv("CN_DAILY_LIMIT_TRANSLATE", "3")),
        "qa": int(os.getenv("CN_DAILY_LIMIT_QA", "3")),
        "burden": int(os.getenv("CN_DAILY_LIMIT_BURDEN", "20")),
        "asr": int(os.getenv("CN_DAILY_LIMIT_ASR", "20")),
        "roundtable": int(os.getenv("CN_DAILY_LIMIT_ROUNDTABLE", "2")),
        "ministry_pursuit": int(os.getenv("CN_DAILY_LIMIT_MINISTRY_PURSUIT", "2")),
        "es_search": int(os.getenv("CN_DAILY_LIMIT_ES_SEARCH", "1")),
        "tts": int(os.getenv("CN_DAILY_LIMIT_TTS", "-1")),
        "translate_en": int(os.getenv("CN_DAILY_LIMIT_TRANSLATE_EN", "-1")),
        "outline_en": int(os.getenv("CN_DAILY_LIMIT_OUTLINE_EN", "-1")),
    }


def _feature_count_limit_select_sql() -> str:
    return ", ".join(f"count_{f}, limit_{f}" for f in FEATURES)


def _update_feature_counts(
    conn: sqlite3.Connection,
    username: str,
    date_str: str,
    counts: dict[str, int],
) -> None:
    set_parts = ["daily_date = ?"] + [f"count_{f} = ?" for f in FEATURES]
    values: list[Any] = [date_str] + [counts[f] for f in FEATURES] + [username]
    conn.execute(
        f"UPDATE users SET {', '.join(set_parts)} WHERE username = ?",
        values,
    )


def _beijing_now() -> datetime:
    """当前上海时间。

    Windows 上若未安装 tzdata，ZoneInfo('Asia/Shanghai') 会失败；
    此时回退到固定 UTC+8，避免配额相关接口全部 500。
    """
    try:
        tz = ZoneInfo("Asia/Shanghai")
    except Exception:
        tz = timezone(timedelta(hours=8))
    return datetime.now(tz)


def _today() -> str:
    """按上海时区取当天日期（YYYY-MM-DD）。"""
    return _beijing_now().strftime("%Y-%m-%d")


def _now_str() -> str:
    """按上海时区取当前时间（YYYY-MM-DD HH:MM:SS）；usage_logs.created_at 用，与 daily_date 同一时区。"""
    return _beijing_now().strftime("%Y-%m-%d %H:%M:%S")


def _hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def _verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


# 等待其它连接释放锁的最长秒数（sqlite3 默认 5 秒）；扣费事务通常只持锁几毫秒
DB_TIMEOUT_SECONDS = 10


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=DB_TIMEOUT_SECONDS)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def _immediate_transaction() -> Iterator[sqlite3.Connection]:
    """BEGIN IMMEDIATE 写事务：一开始就拿写锁，事务内「读额度 → 判断 → 扣费/退还 → 写记录」是原子的，
    并发请求不会同时通过额度检查。正常结束 COMMIT；任何异常先 ROLLBACK 再原样抛出。"""
    conn = _connect()
    conn.isolation_level = None  # 关闭 sqlite3 模块的隐式事务，由这里显式控制
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
    finally:
        conn.close()


def _insert_usage_log(conn: sqlite3.Connection, username: str, feature: str, amount: int) -> None:
    """写一条使用记录（扣费为正、退还为负）；只记用户名/功能/数量/时间，不记任何用户输入。"""
    conn.execute(
        "INSERT INTO usage_logs (username, feature, amount, created_at) VALUES (?, ?, ?, ?)",
        (username, feature, amount, _now_str()),
    )


def init_db() -> None:
    """初始化数据库与表结构（不存在则创建）。"""
    limits = _default_limits()
    with _connect() as conn:
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                hashed_password TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                daily_date TEXT NOT NULL DEFAULT '2000-01-01',
                count_outline INTEGER NOT NULL DEFAULT 0,
                limit_outline INTEGER NOT NULL DEFAULT {limits['outline']},
                count_translate INTEGER NOT NULL DEFAULT 0,
                limit_translate INTEGER NOT NULL DEFAULT {limits['translate']},
                count_qa INTEGER NOT NULL DEFAULT 0,
                limit_qa INTEGER NOT NULL DEFAULT {limits['qa']},
                count_burden INTEGER NOT NULL DEFAULT 0,
                limit_burden INTEGER NOT NULL DEFAULT {limits['burden']},
                count_asr INTEGER NOT NULL DEFAULT 0,
                limit_asr INTEGER NOT NULL DEFAULT {limits['asr']},
                count_roundtable INTEGER NOT NULL DEFAULT 0,
                limit_roundtable INTEGER NOT NULL DEFAULT {limits['roundtable']},
                count_ministry_pursuit INTEGER NOT NULL DEFAULT 0,
                limit_ministry_pursuit INTEGER NOT NULL DEFAULT {limits['ministry_pursuit']},
                count_es_search INTEGER NOT NULL DEFAULT 0,
                limit_es_search INTEGER NOT NULL DEFAULT {limits['es_search']},
                count_tts INTEGER NOT NULL DEFAULT 0,
                limit_tts INTEGER NOT NULL DEFAULT {limits['tts']},
                count_translate_en INTEGER NOT NULL DEFAULT 0,
                limit_translate_en INTEGER NOT NULL DEFAULT {limits['translate_en']},
                count_outline_en INTEGER NOT NULL DEFAULT 0,
                limit_outline_en INTEGER NOT NULL DEFAULT {limits['outline_en']},
                is_admin INTEGER NOT NULL DEFAULT 0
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
        try:
            conn.execute(
                "ALTER TABLE users ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0"
            )
        except sqlite3.OperationalError:
            pass
        for col_sql in (
            "ALTER TABLE users ADD COLUMN count_ministry_pursuit INTEGER NOT NULL DEFAULT 0",
            f"ALTER TABLE users ADD COLUMN limit_ministry_pursuit INTEGER NOT NULL DEFAULT {limits['ministry_pursuit']}",
            "ALTER TABLE users ADD COLUMN count_es_search INTEGER NOT NULL DEFAULT 0",
            f"ALTER TABLE users ADD COLUMN limit_es_search INTEGER NOT NULL DEFAULT {limits['es_search']}",
            *(
                f"ALTER TABLE users ADD COLUMN {col}"
                for f in ("tts", "translate_en", "outline_en")
                for col in (
                    f"count_{f} INTEGER NOT NULL DEFAULT 0",
                    f"limit_{f} INTEGER NOT NULL DEFAULT {limits[f]}",
                )
            ),
        ):
            try:
                conn.execute(col_sql)
            except sqlite3.OperationalError:
                pass
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS material_categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                dir_name TEXT NOT NULL UNIQUE,
                sort_order INTEGER DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS materials (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category_id INTEGER NOT NULL REFERENCES material_categories(id),
                display_name TEXT NOT NULL,
                stored_name TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        # 使用记录：每次扣费 +amount、每次实际退还 -amount；created_at 为北京时间
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS usage_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                feature TEXT NOT NULL,
                amount INTEGER NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_usage_logs_feature_time ON usage_logs (feature, created_at)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_usage_logs_user_time ON usage_logs (username, created_at)"
        )
        conn.commit()
    print("[CN] materials tables ready")


def check_and_increment_daily_usage(
    username: str, feature: str, amount: int = 1
) -> dict:
    """
    检查并递增指定功能的每日用量。
    feature ∈ FEATURES
    amount: 一次扣减次数（默认 1，兼容其它功能的原有调用）
    返回 {"allowed", "used", "limit", "feature"}
    """
    if feature not in FEATURES:
        raise ValueError(f"未知 feature: {feature!r}")
    if not isinstance(amount, int) or amount < 1:
        raise ValueError(f"amount 必须为正整数，收到: {amount!r}")

    with _immediate_transaction() as conn:
        today = _today()
        row = conn.execute(
            f"""
            SELECT daily_date, {_feature_count_limit_select_sql()}
            FROM users WHERE username = ?
            """,
            (username,),
        ).fetchone()
        if not row:
            return {"allowed": False, "used": 0, "limit": 0, "feature": feature}

        date_str = row["daily_date"]
        counts = {f: row[f"count_{f}"] for f in FEATURES}
        limits = {f: row[f"limit_{f}"] for f in FEATURES}

        if date_str != today:
            counts = {f: 0 for f in FEATURES}
            date_str = today

        used = counts[feature]
        limit = limits[feature]

        if limit != -1 and used + amount > limit:
            # 额度不足：不扣费、不写记录
            return {"allowed": False, "used": used, "limit": limit, "feature": feature}

        counts[feature] = used + amount
        _update_feature_counts(conn, username, date_str, counts)
        # 与扣费在同一事务：写记录失败则扣费一并回滚
        _insert_usage_log(conn, username, feature, amount)
        return {
            "allowed": True,
            "used": counts[feature],
            "limit": limit,
            "feature": feature,
        }


def refund_daily_usage(username: str, feature: str, amount: int = 1) -> None:
    """
    生成失败时退还配额（count 按 amount 减少，不低于 0）。
    跟 check_and_increment_daily_usage 是一对；amount 默认 1，兼容原有调用。
    """
    if feature not in FEATURES:
        raise ValueError(f"未知 feature: {feature!r}")
    if not isinstance(amount, int) or amount < 0:
        raise ValueError(f"amount 必须为非负整数，收到: {amount!r}")
    if amount == 0:
        return

    with _immediate_transaction() as conn:
        today = _today()
        row = conn.execute(
            f"""
            SELECT daily_date, {_feature_count_limit_select_sql()}
            FROM users WHERE username = ?
            """,
            (username,),
        ).fetchone()
        if not row:
            return

        date_str = row["daily_date"]
        counts = {f: row[f"count_{f}"] for f in FEATURES}

        if date_str != today:
            counts = {f: 0 for f in FEATURES}
            date_str = today

        before = counts[feature]
        counts[feature] = max(0, before - amount)
        _update_feature_counts(conn, username, date_str, counts)
        # 按实际退还量记录（计数不低于 0 的截断、跨天清零都会让实际值小于 amount）；为 0 不写
        refunded = before - counts[feature]
        if refunded > 0:
            _insert_usage_log(conn, username, feature, -refunded)


def get_daily_usage(username: str) -> dict:
    """返回 FEATURES 中各组用量，不递增。"""
    today = _today()
    conn = _connect()
    try:
        row = conn.execute(
            f"""
            SELECT daily_date, {_feature_count_limit_select_sql()}
            FROM users WHERE username = ?
            """,
            (username,),
        ).fetchone()
        if not row:
            return {f: {"used": 0, "limit": 0} for f in FEATURES}

        reset = row["daily_date"] != today
        return {
            f: {
                "used": 0 if reset else row[f"count_{f}"],
                "limit": row[f"limit_{f}"],
            }
            for f in FEATURES
        }
    finally:
        conn.close()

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


def get_user(username: str) -> dict[str, Any] | None:
    username = (username or "").strip()
    if not username:
        return None
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT id, username, created_at, is_admin
            FROM users WHERE username = ?
            """,
            (username,),
        ).fetchone()
    if not row:
        return None
    return {
        "id": row["id"],
        "username": row["username"],
        "created_at": row["created_at"],
        "is_admin": bool(row["is_admin"]),
    }


def create_user(username: str, password: str, *, is_admin: bool = False) -> bool:
    username = (username or "").strip()
    password = password or ""
    if not username or not password:
        return False
    limits = _default_limits()
    hashed = _hash_password(password)
    admin_flag = 1 if is_admin else 0
    try:
        with _connect() as conn:
            conn.execute(
                f"""
                INSERT INTO users(
                    username, hashed_password, is_admin,
                    {", ".join(f"limit_{f}" for f in FEATURES)}
                ) VALUES(?, ?, ?{", ?" * len(FEATURES)})
                """,
                (username, hashed, admin_flag, *(limits[f] for f in FEATURES)),
            )
            conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def set_admin(username: str, is_admin: bool) -> bool:
    username = (username or "").strip()
    if not username:
        return False
    with _connect() as conn:
        cur = conn.execute(
            "UPDATE users SET is_admin = ? WHERE username = ?",
            (1 if is_admin else 0, username),
        )
        conn.commit()
        return cur.rowcount > 0


def set_user_daily_limit(username: str, feature: str, daily_limit: int) -> bool:
    """设置指定用户某功能的每日上限。"""
    if feature not in FEATURES:
        raise ValueError(f"未知 feature: {feature!r}")
    limit_col = f"limit_{feature}"
    with _connect() as conn:
        cur = conn.execute(
            f"UPDATE users SET {limit_col} = ? WHERE username = ?",
            (daily_limit, username),
        )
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
    user = get_user(username)
    if not user:
        raise ValueError("用户不存在")
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": username,
        "is_admin": user["is_admin"],
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(days=TOKEN_EXPIRE_DAYS)).timestamp()),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def verify_token(token: str) -> dict[str, Any] | None:
    """解析 JWT 并返回当前用户对象（is_admin 以数据库为准）。"""
    token = (token or "").strip()
    if not token:
        return None
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        sub = payload.get("sub")
        if not isinstance(sub, str) or not sub.strip():
            return None
        return get_user(sub.strip())
    except JWTError:
        return None


def get_current_user_optional(request: Request) -> dict[str, Any] | None:
    """FastAPI 依赖：JWT 可选，无效或缺失时返回 None。"""
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return None
    token = auth.split(" ", 1)[1].strip()
    return verify_token(token)


def get_current_user(request: Request) -> dict[str, Any]:
    """FastAPI 依赖：从 Authorization Bearer 解析 CN JWT，返回用户 dict。"""
    from fastapi import HTTPException

    user = get_current_user_optional(request)
    if not user:
        raise HTTPException(status_code=401, detail=UNAUTHORIZED_DETAIL)
    return user


def _check_admin_access(
    request: Request,
    x_admin_token: str | None = None,
    current_user: dict[str, Any] | None = None,
) -> bool:
    """管理员鉴权核心：X-Admin-Token 或 is_admin JWT 二选一（OR）。

    都不满足时：没有有效登录（无 JWT / JWT 无效或过期）→ 401，前端据此跳转登录页；
    已登录但不是管理员 → 403，前端原地提示，不跳转。
    """
    from fastapi import HTTPException

    if current_user is None:
        current_user = get_current_user_optional(request)
    if x_admin_token is None:
        x_admin_token = request.headers.get("X-Admin-Token")

    admin_token = os.environ.get("CN_ADMIN_TOKEN", "")
    if x_admin_token and admin_token and x_admin_token == admin_token:
        return True
    if current_user and current_user.get("is_admin"):
        return True
    if not current_user:
        raise HTTPException(status_code=401, detail=UNAUTHORIZED_DETAIL)
    raise HTTPException(status_code=403, detail="需要管理员权限")


def _make_verify_admin_access_dep():
    from fastapi import Depends, Header

    def _dep(
        request: Request,
        x_admin_token: str | None = Header(None),
        current_user: dict[str, Any] | None = Depends(get_current_user_optional),
    ) -> bool:
        return _check_admin_access(
            request,
            x_admin_token=x_admin_token,
            current_user=current_user,
        )

    return _dep


# FastAPI 路由使用 Depends(verify_admin_access)
verify_admin_access = _make_verify_admin_access_dep()


def quota_exceeded_message(feature: str, limit: int) -> str:
    label = FEATURE_LABELS.get(feature, feature)
    return f"今日{label}次数已达上限（{limit}次），请明天再来"


def charge_daily_usage(username: str, feature: str) -> None:
    """扣一次每日次数；超限或已禁用时抛 429。"""
    from fastapi import HTTPException

    usage = check_and_increment_daily_usage(username, feature)
    if usage["allowed"]:
        return
    if usage["limit"] == 0:
        detail = f"您的账号未开通{FEATURE_LABELS[feature]}功能，请联系管理员"
    else:
        detail = quota_exceeded_message(feature, usage["limit"])
    raise HTTPException(status_code=429, detail=detail)


def list_users() -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT id, username, created_at, is_admin
            FROM users
            ORDER BY id DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]


def get_user_feature_limits(username: str) -> dict[str, Any] | None:
    """返回指定用户各组功能的 limit 与当日 usage（管理员用）。"""
    username = (username or "").strip()
    if not username:
        return None
    today = _today()
    with _connect() as conn:
        row = conn.execute(
            f"""
            SELECT daily_date, {_feature_count_limit_select_sql()}
            FROM users WHERE username = ?
            """,
            (username,),
        ).fetchone()
    if not row:
        return None
    reset = row["daily_date"] != today
    limits: dict[str, int] = {}
    usage: dict[str, dict[str, int]] = {}
    for feat in FEATURES:
        lim = row[f"limit_{feat}"]
        used = 0 if reset else row[f"count_{feat}"]
        limits[feat] = lim
        usage[feat] = {"used": used, "limit": lim}
    return {"username": username, "limits": limits, "usage": usage}


def delete_user(username: str) -> bool:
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


def _parse_date_param(value: str | None, name: str) -> str | None:
    value = (value or "").strip()
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError as e:
        raise ValueError(f"{name} 格式应为 YYYY-MM-DD") from e


def get_usage_stats(
    start_date: str | None = None,
    end_date: str | None = None,
    feature: str | None = None,
    username: str | None = None,
) -> dict[str, Any]:
    """汇总 usage_logs（按 amount 求和，退还的负数自动抵消）。

    start_date / end_date：YYYY-MM-DD（北京时间，含首尾两天），不传为不限；
    feature：FEATURES 中的 key，不传为全部；username：模糊匹配，不传为全部。
    参数不合法时抛 ValueError。
    """
    start = _parse_date_param(start_date, "start_date")
    end = _parse_date_param(end_date, "end_date")
    if start and end and start > end:
        raise ValueError("开始日期不能晚于结束日期")
    feature = (feature or "").strip() or None
    if feature is not None and feature not in FEATURES:
        raise ValueError(f"未知 feature: {feature!r}")
    username = (username or "").strip() or None

    where: list[str] = []
    params: list[Any] = []
    if start:
        where.append("created_at >= ?")
        params.append(f"{start} 00:00:00")
    if end:
        where.append("created_at <= ?")
        params.append(f"{end} 23:59:59")
    if feature:
        where.append("feature = ?")
        params.append(feature)
    if username:
        escaped = username.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append("username LIKE ? ESCAPE '\\'")
        params.append(f"%{escaped}%")
    where_sql = f"WHERE {' AND '.join(where)}" if where else ""

    conn = _connect()
    try:
        since_row = conn.execute("SELECT MIN(created_at) AS t FROM usage_logs").fetchone()
        user_rows = conn.execute(
            f"""
            SELECT username, feature, SUM(amount) AS n
            FROM usage_logs {where_sql}
            GROUP BY username, feature
            """,
            params,
        ).fetchall()
        month_rows = conn.execute(
            f"""
            SELECT substr(created_at, 1, 7) AS month, feature, SUM(amount) AS n
            FROM usage_logs {where_sql}
            GROUP BY month, feature
            """,
            params,
        ).fetchall()
    finally:
        conn.close()

    def _empty_counts() -> dict[str, int]:
        return {f: 0 for f in FEATURES}

    totals = _empty_counts()
    by_user: dict[str, dict[str, int]] = {}
    for r in user_rows:
        if r["feature"] not in totals:  # 已从 FEATURES 移除的历史 key 不参与统计
            continue
        by_user.setdefault(r["username"], _empty_counts())[r["feature"]] += r["n"]
        totals[r["feature"]] += r["n"]

    by_month: dict[str, dict[str, int]] = {}
    for r in month_rows:
        if r["feature"] not in totals:
            continue
        by_month.setdefault(r["month"], _empty_counts())[r["feature"]] += r["n"]

    users_list = [
        {"username": u, "counts": c, "total": sum(c.values())}
        for u, c in by_user.items()
        if any(c.values())  # 扣了又全部退还、净次数为 0 的用户不列出
    ]
    users_list.sort(key=lambda x: (-x["total"], x["username"]))
    months_list = [
        {"month": m, "counts": c, "total": sum(c.values())}
        for m, c in sorted(by_month.items())
    ]

    since = since_row["t"] if since_row else None
    return {
        "since": since[:10] if since else None,
        "features": [{"key": f, "label": FEATURE_LABELS.get(f, f)} for f in FEATURES],
        "filters": {"start_date": start, "end_date": end, "feature": feature, "username": username},
        "totals": totals,
        "grand_total": sum(totals.values()),
        "by_user": users_list,
        "by_month": months_list,
    }
