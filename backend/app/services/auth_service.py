import datetime
import secrets

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.security.jwt import JWTService, JWTValidationError
from app.core.security.passwords import PasswordService
from app.core.security.permissions import UserRole
from app.db.base import ensure_utc, utc_now
from app.db.migrations.runner import begin_immediate
from app.models.user import User
from app.models.user_session import UserSession
from app.schemas.audit import AuditAction
from app.services.audit_service import append_audit_event
from app.services.exceptions import AuthenticationError


def normalize_username(raw_username: str) -> str:
    """Normalize usernames case-insensitively and strip whitespace."""
    return raw_username.strip().lower()


def authenticate_user(
    session: Session,
    *,
    username: str,
    password: str,
    password_service: PasswordService,
    jwt_service: JWTService,
    request_id: str,
    ttl_minutes: int,
) -> tuple[User, UserSession, str]:
    """Verify credentials constant-time, create active session, emit audit event."""
    norm_username = normalize_username(username)
    begin_immediate(session)

    user = session.scalar(select(User).where(User.username == norm_username))
    if user is None:
        password_service.verify_dummy_timing(password)
        append_audit_event(
            session,
            actor_user_id=None,
            actor_role="ANONYMOUS",
            action=AuditAction.LOGIN_FAILED,
            entity_type="User",
            entity_id="UNKNOWN",
            previous_status=None,
            new_status=None,
            reason="Authentication failed for supplied credentials.",
            request_id=request_id,
        )
        session.commit()
        raise AuthenticationError("Invalid authentication credentials.")

    if not password_service.verify_password(user.password_hash, password):
        append_audit_event(
            session,
            actor_user_id=user.id,
            actor_role=user.role,
            action=AuditAction.LOGIN_FAILED,
            entity_type="User",
            entity_id=user.id,
            previous_status=None,
            new_status=None,
            reason="Authentication failed for supplied credentials.",
            request_id=request_id,
        )
        session.commit()
        raise AuthenticationError("Invalid authentication credentials.")

    if not user.is_active:
        append_audit_event(
            session,
            actor_user_id=user.id,
            actor_role=user.role,
            action=AuditAction.LOGIN_FAILED,
            entity_type="User",
            entity_id=user.id,
            previous_status="INACTIVE",
            new_status="INACTIVE",
            reason="Authentication rejected because account is inactive.",
            request_id=request_id,
        )
        session.commit()
        raise AuthenticationError("Invalid authentication credentials.")

    if password_service.needs_rehash(user.password_hash):
        user.password_hash = password_service.hash_password(password)
        user.updated_at = utc_now()

    now = utc_now()
    access_jwt, claims = jwt_service.issue_access_token(
        user_id=user.id,
        token_version=user.token_version,
    )
    user_session = UserSession(
        session_id=f"SES-{secrets.token_hex(12).upper()}",
        user_id=user.id,
        token_jti=claims.jti,
        created_at=now,
        expires_at=now + datetime.timedelta(minutes=ttl_minutes),
        revoked_at=None,
        last_seen_at=now,
    )
    session.add(user_session)
    append_audit_event(
        session,
        actor_user_id=user.id,
        actor_role=user.role,
        action=AuditAction.LOGIN_SUCCEEDED,
        entity_type="UserSession",
        entity_id=user_session.session_id,
        previous_status=None,
        new_status="ACTIVE",
        reason="Authenticated short-lived session established.",
        request_id=request_id,
    )
    session.commit()
    return user, user_session, access_jwt


def validate_active_session(
    session: Session,
    *,
    token: str,
    jwt_service: JWTService,
) -> tuple[User, UserSession]:
    """Verify JWT signature/claims AND server-side session revocation/account status."""
    try:
        claims = jwt_service.decode_and_validate(token)
    except JWTValidationError as exc:
        raise AuthenticationError(str(exc)) from exc

    user_session = session.scalar(select(UserSession).where(UserSession.token_jti == claims.jti))
    now = utc_now()
    if (
        user_session is None
        or user_session.revoked_at is not None
        or ensure_utc(user_session.expires_at) <= now
    ):
        raise AuthenticationError("Session is expired or has been revoked.")

    user = session.scalar(select(User).where(User.id == claims.sub))
    if user is None or not user.is_active or user.token_version != claims.token_version:
        raise AuthenticationError("Account is inactive or credentials were rotated.")

    return user, user_session


def logout_user_session(
    session: Session,
    *,
    user: User,
    user_session: UserSession,
    request_id: str,
) -> UserSession:
    """Revoke current session server-side and append LOGOUT audit entry."""
    begin_immediate(session)
    now = utc_now()
    user_session.revoked_at = now
    session.add(user_session)
    append_audit_event(
        session,
        actor_user_id=user.id,
        actor_role=user.role,
        action=AuditAction.LOGOUT,
        entity_type="UserSession",
        entity_id=user_session.session_id,
        previous_status="ACTIVE",
        new_status="REVOKED",
        reason="User initiated logout.",
        request_id=request_id,
    )
    session.commit()
    return user_session


def change_user_password(
    session: Session,
    *,
    user: User,
    current_password: str,
    new_password: str,
    password_service: PasswordService,
    request_id: str,
) -> None:
    """Rotate Argon2id password, increment token_version, revoke prior sessions, and audit."""
    if not password_service.verify_password(user.password_hash, current_password):
        raise AuthenticationError("Current password verification failed.")

    password_service.validate_password_policy(new_password)
    new_hash = password_service.hash_password(new_password)
    now = utc_now()

    begin_immediate(session)
    user.password_hash = new_hash
    user.password_changed_at = now
    user.token_version += 1
    user.version += 1
    user.updated_at = now
    session.add(user)

    session.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    append_audit_event(
        session,
        actor_user_id=user.id,
        actor_role=user.role,
        action=AuditAction.PASSWORD_CHANGED,
        entity_type="User",
        entity_id=user.id,
        previous_status="ACTIVE",
        new_status="ACTIVE",
        reason="Password rotated and active sessions revoked.",
        request_id=request_id,
        after_state={"token_version": user.token_version, "role": user.role},
    )
    session.commit()


def user_role_enum(user: User) -> UserRole:
    """Convert persisted user role string into strict ``UserRole`` enum."""
    return UserRole(user.role)
