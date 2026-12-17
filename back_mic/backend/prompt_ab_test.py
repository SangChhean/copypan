# -*- coding: utf-8 -*-
"""【纲目加强要求·测试开关】做稿照常进行，页面上出来的是 A 份（现在的指令）。生成 A 之后，把同一份 Prompt
（同一批原文、同一个骨架、同样的负担说明和重点）里的指令原句换成新句，用同一个模型、同样的设定再生成一份 B 份，
只存档，不显示在页面上。正式的做稿指令（prompts.py）一个字都不改。

开关（.env）：
- PROMPT_AB_USERS=账号1,账号2   只有这些账号做稿时才生成 B（正式网站用这个；别人完全不受影响）
- PROMPT_AB_TEST=1              所有人都生成 B（只在本机测试时用，正式网站不要设）
两行都没有：本模块什么都不做，做稿流程与原来完全相同。还原：删掉这一行、重启后端。

存档位置：docs/纲目加强要求_测试记录/测试结果/<3.0|4.0>/<时间>_<题目>/，只存 A、B 两份纲目（B 失败时多一份原因）。
下载：已登录的开关账号，在浏览器打开 /api/prompt_ab_test/download，得到全部结果的压缩包。
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import re
import time
from datetime import datetime
from pathlib import Path
from contextvars import ContextVar
from typing import Any, Awaitable, Callable

logger = logging.getLogger(__name__)

_HERE = Path(__file__).resolve().parent
_EDITS_FILE = _HERE / "prompt_ab_test_edits.json"
_OUT_ROOT = _HERE.parent.parent / "docs" / "纲目加强要求_测试记录" / "测试结果"
_tasks: set[asyncio.Task] = set()  # 保留引用，免得后台任务被回收


_user: ContextVar[str] = ContextVar("prompt_ab_user", default="")


def _allowed_users() -> set[str]:
    return {u.strip() for u in (os.environ.get("PROMPT_AB_USERS") or "").split(",") if u.strip()}


def _all_users_on() -> bool:
    return (os.environ.get("PROMPT_AB_TEST") or "").strip() == "1"


def user_allowed(username: str) -> bool:
    return _all_users_on() or (bool(username) and username in _allowed_users())


def enabled() -> bool:
    """这次请求要不要生成 B：看发请求的账号在不在名单里（账号由 UserMiddleware 记下）。"""
    return user_allowed(_user.get())


class UserMiddleware:
    """记下这次请求是哪个账号（只读登录凭证，不改请求）。没设开关账号名单时直接放行，什么都不做。"""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or not _allowed_users():
            await self.app(scope, receive, send)
            return
        token = _user.set(_username_from_scope(scope))
        try:
            await self.app(scope, receive, send)
        finally:
            _user.reset(token)


def _username_from_scope(scope) -> str:
    raw = ""
    cookie = ""
    for k, v in scope.get("headers") or []:
        if k == b"authorization":
            raw = v.decode("latin-1")
        elif k == b"cookie":
            cookie = v.decode("latin-1")
    tok = raw[7:].strip() if raw.lower().startswith("bearer ") else ""
    if not tok and cookie:
        for part in cookie.split(";"):
            name, _, val = part.strip().partition("=")
            if name == "session":
                tok = val
                break
    if not tok:
        return ""
    try:
        from utils.jwt_op import jwt_decode  # 与登录验证同一把钥匙；过期或伪造都会解不开
        return str(jwt_decode(tok).get("username") or "")
    except Exception:
        return ""


def zip_results() -> bytes:
    buf = io.BytesIO()
    import zipfile
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        if _OUT_ROOT.exists():
            for f in sorted(_OUT_ROOT.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(_OUT_ROOT).as_posix())
    return buf.getvalue()


def make_router():
    """下载测试结果：GET /api/prompt_ab_test/download（只有开关账号能下载）。"""
    from fastapi import APIRouter, Depends, HTTPException
    from fastapi.responses import Response
    from urllib.parse import quote
    from user.token import test_token

    router = APIRouter(prefix="/api/prompt_ab_test")

    @router.get("/download")
    def download(userinfo: dict = Depends(test_token)):
        if not user_allowed(userinfo.get("username", "")):
            raise HTTPException(status_code=403, detail="这个账号没有开测试开关")
        name = quote(f"纲目测试结果_{datetime.now():%m%d_%H%M}.zip")
        return Response(
            content=zip_results(),
            media_type="application/zip",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}"},
        )

    return router


def _edits() -> dict[str, list[list[str]]]:
    return json.loads(_EDITS_FILE.read_text(encoding="utf-8"))["edits"]


def build_prompt_b(version: str, prompt_type: str, prompt_a: str) -> tuple[str, list[str]]:
    """把 A 的 Prompt 换成 B：逐条把旧句换成新句。每条旧句必须在 Prompt 里恰好出现一次，否则报错（宁可不出 B，也不出错的 B）。"""
    e = _edits()
    keys = [f"{version}_{'V4' if prompt_type == 'skeleton' else 'FLAT'}"]
    if version == "4.0":
        keys.append("4.0_KEY_VERSES")  # 只在填了关键经节、Prompt 里有这一段时才换
    text, done = prompt_a, []
    for key in keys:
        for old, new in e[key]:
            n = text.count(old)
            if key == "4.0_KEY_VERSES" and n == 0:
                continue
            if n != 1:
                raise RuntimeError(f"{key}：旧句在 Prompt 里出现 {n} 次，无法替换：{old[:40]!r}")
            text = text.replace(old, new)
            done.append(key)
    return text, done


def fix_quotes(text: str) -> str:
    """3.0 的模型常写英文 "：每一行里成对的，按次序换成“”；一行里是单数、配不成对的，原样留着给人看。"""
    out = []
    for line in text.split("\n"):
        n = line.count('"')
        if n and n % 2 == 0:
            parts = line.split('"')
            line = parts[0] + "".join(("“" if i % 2 else "”") + p for i, p in enumerate(parts[1:], 1))
        out.append(line)
    return "\n".join(out)


