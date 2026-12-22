# -*- coding: utf-8 -*-
"""全备供应的费用记录设置与启动。代码与问答站共用（back_qa/qa/usage_store.py），数据库各自独立。"""
from __future__ import annotations

import contextlib
import logging
import sqlite3
from pathlib import Path

from back_qa.qa import usage_store

logger = logging.getLogger("qa")

DB_PATH = Path(__file__).resolve().parent / "cn_usage.db"
FEATURES = {
    "qa": "职事问答",
    "tts": "朗读",
    "asr": "语音转写",
    "translate_en": "问答英文翻译",
    "outline": "纲目制作",
    "burden": "负担说明",
    "outline_en": "纲目英译",
    "translate": "纲目翻译",
    "roundtable": "小排材料制作",
    "ministry_pursuit": "职事书报追求材料制作",
}

# 本站的反馈与问答站写在同一个文件；这里只读，不建表、不改动
_FEEDBACK_DB = Path(__file__).resolve().parents[1] / "back_qa" / "qa" / "qa_users.db"
_QA_SITE_MONITOR_KEY = "qa:monitor:records"


def configure() -> None:
    usage_store.configure(DB_PATH, FEATURES)


def feedback_usernames() -> dict[str, str]:
    """有反馈的 request_id → 用户名；读不到时返回空，只影响以前的记录能否认出用户。"""
    if not _FEEDBACK_DB.is_file():
        return {}
    try:
        with contextlib.closing(sqlite3.connect(f"{_FEEDBACK_DB.as_uri()}?mode=ro", uri=True)) as conn:
            return dict(conn.execute(
                "SELECT request_id, username FROM feedback WHERE request_id != '' AND username != '' ORDER BY id"
            ).fetchall())
    except sqlite3.Error as e:
        logger.warning("[usage] 读取反馈失败，以前的记录不分用户: %s", e)
        return {}


def start() -> None:
    """启动时执行：定下开始统计时间，并导入 Redis 里本站以前的记录（只做一次）。失败不影响启动。"""
    try:
        configure()
        from back_qa.qa.dependencies import get_redis_client
        from back_qa.qa.qa_service import _MONITOR_KEY

        redis_client = get_redis_client()
        if _MONITOR_KEY == _QA_SITE_MONITOR_KEY:
            logger.warning("[usage] 未设置 QA_MONITOR_KEY，监控记录与问答站混在一起，不导入以前的记录")
            redis_client = None
        usage_store.startup(redis_client, _MONITOR_KEY, feedback_usernames())
    except Exception as e:
        logger.error("[usage] 启动失败（不影响使用）: %s", e)
