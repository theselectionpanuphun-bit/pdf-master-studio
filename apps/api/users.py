from __future__ import annotations

from fastapi import APIRouter, Cookie, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from database.models import AuthSession, User, UserSetting
from doc_service.storage import used_bytes
from ocr_engine.recognition import status as ocr_status
from shared.config import get_settings
from shared.exceptions import NotFound

from . import auth
from .auth import admin_user, current_user, get_db

router = APIRouter(tags=["users"])


class Login(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class Register(Login):
    name: str = Field("", max_length=120)


def _me(db, u: User) -> dict:
    s = get_settings()
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "used_bytes": used_bytes(db, u.id),
            "quota_bytes": s.user_quota_mb * 1024 * 1024 if s.mode == "web" else None}


@router.get("/config")
def config(u: User | None = Depends(auth.session_user)):
    s = get_settings()
    return {"signed_in": u is not None, "mode": s.mode, "allow_registration": s.allow_registration and s.mode == "web",
            "max_upload_mb": s.max_upload_mb, "ocr": ocr_status()}


@router.post("/auth/register")
def register(b: Register, resp: Response, db=Depends(get_db)):
    if not get_settings().allow_registration or get_settings().mode != "web":
        raise auth.Forbidden("ระบบปิดรับสมัครสมาชิก")
    u = auth.create_user(db, b.email, b.password, b.name)
    auth.start_session(db, resp, u)
    return _me(db, u)


@router.post("/auth/login")
def login(b: Login, resp: Response, db=Depends(get_db)):
    u = auth.verify(db, b.email, b.password)
    auth.start_session(db, resp, u)
    return _me(db, u)


@router.post("/auth/logout")
def logout(resp: Response, db=Depends(get_db), pms_session: str | None = Cookie(None)):
    auth.end_session(db, resp, pms_session)
    return {"ok": True}


@router.get("/auth/me")
def me(db=Depends(get_db), u: User = Depends(current_user)):
    return _me(db, u)


class ChangePassword(BaseModel):
    old: str = Field(max_length=200)
    new: str = Field(max_length=200)


@router.post("/auth/password")
def change_password(b: ChangePassword, resp: Response, db=Depends(get_db), u: User = Depends(current_user)):
    auth.verify(db, u.email, b.old)
    u.password_hash = auth.hash_password(b.new)
    db.execute(delete(AuthSession).where(AuthSession.user_id == u.id))  # sign out everywhere
    db.commit()
    auth.start_session(db, resp, u)
    return {"ok": True}


@router.get("/settings")
def get_user_settings(db=Depends(get_db), u: User = Depends(current_user)):
    s = db.get(UserSetting, u.id)
    return s.data if s else {}


class SettingsBody(BaseModel):
    theme: str | None = Field(None, pattern="^(light|dark)$")
    lang: str | None = Field(None, pattern="^(th|en)$")
    default_style: dict | None = None


@router.put("/settings")
def put_user_settings(b: SettingsBody, db=Depends(get_db), u: User = Depends(current_user)):
    s = db.get(UserSetting, u.id) or UserSetting(user_id=u.id, data={})
    s.data = {**s.data, **b.model_dump(exclude_none=True)}
    db.add(s)
    db.commit()
    return s.data


@router.get("/admin/users")
def list_users(db=Depends(get_db), _: User = Depends(admin_user)):
    return [{"id": u.id, "email": u.email, "name": u.name, "role": u.role, "active": u.active,
             "created_at": u.created_at.isoformat() + "Z", "used_bytes": used_bytes(db, u.id)}
            for u in db.scalars(select(User).order_by(User.created_at))]


class NewUser(Register):
    role: str = Field("user", pattern="^(user|admin)$")


@router.post("/admin/users")
def add_user(b: NewUser, db=Depends(get_db), _: User = Depends(admin_user)):
    return {"id": auth.create_user(db, b.email, b.password, b.name, b.role).id}


class PatchUser(BaseModel):
    active: bool | None = None
    role: str | None = Field(None, pattern="^(user|admin)$")
    password: str | None = None


@router.patch("/admin/users/{uid}")
def patch_user(uid: str, b: PatchUser, db=Depends(get_db), me: User = Depends(admin_user)):
    u = db.get(User, uid)
    if not u:
        raise NotFound("ไม่พบผู้ใช้")
    if u.id == me.id and (b.active is False or b.role == "user"):
        raise auth.Forbidden("ระงับหรือลดสิทธิ์บัญชีของตัวเองไม่ได้")
    if b.active is not None:
        u.active = b.active
    if b.role:
        u.role = b.role
    if b.password:
        u.password_hash = auth.hash_password(b.password)
    if b.active is False or b.password:
        db.execute(delete(AuthSession).where(AuthSession.user_id == u.id))
    db.commit()
    return {"ok": True}
