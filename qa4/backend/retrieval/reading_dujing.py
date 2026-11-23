# -*- coding: utf-8 -*-
"""读经行判定（E0.3）与块层级标记（导出派生字段）。

节期/生命：不依赖 ES type=`b_read`；凡 zh 以「读经/讀經」开头或 en 以
「Scripture Reading」开头，一律视为读经行（level=0）。
"""
from __future__ import annotations

from typing import Any, Optional

_ZH_PREFIXES = ("读经", "讀經")
_EN_PREFIX = "Scripture Reading"

# pan_reading / 纲目 type → 展示层级（读经另行覆盖为 0）
_TYPE_LEVEL = {
    "title": 0,
    "bookname": 0,
    "b_read": 0,
    "bible_reading": 0,
    "heading": 1,  # life：仍可能被 outline_level 覆盖
    "ot1": 1,
    "ot2": 2,
    "ot3": 3,
    "ot4": 4,
    "ot5": 5,
    "text": 0,
}


def is_zh_dujing_text(text: str) -> bool:
    return str(text or "").startswith(_ZH_PREFIXES)


def is_en_scripture_text(text: str) -> bool:
    return str(text or "").startswith(_EN_PREFIX)


def is_dujing_block(
    zh: str = "",
    en: str = "",
    *,
    es_type: Optional[str] = None,
) -> bool:
    """E0.3：按文本判定读经行；忽略 es_type。"""
    _ = es_type
    return is_zh_dujing_text(zh) or is_en_scripture_text(en)


def is_empty_dujing_label(text: str) -> bool:
    """仅「读经」/「读经：」/空白后缀。"""
    import re

    t = (text or "").strip()
    if t in {"读经", "讀經", "读经：", "读经:", "讀經：", "讀經:"}:
        return True
    m = re.match(r"^[读讀]经\s*[:：]?\s*(.*)$", t)
    return bool(m) and not (m.group(1) or "").strip()


def has_dujing_in_head(
    zh_blocks: list[Any],
    en_blocks: list[Any],
    *,
    head_n: int = 5,
) -> bool:
    """E0.3：前 head_n 个块中是否出现读经（不限 type）。"""
    for x in (zh_blocks or [])[:head_n]:
        if isinstance(x, (list, tuple)) and x and is_zh_dujing_text(str(x[0] or "")):
            return True
        if isinstance(x, dict) and is_zh_dujing_text(str(x.get("zh") or x.get("text") or "")):
            return True
    for x in (en_blocks or [])[:head_n]:
        if isinstance(x, (list, tuple)) and x and is_en_scripture_text(str(x[0] or "")):
            return True
        if isinstance(x, dict) and is_en_scripture_text(str(x.get("en") or x.get("text") or "")):
            return True
    return False


def block_level(
    *,
    zh: str = "",
    en: str = "",
    es_type: Optional[str] = None,
    kind: str = "feast",
) -> int:
    """导出 JSON 的 level（整数）。详见 block_level_info。"""
    lv, _src = block_level_info(zh=zh, en=en, es_type=es_type, kind=kind)
    return lv


def block_level_info(
    *,
    zh: str = "",
    en: str = "",
    es_type: Optional[str] = None,
    kind: str = "feast",
) -> tuple[int, str]:
    """返回 (level, level_src)。level_src 标明派生规则来源。

    - dujing_text：文本读经行 → 0
    - es_type：按 pan_reading type 映射
    - life_html.outline_level：生命读经按行首编号（壹/一/1/a）
    - default：回退 0
    """
    if is_dujing_block(zh, en, es_type=es_type):
        return 0, "dujing_text"

    kind_l = (kind or "").lower()
    if kind_l in {"life", "feasts", "feast"}:
        pass

    if kind_l == "life":
        # heading / 无可靠 type 时用编号规则
        try:
            from retrieval.life_html import outline_level
        except Exception:
            outline_level = None  # type: ignore
        if es_type == "heading" and outline_level is not None:
            return int(outline_level(zh) or 1), "life_html.outline_level"
        if es_type and es_type in _TYPE_LEVEL and es_type not in {"heading", "text"}:
            return int(_TYPE_LEVEL[es_type]), "es_type"
        if outline_level is not None:
            lv = int(outline_level(zh) or 0)
            if lv > 0:
                return lv, "life_html.outline_level"
        if es_type and es_type in _TYPE_LEVEL:
            return int(_TYPE_LEVEL[es_type]), "es_type"
        return 0, "default"

    # feasts（及默认）
    if es_type and es_type in _TYPE_LEVEL:
        return int(_TYPE_LEVEL[es_type]), "es_type"
    return 0, "default"
