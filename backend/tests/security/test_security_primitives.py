import datetime
from pathlib import Path

import jwt
import pytest
from app.cli.bootstrap import main as bootstrap_main
from app.core.config import SecurityConfigError, SecuritySettings
from app.core.security.csrf import CSRFService, CSRFValidationError
from app.core.security.jwt import JWTService, JWTValidationError
from app.core.security.passwords import PasswordPolicyError, PasswordService
from app.core.security.permissions import (
    AuthorizationError,
    FacilityAccessError,
    Permission,
    UserRole,
    enforce_facility_access,
    has_permission,
    parse_role_strict,
)
from app.core.security.rate_limiting import RateLimitExceededError, SlidingWindowRateLimiter
from app.db.base import ensure_utc
from app.db.migrations.runner import ensure_sqlite_pragmas, run_migrations
from app.db.session import create_db_engine, get_db_session, initialize_database
from app.services.exceptions import WorkflowConflictError
from pydantic import ValidationError

from tests.module06_helpers import (
    CSRF_TEST_SECRET,
    JWT_TEST_SECRET,
    STRONG_PASS,
    make_test_settings,
)


def test_security_settings_rejects_weak_secrets_wildcard_cors_and_insecure_prod() -> None:
    with pytest.raises(ValidationError):
        SecuritySettings(
            jwt_secret_key="changeme-short",
            csrf_secret_key=CSRF_TEST_SECRET,
        )
    with pytest.raises(ValidationError):
        SecuritySettings(
            jwt_secret_key="admin123" * 5,
            csrf_secret_key=CSRF_TEST_SECRET,
        )
    with pytest.raises(ValidationError):
        SecuritySettings(
            environment="production",
            jwt_secret_key=JWT_TEST_SECRET,
            csrf_secret_key=CSRF_TEST_SECRET,
            cookie_secure=False,
        )
    with pytest.raises(ValidationError):
        SecuritySettings(
            environment="production",
            jwt_secret_key=JWT_TEST_SECRET,
            csrf_secret_key=CSRF_TEST_SECRET,
            hsts_enabled=False,
        )
    with pytest.raises(ValidationError):
        SecuritySettings(
            jwt_secret_key=JWT_TEST_SECRET,
            csrf_secret_key=CSRF_TEST_SECRET,
            trusted_origins=("*",),
        )


def test_argon2id_password_hashing_verification_and_rehash() -> None:
    prod_pw = PasswordService()
    passphrase = "correct horse battery staple medsupply passphrase"
    hashed = prod_pw.hash_password(passphrase)
    assert hashed.startswith("$argon2id$")
    assert passphrase not in hashed
    assert prod_pw.verify_password(hashed, passphrase) is True
    assert prod_pw.verify_password(hashed, "wrong passphrase") is False
    assert prod_pw.verify_password("malformed-hash", passphrase) is False
    assert prod_pw.needs_rehash(hashed) is False
    assert prod_pw.needs_rehash("malformed") is True

    # Parameter upgrade triggers rehash cleanly
    fast_pw = PasswordService(time_cost=1, memory_cost_kib=1024, parallelism=1)
    fast_hash = fast_pw.hash_password(passphrase)
    assert prod_pw.needs_rehash(fast_hash) is True

    with pytest.raises(PasswordPolicyError):
        prod_pw.hash_password("short")
    with pytest.raises(PasswordPolicyError):
        prod_pw.hash_password("a" * 1025)


def test_jwt_validation_rejects_expired_tampered_wrong_claims_future_and_alg_confusion() -> None:
    clock = [datetime.datetime(2026, 4, 1, 12, 0, tzinfo=datetime.UTC)]
    settings = make_test_settings()
    svc = JWTService(settings, now_fn=lambda: clock[0])

    token, claims = svc.issue_access_token(user_id="USR-1", token_version=2)
    decoded = svc.decode_and_validate(token)
    assert decoded == claims

    # Tampered signature
    tampered = token[:-2] + ("AA" if not token.endswith("AA") else "BB")
    with pytest.raises(JWTValidationError):
        svc.decode_and_validate(tampered)

    # Expired token
    clock[0] = clock[0] + datetime.timedelta(minutes=20)
    with pytest.raises(JWTValidationError):
        svc.decode_and_validate(token)

    # Issued in far future
    future_now = datetime.datetime(2026, 4, 1, 12, 0, tzinfo=datetime.UTC)
    future_tok = jwt.encode(
        {
            "sub": "USR-1",
            "jti": "J1",
            "iat": int((future_now + datetime.timedelta(minutes=5)).timestamp()),
            "exp": int((future_now + datetime.timedelta(minutes=20)).timestamp()),
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "token_type": "access",
            "token_version": 1,
        },
        JWT_TEST_SECRET,
        algorithm="HS256",
    )
    with pytest.raises(JWTValidationError):
        JWTService(settings, now_fn=lambda: future_now).decode_and_validate(future_tok)

    # Algorithm none / mismatch
    none_tok = jwt.encode({"sub": "USR-1"}, key="", algorithm="none")
    with pytest.raises(JWTValidationError):
        svc.decode_and_validate(none_tok)

    wrong_alg_tok = jwt.encode(
        {
            "sub": "USR-1",
            "jti": "J2",
            "iat": int(future_now.timestamp()),
            "exp": int((future_now + datetime.timedelta(minutes=10)).timestamp()),
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "token_type": "access",
            "token_version": 1,
        },
        JWT_TEST_SECRET,
        algorithm="HS384",
    )
    with pytest.raises(JWTValidationError):
        svc.decode_and_validate(wrong_alg_tok)

    # Wrong issuer / audience
    wrong_iss_tok = jwt.encode(
        {
            "sub": "USR-1",
            "jti": "J3",
            "iat": int(future_now.timestamp()),
            "exp": int((future_now + datetime.timedelta(minutes=10)).timestamp()),
            "iss": "evil-issuer",
            "aud": settings.jwt_audience,
            "token_type": "access",
            "token_version": 1,
        },
        JWT_TEST_SECRET,
        algorithm="HS256",
    )
    with pytest.raises(JWTValidationError):
        JWTService(settings, now_fn=lambda: future_now).decode_and_validate(wrong_iss_tok)


