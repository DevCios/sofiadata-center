from __future__ import annotations

from collections.abc import Generator
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

from sqlalchemy import JSON, DateTime, String, create_engine, text
from sqlalchemy.dialects.postgresql import INET, JSONB
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from rmm_core.config import get_settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


JSONBVariant = JSON().with_variant(JSONB(), "postgresql")
INETVariant = String(64).with_variant(INET(), "postgresql")


class Base(DeclarativeBase):
    """Declarative base for all domain ORM models."""


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
    )


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    settings = get_settings()
    kwargs: dict[str, Any] = {"pool_pre_ping": True}
    if not settings.database_url.startswith("sqlite"):
        kwargs.update({"pool_size": 10, "max_overflow": 20, "pool_recycle": 1800})
    return create_engine(settings.database_url, **kwargs)


def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autocommit=False, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    factory = get_session_factory()
    db = factory()
    try:
        yield db
    finally:
        db.close()


def check_database_ready(db: Session) -> bool:
    try:
        db.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
