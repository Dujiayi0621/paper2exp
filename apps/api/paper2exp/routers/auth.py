from __future__ import annotations

from fastapi import APIRouter, Request, Response

from ..deps import CurrentUser, CurrentWriteUser, DbDep
from ..errors import AppError
from ..models import AuditLog, User
from ..schemas import AuthOut, LoginIn, UserOut
from ..security import clear_session_cookies, set_session_cookies, verify_password


router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=AuthOut)
def login(payload: LoginIn, response: Response, request: Request, db: DbDep) -> AuthOut:
    user = db.query(User).filter(User.email == payload.email.strip().lower()).first()
    if not user or not verify_password(payload.password, user.password_hash) or not user.is_active:
        # Do not reveal whether the e-mail exists.
        raise AppError("E_AUTH", "邮箱或密码不正确", 401)
    csrf = set_session_cookies(response, user.id, user.email, user.role)
    db.add(AuditLog(actor_type="user", actor_id=user.id, action="auth.login", detail={"ip": request.client.host if request.client else ""}))
    db.commit()
    return AuthOut(user=UserOut.model_validate(user), csrf_token=csrf)


@router.post("/logout")
def logout(response: Response, user: CurrentWriteUser, db: DbDep) -> dict[str, bool]:
    clear_session_cookies(response)
    db.add(AuditLog(actor_type="user", actor_id=user.id, action="auth.logout"))
    db.commit()
    return {"ok": True}


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)
