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
