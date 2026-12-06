import datetime
import sqlite3

from sqlalchemy import Connection, DateTime, Engine, String, select, text
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db.base import Base, utc_now

# Ensure all ORM table models register cleanly with Base.metadata
from app.models.approval_decision import ApprovalDecision  # noqa: F401
from app.models.audit_log import AuditLogEntry  # noqa: F401
from app.models.idempotency import IdempotencyRecord  # noqa: F401
from app.models.regional_platform import (  # noqa: F401
    GeneratedReportRecord,
    RegionalStateRecord,
    SimulationRunRecord,
)
from app.models.user import User  # noqa: F401
from app.models.user_session import UserSession  # noqa: F401
from app.models.workflow import (  # noqa: F401
    InventoryReservation,
    SimulatedOperationalState,
    WorkflowRecord,
)

INITIAL_SCHEMA_VERSION: str = "0001_module06_initial_schema"
PHASE10_SCHEMA_VERSION: str = "0002_phase10_regional_platform"


class SchemaMigration(Base):
    """Idempotent version ledger tracking applied schema migrations without data loss."""

    __tablename__ = "schema_migrations"

    version: Mapped[str] = mapped_column(String(128), primary_key=True)
    applied_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


def run_migrations(engine: Engine) -> None:
    """Apply initial schema and verify version tracking non-destructively."""
    Base.metadata.create_all(bind=engine)
    with Session(engine) as session:
        for mig_ver in (INITIAL_SCHEMA_VERSION, PHASE10_SCHEMA_VERSION):
            existing = session.scalar(
                select(SchemaMigration).where(SchemaMigration.version == mig_ver)
            )
            if existing is None:
                session.add(SchemaMigration(version=mig_ver, applied_at=utc_now()))
        session.commit()


def ensure_sqlite_pragmas(dbapi_connection: object, *, is_memory: bool) -> None:
    """Enable strict SQLite foreign keys and WAL concurrency when supported."""
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        if not is_memory:
            cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()


def begin_immediate(session: Session) -> None:
    """Acquire an explicit SQLite write lock before serialized version/audit mutations."""
    conn: Connection = session.connection()
    if conn.dialect.name == "sqlite":
        conn.execute(text("BEGIN IMMEDIATE"))
