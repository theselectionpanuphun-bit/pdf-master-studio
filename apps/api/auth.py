"""Accounts and cookie sessions."""
from __future__ import annotations

import datetime as dt
import hashlib
import re
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Cookie, Depends, Response
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from database.models import AuthSession, User, new_id, utcnow
from database.session import new_session
from shared.config import get_settings
from shared.exceptions import PMSError

COOKIE = "pms_session"
_ph = PasswordHasher()
_DUMMY = _ph.hash(secrets.token_hex(8))  # equalises timing for unknown accounts


class AuthError(PMSError):
    code, status = "unauthorized", 401


class Forbidden(PMSError):
    code, status = "forbidden", 403


def get_db():
    with new_session() as db:
        yield db


def norm_email(e: str) -> str:
    e = e.strip().lower()
    if len(e) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", e):
        raise PMSError("อีเมลไม่ถูกต้อง")
    return e


def hash_password(p: str) -> str:
    if len(p) < 10 or len(p) > 200:
        raise PMSError("รหัสผ่านต้องยาว 10–200 ตัวอักษร")
    return _ph.hash(p)


def create_user(db: Session, email: str, password: str, name: str = "", role: str = "user") -> User:
    email = norm_email(email)
    if db.scalar(select(User.id).where(User.email == email)):
        raise PMSError("อีเมลนี้ถูกใช้แล้ว")
    u = User(id=new_id(), email=email, name=name.strip()[:120], password_hash=hash_password(password), role=role)
    db.add(u)
    db.commit()
    return u


def verify(db: Session, email: str, password: str) -> User:
    bad = AuthError("อีเมลหรือรหัสผ่านไม่ถูกต้อง")
    u = db.scalar(select(User).where(User.email == email.strip().lower()))
    if u and u.locked_until and u.locked_until > utcnow():
        raise PMSError("ลองผิดหลายครั้งเกินไป กรุณารอ 15 นาทีแล้วลองใหม่")
    try:
        _ph.verify(u.password_hash if u else _DUMMY, password[:200])
        ok = u is not None
    except (VerifyMismatchError, InvalidHashError):
        ok = False
    if not ok:
        if u:
            db.execute(update(User).where(User.id == u.id).values(failed_logins=User.failed_logins + 1))
            db.commit()
            db.refresh(u)
            if u.failed_logins >= 8:
                u.locked_until, u.failed_logins = utcnow() + dt.timedelta(minutes=15), 0
                db.commit()
        raise bad
    if not u.active:
        raise Forbidden("บัญชีนี้ถูกระงับ")
    u.failed_logins, u.locked_until = 0, None
    if _ph.check_needs_rehash(u.password_hash):
        u.password_hash = _ph.hash(password)
    db.commit()
    return u


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(db: Session, resp: Response, user: User) -> None:
    s, token = get_settings(), secrets.token_urlsafe(32)
    hours = s.session_hours if s.mode == "web" else 24 * 30
    db.execute(delete(AuthSession).where(AuthSession.expires_at < utcnow()))
    db.add(AuthSession(user_id=user.id, token_hash=_h(token), expires_at=utcnow() + dt.timedelta(hours=hours)))
    db.commit()
    resp.set_cookie(COOKIE, token, max_age=hours * 3600, httponly=True, samesite="strict",
                    secure=s.cookie_secure and s.mode == "web", path="/")


def end_session(db: Session, resp: Response, token: str | None) -> None:
    if token:
        db.execute(delete(AuthSession).where(AuthSession.token_hash == _h(token)))
        db.commit()
    resp.delete_cookie(COOKIE, path="/")


def session_user(db: Session = Depends(get_db), pms_session: str | None = Cookie(None)) -> User | None:
    if pms_session:
        u = db.scalar(select(User).join(AuthSession, AuthSession.user_id == User.id).where(
            AuthSession.token_hash == _h(pms_session), AuthSession.expires_at > utcnow()))
        if u and u.active:
            return u
    return None


def current_user(u: User | None = Depends(session_user)) -> User:
    if not u:
        raise AuthError("กรุณาเข้าสู่ระบบ")
    return u


def admin_user(u: User = Depends(current_user)) -> User:
    if u.role != "admin":
        raise Forbidden("ต้องเป็นผู้ดูแลระบบ")
    return u


def bootstrap(db: Session) -> None:
    """Create the first account: the local user on desktop, or the configured admin on web."""
    s = get_settings()
    if db.scalar(select(func.count(User.id))):
        return
    if s.mode == "desktop":
        create_user(db, "local@desktop.invalid", secrets.token_urlsafe(32), "Desktop", "admin")
    elif s.admin_email and s.admin_password:
        create_user(db, s.admin_email, s.admin_password, "Administrator", "admin")