def test_csrf_permissions_facility_boundaries_and_rate_limiter() -> None:
    settings = make_test_settings()
    csrf = CSRFService(settings)
    tok = csrf.issue_token("JTI-123")
    csrf.validate_double_submit(cookie_token=tok, header_token=tok, session_binding="JTI-123")
    csrf.validate_origin(origin="http://testserver")

    with pytest.raises(CSRFValidationError):
        csrf.validate_double_submit(
            cookie_token=tok, header_token="wrong", session_binding="JTI-123"
        )
    with pytest.raises(CSRFValidationError):
        csrf.validate_double_submit(cookie_token=tok, header_token=tok, session_binding="OTHER-JTI")
    with pytest.raises(CSRFValidationError):
        csrf.validate_origin(origin="https://evil.example")

    assert parse_role_strict("UNKNOWN_ROLE") is None
    assert (
        has_permission(role="UNKNOWN_ROLE", is_active=True, permission=Permission.INVENTORY_READ)
        is False
    )
    assert (
        has_permission(role=UserRole.VIEWER, is_active=False, permission=Permission.INVENTORY_READ)
        is False
    )
    assert (
        has_permission(
            role=UserRole.VIEWER, is_active=True, permission=Permission.REDISTRIBUTION_APPROVE
        )
        is False
    )
    assert (
        has_permission(role=UserRole.ADMIN, is_active=True, permission=Permission.AUDIT_VERIFY)
        is True
    )

    enforce_facility_access(
        role=UserRole.PHARMACIST,
        assigned_facility_id="FAC-A",
        target_facility_ids=("FAC-A", "FAC-B"),
    )
    with pytest.raises(AuthorizationError):
        enforce_facility_access(
            role=UserRole.PHARMACIST, assigned_facility_id="FAC-A", target_facility_ids=("FAC-C",)
        )

    now = [100.0]
    limiter = SlidingWindowRateLimiter(clock=lambda: now[0])
    for _ in range(3):
        limiter.check_and_record(bucket="login", key="ip1", limit=3, window_seconds=60)
    with pytest.raises(RateLimitExceededError):
        limiter.check_and_record(bucket="login", key="ip1", limit=3, window_seconds=60)
    now[0] += 61.0
    limiter.check_and_record(bucket="login", key="ip1", limit=3, window_seconds=60)
    limiter.reset()


