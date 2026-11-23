# -*- coding: utf-8 -*-
"""诗歌歌词展示：去重标题行、节解析（容错）。"""

from __future__ import annotations

import re
from typing import Any

# 节号：一…十等常见写法或「副」；行首可有空格；节号与正文之间用全角空格
_STANZA_START_RE = re.compile(
    r"^\s*(?P<label>[一二三四五六七八九十百千零〇○两廿卅]+|副)\s*　\s*(?P<body>.*)$"
)


def strip_duplicate_title_line(
    text: str,
    *,
    name: str = "",
    title: str = "",
) -> str:
    """若歌词首行与标题（name / title）相同，去掉该行（后端组装时处理）。"""
    raw = text if text is not None else ""
    if not raw:
        return raw
    lines = raw.split("\n")
    first = (lines[0] or "").strip()
    if not first:
        return raw
    cands = {(name or "").strip(), (title or "").strip()}
    cands.discard("")
    if first not in cands:
        return raw
    rest = lines[1:]
    # 去掉首行后若紧跟空行，再剥一层空行
    while rest and not (rest[0] or "").strip():
        rest = rest[1:]
    return "\n".join(rest)


def parse_hymn_stanzas(text: str) -> list[dict[str, Any]]:
    """解析歌词为节列表：[{label, lines}]。

    - 无节号：整段作为 label='' 的一节；
    - 无法识别的行原样并入当前节（不报错）；
    - 「副」视为节号；同一节内多行（含引文）保留换行。
    """
    raw = text if text is not None else ""
    if not raw.strip():
        return []
    stanzas: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    def _ensure_plain() -> dict[str, Any]:
        nonlocal current
        if current is None:
            current = {"label": "", "lines": []}
            stanzas.append(current)
        return current

    for line in raw.split("\n"):
        m = _STANZA_START_RE.match(line)
        if m:
            label = m.group("label") or ""
            body = m.group("body")
            current = {"label": label, "lines": []}
            stanzas.append(current)
            # 节号同行正文；即使为空也占一行，避免丢结构
            current["lines"].append(body if body is not None else "")
            continue
        _ensure_plain()["lines"].append(line)

    # 去掉纯空 lines 的无意义节（但保留有 label 的空节极少见，仍保留）
    out: list[dict[str, Any]] = []
    for st in stanzas:
        lines = list(st.get("lines") or [])
        label = str(st.get("label") or "")
        if not label and not any((ln or "").strip() for ln in lines):
            continue
        out.append({"label": label, "lines": lines})
    return out or [{"label": "", "lines": [raw]}]


def stanzas_to_text(stanzas: list[dict[str, Any]]) -> str:
    """节结构还原为纯文本（复制用）：节号与正文用全角空格连接。"""
    parts: list[str] = []
    for i, st in enumerate(stanzas or []):
        label = str(st.get("label") or "")
        lines = list(st.get("lines") or [])
        if i > 0:
            parts.append("")  # 节间空行
        if not lines:
            if label:
                parts.append(label)
            continue
        for j, ln in enumerate(lines):
            if j == 0 and label:
                parts.append(f"{label}　{ln}")
            else:
                parts.append(ln)
    return "\n".join(parts)


def convert_stanzas_traditional(stanzas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """节结构简→繁（OpenCC 缓存）。"""
    from core.translate import to_traditional

    out: list[dict[str, Any]] = []
    for st in stanzas or []:
        label = str(st.get("label") or "")
        lines = [to_traditional(str(ln or "")) for ln in (st.get("lines") or [])]
        out.append(
            {
                "label": to_traditional(label) if label else "",
                "lines": lines,
            }
        )
    return out
