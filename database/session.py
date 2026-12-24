from __future__ import annotations

from functools import lru_cache

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from shared.config import get_settings, resource_root


@lru_cache
def get_engine() -> Engine:
    s = get_settings()
    if not s.db_url.startswith("sqlite"):
        return create_engine(s.db_url, pool_pre_ping=True)
    s.storage_dir.mkdir(parents=True, exist_ok=True)
    engine = create_engine(s.db_url, connect_args={"timeout": 30, "check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _pragmas(conn, _):
        c = conn.cursor()
        for p in ("journal_mode=WAL", "foreign_keys=ON", "synchronous=NORMAL", "busy_timeout=30000", "secure_delete=ON"):
            c.execute(f"PRAGMA {p}")
        c.close()

    return engine


@lru_cache
def _maker():
    return sessionmaker(get_engine(), expire_on_commit=False)


def new_session() -> Session:
    return _maker()()


def migrate() -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(resource_root() / "database" / "migrations"))
    command.upgrade(cfg, "head")
