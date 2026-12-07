import secrets

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.security.passwords import PasswordPolicyError, PasswordService
from app.core.security.permissions import DEMO_ROLES, UserRole, is_demo_role
from app.db.base import utc_now
from app.db.migrations.runner import begin_immediate
from app.models.user import User
from app.models.user_session import UserSession
from app.schemas.audit import AuditAction
from app.schemas.users import (
    PaginatedUsersResponse,
    RevokeSessionsResponse,
    UserPublicView,
)
from app.services.audit_service import append_audit_event
from app.services.auth_service import normalize_username
from app.services.exceptions import (
    ForbiddenError,
    ResourceNotFoundError,
    WorkflowConflictError,
    WorkflowValidationError,
)


def bootstrap_initial_admin(
    session: Session,
    *,
    username: str,
    password: str,
    password_service: PasswordService,
    request_id: str,
) -> User:
    """Provision initial ADMIN once from environment/CLI without default credentials."""
    norm_username = normalize_username(username)
    if not norm_username or len(norm_username) < 3:
        raise WorkflowValidationError(
            code="INVALID_USERNAME",
            message="Administrator username must be at least 3 characters.",
        )

    begin_immediate(session)
    existing_admins = int(
        session.scalar(
            select(func.count()).select_from(User).where(User.role == UserRole.ADMIN.value)
        )
        or 0
    )
    if existing_admins > 0:
        session.rollback()
        raise WorkflowConflictError(
            code="BOOTSTRAP_ALREADY_COMPLETED",
            message="An administrator account already exists; duplicate bootstrap denied.",
        )

    try:
        pw_hash = password_service.hash_password(password)
    except PasswordPolicyError as exc:
        session.rollback()
        raise WorkflowValidationError(code="PASSWORD_POLICY_ERROR", message=str(exc)) from exc

    now = utc_now()
    admin = User(
        id=f"USR-{secrets.token_hex(8).upper()}",
        username=norm_username,
        password_hash=pw_hash,
        role=UserRole.ADMIN.value,
        assigned_facility_id=None,
        is_active=True,
        created_at=now,
        updated_at=now,
        password_changed_at=now,
        token_version=1,
        version=1,
    )
    session.add(admin)
    session.flush()
    append_audit_event(
        session,
        actor_user_id=None,
        actor_role="BOOTSTRAP_CLI",
        action=AuditAction.USER_CREATED,
        entity_type="User",
        entity_id=admin.id,
        previous_status=None,
        new_status="ACTIVE",
        reason="Initial administrator account provisioned via bootstrap.",
        request_id=request_id,
        after_state={"username": admin.username, "role": admin.role, "is_active": True},
    )
    session.commit()
    return admin


def _enforce_user_sandbox_access(*, actor: User, target: User) -> None:
    """Block DEMO_ADMIN from viewing, mutating, or revoking real/cross-sandbox accounts."""
    if actor.role == UserRole.DEMO_ADMIN.value and (
        actor.sandbox_id is None
        or target.sandbox_id is None
        or target.sandbox_id != actor.sandbox_id
    ):
        raise ForbiddenError(
            code="SANDBOX_ISOLATION_VIOLATION",
            message="Demo administrator actions are restricted to your own sandbox.",
        )


def create_user(
    session: Session,
    *,
    actor: User,
    username: str,
    password: str,
    role: UserRole,
    assigned_facility_id: str | None,
    password_service: PasswordService,
    request_id: str,
) -> UserPublicView:
    """Admin-only user creation guarding duplicates, sandboxes, and unscoped pharmacists."""
    norm_username = normalize_username(username)
    if actor.role == UserRole.DEMO_ADMIN.value and (
        role == UserRole.ADMIN or role in DEMO_ROLES
    ):
        raise ForbiddenError(
            code="SANDBOX_ROLE_FORBIDDEN",
            message="Demo administrator cannot provision production ADMIN or system demo roles.",
        )

    if role in (UserRole.PHARMACIST, UserRole.DEMO_PHARMACIST) and (
        assigned_facility_id is None or not assigned_facility_id.strip()
    ):
        raise WorkflowValidationError(
            code="FACILITY_REQUIRED_FOR_PHARMACIST",
            message="PHARMACIST users must be assigned to a specific facility.",
        )

    try:
        pw_hash = password_service.hash_password(password)
    except PasswordPolicyError as exc:
        raise WorkflowValidationError(code="PASSWORD_POLICY_ERROR", message=str(exc)) from exc

    begin_immediate(session)
    dup = session.scalar(select(User).where(User.username == norm_username))
    if dup is not None:
        session.rollback()
        raise WorkflowConflictError(
            code="DUPLICATE_USERNAME",
            message=f"Username {norm_username!r} already exists.",
        )

    now = utc_now()
    is_demo_actor = actor.role == UserRole.DEMO_ADMIN.value
    new_user = User(
        id=f"USR-{'SBX-' if is_demo_actor else ''}{secrets.token_hex(8).upper()}",
        username=norm_username,
        password_hash=pw_hash,
        role=role.value,
        assigned_facility_id=assigned_facility_id.strip() if assigned_facility_id else None,
        sandbox_id=actor.sandbox_id if is_demo_actor else None,
        expires_at=actor.expires_at if is_demo_actor else None,
        is_active=True,
        created_at=now,
        updated_at=now,
        password_changed_at=now,
        token_version=1,
        version=1,
    )
    session.add(new_user)
    session.flush()
    append_audit_event(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action=AuditAction.USER_CREATED,
        entity_type="User",
        entity_id=new_user.id,
        previous_status=None,
        new_status="ACTIVE_DEMO" if is_demo_actor else "ACTIVE",
        reason=f"User created with role {role.value}.",
        request_id=request_id,
        after_state={
            "username": new_user.username,
            "role": new_user.role,
            "assigned_facility_id": new_user.assigned_facility_id,
            "sandbox_id": new_user.sandbox_id,
        },
    )
    session.commit()
    return UserPublicView.model_validate(new_user)


