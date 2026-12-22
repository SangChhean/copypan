# -*- coding: utf-8 -*-
"""问答站的费用记录设置。"""
from pathlib import Path

from back_qa.qa import usage_store

DB_PATH = Path(__file__).resolve().parent / "qa_usage.db"
FEATURES = {"qa": "提问", "tts": "朗读", "asr": "语音输入", "translate_en": "英文翻译"}


def configure() -> None:
    usage_store.configure(DB_PATH, FEATURES)
