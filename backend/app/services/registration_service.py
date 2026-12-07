import datetime
import hashlib
import secrets

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.security.passwords import PasswordPolicyError, PasswordService
from app.core.security.permissions import UserRole
from app.db.base import ensure_utc, utc_now
from app.db.migrations.runner import begin_immediate
from app.models.idempotency import IdempotencyRecord
from app.models.registration import RegistrationStatus, UserRegistrationRequest
from app.models.user import User
from app.schemas.audit import AuditAction
from app.schemas.registrations import (
    ApproveRegistrationRequest,
    CreateRegistrationRequest,
    PaginatedRegistrationsResponse,
    RegistrationPublicView,
    RegistrationSubmissionReceipt,
    RejectRegistrationRequest,
    RequestMoreInfoRequest,
)
from app.services.audit_service import append_audit_event
from app.services.auth_service import normalize_username
from app.services.exceptions import (
    ForbiddenError,
    ResourceNotFoundError,
    WorkflowConflictError,
    WorkflowValidationError,
)


def _sha256_hex(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _enforce_registration_sandbox(*, actor: User, reg: UserRegistrationRequest) -> None:
    """Prevent DEMO_ADMIN from viewing or acting on real requests or foreign sandboxes."""
    if actor.role == UserRole.DEMO_ADMIN.value:
        if actor.sandbox_id is None or reg.sandbox_id != actor.sandbox_id:
            raise ForbiddenError(
                code="SANDBOX_ISOLATION_VIOLATION",
                message="Demo administrators can review only requests within their own sandbox.",
            )
    else:
        if reg.sandbox_id is not None:
            raise ForbiddenError(
                code="SANDBOX_ISOLATION_VIOLATION",
                message="Isolated sandbox requests cannot be merged into production onboarding.",
            )


def submit_registration_request(
    session: Session,
    *,
    payload: CreateRegistrationRequest,
    password_service: PasswordService,
    request_id: str,
) -> RegistrationSubmissionReceipt:
    """Persist public access request without activating any user account or permissions."""
    norm_email = normalize_username(payload.work_email)
    norm_username = norm_email

    if payload.requested_role == UserRole.PHARMACIST and (
        payload.requested_facility_id is None or not payload.requested_facility_id.strip()
    ):
        raise WorkflowValidationError(
            code="FACILITY_REQUIRED_FOR_PHARMACIST",
            message="Pharmacist requests must specify a healthcare facility identifier.",
        )

    try:
        pw_hash = password_service.hash_password(payload.password)
    except PasswordPolicyError as exc:
        raise WorkflowValidationError(code="PASSWORD_POLICY_ERROR", message=str(exc)) from exc

    begin_immediate(session)
    existing_user = session.scalar(select(User).where(User.username == norm_username))
    if existing_user is not None:
        session.rollback()
        raise WorkflowConflictError(
            code="ACCOUNT_ALREADY_EXISTS",
            message=(
                "An active account with this work email already exists. "
                "Sign in or request recovery."
            ),
        )

    active_req = session.scalar(
        select(UserRegistrationRequest).where(
            UserRegistrationRequest.work_email == norm_email,
            UserRegistrationRequest.status.in_(
                (
                    RegistrationStatus.DRAFT.value,
                    RegistrationStatus.EMAIL_VERIFICATION_PENDING.value,
                    RegistrationStatus.PENDING_ADMIN_APPROVAL.value,
                )
            ),
            UserRegistrationRequest.sandbox_id.is_(None),
        )
    )
    if active_req is not None:
        session.rollback()
        raise WorkflowConflictError(
            code="PENDING_REQUEST_EXISTS",
            message="An open registration request already exists for this email address.",
        )

    now = utc_now()
    lookup_secret = secrets.token_urlsafe(18)
    verification_code: str | None = None
    initial_status = RegistrationStatus.PENDING_ADMIN_APPROVAL
    if payload.submit_as_draft:
        initial_status = RegistrationStatus.DRAFT
    elif payload.require_email_verification:
        initial_status = RegistrationStatus.EMAIL_VERIFICATION_PENDING
        verification_code = f"VERIFY-{secrets.token_hex(4).upper()}"

    reg = UserRegistrationRequest(
        id=f"REG-{secrets.token_hex(6).upper()}",
        full_name=payload.full_name.strip(),
        work_email=norm_email,
        requested_username=norm_username,
        password_hash=pw_hash,
        job_title=payload.job_title.strip(),
        organization=payload.organization.strip(),
        requested_role=payload.requested_role.value,
        requested_facility_id=(
            payload.requested_facility_id.strip() if payload.requested_facility_id else None
        ),
        explanation=payload.explanation.strip() if payload.explanation else None,
        status=initial_status.value,
        email_verified=False,
        email_delivery_mode="IN_APP_QUEUE",
        verification_token_hash=_sha256_hex(verification_code) if verification_code else None,
        lookup_secret_hash=_sha256_hex(lookup_secret),
        sandbox_id=None,
        expires_at=now + datetime.timedelta(days=14),
        created_at=now,
        updated_at=now,
        version=1,
    )
    session.add(reg)
    session.flush()

    append_audit_event(
        session,
        actor_user_id=None,
        actor_role="PUBLIC_APPLICANT",
        action=AuditAction.REGISTRATION_SUBMITTED,
        entity_type="UserRegistrationRequest",
        entity_id=reg.id,
        previous_status=None,
        new_status=reg.status,
        reason="Public onboarding access request submitted for administrator review.",
        request_id=request_id,
        after_state={
            "request_id": reg.id,
            "requested_role": reg.requested_role,
            "requested_facility_id": reg.requested_facility_id,
            "status": reg.status,
        },
    )
    session.commit()
    return RegistrationSubmissionReceipt(
        registration=RegistrationPublicView.model_validate(reg),
        lookup_secret=lookup_secret,
        verification_code=verification_code,
        notice=(
            "Request recorded in the Administrator approval queue "
            "(email delivery unconfigured; no automatic role has been granted)."
        ),
    )


def handle_applicant_status_or_action(
    session: Session,
    *,
    registration_id: str,
    lookup_secret: str,
    action: str,
    verification_code: str | None = None,
    followup_note: str | None = None,
    request_id: str,
) -> RegistrationPublicView:
    """Allow applicant with lookup_secret to inspect status, verify email, reply, or cancel."""
    begin_immediate(session)
    reg = session.get(UserRegistrationRequest, registration_id)
    if reg is None or not secrets.compare_digest(
        reg.lookup_secret_hash, _sha256_hex(lookup_secret)
    ):
        session.rollback()
        raise ForbiddenError(
            code="REGISTRATION_ACCESS_DENIED",
            message="Registration request ID or lookup key could not be verified.",
        )

    now = utc_now()
    if (
        reg.expires_at is not None
        and ensure_utc(reg.expires_at) <= now
        and reg.status
        in (
            RegistrationStatus.DRAFT.value,
            RegistrationStatus.EMAIL_VERIFICATION_PENDING.value,
            RegistrationStatus.PENDING_ADMIN_APPROVAL.value,
        )
    ):
        reg.status = RegistrationStatus.EXPIRED.value
        reg.updated_at = now
        reg.version += 1
        session.commit()
        return RegistrationPublicView.model_validate(reg)

    if action == "STATUS":
        session.commit()
        return RegistrationPublicView.model_validate(reg)

    if action == "VERIFY_EMAIL":
        if reg.status != RegistrationStatus.EMAIL_VERIFICATION_PENDING.value:
            session.rollback()
            raise WorkflowConflictError(
                code="INVALID_STATE_TRANSITION",
                message="Email verification is not currently pending on this request.",
            )
        if not verification_code or not reg.verification_token_hash or not secrets.compare_digest(
            reg.verification_token_hash, _sha256_hex(verification_code.strip())
        ):
            session.rollback()
            raise ForbiddenError(
                code="INVALID_VERIFICATION_CODE",
                message="Verification code does not match.",
            )
        prev = reg.status
        reg.email_verified = True
        reg.status = RegistrationStatus.PENDING_ADMIN_APPROVAL.value
        reg.updated_at = now
        reg.version += 1
        append_audit_event(
            session,
            actor_user_id=None,
            actor_role="PUBLIC_APPLICANT",
            action=AuditAction.REGISTRATION_EMAIL_VERIFIED,
            entity_type="UserRegistrationRequest",
            entity_id=reg.id,
            previous_status=prev,
            new_status=reg.status,
            reason="Applicant completed verification challenge; awaiting Administrator decision.",
            request_id=request_id,
        )
        session.commit()
        return RegistrationPublicView.model_validate(reg)

    if action == "SUBMIT":
        if reg.status != RegistrationStatus.DRAFT.value:
            session.rollback()
            raise WorkflowConflictError(
                code="INVALID_STATE_TRANSITION",
                message="Only DRAFT requests can be submitted.",
            )
        prev = reg.status
        reg.status = RegistrationStatus.PENDING_ADMIN_APPROVAL.value
        reg.updated_at = now
        reg.version += 1
        append_audit_event(
            session,
            actor_user_id=None,
            actor_role="PUBLIC_APPLICANT",
            action=AuditAction.REGISTRATION_SUBMITTED,
            entity_type="UserRegistrationRequest",
            entity_id=reg.id,
            previous_status=prev,
            new_status=reg.status,
            reason="Draft registration submitted into administrator queue.",
            request_id=request_id,
        )
        session.commit()
        return RegistrationPublicView.model_validate(reg)

    if action == "RESPOND_INFO":
        if reg.status != RegistrationStatus.PENDING_ADMIN_APPROVAL.value:
            session.rollback()
            raise WorkflowConflictError(
                code="INVALID_STATE_TRANSITION",
                message="Additional information can only be attached while pending review.",
            )
        if not followup_note or len(followup_note.strip()) < 3:
            session.rollback()
            raise WorkflowValidationError(
                code="FOLLOWUP_NOTE_REQUIRED",
                message="Provide a response message of at least 3 characters.",
            )
        reg.applicant_followup_note = followup_note.strip()
        reg.updated_at = now
        reg.version += 1
        session.commit()
        return RegistrationPublicView.model_validate(reg)

    if action == "CANCEL":
        if reg.status in (
            RegistrationStatus.APPROVED.value,
            RegistrationStatus.REJECTED.value,
            RegistrationStatus.EXPIRED.value,
            RegistrationStatus.CANCELLED.value,
        ):
            session.rollback()
            raise WorkflowConflictError(
                code="INVALID_STATE_TRANSITION",
                message=f"Cannot cancel request in terminal state {reg.status}.",
            )
        prev = reg.status
        reg.status = RegistrationStatus.CANCELLED.value
        reg.updated_at = now
        reg.version += 1
        append_audit_event(
            session,
            actor_user_id=None,
            actor_role="PUBLIC_APPLICANT",
            action=AuditAction.REGISTRATION_CANCELLED,
            entity_type="UserRegistrationRequest",
            entity_id=reg.id,
            previous_status=prev,
            new_status=reg.status,
            reason="Applicant withdrew pending access request.",
            request_id=request_id,
        )
        session.commit()
        return RegistrationPublicView.model_validate(reg)

    session.rollback()
    raise WorkflowValidationError(code="UNKNOWN_ACTION", message="Unsupported action.")


def list_registration_requests(
    session: Session,
    *,
    actor: User,
    status_filter: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> PaginatedRegistrationsResponse:
    """List registration requests filtered cleanly by environment/sandbox isolation."""
    stmt = select(UserRegistrationRequest)
    count_stmt = select(func.count()).select_from(UserRegistrationRequest)

    if actor.role == UserRole.DEMO_ADMIN.value:
        sbx = actor.sandbox_id or "__NO_SANDBOX__"
        stmt = stmt.where(UserRegistrationRequest.sandbox_id == sbx)
        count_stmt = count_stmt.where(UserRegistrationRequest.sandbox_id == sbx)
    else:
        stmt = stmt.where(UserRegistrationRequest.sandbox_id.is_(None))
        count_stmt = count_stmt.where(UserRegistrationRequest.sandbox_id.is_(None))

    if status_filter:
        stmt = stmt.where(UserRegistrationRequest.status == status_filter)
        count_stmt = count_stmt.where(UserRegistrationRequest.status == status_filter)

    total = int(session.scalar(count_stmt) or 0)
    offset = (page - 1) * page_size
    rows = session.scalars(
        stmt.order_by(
            UserRegistrationRequest.created_at.desc(),
            UserRegistrationRequest.id.asc(),
        )
        .offset(offset)
        .limit(page_size)
    ).all()
    return PaginatedRegistrationsResponse(
        items=tuple(RegistrationPublicView.model_validate(r) for r in rows),
        total=total,
        page=page,
        page_size=page_size,
    )


def _check_idempotency(
    session: Session,
    *,
    user_id: str,
    idempotency_key: str,
    endpoint: str,
    payload_hash: str,
) -> RegistrationPublicView | None:
    existing = session.scalar(
        select(IdempotencyRecord).where(
            IdempotencyRecord.user_id == user_id,
            IdempotencyRecord.idempotency_key == idempotency_key,
            IdempotencyRecord.endpoint == endpoint,
        )
    )
    if existing is None:
        return None
    if existing.request_fingerprint != payload_hash:
        raise WorkflowConflictError(
            code="IDEMPOTENCY_KEY_REUSED",
            message="Idempotency-Key reused with different approval payload.",
        )
    return RegistrationPublicView.model_validate_json(existing.response_body_json)


def approve_registration_request(
    session: Session,
    *,
    actor: User,
    registration_id: str,
    payload: ApproveRegistrationRequest,
    idempotency_key: str,
    request_id: str,
) -> RegistrationPublicView:
    """Atomically approve access request and provision activated User with confirmed role."""
    if not payload.confirm_authorized:
        raise WorkflowValidationError(
            code="CONFIRMATION_REQUIRED",
            message="Administrator must explicitly confirm authorization before activation.",
        )

    if payload.assigned_role == UserRole.PHARMACIST and (
        payload.assigned_facility_id is None or not payload.assigned_facility_id.strip()
    ):
        raise WorkflowValidationError(
            code="FACILITY_REQUIRED_FOR_PHARMACIST",
            message="Approving PHARMACIST access requires an explicit assigned_facility_id.",
        )

    if actor.role == UserRole.DEMO_ADMIN.value and payload.assigned_role == UserRole.ADMIN:
        raise ForbiddenError(
            code="SANDBOX_ROLE_FORBIDDEN",
            message="Demo administrator cannot grant production ADMIN role.",
        )

    endpoint = f"POST:/registrations/{registration_id}/approve"
    payload_hash = _sha256_hex(payload.model_dump_json())

    begin_immediate(session)
    replayed = _check_idempotency(
        session,
        user_id=actor.id,
        idempotency_key=idempotency_key,
        endpoint=endpoint,
        payload_hash=payload_hash,
    )
    if replayed is not None:
        session.commit()
        return replayed

    reg = session.get(UserRegistrationRequest, registration_id)
    if reg is None:
        session.rollback()
        raise ResourceNotFoundError(
            code="REGISTRATION_NOT_FOUND", message="Registration request does not exist."
        )
    _enforce_registration_sandbox(actor=actor, reg=reg)

    if actor.username.lower() == reg.requested_username.lower():
        session.rollback()
        raise ForbiddenError(
            code="SELF_APPROVAL_FORBIDDEN",
            message="Applicants cannot approve their own registration request.",
        )

    if reg.version != payload.expected_version:
        session.rollback()
        raise WorkflowConflictError(
            code="REGISTRATION_VERSION_CONFLICT",
            message="Registration request changed concurrently; refresh queue and retry.",
        )

    if reg.status != RegistrationStatus.PENDING_ADMIN_APPROVAL.value:
        session.rollback()
        raise WorkflowConflictError(
            code="INVALID_STATE_TRANSITION",
            message=f"Only PENDING_ADMIN_APPROVAL requests can be approved (found {reg.status}).",
        )

    dup_user = session.scalar(
        select(User).where(
            or_(User.username == reg.requested_username, User.id == reg.created_user_id)
        )
    )
    if dup_user is not None:
        session.rollback()
        raise WorkflowConflictError(
            code="DUPLICATE_USERNAME",
            message="An account already exists for this applicant identity.",
        )

    now = utc_now()
    is_sbx = reg.sandbox_id is not None
    fac_scope = payload.assigned_facility_id.strip() if payload.assigned_facility_id else None
    new_user = User(
        id=f"USR-{'SBX-' if is_sbx else ''}{secrets.token_hex(6).upper()}",
        username=reg.requested_username,
        password_hash=reg.password_hash,
        role=payload.assigned_role.value,
        assigned_facility_id=fac_scope,
        display_name=reg.full_name,
        job_title=reg.job_title,
        sandbox_id=reg.sandbox_id,
        expires_at=actor.expires_at if is_sbx else None,
        is_active=True,
        created_at=now,
        updated_at=now,
        password_changed_at=now,
        token_version=1,
        version=1,
    )
    session.add(new_user)
    session.flush()

    prev_status = reg.status
    reg.status = RegistrationStatus.APPROVED.value
    reg.approved_role = payload.assigned_role.value
    reg.approved_facility_id = fac_scope
    reg.decision_reason = payload.reason.strip()
    reg.decided_by_user_id = actor.id
    reg.decided_at = now
    reg.created_user_id = new_user.id
    reg.updated_at = now
    reg.version += 1

    append_audit_event(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action=AuditAction.REGISTRATION_APPROVED,
        entity_type="UserRegistrationRequest",
        entity_id=reg.id,
        previous_status=prev_status,
        new_status=reg.status,
        reason=reg.decision_reason,
        request_id=request_id,
        idempotency_key=idempotency_key,
        before_state={"requested_role": reg.requested_role, "sandbox_id": reg.sandbox_id},
        after_state={
            "approved_role": reg.approved_role,
            "approved_facility_id": fac_scope,
            "created_user_id": new_user.id,
            "sandbox_id": reg.sandbox_id,
        },
    )
    append_audit_event(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action=AuditAction.USER_CREATED,
        entity_type="User",
        entity_id=new_user.id,
        previous_status=None,
        new_status="ACTIVE_DEMO" if is_sbx else "ACTIVE",
        reason=f"Activated via Admin approval of {reg.id}.",
        request_id=request_id,
        after_state={
            "role": new_user.role,
            "assigned_facility_id": fac_scope,
            "sandbox_id": reg.sandbox_id,
        },
    )

    view = RegistrationPublicView.model_validate(reg)
    session.add(
        IdempotencyRecord(
            id=f"IDEM-{secrets.token_hex(6).upper()}",
            idempotency_key=idempotency_key,
            user_id=actor.id,
            endpoint=endpoint,
            request_fingerprint=payload_hash,
            response_status_code=200,
            response_body_json=view.model_dump_json(),
            created_at=now,
            expires_at=now + datetime.timedelta(hours=24),
        )
    )
    session.commit()
    return view


def reject_registration_request(
    session: Session,
    *,
    actor: User,
    registration_id: str,
    payload: RejectRegistrationRequest,
    idempotency_key: str,
    request_id: str,
) -> RegistrationPublicView:
    """Atomically reject pending access request without creating or activating any account."""
    endpoint = f"POST:/registrations/{registration_id}/reject"
    payload_hash = _sha256_hex(payload.model_dump_json())

    begin_immediate(session)
    replayed = _check_idempotency(
        session,
        user_id=actor.id,
        idempotency_key=idempotency_key,
        endpoint=endpoint,
        payload_hash=payload_hash,
    )
    if replayed is not None:
        session.commit()
        return replayed

    reg = session.get(UserRegistrationRequest, registration_id)
    if reg is None:
        session.rollback()
        raise ResourceNotFoundError(
            code="REGISTRATION_NOT_FOUND", message="Registration request does not exist."
        )
    _enforce_registration_sandbox(actor=actor, reg=reg)

    if reg.version != payload.expected_version:
        session.rollback()
        raise WorkflowConflictError(
            code="REGISTRATION_VERSION_CONFLICT",
            message="Registration request changed concurrently; refresh queue and retry.",
        )

    if reg.status != RegistrationStatus.PENDING_ADMIN_APPROVAL.value:
        session.rollback()
        raise WorkflowConflictError(
            code="INVALID_STATE_TRANSITION",
            message=f"Only PENDING_ADMIN_APPROVAL requests can be rejected (found {reg.status}).",
        )

    now = utc_now()
    prev_status = reg.status
    reg.status = RegistrationStatus.REJECTED.value
    reg.decision_reason = payload.reason.strip()
    reg.decided_by_user_id = actor.id
    reg.decided_at = now
    reg.updated_at = now
    reg.version += 1

    append_audit_event(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action=AuditAction.REGISTRATION_REJECTED,
        entity_type="UserRegistrationRequest",
        entity_id=reg.id,
        previous_status=prev_status,
        new_status=reg.status,
        reason=reg.decision_reason,
        request_id=request_id,
        idempotency_key=idempotency_key,
        after_state={"requested_role": reg.requested_role, "sandbox_id": reg.sandbox_id},
    )
    view = RegistrationPublicView.model_validate(reg)
    session.add(
        IdempotencyRecord(
            id=f"IDEM-{secrets.token_hex(6).upper()}",
            idempotency_key=idempotency_key,
            user_id=actor.id,
            endpoint=endpoint,
            request_fingerprint=payload_hash,
            response_status_code=200,
            response_body_json=view.model_dump_json(),
            created_at=now,
            expires_at=now + datetime.timedelta(hours=24),
        )
    )
    session.commit()
    return view


def request_more_info_for_registration(
    session: Session,
    *,
    actor: User,
    registration_id: str,
    payload: RequestMoreInfoRequest,
    request_id: str,
) -> RegistrationPublicView:
    """Keep request PENDING_ADMIN_APPROVAL while recording administrator clarification prompt."""
    begin_immediate(session)
    reg = session.get(UserRegistrationRequest, registration_id)
    if reg is None:
        session.rollback()
        raise ResourceNotFoundError(
            code="REGISTRATION_NOT_FOUND", message="Registration request does not exist."
        )
    _enforce_registration_sandbox(actor=actor, reg=reg)

    if reg.version != payload.expected_version:
        session.rollback()
        raise WorkflowConflictError(
            code="REGISTRATION_VERSION_CONFLICT",
            message="Registration request changed concurrently; refresh queue and retry.",
        )

    if reg.status != RegistrationStatus.PENDING_ADMIN_APPROVAL.value:
        session.rollback()
        raise WorkflowConflictError(
            code="INVALID_STATE_TRANSITION",
            message="Clarification can only be requested while status is PENDING_ADMIN_APPROVAL.",
        )

    now = utc_now()
    reg.more_info_prompt = payload.prompt.strip()
    reg.updated_at = now
    reg.version += 1

    append_audit_event(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action=AuditAction.REGISTRATION_INFO_REQUESTED,
        entity_type="UserRegistrationRequest",
        entity_id=reg.id,
        previous_status=reg.status,
        new_status=reg.status,
        reason=reg.more_info_prompt,
        request_id=request_id,
    )
    session.commit()
    return RegistrationPublicView.model_validate(reg)
