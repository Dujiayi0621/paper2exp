from __future__ import annotations

from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .errors import AppError
from .models import Device, User
from .security import (
    COOKIE_CSRF,
    COOKIE_SESSION,
    decode_token,
    hash_token,
)


DbDep = Annotated[Session, Depends(get_db)]


def _extract_session_token(request: Request) -> tuple[str, str]:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip(), "bearer"
    token = request.cookies.get(COOKIE_SESSION, "")
    if token:
        return token, "cookie"
    raise AppError("E_AUTH", "未登录或登录已过期", 401)


def get_current_user(request: Request, db: DbDep) -> User:
    token, _ = _extract_session_token(request)
    payload = decode_token(token, "user")
    user = db.get(User, payload.get("sub"))
    if not user or not user.is_active:
        raise AppError("E_AUTH", "账号不可用", 401)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_csrf(request: Request, user: CurrentUser) -> User:
    """Double-submit CSRF check for cookie-authenticated writes. Bearer clients are exempt."""
    _, source = _extract_session_token(request)
    if source == "bearer":
        return user
    cookie = request.cookies.get(COOKIE_CSRF, "")
    header = request.headers.get("x-csrf-token", "")
    if not cookie or not header or cookie != header:
        raise AppError("E_PERM", "CSRF 校验失败，请刷新页面后重试", 403)
    return user


CurrentWriteUser = Annotated[User, Depends(require_csrf)]


def get_current_device(request: Request, db: DbDep) -> Device:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise AppError("E_AUTH", "Runner 需要设备令牌", 401)
    raw = auth[7:].strip()
    device = db.query(Device).filter(Device.token_hash == hash_token(raw)).first()
    if not device or device.revoked_at is not None:
        raise AppError("E_AUTH", "设备已被移除或令牌无效", 401)
    return device


CurrentDevice = Annotated[Device, Depends(get_current_device)]


def pagination(limit: int = 50, offset: int = 0) -> tuple[int, int]:
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    return limit, offset


def ensure_project_access(db: Session, project_id: str, user: User):
    from .models import Project

    project = db.get(Project, project_id)
    if not project:
        raise AppError("E_NOT_FOUND", "项目不存在", 404)
    if project.owner_id != user.id and user.role != "admin":
        raise AppError("E_PERM", "无权访问该项目", 403)
    return project


def ensure_run_access(db: Session, run_id: str, user: User):
    from .models import Run

    run = db.get(Run, run_id)
    if not run:
        raise AppError("E_NOT_FOUND", "运行不存在", 404)
    ensure_project_access(db, run.project_id, user)
    return run


def default_share_settings() -> dict[str, Any]:
    return {
        "default_budget_usd": settings.default_budget_usd,
        "default_gpu_hours": settings.default_gpu_hours,
        "default_max_tokens": settings.default_max_tokens,
        "default_auto_approve": settings.demo_auto_approve,
        "default_execution_mode": "builtin",
    }
