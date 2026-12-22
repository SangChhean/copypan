# -*- coding: utf-8 -*-
"""QA 用户注册/登录与管理员用户管理接口。"""

from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from back_qa.qa.auth import (
    check_and_increment_daily_usage,
    create_invite_code,
    create_token,
    create_user,
    get_all_usage,
    get_daily_usage,
    list_invite_codes,
    list_users,
    set_user_daily_limit,
    set_user_limits,
    use_invite_code,
    verify_token,
    verify_user,
)

router = APIRouter()


class RegisterRequest(BaseModel):
    invite_code: str
    username: str
    password: str

    @field_validator("invite_code", "username", "password")
    @classmethod
    def _not_empty(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("字段不能为空")
        return v


class LoginRequest(BaseModel):
    username: str
    password: str

    @field_validator("username", "password")
    @classmethod
    def _not_empty(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("字段不能为空")
        return v


class InviteRequest(BaseModel):
    code: str

    @field_validator("code")
    @classmethod
    def _not_empty(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("邀请码不能为空")
        return v


def _require_user(request: Request) -> str:
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="未登录或 token 格式错误")
    token = auth.split(" ", 1)[1].strip()
    username = verify_token(token)
    if not username:
        raise HTTPException(status_code=401, detail="token 无效或已过期")
    return username


_FEATURE_NAMES = {"qa": "问答", "tts": "朗读", "asr": "语音输入", "translate_en": "英文翻译"}


def charge_daily_usage(username: str, feature: str) -> None:
    """扣一次每日次数；超限或已禁用时抛 429。"""
    usage = check_and_increment_daily_usage(username, feature)
    if usage["allowed"]:
        return
    name = _FEATURE_NAMES[feature]
    if usage["limit"] == 0:
        detail = f"您的账号未开通{name}功能，请联系管理员"
    else:
        detail = f"今日{name}次数已达上限（{usage['limit']}次），请明天再来"
    raise HTTPException(status_code=429, detail=detail)


def _check_admin(request: Request) -> None:
    """管理员 token 验证（与 qa_router 逻辑一致）。"""
    token = os.environ.get("QA_ADMIN_TOKEN", "")
    if not token:
        raise HTTPException(status_code=503, detail="管理接口未配置 QA_ADMIN_TOKEN")
    provided = request.headers.get("X-Admin-Token", "")
    if provided != token:
        raise HTTPException(status_code=401, detail="无效的管理员 Token")


@router.post("/api/qa/auth/register")
async def register(req: RegisterRequest):
    """公开：邀请码 + 用户名 + 密码注册。"""
    if not use_invite_code(req.invite_code, req.username):
        raise HTTPException(status_code=400, detail="邀请码无效或已使用")
    if not create_user(req.username, req.password):
        raise HTTPException(status_code=400, detail="用户名已存在")
    return {"ok": True}


@router.post("/api/qa/auth/login")
async def login(req: LoginRequest):
    """公开：用户名密码登录，返回 JWT。"""
    if not verify_user(req.username, req.password):
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    token = create_token(req.username)
    return {"token": token, "username": req.username}


@router.get("/api/qa/auth/me")
async def me(request: Request):
    """已登录：返回当前用户名。"""
    username = _require_user(request)
    return {"username": username}


@router.get("/api/qa/auth/usage")
async def get_usage(request: Request):
    """已登录：返回当日问答用量（不递增）。"""
    username = _require_user(request)
    return get_daily_usage(username)


@router.post("/api/qa/auth/invite")
async def create_invite(req: InviteRequest, request: Request):
    """管理员：创建邀请码。"""
    _check_admin(request)
    if not create_invite_code(req.code):
        raise HTTPException(status_code=400, detail="邀请码已存在")
    return {"ok": True, "code": req.code}


@router.get("/api/qa/auth/users")
async def users(request: Request):
    """管理员：用户列表（不含密码）。"""
    _check_admin(request)
    return {"items": list_users()}


@router.delete("/api/qa/auth/users/{username}")
async def delete_user_api(username: str, request: Request):
    """管理员：删除用户。"""
    _check_admin(request)
    from back_qa.qa.auth import delete_user

    if not delete_user(username):
        raise HTTPException(status_code=404, detail="用户不存在")
    return {"ok": True}


@router.get("/api/qa/auth/invites")
async def invites(request: Request):
    """管理员：邀请码列表。"""
    _check_admin(request)
    return {"items": list_invite_codes()}


class SetLimitRequest(BaseModel):
    daily_limit: int = Field(le=1_000_000)


class UserLimits(BaseModel):
    """四项每日上限：-1 = 不限，0 = 禁用。缺一项都不接受。"""

    qa: int = Field(ge=-1, le=1_000_000)
    tts: int = Field(ge=-1, le=1_000_000)
    asr: int = Field(ge=-1, le=1_000_000)
    translate_en: int = Field(ge=-1, le=1_000_000)


@router.get("/api/qa/auth/users/{username}/limits")
async def get_limits(username: str, request: Request):
    """管理员：某用户四项的上限与今日已用。"""
    _check_admin(request)
    usage = get_all_usage(username)
    if usage is None:
        raise HTTPException(status_code=404, detail=f"用户 {username!r} 不存在")
    return {"username": username, "usage": usage}


@router.post("/api/qa/auth/users/{username}/limits")
async def set_limits(username: str, req: UserLimits, request: Request):
    """管理员：一次保存四项上限。"""
    _check_admin(request)
    if not set_user_limits(username, req.model_dump()):
        raise HTTPException(status_code=404, detail=f"用户 {username!r} 不存在")
    return {"ok": True, "username": username, "usage": get_all_usage(username)}


@router.post("/api/qa/auth/users/{username}/limit")
async def set_limit(username: str, req: SetLimitRequest, request: Request):
    """管理员：设置指定用户的每日问答上限。"""
    _check_admin(request)
    if req.daily_limit < -1:
        raise HTTPException(status_code=400, detail="daily_limit 不能小于 -1（-1 = 不限，0 = 禁用）")
    ok = set_user_daily_limit(username, req.daily_limit)
    if not ok:
        raise HTTPException(status_code=404, detail=f"用户 {username!r} 不存在")
    return {"ok": True, "username": username, "daily_limit": req.daily_limit}

