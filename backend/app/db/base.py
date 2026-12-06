import datetime

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Shared SQLAlchemy 2.0 declarative base for all persisted Module 06 entities."""


def utc_now() -> datetime.datetime:
    """Return current timezone-aware UTC timestamp."""
    return datetime.datetime.now(datetime.UTC)


def ensure_utc(dt: datetime.datetime) -> datetime.datetime:
    """Normalize naive SQLite timestamps cleanly to explicit timezone-aware UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=datetime.UTC)
    return dt.astimezone(datetime.UTC)
