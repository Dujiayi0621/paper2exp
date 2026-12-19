from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from fastapi import Response

from .config import settings
from .errors import AppError


JWT_ALG = "HS256"
COOKIE_SESSION = "p2e_token"
COOKIE_CSRF = "p2e_csrf"


def hash_password(password: str, *, iterations: int = 390_000) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, iterations_s, salt_hex, digest_hex = encoded.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations_s)
        )
        return hmac.compare_digest(digest.hex(), digest_hex)
    except Exception:
        return False


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_device_token() -> str:
    return "p2e_dev_" + secrets.token_urlsafe(36)


def create_access_token(user_id: str, email: str, role: str = "owner") -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "typ": "user",
        "sub": user_id,
        "email": email,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.access_token_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=JWT_ALG)


def create_mcp_token(run_id: str, stage_key: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "typ": "mcp",
        "run_id": run_id,
        "stage": stage_key,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=15)).timestamp()),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=JWT_ALG)


def create_artifact_token(artifact_id: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "typ": "artifact",
        "artifact_id": artifact_id,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.artifact_token_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=JWT_ALG)


def decode_token(token: str, expected_type: str | None = None) -> dict[str, Any]:
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[JWT_ALG])
    except jwt.ExpiredSignatureError as exc:
        raise AppError("E_AUTH", "登录或令牌已过期", 401) from exc
    except jwt.PyJWTError as exc:
        raise AppError("E_AUTH", "无效的认证令牌", 401) from exc
    if expected_type and payload.get("typ") != expected_type:
        raise AppError("E_AUTH", "令牌类型不匹配", 401)
    return payload


def set_session_cookies(response: Response, user_id: str, email: str, role: str) -> str:
    token = create_access_token(user_id, email, role)
    csrf = secrets.token_urlsafe(24)
    max_age = settings.access_token_minutes * 60
    response.set_cookie(
        COOKIE_SESSION,
        token,
        max_age=max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        COOKIE_CSRF,
        csrf,
        max_age=max_age,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    return csrf


def clear_session_cookies(response: Response) -> None:
    response.delete_cookie(COOKIE_SESSION, path="/")
    response.delete_cookie(COOKIE_CSRF, path="/")
