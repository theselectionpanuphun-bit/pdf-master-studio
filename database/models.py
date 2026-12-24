from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def new_id() -> str:
    return uuid.uuid4().hex


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)  # stored as naive UTC in both databases


class Base(DeclarativeBase):
    pass


class _Id:
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


def _user_fk():
    return mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)


class User(_Id, Base):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), default="user")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[dt.datetime | None] = mapped_column(DateTime)


class AuthSession(_Id, Base):
    __tablename__ = "auth_sessions"
    user_id: Mapped[str] = _user_fk()
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime)


class Project(_Id, Base):
    __tablename__ = "projects"
    user_id: Mapped[str] = _user_fk()
    name: Mapped[str] = mapped_column(String(200))


class StoredFile(_Id, Base):
    __tablename__ = "stored_files"
    user_id: Mapped[str] = _user_fk()
    key: Mapped[str] = mapped_column(String(300), unique=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    kind: Mapped[str] = mapped_column(String(16))  # original | revision | asset | export
    size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[dt.datetime | None] = mapped_column(DateTime, index=True)


class Document(_Id, Base):
    __tablename__ = "documents"
    user_id: Mapped[str] = _user_fk()
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    current_revision_id: Mapped[str | None] = mapped_column(String(32))
    was_encrypted: Mapped[bool] = mapped_column(Boolean, default=False)
    save_path: Mapped[str | None] = mapped_column(String(1000))  # desktop only: where Save writes
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Revision(_Id, Base):
    """Editing history: one immutable PDF per edit."""
    __tablename__ = "revisions"
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[str | None] = mapped_column(String(32), index=True)
    file_id: Mapped[str | None] = mapped_column(ForeignKey("stored_files.id", ondelete="SET NULL"))
    number: Mapped[int] = mapped_column(Integer)
    op: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200))
    label: Mapped[str] = mapped_column(String(200), default="")
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    ocr_base_id: Mapped[str] = mapped_column(String(32))
    discarded: Mapped[bool] = mapped_column(Boolean, default=False)


class DocumentPage(Base):
    __tablename__ = "document_pages"
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True)
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    width: Mapped[float] = mapped_column(Float)
    height: Mapped[float] = mapped_column(Float)
    rotation: Mapped[int] = mapped_column(Integer)


class OCRResult(_Id, Base):
    __tablename__ = "ocr_results"
    __table_args__ = (UniqueConstraint("ocr_base_id", "page", name="uq_ocr_base_page"),)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    ocr_base_id: Mapped[str] = mapped_column(String(32))
    page: Mapped[int] = mapped_column(Integer)
    confidence: Mapped[float] = mapped_column(Float)
    data: Mapped[dict] = mapped_column(JSON)


class Job(_Id, Base):
    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_queue", "status", "created_at"),)
    user_id: Mapped[str] = _user_fk()
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    batch_id: Mapped[str | None] = mapped_column(String(32), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # operation | export | batch
    title: Mapped[str] = mapped_column(String(300))
    payload: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="queued")  # queued running succeeded failed cancelled
    progress: Mapped[int] = mapped_column(Integer, default=0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    heartbeat: Mapped[dt.datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime)


class FontPreset(_Id, Base):
    __tablename__ = "font_presets"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_preset_name"),)
    user_id: Mapped[str] = _user_fk()
    name: Mapped[str] = mapped_column(String(100))
    style: Mapped[dict] = mapped_column(JSON)


class ExportHistory(_Id, Base):
    __tablename__ = "export_history"
    user_id: Mapped[str] = _user_fk()
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    file_id: Mapped[str | None] = mapped_column(ForeignKey("stored_files.id", ondelete="SET NULL"))
    format: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(255))
    size: Mapped[int] = mapped_column(BigInteger)


class UserSetting(Base):
    __tablename__ = "user_settings"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