def list_users(
    session: Session,
    *,
    actor: User | None = None,
    page: int = 1,
    page_size: int = 50,
) -> PaginatedUsersResponse:
    """Return paginated users safely scoped to real users or the demo caller's sandbox."""
    stmt = select(User)
    count_stmt = select(func.count()).select_from(User)
    if actor is not None and actor.role == UserRole.DEMO_ADMIN.value:
        sbx = actor.sandbox_id or "__NO_SANDBOX__"
        stmt = stmt.where(User.sandbox_id == sbx)
        count_stmt = count_stmt.where(User.sandbox_id == sbx)
    elif actor is not None:
        stmt = stmt.where(User.sandbox_id.is_(None))
        count_stmt = count_stmt.where(User.sandbox_id.is_(None))

    total = int(session.scalar(count_stmt) or 0)
    offset = (page - 1) * page_size
    rows = session.scalars(
        stmt.order_by(User.created_at.asc(), User.id.asc()).offset(offset).limit(page_size)
    ).all()
    return PaginatedUsersResponse(
        items=tuple(UserPublicView.model_validate(r) for r in rows),
        total=total,
        page=page,
        page_size=page_size,
    )


def update_user(
    session: Session,
    *,
    actor: User,
    target_user_id: str,
    role: UserRole | None,
    assigned_facility_id: str | None,
    clear_facility_assignment: bool,
    expected_version: int,
    request_id: str,
) -> UserPublicView:
    """Update user role or facility scope with self-escalation and last-admin protections."""
    if actor.id == target_user_id and role is not None and role.value != actor.role:
        raise ForbiddenError(
            code="SELF_ROLE_MODIFICATION_FORBIDDEN",
            message="Users cannot modify their own RBAC role.",
        )

    begin_immediate(session)
    target = session.scalar(select(User).where(User.id == target_user_id))
    if target is None:
        session.rollback()
        raise ResourceNotFoundError(code="USER_NOT_FOUND", message="Target user does not exist.")
    _enforce_user_sandbox_access(actor=actor, target=target)
    if actor.role == UserRole.DEMO_ADMIN.value and role is not None and (
        role == UserRole.ADMIN or is_demo_role(role)
    ):
        session.rollback()
        raise ForbiddenError(
            code="SANDBOX_ROLE_FORBIDDEN",
            message="Demo administrator cannot assign production ADMIN or system demo roles.",
        )
    if target.version != expected_version:
        session.rollback()
        raise WorkflowConflictError(
            code="USER_VERSION_CONFLICT",
            message="User record changed concurrently; refresh and retry.",
        )

    before_role = target.role
    before_fac = target.assigned_facility_id
    new_role = role.value if role is not None else target.role
    if clear_facility_assignment:
        new_fac: str | None = None
    elif assigned_facility_id is not None:
        new_fac = assigned_facility_id.strip() or None
    else:
        new_fac = target.assigned_facility_id

    if new_role == UserRole.PHARMACIST.value and new_fac is None:
        session.rollback()
        raise WorkflowValidationError(
            code="FACILITY_REQUIRED_FOR_PHARMACIST",
            message="PHARMACIST users require an assigned_facility_id.",
        )

    if (
        before_role == UserRole.ADMIN.value
        and new_role != UserRole.ADMIN.value
        and target.is_active
    ):
        active_admins = int(
            session.scalar(
                select(func.count())
                .select_from(User)
                .where(User.role == UserRole.ADMIN.value, User.is_active.is_(True))
            )
            or 0
        )
        if active_admins <= 1:
            session.rollback()
            raise WorkflowConflictError(
                code="LAST_ACTIVE_ADMIN_PROTECTED",
                message="Cannot demote the last active administrator.",
            )

    now = utc_now()
    scope_changed = (new_role != before_role) or (new_fac != before_fac)
    target.role = new_role
    target.assigned_facility_id = new_fac
    target.version += 1
    if scope_changed:
        target.token_version += 1
        session.execute(
            update(UserSession)
            .where(UserSession.user_id == target.id, UserSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
    target.updated_at = now
    session.add(target)

    action = AuditAction.USER_ROLE_CHANGED if new_role != before_role else AuditAction.USER_UPDATED
    append_audit_event(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action=action,
        entity_type="User",
        entity_id=target.id,
        previous_status=before_role,
        new_status=new_role,
        reason="Administrative user update.",
        request_id=request_id,
        before_state={"role": before_role, "assigned_facility_id": before_fac},
        after_state={
            "role": new_role,
            "assigned_facility_id": new_fac,
            "token_version": target.token_version,
        },
    )
    session.commit()
    return UserPublicView.model_validate(target)


def deactivate_user(
    session: Session,
    *,
    actor: User,
    target_user_id: str,
    expected_version: int,
    request_id: str,
) -> UserPublicView:
    """Deactivate a user account atomically, revoking active sessions and guarding last admin."""
    begin_immediate(session)
    target = session.scalar(select(User).where(User.id == target_user_id))
    if target is None:
        session.rollback()
        raise ResourceNotFoundError(code="USER_NOT_FOUND", message="Target user does not exist.")
    _enforce_user_sandbox_access(actor=actor, target=target)
    if target.version != expected_version:
        session.rollback()
        raise WorkflowConflictError(
            code="USER_VERSION_CONFLICT",
            message="User record changed concurrently; refresh and retry.",
        )

    if target.role == UserRole.ADMIN.value and target.is_active:
        active_admins = int(
            session.scalar(
                select(func.count())
                .select_from(User)
                .where(User.role == UserRole.ADMIN.value, User.is_active.is_(True))
            )
            or 0
        )
        if active_admins <= 1:
            session.rollback()
            raise WorkflowConflictError(
                code="LAST_ACTIVE_ADMIN_PROTECTED",
                message="Cannot deactivate the last active administrator.",
            )

    now = utc_now()
    target.is_active = False
    target.token_version += 1
    target.version += 1
    target.updated_at = now
    session.add(target)

    session.execute(
        update(UserSession)
        .where(UserSession.user_id == target.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    append_audit_event(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action=AuditAction.USER_DEACTIVATED,
        entity_type="User",
        entity_id=target.id,
        previous_status="ACTIVE",
        new_status="INACTIVE",
        reason="Administrator deactivated user and revoked active sessions.",
        request_id=request_id,
        before_state={"is_active": True},
        after_state={"is_active": False, "token_version": target.token_version},
    )
    session.commit()
    return UserPublicView.model_validate(target)


def revoke_user_sessions(
    session: Session,
    *,
    actor: User,
    target_user_id: str,
    reason: str,
    request_id: str,
) -> RevokeSessionsResponse:
    """Increment token_version and revoke all active sessions for target user (sandbox-safe)."""
    begin_immediate(session)
    target = session.scalar(select(User).where(User.id == target_user_id))
    if target is None:
        session.rollback()
        raise ResourceNotFoundError(code="USER_NOT_FOUND", message="Target user does not exist.")
    _enforce_user_sandbox_access(actor=actor, target=target)

    now = utc_now()
    target.token_version += 1
    target.version += 1
    target.updated_at = now
    session.add(target)

    res = session.execute(
        update(UserSession)
        .where(UserSession.user_id == target.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    revoked_count = int(getattr(res, "rowcount", 0) or 0)
    append_audit_event(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action=AuditAction.USER_SESSIONS_REVOKED,
        entity_type="User",
        entity_id=target.id,
        previous_status="ACTIVE_SESSIONS",
        new_status="REVOKED",
        reason=reason.strip() or "Administrator forced session revocation.",
        request_id=request_id,
        after_state={
            "sessions_revoked": revoked_count,
            "new_token_version": target.token_version,
            "sandbox_id": target.sandbox_id,
        },
    )
    session.commit()
    return RevokeSessionsResponse(
        user_id=target.id,
        sessions_revoked=revoked_count,
        new_token_version=target.token_version,
    )