def _safe(s: str, n: int = 30) -> str:
    return re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", (s or "").strip())[:n] or "无题"


def schedule_b(
    *,
    version: str,
    prompt_type: str,
    prompt_a: str,
    answer_a: str,
    model: str,
    call: Callable[[str], Awaitable[tuple[str | None, dict | None]]],
    meta: dict[str, Any],
    skeleton: Any = None,
    postprocess: Callable[[str], str] | None = None,
) -> None:
    """在后台生成 B 并存档。失败只记日志，不影响页面上的 A。"""
    try:
        task = asyncio.get_event_loop().create_task(
            _run_b(version, prompt_type, prompt_a, answer_a, model, call, meta, skeleton, postprocess)
        )
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
    except Exception as e:  # noqa: BLE001
        logger.error("[AB测试] 无法启动 B：%s", e, exc_info=True)


async def _run_b(version, prompt_type, prompt_a, answer_a, model, call, meta, skeleton, postprocess):
    folder = _OUT_ROOT / version / f"{datetime.now():%m%d_%H%M%S}_{_safe(meta.get('query', ''))}"
    folder.mkdir(parents=True, exist_ok=True)

    def w(name: str, content: str) -> None:
        (folder / name).write_text(content or "", encoding="utf-8")

    w("纲目_A_现指令.txt", answer_a)
    info: dict[str, Any] = {"版本": version, "Prompt类型": prompt_type, "模型": model, **meta}
    try:
        prompt_b, done = build_prompt_b(version, prompt_type, prompt_a)
        info["B 已替换"] = f"{len(done)} 处"
        t0 = time.time()
        gen, usage = await call(prompt_b)
        if not (gen or "").strip():
            raise RuntimeError("模型未产生正文")
        answer_b = gen.strip()
        if postprocess:
            answer_b = postprocess(answer_b) or answer_b
        if version == "3.0":
            answer_b = fix_quotes(answer_b)
        w("纲目_B_新指令.txt", answer_b)
        info["B 用时（秒）"] = round(time.time() - t0, 1)
        info["B 用量"] = usage
        logger.info("[AB测试] B 已存档：%s", folder)
    except Exception as e:  # noqa: BLE001
        info["B 失败"] = f"{type(e).__name__}: {e}"
        logger.error("[AB测试] B 生成失败：%s", e, exc_info=True)
    if "B 失败" in info:  # 只在 B 失败时留一份原因，平常只存 A、B 两份纲目
        w("B失败原因.json", json.dumps(info, ensure_ascii=False, indent=1, default=str))
