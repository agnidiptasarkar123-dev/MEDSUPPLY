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
from app.models.registration import UserRegistrationRequest  # noqa: F401
from app.models.user import User  # noqa: F401
from app.models.user_session import UserSession  # noqa: F401
from app.models.workflow import (  # noqa: F401
    InventoryReservation,
    SimulatedOperationalState,
    WorkflowRecord,
)

INITIAL_SCHEMA_VERSION: str = "0001_module06_initial_schema"
PHASE10_SCHEMA_VERSION: str = "0002_phase10_regional_platform"
PHASE11_DEMO_SCHEMA_VERSION: str = "0003_public_demo_reviewer_and_time"
PHASE12_PORTAL_REG_SCHEMA_VERSION: str = "0004_demo_portals_and_registrations"


class SchemaMigration(Base):
    """Idempotent version ledger tracking applied schema migrations without data loss."""

    __tablename__ = "schema_migrations"

    version: Mapped[str] = mapped_column(String(128), primary_key=True)
    applied_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


def _migrate_sqlite_users_if_needed(engine: Engine) -> None:
    """Add public-demo columns and DEMO_REVIEWER constraint on pre-existing SQLite DBs."""
    if engine.dialect.name != "sqlite":
        return
    with engine.begin() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(users)"))}
        if "display_name" not in cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN display_name VARCHAR(128)"))
        if "job_title" not in cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN job_title VARCHAR(128)"))
        if "sandbox_id" not in cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN sandbox_id VARCHAR(64)"))
        if "expires_at" not in cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN expires_at DATETIME"))
        ddl_row = conn.execute(
            text("SELECT sql FROM sqlite_master WHERE type='table' AND name='users'")
        ).first()
        if ddl_row and ddl_row[0] and "DEMO_ADMIN" not in str(ddl_row[0]):
            conn.execute(text("PRAGMA foreign_keys=OFF"))
            conn.execute(text("ALTER TABLE users RENAME TO users_legacy"))
            User.__table__.create(bind=conn)  # type: ignore[attr-defined]
            conn.execute(
                text(
                    """
                    INSERT INTO users (
                        id, username, password_hash, role, assigned_facility_id,
                        display_name, job_title, sandbox_id, expires_at, is_active,
                        created_at, updated_at, password_changed_at, token_version, version
                    )
                    SELECT
                        id, username, password_hash, role, assigned_facility_id,
                        display_name, job_title, sandbox_id, expires_at, is_active,
                        created_at, updated_at, password_changed_at, token_version, version
                    FROM users_legacy
                    """
                )
            )
            conn.execute(text("DROP TABLE users_legacy"))
            conn.execute(text("PRAGMA foreign_keys=ON"))


def run_migrations(engine: Engine) -> None:
    """Apply initial schema and verify version tracking non-destructively."""
    Base.metadata.create_all(bind=engine)
    _migrate_sqlite_users_if_needed(engine)
    with Session(engine) as session:
        for mig_ver in (
            INITIAL_SCHEMA_VERSION,
            PHASE10_SCHEMA_VERSION,
            PHASE11_DEMO_SCHEMA_VERSION,
            PHASE12_PORTAL_REG_SCHEMA_VERSION,
        ):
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
