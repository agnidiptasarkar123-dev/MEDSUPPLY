import datetime
import tempfile
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from app.cli import seed_demo
from app.core.config import SecuritySettings
from app.core.security.permissions import UserRole, is_admin_role, is_demo_role
from app.core.time_utils import (
    current_utc_timestamp,
    format_display_timestamp,
    format_utc_iso,
    resolve_demo_reference_date,
    resolve_display_timezone,
)
from app.db import session as db_session_mod
from app.db.migrations.runner import _migrate_sqlite_users_if_needed, begin_immediate
from app.db.session import create_db_engine
from app.schemas.common import ApiErrorDetail, ApiErrorResponse, ResponseMeta
from app.schemas.registrations import ApproveRegistrationRequest, CreateRegistrationRequest
from pydantic import ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from tests.module06_helpers import STRONG_PASS


def test_cli_seed_demo_entrypoint(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cover missing password failure, fresh DB seeding, and idempotent re-run."""
    monkeypatch.delenv("MEDSUPPLY_BOOTSTRAP_ADMIN_PASSWORD", raising=False)
    assert seed_demo.main() == 1

    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "cli_seed.db"
        monkeypatch.setenv("MEDSUPPLY_ENV", "test")
        monkeypatch.setenv("MEDSUPPLY_DATABASE_URL", f"sqlite:///{db_file}")
        monkeypatch.setenv("MEDSUPPLY_JWT_SECRET_KEY", "A9kL2pQ7wX4zM8vN3bC6jH1gF5dS9aR4tY7uI2oP")
        monkeypatch.setenv("MEDSUPPLY_CSRF_SECRET_KEY", "Z1xC4vB7nM0qW3eR6tY9uI2oP5aS8dF1gH4jK7lZ")
        monkeypatch.setenv("MEDSUPPLY_BOOTSTRAP_ADMIN_PASSWORD", STRONG_PASS)
        assert seed_demo.main() == 0
        # Second invocation finds existing admin and demo users
        assert seed_demo.main() == 0


def test_time_utils_and_config_edge_cases(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cover timezone fallback, naive/aware UTC ISO formatting, and MEDSUPPLY_DEMO_MODE parsing."""
    assert resolve_display_timezone("Invalid/Nonexistent_Zone") == ZoneInfo("Asia/Kolkata")
    assert format_utc_iso(datetime.datetime(2026, 5, 1, 10, 0, 0)) == "2026-05-01T10:00:00Z"
    assert "+05:30" in format_display_timestamp(datetime.datetime(2026, 5, 1, 10, 0, 0))

    monkeypatch.setenv("MEDSUPPLY_FROZEN_UTC_NOW", "2026-05-01T12:00:00")
    frozen = current_utc_timestamp()
    assert frozen.tzinfo == datetime.UTC
    assert resolve_demo_reference_date() == datetime.date(2026, 5, 1)

    monkeypatch.setenv("MEDSUPPLY_ENV", "production")
    monkeypatch.setenv("MEDSUPPLY_JWT_SECRET_KEY", "A9kL2pQ7wX4zM8vN3bC6jH1gF5dS9aR4tY7uI2oP")
    monkeypatch.setenv("MEDSUPPLY_CSRF_SECRET_KEY", "Z1xC4vB7nM0qW3eR6tY9uI2oP5aS8dF1gH4jK7lZ")
    monkeypatch.setenv("MEDSUPPLY_DEMO_MODE", "true")
    cfg = SecuritySettings.from_env()
    assert cfg.demo_mode is True


def test_permissions_and_schemas_validators() -> None:
    """Cover role helpers and schema validation errors on common/registrations."""
    assert is_demo_role(UserRole.DEMO_ADMIN) is True
    assert is_admin_role(UserRole.DEMO_ADMIN) is True
    assert is_admin_role(UserRole.VIEWER) is False

    meta = ResponseMeta(request_id="REQ-META-1")
    err = ApiErrorResponse(
        error=ApiErrorDetail(code="BAD", message="msg"),
        request_id="REQ-META-1",
        meta=meta,
    )
    assert err.meta is meta

    with pytest.raises(ValidationError):
        CreateRegistrationRequest(
            full_name="Bad Email",
            work_email="not-an-email",
            password=STRONG_PASS,
            job_title="Analyst",
            organization="Org",
            requested_role=UserRole.VIEWER,
        )
    with pytest.raises(ValidationError):
        CreateRegistrationRequest(
            full_name="Bad Role",
            work_email="ok@medsupply.org",
            password=STRONG_PASS,
            job_title="Analyst",
            organization="Org",
            requested_role=UserRole.DEMO_VIEWER,
        )
    with pytest.raises(ValidationError):
        ApproveRegistrationRequest(
            confirm_authorized=True,
            assigned_role=UserRole.DEMO_ADMIN,
            reason="Invalid role assignment",
            expected_version=1,
        )


def test_db_migrations_legacy_sqlite_and_non_sqlite_branches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cover legacy SQLite user table upgrade path and non-sqlite guards."""
    # Non-sqlite dialect branch in _migrate_sqlite_users_if_needed and begin_immediate
    fake_eng = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
    _migrate_sqlite_users_if_needed(fake_eng)  # type: ignore[arg-type]

    class _FakeSess:
        def connection(self) -> object:
            return SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))

    begin_immediate(_FakeSess())  # type: ignore[arg-type]

    # Simulate non-sqlite URL string branch cleanly without requiring optional psycopg driver
    sentinel = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
    monkeypatch.setattr(db_session_mod, "create_engine", lambda *args, **kwargs: sentinel)
    eng_mock_url = create_db_engine("postgresql+psycopg://user:pass@localhost/medsupply")
    assert eng_mock_url is sentinel

    # Legacy SQLite DB missing 4 Phase 11/12 columns and DEMO_ADMIN constraint
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "legacy.db"
        legacy_eng = create_engine(f"sqlite:///{db_file}", future=True)
        with legacy_eng.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE users (
                        id VARCHAR(64) PRIMARY KEY,
                        username VARCHAR(64) NOT NULL UNIQUE,
                        password_hash VARCHAR(255) NOT NULL,
                        role VARCHAR(32) NOT NULL CHECK (role IN ('ADMIN','VIEWER')),
                        assigned_facility_id VARCHAR(64),
                        is_active BOOLEAN NOT NULL,
                        created_at DATETIME NOT NULL,
                        updated_at DATETIME NOT NULL,
                        password_changed_at DATETIME NOT NULL,
                        token_version INTEGER NOT NULL,
                        version INTEGER NOT NULL
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    INSERT INTO users (
                        id, username, password_hash, role, assigned_facility_id,
                        is_active, created_at, updated_at, password_changed_at,
                        token_version, version
                    ) VALUES (
                        'USR-LEGACY', 'legacy_admin', 'hash', 'ADMIN', NULL,
                        1, '2026-01-01T00:00:00', '2026-01-01T00:00:00', '2026-01-01T00:00:00', 1, 1
                    )
                    """
                )
            )
        _migrate_sqlite_users_if_needed(legacy_eng)
        with Session(legacy_eng) as sess:
            row = sess.execute(
                text("SELECT username, sandbox_id FROM users WHERE id='USR-LEGACY'")
            ).first()
            assert row == ("legacy_admin", None)