def test_config_env_cli_bootstrap_jwt_csrf_and_db_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "env_boot.sqlite"
    db_url = f"sqlite:///{db_file}"

    # PasswordService needs_rehash branch
    pw_low = PasswordService(time_cost=2, memory_cost_kib=16384, parallelism=1)
    pw_high = PasswordService(time_cost=3, memory_cost_kib=16384, parallelism=1)
    assert pw_low.verify_password("", "some-password") is False
    hashed_low = pw_low.hash_password(STRONG_PASS)
    assert pw_high.needs_rehash(hashed_low) is True

    # SecuritySettings.from_env branches
    for env_name in ("production", "development", "test"):
        monkeypatch.setenv("MEDSUPPLY_ENV", env_name)
        monkeypatch.setenv("MEDSUPPLY_DATABASE_URL", db_url)
        monkeypatch.setenv("MEDSUPPLY_JWT_SECRET_KEY", JWT_TEST_SECRET)
        monkeypatch.setenv("MEDSUPPLY_CSRF_SECRET_KEY", CSRF_TEST_SECRET)
        monkeypatch.setenv("MEDSUPPLY_TRUSTED_ORIGINS", "https://medsupply.local")
        cfg = SecuritySettings.from_env()
        assert cfg.environment == env_name

    monkeypatch.setenv("MEDSUPPLY_ENV", "staging")
    with pytest.raises(SecurityConfigError):
        SecuritySettings.from_env()

    # Restore valid test env for CLI bootstrap
    monkeypatch.setenv("MEDSUPPLY_ENV", "test")
    monkeypatch.delenv("MEDSUPPLY_BOOTSTRAP_ADMIN_USER", raising=False)
    monkeypatch.delenv("MEDSUPPLY_BOOTSTRAP_ADMIN_PASSWORD", raising=False)
    assert bootstrap_main() == 1

    monkeypatch.setenv("MEDSUPPLY_BOOTSTRAP_ADMIN_USER", "cli_admin")
    monkeypatch.setenv("MEDSUPPLY_BOOTSTRAP_ADMIN_PASSWORD", STRONG_PASS)
    assert bootstrap_main() == 0
    with pytest.raises(WorkflowConflictError):
        bootstrap_main()

    # DB session generator & idempotent migration + in-memory pragma + aware UTC check
    mem_eng = create_db_engine("sqlite:///:memory:")
    run_migrations(mem_eng)
    eng, factory = initialize_database(db_url)
    run_migrations(eng)
    ensure_sqlite_pragmas(object(), is_memory=False)
    gen = get_db_session(factory)
    sess = next(gen)
    assert sess is not None
    with pytest.raises(StopIteration):
        next(gen)
    naive = datetime.datetime(2026, 4, 1, 12, 0, 0)
    assert ensure_utc(naive).tzinfo == datetime.UTC
    assert (
        ensure_utc(datetime.datetime(2026, 4, 1, 12, 0, tzinfo=datetime.UTC)).tzinfo == datetime.UTC
    )

    # Additional JWT branches
    settings = make_test_settings()
    fixed_now = datetime.datetime(2026, 4, 1, 12, 0, 0, tzinfo=datetime.UTC)
    jwt_svc = JWTService(settings, now_fn=lambda: fixed_now)
    with pytest.raises(JWTValidationError):
        jwt_svc.decode_and_validate("")
    with pytest.raises(JWTValidationError):
        jwt_svc.decode_and_validate("not-a-jwt")

    alg384 = jwt.encode(
        {
            "sub": "USR-1",
            "jti": "J384",
            "iat": int(fixed_now.timestamp()),
            "exp": int((fixed_now + datetime.timedelta(minutes=5)).timestamp()),
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "token_type": "access",
            "token_version": 1,
        },
        JWT_TEST_SECRET,
        algorithm="HS384",
    )
    with pytest.raises(JWTValidationError):
        jwt_svc.decode_and_validate(alg384)

    bad_type = jwt.encode(
        {
            "sub": "USR-1",
            "jti": "JTYPE",
            "iat": int(fixed_now.timestamp()),
            "exp": int((fixed_now + datetime.timedelta(minutes=5)).timestamp()),
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "token_type": "refresh",
            "token_version": 1,
        },
        JWT_TEST_SECRET,
        algorithm="HS256",
    )
    with pytest.raises(JWTValidationError):
        jwt_svc.decode_and_validate(bad_type)

    bool_ver = jwt.encode(
        {
            "sub": "USR-1",
            "jti": "JBOOL",
            "iat": int(fixed_now.timestamp()),
            "exp": int((fixed_now + datetime.timedelta(minutes=5)).timestamp()),
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "token_type": "access",
            "token_version": True,
        },
        JWT_TEST_SECRET,
        algorithm="HS256",
    )
    with pytest.raises(JWTValidationError):
        jwt_svc.decode_and_validate(bool_ver)

    bad_claims = jwt.encode(
        {
            "sub": "USR-1",
            "jti": "JBAD",
            "iat": int(fixed_now.timestamp()),
            "exp": int((fixed_now + datetime.timedelta(minutes=5)).timestamp()),
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "token_type": "access",
            "token_version": "not-an-int",
        },
        JWT_TEST_SECRET,
        algorithm="HS256",
    )
    with pytest.raises(JWTValidationError):
        jwt_svc.decode_and_validate(bad_claims)

    # Additional CSRF & scoped VIEWER branches
    csrf = CSRFService(settings)
    with pytest.raises(CSRFValidationError):
        csrf.validate_double_submit(cookie_token=None, header_token="x", session_binding="J1")
    with pytest.raises(CSRFValidationError):
        csrf.validate_double_submit(
            cookie_token="nodot", header_token="nodot", session_binding="J1"
        )
    csrf.validate_origin(origin=None, referer="http://testserver/login")
    with pytest.raises(CSRFValidationError):
        csrf.validate_origin(origin=None, referer="malformed-referer")

    with pytest.raises(FacilityAccessError):
        enforce_facility_access(
            role=UserRole.VIEWER,
            assigned_facility_id="FAC-1",
            target_facility_ids=("FAC-2",),
        )
