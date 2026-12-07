import datetime
import hashlib
import hmac
import secrets
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.security.jwt import JWTService, JWTValidationError
from app.core.security.passwords import PasswordService
from app.core.security.permissions import DEMO_ROLES, UserRole
from app.db.base import ensure_utc, utc_now
from app.db.migrations.runner import begin_immediate
from app.models.registration import RegistrationStatus, UserRegistrationRequest
from app.models.user import User
from app.models.user_session import UserSession
from app.schemas.audit import AuditAction
from app.services.audit_service import append_audit_event
from app.services.exceptions import AppServiceError, AuthenticationError, ForbiddenError


@dataclass(frozen=True)
class DemoPortalSpec:
    """Backend-owned configuration for an isolated demo role portal."""

    role: UserRole
    prefix: str
    display_name: str
    job_title: str
    assigned_facility_id: str | None
    landing_route: str


DEMO_PORTAL_SPECS: dict[UserRole, DemoPortalSpec] = {
    UserRole.DEMO_ADMIN: DemoPortalSpec(
        role=UserRole.DEMO_ADMIN,
        prefix="demo_adm",
        display_name="MedSupply Demo Administrator",
        job_title="Regional System Administrator — Demo",
        assigned_facility_id=None,
        landing_route="/approvals-audit",
    ),
    UserRole.DEMO_SUPPLY_MANAGER: DemoPortalSpec(
        role=UserRole.DEMO_SUPPLY_MANAGER,
        prefix="demo_mgr",
        display_name="MedSupply Demo Supply Manager",
        job_title="Regional Healthcare Supply Coordinator",
        assigned_facility_id=None,
        landing_route="/",
    ),
    UserRole.DEMO_PHARMACIST: DemoPortalSpec(
        role=UserRole.DEMO_PHARMACIST,
        prefix="demo_phm",
        display_name="MedSupply Demo Pharmacist",
        job_title="Facility Pharmacist",
        assigned_facility_id="FAC-B",
        landing_route="/inventory",
    ),
    UserRole.DEMO_VIEWER: DemoPortalSpec(
        role=UserRole.DEMO_VIEWER,
        prefix="demo_vw",
        display_name="MedSupply Demo Viewer",
        job_title="Healthcare Network Observer",
        assigned_facility_id=None,
        landing_route="/",
    ),
    UserRole.DEMO_REVIEWER: DemoPortalSpec(
        role=UserRole.DEMO_REVIEWER,
        prefix="demo_rev",
        display_name="MedSupply Demo Reviewer",
        job_title="Regional Supply Coordinator — Demo Reviewer",
        assigned_facility_id=None,
        landing_route="/",
    ),
}


def sign_demo_regeneration_token(*, secret: str, user_id: str, sandbox_id: str) -> str:
    """Bind demo revocation permission cryptographically to prior provisional identity."""
    payload = f"{user_id}|{sandbox_id}"
    sig = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}|{sig}"


