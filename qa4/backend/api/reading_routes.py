# -*- coding: utf-8 -*-
"""整篇阅读：GET /api/reading/message?id=…（汇集点开；不连 ES）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from api.deps import require_user

router = APIRouter(prefix="/api/reading", tags=["reading"])


@router.get("/message")
def get_message(
    request: Request,
    id: str = Query(..., min_length=1, description="reading_json 篇 id"),
    username: str = Depends(require_user),
):
    _ = username
    mid = (id or "").strip()
    if not mid:
        raise HTTPException(status_code=400, detail={"message": "缺少篇 id"})
    try:
        from retrieval.reading_json import ReadingJsonError, load_message
        from retrieval.reading_render import reading_doc_to_payload

        doc = load_message(mid, use_cache=True)
        return reading_doc_to_payload(doc)
    except ReadingJsonError as e:
        raise HTTPException(status_code=404, detail={"message": str(e)}) from e
    except Exception as e:
        raise HTTPException(
            status_code=500, detail={"message": f"读取失败：{type(e).__name__}"}
        ) from e


@router.get("/advance")
def get_advance(
    request: Request,
    id: str = Query(..., min_length=1, description="进展篇 id"),
    username: str = Depends(require_user),
):
    """进展纲目正文（本地 advance_entries；不连图谱）。"""
    _ = username
    eid = (id or "").strip()
    if not eid:
        raise HTTPException(status_code=400, detail={"message": "缺少进展 id"})
    try:
        from advance.query import get_entry

        entry = get_entry(eid)
        if not entry:
            raise HTTPException(status_code=404, detail={"message": "未找到该进展篇"})
        title = str(entry.get("title") or "")
        content = str(entry.get("content") or "")
        # 原文 content 原样返回；繁体仅供显示，复制仍用 content
        content_tw = _advance_content_zh_tw(content)
        title_tw = _advance_content_zh_tw(title)
        return {
            "id": str(entry.get("id") or eid),
            "title": title,
            "title_zh_tw": title_tw,
            "aliases": list(entry.get("aliases") or []),
            "content": content,
            "content_zh_tw": content_tw,
            "html_zh": "",
            "html_zh_tw": "",
            "html_en": "",
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500, detail={"message": f"读取失败：{type(e).__name__}"}
        ) from e


def _advance_content_zh_tw(content: str) -> str:
    """简→繁（有 OpenCC 则转；失败则原样）。"""
    text = content or ""
    try:
        from opencc import OpenCC

        return OpenCC("s2t").convert(text)
    except Exception:
        return text
