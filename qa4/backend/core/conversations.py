# -*- coding: utf-8 -*-
"""对话记录：每位用户自己的多个对话，存在与用户同一个 SQLite（auth.db）里。

表：
- conversations(id, username, title, created_at, updated_at, deleted)
- conv_messages(id, conv_id, seq, role, content, data, created_at)
  role：user | assistant；content：问题原文或回答纯文字（列表、搜索用）；
  data：前端整条消息的 JSON（回答的 HTML、出处、经文/诗歌卡片等），打开旧对话时原样还原。
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Optional

MAX_DATA_BYTES = 3 * 1024 * 1024  # 单条消息的 data 上限
TITLE_MAX = 40


# 超过上限时依次保留的字段：先留回答本身，再留书目等，大的结构化数据（汇集、进展等）最后舍去
_KEEP_ORDER = (
    "role", "intent", "queryType", "plain", "plainDisplay", "html", "bibliography", "sourceItems",
    "notFoundMsg", "compareGroup", "compareMode", "currentLang",
)


def _fit_data(d: dict[str, Any]) -> str:
    """单条消息的 data 超过上限时，不整条丢掉：只留回答正文、书目等主要字段，并标上 trimmed。"""
    data = json.dumps(d, ensure_ascii=False)
    if len(data.encode("utf-8")) <= MAX_DATA_BYTES:
        return data
    out: dict[str, Any] = {"trimmed": True}
    for k in _KEEP_ORDER:
        if k not in d:
            continue
        trial = dict(out)
        trial[k] = d[k]
        if len(json.dumps(trial, ensure_ascii=False).encode("utf-8")) <= MAX_DATA_BYTES:
            out = trial
    return json.dumps(out, ensure_ascii=False)


class ConversationStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    username TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    deleted INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_conv_user ON conversations(username, deleted, updated_at);
                CREATE TABLE IF NOT EXISTS conv_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conv_id TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL DEFAULT '',
                    data TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_convmsg_conv ON conv_messages(conv_id, seq);
                """
            )
            conn.commit()

    @staticmethod
    def make_title(text: str) -> str:
        t = " ".join(str(text or "").split())
        return (t[:TITLE_MAX] + "…") if len(t) > TITLE_MAX else (t or "新对话")

    def _own(self, conn: sqlite3.Connection, username: str, conv_id: str) -> Optional[sqlite3.Row]:
        return conn.execute(
            "SELECT * FROM conversations WHERE id=? AND username=? AND deleted=0", (conv_id, username)
        ).fetchone()

    def list(self, username: str, limit: int = 300, q: str = "") -> list[dict[str, Any]]:
        """q 非空时只列标题或其中某个提问含 q 的对话（不分大小写）。"""
        q = " ".join(str(q or "").split())[:100]
        with self._connect() as conn:
            if q:
                like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
                rows = conn.execute(
                    "SELECT id, title, created_at, updated_at FROM conversations c WHERE username=? AND deleted=0 AND ("
                    " title LIKE ? ESCAPE '\\' OR EXISTS (SELECT 1 FROM conv_messages m WHERE m.conv_id=c.id AND m.role='user'"
                    " AND m.content LIKE ? ESCAPE '\\')) ORDER BY updated_at DESC LIMIT ?",
                    (username, like, like, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, title, created_at, updated_at FROM conversations WHERE username=? AND deleted=0 "
                    "ORDER BY updated_at DESC LIMIT ?",
                    (username, int(limit)),
                ).fetchall()
        return [dict(r) for r in rows]

    def create(self, username: str, title: str = "") -> dict[str, Any]:
        now = time.time()
        cid = uuid.uuid4().hex
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO conversations(id, username, title, created_at, updated_at) VALUES (?,?,?,?,?)",
                (cid, username, self.make_title(title) if title else "新对话", now, now),
            )
            conn.commit()
        return {"id": cid, "title": self.make_title(title) if title else "新对话", "created_at": now, "updated_at": now}

    def get(self, username: str, conv_id: str) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            c = self._own(conn, username, conv_id)
            if not c:
                return None
            rows = conn.execute(
                "SELECT seq, role, content, data, created_at FROM conv_messages WHERE conv_id=? ORDER BY seq", (conv_id,)
            ).fetchall()
        msgs = []
        for r in rows:
            try:
                data = json.loads(r["data"] or "{}")
            except Exception:
                data = {}
            msgs.append({"seq": r["seq"], "role": r["role"], "content": r["content"], "data": data, "created_at": r["created_at"]})
        return {"id": c["id"], "title": c["title"], "created_at": c["created_at"], "updated_at": c["updated_at"], "messages": msgs}

    def append(self, username: str, conv_id: str, items: list[dict[str, Any]]) -> Optional[int]:
        """追加消息；返回新的消息总数。对话不属于该用户 → None。"""
        now = time.time()
        with self._connect() as conn:
            c = self._own(conn, username, conv_id)
            if not c:
                return None
            row = conn.execute("SELECT COALESCE(MAX(seq), 0) AS m FROM conv_messages WHERE conv_id=?", (conv_id,)).fetchone()
            seq = int(row["m"] or 0)
            first_user = None
            for it in items:
                role = "user" if it.get("role") == "user" else "assistant"
                content = str(it.get("content") or "")[:20000]
                data = _fit_data(it.get("data") or {})
                seq += 1
                conn.execute(
                    "INSERT INTO conv_messages(conv_id, seq, role, content, data, created_at) VALUES (?,?,?,?,?,?)",
                    (conv_id, seq, role, content, data, now),
                )
                if role == "user" and first_user is None:
                    first_user = content
            title = c["title"]
            if (not title or title == "新对话") and first_user:
                title = self.make_title(first_user)
            conn.execute("UPDATE conversations SET updated_at=?, title=? WHERE id=?", (now, title, conv_id))
            conn.commit()
        return seq

    def rename(self, username: str, conv_id: str, title: str) -> bool:
        t = " ".join(str(title or "").split())[:80]
        if not t:
            return False
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE conversations SET title=? WHERE id=? AND username=? AND deleted=0", (t, conv_id, username)
            )
            conn.commit()
            return cur.rowcount > 0

    def delete(self, username: str, conv_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE conversations SET deleted=1 WHERE id=? AND username=? AND deleted=0", (conv_id, username)
            )
            conn.commit()
            return cur.rowcount > 0
