# -*- coding: utf-8 -*-
"""对话记录接口（都要登录，只能看、改自己的对话）。

GET    /api/conv                  列出我的对话（新的在前）
POST   /api/conv                  新建 {title?} → {id, title}
GET    /api/conv/{id}             取一个对话的全部消息
POST   /api/conv/{id}/messages    追加消息 {items:[{role, content, data}]}
PATCH  /api/conv/{id}             改名 {title}
DELETE /api/conv/{id}             删除（软删除）
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from api.deps import require_user

router = APIRouter(prefix="/api/conv", tags=["conversations"])


def _store(request: Request):
    st = getattr(request.app.state, "conversations", None)
    if st is None:
        raise HTTPException(status_code=503, detail={"message": "对话记录未启用"})
    return st


class CreateReq(BaseModel):
    title: str = ""


class MsgItem(BaseModel):
    role: str = Field(..., pattern="^(user|assistant)$")
    content: str = ""
    data: dict[str, Any] = Field(default_factory=dict)


class AppendReq(BaseModel):
    items: list[MsgItem] = Field(default_factory=list, max_length=20)


class RenameReq(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)


@router.get("")
def list_conversations(request: Request, q: str = "", username: str = Depends(require_user)):
    return {"items": _store(request).list(username, q=q)}


@router.post("")
def create_conversation(req: CreateReq, request: Request, username: str = Depends(require_user)):
    return _store(request).create(username, req.title)


@router.get("/{conv_id}")
def get_conversation(conv_id: str, request: Request, username: str = Depends(require_user)):
    c = _store(request).get(username, conv_id)
    if c is None:
        raise HTTPException(status_code=404, detail={"message": "对话不存在"})
    return c


@router.post("/{conv_id}/messages")
def append_messages(conv_id: str, req: AppendReq, request: Request, username: str = Depends(require_user)):
    n: Optional[int] = _store(request).append(username, conv_id, [i.model_dump() for i in req.items])
    if n is None:
        raise HTTPException(status_code=404, detail={"message": "对话不存在"})
    return {"ok": True, "count": n}


@router.patch("/{conv_id}")
def rename_conversation(conv_id: str, req: RenameReq, request: Request, username: str = Depends(require_user)):
    if not _store(request).rename(username, conv_id, req.title):
        raise HTTPException(status_code=404, detail={"message": "对话不存在"})
    return {"ok": True}


@router.delete("/{conv_id}")
def delete_conversation(conv_id: str, request: Request, username: str = Depends(require_user)):
    if not _store(request).delete(username, conv_id):
        raise HTTPException(status_code=404, detail={"message": "对话不存在"})
    return {"ok": True}