def verify_demo_regeneration_token(*, secret: str, token: str) -> tuple[str, str] | None:
    """Verify HMAC regeneration token without allowing cross-visitor account revocation."""
    parts = token.split("|")
    if len(parts) != 3:
        return None
    user_id, sandbox_id, provided_sig = parts
    payload = f"{user_id}|{sandbox_id}"
    expected_sig = hmac.new(
        secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(provided_sig, expected_sig):
        return None
    return user_id, sandbox_id


def seed_demo_admin_sandbox(
    session: Session,
    *,
    sandbox_id: str,
    password_service: PasswordService,
    now: datetime.datetime,
) -> None:
    """Populate realistic synthetic pending requests and sandbox user scoped to sandbox_id."""
    lookup_hash = hashlib.sha256(f"sbx:{sandbox_id}".encode()).hexdigest()
    placeholder_hash = password_service.hash_password(f"Sbx-{secrets.token_urlsafe(14)}")

    req1 = UserRegistrationRequest(
        id=f"REG-SBX-{secrets.token_hex(4).upper()}",
        full_name="Dr. Ananya Rao (Demo Applicant)",
        work_email="ananya.rao@northvalley.demo",
        requested_username=f"sbx_rao_{secrets.token_hex(3)}",
        password_hash=placeholder_hash,
        job_title="Clinical Lead Pharmacist",
        organization="North Valley Clinic (Simulated)",
        requested_role=UserRole.PHARMACIST.value,
        requested_facility_id="FAC-B",
        explanation="Requesting scoped batch & FEFO visibility for North Valley dispensary.",
        status=RegistrationStatus.PENDING_ADMIN_APPROVAL.value,
        email_verified=True,
        email_delivery_mode="IN_APP_QUEUE",
        lookup_secret_hash=lookup_hash,
        sandbox_id=sandbox_id,
        expires_at=now + datetime.timedelta(days=1),
        created_at=now,
        updated_at=now,
    )
    req2 = UserRegistrationRequest(
        id=f"REG-SBX-{secrets.token_hex(4).upper()}",
        full_name="Vikram Nair (Demo Applicant)",
        work_email="vikram.nair@eastridge.demo",
        requested_username=f"sbx_nair_{secrets.token_hex(3)}",
        password_hash=placeholder_hash,
        job_title="Regional Cold-Chain Coordinator",
        organization="East Ridge Hospital (Simulated)",
        requested_role=UserRole.SUPPLY_MANAGER.value,
        requested_facility_id=None,
        explanation="Coordinating insulin stockout rebalancing exercises.",
        status=RegistrationStatus.PENDING_ADMIN_APPROVAL.value,
        email_verified=False,
        email_delivery_mode="IN_APP_QUEUE",
        lookup_secret_hash=lookup_hash,
        sandbox_id=sandbox_id,
        expires_at=now + datetime.timedelta(days=1),
        created_at=now,
        updated_at=now,
    )
    sbx_viewer = User(
        id=f"USR-SBX-{secrets.token_hex(5).upper()}",
        username=f"sbx_observer_{secrets.token_hex(3)}",
        password_hash=placeholder_hash,
        role=UserRole.VIEWER.value,
        assigned_facility_id=None,
        display_name="Sandbox Facility Observer",
        job_title="Simulated Regional Observer",
        sandbox_id=sandbox_id,
        expires_at=now + datetime.timedelta(minutes=30),
        is_active=True,
        created_at=now,
        updated_at=now,
        password_changed_at=now,
        token_version=1,
        version=1,
    )
    session.add_all([req1, req2, sbx_viewer])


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
    now = utc_now()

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

    if not user.is_active or (user.expires_at is not None and ensure_utc(user.expires_at) <= now):
        append_audit_event(
            session,
            actor_user_id=user.id,
            actor_role=user.role,
            action=AuditAction.LOGIN_FAILED,
            entity_type="User",
            entity_id=user.id,
            previous_status="INACTIVE",
            new_status="EXPIRED" if user.expires_at is not None else "INACTIVE",
            reason="Authentication rejected because account is inactive or expired.",
            request_id=request_id,
        )
        session.commit()
        raise AuthenticationError("Invalid authentication credentials.")

    if password_service.needs_rehash(user.password_hash):
        user.password_hash = password_service.hash_password(password)
        user.updated_at = now

    effective_ttl = ttl_minutes
    if user.expires_at is not None:
        remaining_mins = max(1, int((ensure_utc(user.expires_at) - now).total_seconds() // 60))
        effective_ttl = min(ttl_minutes, remaining_mins)

    access_jwt, claims = jwt_service.issue_access_token(
        user_id=user.id,
        token_version=user.token_version,
    )
    user_session = UserSession(
        session_id=f"SES-{secrets.token_hex(12).upper()}",
        user_id=user.id,
        token_jti=claims.jti,
        created_at=now,
        expires_at=now + datetime.timedelta(minutes=effective_ttl),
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
    if (
        user is None
        or not user.is_active
        or (user.expires_at is not None and ensure_utc(user.expires_at) <= now)
        or user.token_version != claims.token_version
    ):
        raise AuthenticationError("Account is inactive, expired, or credentials were rotated.")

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


def provision_demo_portal_account(
    session: Session,
    *,
    role: UserRole,
    password_service: PasswordService,
    ttl_minutes: int,
    max_active_accounts: int,
    request_id: str,
    regen_secret: str,
    regeneration_token: str | None = None,
) -> tuple[User, str, str, str]:
    """Provision or atomically regenerate a short-lived, sandbox-isolated demo portal identity."""
    if role not in DEMO_ROLES:
        raise ForbiddenError(
            code="INVALID_DEMO_ROLE",
            message="Requested role is not eligible for public demonstration provisioning.",
        )

    spec = DEMO_PORTAL_SPECS[role]
    begin_immediate(session)
    now = utc_now()

    if regeneration_token is not None:
        verified = verify_demo_regeneration_token(secret=regen_secret, token=regeneration_token)
        if verified is None:
            session.rollback()
            raise ForbiddenError(
                code="INVALID_REGENERATION_TOKEN",
                message="Invalid or tampered demo regeneration token.",
            )
        prior_uid, prior_sandbox = verified
        prior_user = session.get(User, prior_uid)
        if prior_user is not None and prior_user.sandbox_id == prior_sandbox:
            prior_user.is_active = False
            prior_user.expires_at = now
            prior_user.token_version += 1
            prior_user.updated_at = now
            session.execute(
                update(UserSession)
                .where(
                    UserSession.user_id == prior_user.id,
                    UserSession.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            append_audit_event(
                session,
                actor_user_id=prior_user.id,
                actor_role=prior_user.role,
                action=AuditAction.USER_SESSIONS_REVOKED,
                entity_type="User",
                entity_id=prior_user.id,
                previous_status="ACTIVE_DEMO",
                new_status="REVOKED_ON_REGENERATE",
                reason="Demo portal credentials regenerated; prior identity & sessions revoked.",
                request_id=request_id,
                after_state={"sandbox_id": prior_sandbox},
            )

    demo_role_values = tuple(r.value for r in DEMO_ROLES)
    session.execute(
        update(User)
        .where(
            User.role.in_(demo_role_values),
            User.is_active.is_(True),
            User.expires_at.is_not(None),
            User.expires_at <= now,
        )
        .values(is_active=False, updated_at=now)
    )

    active_demos = session.scalars(
        select(User)
        .where(
            User.role.in_(demo_role_values),
            User.is_active.is_(True),
        )
        .order_by(User.created_at.asc())
    ).all()

    if len(active_demos) >= max_active_accounts:
        raise AppServiceError(
            status_code=429,
            code="DEMO_QUOTA_REACHED",
            message="Maximum active public demo sessions reached. Try again after expiration.",
        )

    username = f"{spec.prefix}_{secrets.token_hex(4)}"
    raw_password = f"Demo-{secrets.token_urlsafe(12)}"
    pw_hash = password_service.hash_password(raw_password)
    expires_at = now + datetime.timedelta(minutes=ttl_minutes)
    sandbox_id = f"SBX-{secrets.token_hex(6).upper()}"

    user = User(
        id=f"USR-DEMO-{secrets.token_hex(6).upper()}",
        username=username,
        password_hash=pw_hash,
        role=role.value,
        assigned_facility_id=spec.assigned_facility_id,
        display_name=spec.display_name,
        job_title=spec.job_title,
        sandbox_id=sandbox_id,
        expires_at=expires_at,
        is_active=True,
        created_at=now,
        updated_at=now,
        password_changed_at=now,
        token_version=1,
        version=1,
    )
    session.add(user)
    session.flush()

    if role == UserRole.DEMO_ADMIN:
        seed_demo_admin_sandbox(
            session,
            sandbox_id=sandbox_id,
            password_service=password_service,
            now=now,
        )

    append_audit_event(
        session,
        actor_user_id=user.id,
        actor_role=role.value,
        action=AuditAction.USER_CREATED,
        entity_type="User",
        entity_id=user.id,
        previous_status=None,
        new_status="ACTIVE_DEMO",
        reason=f"Short-lived isolated public demo identity provisioned ({role.value}).",
        request_id=request_id,
        after_state={
            "role": role.value,
            "sandbox_id": sandbox_id,
            "assigned_facility_id": spec.assigned_facility_id,
            "expires_at": expires_at.isoformat(),
        },
    )
    session.commit()
    regen_tok = sign_demo_regeneration_token(
        secret=regen_secret, user_id=user.id, sandbox_id=sandbox_id
    )
    return user, raw_password, spec.landing_route, regen_tok


def provision_demo_reviewer_account(
    session: Session,
    *,
    password_service: PasswordService,
    ttl_minutes: int,
    max_active_accounts: int,
    request_id: str,
) -> tuple[User, str]:
    """Backward-compatible helper provisioning a default DEMO_REVIEWER identity."""
    user, raw_password, _, _ = provision_demo_portal_account(
        session,
        role=UserRole.DEMO_REVIEWER,
        password_service=password_service,
        ttl_minutes=ttl_minutes,
        max_active_accounts=max_active_accounts,
        request_id=request_id,
        regen_secret="legacy-compat-ephemeral",
        regeneration_token=None,
    )
    return user, raw_password


def user_role_enum(user: User) -> UserRole:
    """Convert persisted user role string into strict ``UserRole`` enum."""
    return UserRole(user.role)
