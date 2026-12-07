import json
import secrets

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.orm import Session

from app.core.security.permissions import (
    UserRole,
    enforce_facility_access,
    is_pharmacist_role,
    is_viewer_role,
)
from app.db.base import utc_now
from app.db.migrations.runner import begin_immediate
from app.models.approval_decision import ApprovalDecision
from app.models.user import User
from app.models.workflow import (
    InventoryReservation,
    ProcurementWorkflowStatus,
    TransferWorkflowStatus,
    WorkflowKind,
    WorkflowRecord,
)
from app.schemas.approvals import (
    ApprovalDecisionView,
    ApproveWorkflowRequest,
    RejectWorkflowRequest,
    TransitionWorkflowRequest,
    WorkflowTransitionResult,
)
from app.schemas.audit import AuditAction
from app.schemas.workflow import (
    CreatePharmacistTransferRequest,
    PaginatedWorkflowsResponse,
    WorkflowRecordView,
)
from app.services.audit_service import append_audit_event
from app.services.concurrency_service import (
    reserve_batch_stock,
    update_reservation_status,
    update_workflow_optimistic,
)
from app.services.exceptions import (
    ForbiddenError,
    ResourceNotFoundError,
    WorkflowConflictError,
    WorkflowValidationError,
)
from app.services.idempotency_service import (
    check_idempotency,
    compute_request_fingerprint,
    save_idempotency_record,
)
from app.services.revalidation_service import (
    revalidate_procurement_at_approval,
    revalidate_transfer_at_approval,
)

_ALLOWED_TRANSFER_TRANSITIONS: dict[str, frozenset[str]] = {
    TransferWorkflowStatus.PROPOSED.value: frozenset(
        {
            TransferWorkflowStatus.APPROVED.value,
            TransferWorkflowStatus.REJECTED.value,
            TransferWorkflowStatus.REQUIRES_REVIEW.value,
        }
    ),
    TransferWorkflowStatus.APPROVED.value: frozenset({TransferWorkflowStatus.IN_TRANSIT.value}),
    TransferWorkflowStatus.IN_TRANSIT.value: frozenset({TransferWorkflowStatus.COMPLETED.value}),
    TransferWorkflowStatus.REJECTED.value: frozenset(),
    TransferWorkflowStatus.COMPLETED.value: frozenset(),
    TransferWorkflowStatus.REQUIRES_REVIEW.value: frozenset(),
}

_ALLOWED_PROCUREMENT_TRANSITIONS: dict[str, frozenset[str]] = {
    ProcurementWorkflowStatus.PENDING.value: frozenset(
        {
            ProcurementWorkflowStatus.APPROVED.value,
            ProcurementWorkflowStatus.REJECTED.value,
            ProcurementWorkflowStatus.REQUIRES_REVIEW.value,
        }
    ),
    ProcurementWorkflowStatus.APPROVED.value: frozenset(
        {ProcurementWorkflowStatus.SIMULATED_ORDERED.value}
    ),
    ProcurementWorkflowStatus.SIMULATED_ORDERED.value: frozenset(
        {ProcurementWorkflowStatus.SIMULATED_RECEIVED.value}
    ),
    ProcurementWorkflowStatus.REJECTED.value: frozenset(),
    ProcurementWorkflowStatus.SIMULATED_RECEIVED.value: frozenset(),
    ProcurementWorkflowStatus.REQUIRES_REVIEW.value: frozenset(),
}


def _assert_transition_allowed(
    *,
    kind: WorkflowKind,
    current_status: str,
    target_status: str,
) -> None:
    matrix = (
        _ALLOWED_TRANSFER_TRANSITIONS
        if kind == WorkflowKind.TRANSFER
        else _ALLOWED_PROCUREMENT_TRANSITIONS
    )
    allowed = matrix.get(current_status, frozenset())
    if target_status not in allowed:
        raise WorkflowConflictError(
            code="INVALID_WORKFLOW_TRANSITION",
            message=(
                f"Transition {current_status} -> {target_status} is not permitted for {kind.value}."
            ),
            details={"current_status": current_status, "target_status": target_status},
        )


def list_workflows(
    session: Session,
    *,
    actor: User,
    kind: WorkflowKind,
    page: int = 1,
    page_size: int = 50,
) -> PaginatedWorkflowsResponse:
    """List workflows enforcing server-side facility scoping for pharmacists."""
    stmt = select(WorkflowRecord).where(WorkflowRecord.recommendation_type == kind.value)
    count_stmt = (
        select(func.count())
        .select_from(WorkflowRecord)
        .where(WorkflowRecord.recommendation_type == kind.value)
    )
    role = UserRole(actor.role)
    if is_pharmacist_role(role) or (
        is_viewer_role(role) and actor.assigned_facility_id is not None
    ):
        fac = actor.assigned_facility_id or "__UNASSIGNED__"
        cond: ColumnElement[bool]
        if kind == WorkflowKind.TRANSFER:
            cond = or_(WorkflowRecord.facility_id == fac, WorkflowRecord.to_facility_id == fac)
        else:
            cond = WorkflowRecord.facility_id == fac
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    total = int(session.scalar(count_stmt) or 0)
    offset = (page - 1) * page_size
    rows = session.scalars(
        stmt.order_by(WorkflowRecord.created_at.desc(), WorkflowRecord.workflow_id.asc())
        .offset(offset)
        .limit(page_size)
    ).all()
    return PaginatedWorkflowsResponse(
        items=tuple(WorkflowRecordView.model_validate(r) for r in rows),
        total=total,
        page=page,
        page_size=page_size,
    )


def get_workflow_for_actor(
    session: Session,
    *,
    actor: User,
    workflow_id: str,
    kind: WorkflowKind,
) -> WorkflowRecordView:
    """Retrieve one workflow enforcing facility visibility without leaking inaccessible IDs."""
    wf = session.scalar(
        select(WorkflowRecord).where(
            WorkflowRecord.workflow_id == workflow_id,
            WorkflowRecord.recommendation_type == kind.value,
        )
    )
    if wf is None:
        raise ResourceNotFoundError(code="WORKFLOW_NOT_FOUND", message="Workflow record not found.")

    fac_targets = (
        (wf.facility_id, wf.to_facility_id) if wf.to_facility_id is not None else (wf.facility_id,)
    )
    try:
        enforce_facility_access(
            role=UserRole(actor.role),
            assigned_facility_id=actor.assigned_facility_id,
            target_facility_ids=fac_targets,
        )
    except PermissionError as exc:
        raise ForbiddenError(code="FACILITY_ACCESS_DENIED", message=str(exc)) from exc
    return WorkflowRecordView.model_validate(wf)


def create_pharmacist_transfer_request(
    session: Session,
    *,
    actor: User,
    req: CreatePharmacistTransferRequest,
    request_id: str,
    transit_days: int = 2,
    link_max_units: int = 1000,
    min_shelf_life_days: int = 14,
) -> WorkflowRecordView:
    """Allow scoped pharmacist to propose a transfer (cannot later self-approve)."""
    enforce_facility_access(
        role=UserRole(actor.role),
        assigned_facility_id=actor.assigned_facility_id,
        target_facility_ids=(req.from_facility_id, req.to_facility_id),
    )
    if req.from_facility_id == req.to_facility_id:
        raise WorkflowValidationError(
            code="SELF_TRANSFER_INVALID",
            message="Source and destination facilities must differ.",
        )

    begin_immediate(session)
    now = utc_now()
    wf = WorkflowRecord(
        workflow_id=f"WF-TRF-{secrets.token_hex(8).upper()}",
        source_recommendation_id=req.source_recommendation_id,
        recommendation_type=WorkflowKind.TRANSFER.value,
        source_module="PHARMACIST_REQUEST",
        facility_id=req.from_facility_id,
        to_facility_id=req.to_facility_id,
        medicine_id=req.medicine_id,
        batch_id=req.batch_id,
        original_quantity=req.quantity,
        current_status=TransferWorkflowStatus.PROPOSED.value,
        version=1,
        created_by_user_id=actor.id,
        decided_by_user_id=None,
        created_at=now,
        updated_at=now,
        source_snapshot_fingerprint="PHARMACIST-MANUAL",
        reasoning_trace_ref=req.source_recommendation_id,
        payload_snapshot_json=json.dumps(
            {
                "transit_days": transit_days,
                "link_max_units": link_max_units,
                "min_shelf_life_days": min_shelf_life_days,
            }
        ),
    )
    session.add(wf)
    session.flush()
    append_audit_event(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action=AuditAction.TRANSFER_REQUEST_CREATED,
        entity_type="WorkflowRecord",
        entity_id=wf.workflow_id,
        previous_status=None,
        new_status=TransferWorkflowStatus.PROPOSED.value,
        reason=req.reason,
        request_id=request_id,
        after_state={"quantity": wf.original_quantity, "batch_id": wf.batch_id},
    )
    session.commit()
    return WorkflowRecordView.model_validate(wf)


def _begin_idempotent_write(
    session: Session,
    *,
    user_id: str,
    endpoint: str,
    idempotency_key: str,
    payload: object,
) -> tuple[str, WorkflowTransitionResult | None]:
    """Acquire exclusive write lock first, then safely check or expire idempotency records."""
    fp = compute_request_fingerprint(payload)
    begin_immediate(session)
    try:
        replay = check_idempotency(
            session,
            user_id=user_id,
            endpoint=endpoint,
            idempotency_key=idempotency_key,
            request_fingerprint=fp,
        )
    except WorkflowConflictError:
        session.rollback()
        raise
    if replay is not None:
        session.rollback()
        return fp, WorkflowTransitionResult.model_validate_json(replay.response_body_json)
    return fp, None


def approve_transfer_workflow(
    session: Session,
    *,
    actor: User,
    workflow_id: str,
    req: ApproveWorkflowRequest,
    idempotency_key: str,
    endpoint: str,
    request_id: str,
) -> WorkflowTransitionResult:
    """Revalidate stock, reserve donor inventory, approve transfer, and audit atomically."""
    fp, cached = _begin_idempotent_write(
        session,
        user_id=actor.id,
        endpoint=endpoint,
        idempotency_key=idempotency_key,
        payload=req.model_dump(),
    )
    if cached is not None:
        return cached
    wf = session.scalar(
        select(WorkflowRecord).where(
            WorkflowRecord.workflow_id == workflow_id,
            WorkflowRecord.recommendation_type == WorkflowKind.TRANSFER.value,
        )
    )
    if wf is None:
        session.rollback()
        raise ResourceNotFoundError(
            code="WORKFLOW_NOT_FOUND", message="Transfer workflow not found."
        )

    if wf.created_by_user_id == actor.id:
        session.rollback()
        raise ForbiddenError(
            code="SELF_APPROVAL_FORBIDDEN",
            message="Users cannot approve transfer requests they created themselves.",
        )

    try:
        _assert_transition_allowed(
            kind=WorkflowKind.TRANSFER,
            current_status=wf.current_status,
            target_status=TransferWorkflowStatus.APPROVED.value,
        )
    except WorkflowConflictError:
        session.rollback()
        raise

    if wf.version != req.expected_version:
        append_audit_event(
            session,
            actor_user_id=actor.id,
            actor_role=actor.role,
            action=AuditAction.WORKFLOW_CONFLICT,
            entity_type="WorkflowRecord",
            entity_id=wf.workflow_id,
            previous_status=wf.current_status,
            new_status=wf.current_status,
            reason=f"Version mismatch: expected {req.expected_version}, found {wf.version}.",
            request_id=request_id,
        )
        session.commit()
        raise WorkflowConflictError(
            code="WORKFLOW_CONFLICT",
            message="Workflow version changed concurrently; refresh and retry.",
        )

    reval = revalidate_transfer_at_approval(
        session,
        workflow=wf,
        reviewed_quantity=req.reviewed_quantity,
        source_recommendation_id=req.source_recommendation_id,
    )
    if not reval.passed:
        _ = update_workflow_optimistic(
            session,
            workflow_id=wf.workflow_id,
            expected_version=wf.version,
            new_status=TransferWorkflowStatus.REQUIRES_REVIEW.value,
        )
        append_audit_event(
            session,
            actor_user_id=actor.id,
            actor_role=actor.role,
            action=AuditAction.WORKFLOW_REVALIDATION_FAILED,
            entity_type="WorkflowRecord",
            entity_id=wf.workflow_id,
            previous_status=wf.current_status,
            new_status=TransferWorkflowStatus.REQUIRES_REVIEW.value,
            reason=reval.detail,
            request_id=request_id,
            idempotency_key=idempotency_key,
            after_state={"failure_code": reval.failure_code},
        )
        session.commit()
        raise WorkflowConflictError(
            code=reval.failure_code or "REVALIDATION_FAILED",
            message=reval.detail,
            details={"new_status": TransferWorkflowStatus.REQUIRES_REVIEW.value},
        )

    prev_status = wf.current_status
    updated = update_workflow_optimistic(
        session,
        workflow_id=wf.workflow_id,
        expected_version=req.expected_version,
        new_status=TransferWorkflowStatus.APPROVED.value,
        decided_by_user_id=actor.id,
    )
    assert updated.batch_id is not None
    reservation: InventoryReservation = reserve_batch_stock(
        session,
        workflow_id=updated.workflow_id,
        facility_id=updated.facility_id,
        medicine_id=updated.medicine_id,
        batch_id=updated.batch_id,
        quantity=req.reviewed_quantity,
    )
    decision = ApprovalDecision(
        decision_id=f"DEC-{secrets.token_hex(8).upper()}",
        workflow_id=updated.workflow_id,
        actor_user_id=actor.id,
        actor_role=actor.role,
        decision_type="APPROVE",
        reason=req.note,
        rejection_category=None,
        reviewed_quantity=req.reviewed_quantity,
        decided_at=utc_now(),
        prior_status=prev_status,
        new_status=TransferWorkflowStatus.APPROVED.value,
        source_version=req.expected_version,
        resulting_version=updated.version,
        idempotency_key=idempotency_key,
    )
    session.add(decision)
    session.flush()
    audit_entry = append_audit_event(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action=AuditAction.TRANSFER_APPROVED,
        entity_type="WorkflowRecord",
        entity_id=updated.workflow_id,
        previous_status=prev_status,
        new_status=TransferWorkflowStatus.APPROVED.value,
        reason=req.note,
        request_id=request_id,
        idempotency_key=idempotency_key,
        before_state={"status": prev_status, "version": req.expected_version},
        after_state={
            "status": updated.current_status,
            "version": updated.version,
            "reserved_quantity": req.reviewed_quantity,
        },
    )
    result = WorkflowTransitionResult(
        workflow_id=updated.workflow_id,
        recommendation_type=WorkflowKind.TRANSFER.value,
        previous_status=prev_status,
        new_status=updated.current_status,
        version=updated.version,
        decision=ApprovalDecisionView.model_validate(decision),
        audit_event_id=audit_entry.event_id,
        reservation_id=reservation.reservation_id,
    )
    save_idempotency_record(
        session,
        user_id=actor.id,
        endpoint=endpoint,
        idempotency_key=idempotency_key,
        request_fingerprint=fp,
        status_code=200,
        response_body_json=result.model_dump_json(),
    )
    session.commit()
    return result


def _optimistic_transition_or_rollback(
    session: Session,
    *,
    workflow_id: str,
    expected_version: int,
    new_status: str,
    decided_by_user_id: str | None = None,
) -> WorkflowRecord:
    """Apply optimistic workflow update and roll back active transaction on conflict."""
    try:
        return update_workflow_optimistic(
            session,
            workflow_id=workflow_id,
            expected_version=expected_version,
            new_status=new_status,
            decided_by_user_id=decided_by_user_id,
        )
    except WorkflowConflictError:
        session.rollback()
        raise


def reject_workflow(
    session: Session,
    *,
    actor: User,
    workflow_id: str,
    kind: WorkflowKind,
    req: RejectWorkflowRequest,
    idempotency_key: str,
    endpoint: str,
    request_id: str,
) -> WorkflowTransitionResult:
    """Reject a pending transfer or procurement workflow with mandatory category and reason."""
    fp, cached = _begin_idempotent_write(
        session,
        user_id=actor.id,
        endpoint=endpoint,
        idempotency_key=idempotency_key,
        payload=req.model_dump(),
    )
    if cached is not None:
        return cached
    wf = session.scalar(
        select(WorkflowRecord).where(
            WorkflowRecord.workflow_id == workflow_id,
            WorkflowRecord.recommendation_type == kind.value,
        )
    )
    if wf is None:
        session.rollback()
        raise ResourceNotFoundError(code="WORKFLOW_NOT_FOUND", message="Workflow record not found.")

    target_status = (
        TransferWorkflowStatus.REJECTED.value
        if kind == WorkflowKind.TRANSFER
        else ProcurementWorkflowStatus.REJECTED.value
    )
    try:
        _assert_transition_allowed(
            kind=kind,
            current_status=wf.current_status,
            target_status=target_status,
        )
    except WorkflowConflictError:
        session.rollback()
        raise

    prev_status = wf.current_status
    updated = _optimistic_transition_or_rollback(
        session,
        workflow_id=wf.workflow_id,
        expected_version=req.expected_version,
        new_status=target_status,
        decided_by_user_id=actor.id,
    )
    decision = ApprovalDecision(
        decision_id=f"DEC-{secrets.token_hex(8).upper()}",
        workflow_id=updated.workflow_id,
        actor_user_id=actor.id,
        actor_role=actor.role,
        decision_type="REJECT",
        reason=req.reason,
        rejection_category=req.rejection_category.value,
        reviewed_quantity=updated.original_quantity,
        decided_at=utc_now(),
        prior_status=prev_status,
        new_status=target_status,
        source_version=req.expected_version,
        resulting_version=updated.version,
        idempotency_key=idempotency_key,
    )
    session.add(decision)
    session.flush()
    audit_action = (
        AuditAction.TRANSFER_REJECTED
        if kind == WorkflowKind.TRANSFER
        else AuditAction.PROCUREMENT_REJECTED
    )
    audit_entry = append_audit_event(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action=audit_action,
        entity_type="WorkflowRecord",
        entity_id=updated.workflow_id,
        previous_status=prev_status,
        new_status=target_status,
        reason=f"[{req.rejection_category.value}] {req.reason}",
        request_id=request_id,
        idempotency_key=idempotency_key,
        before_state={"status": prev_status, "version": req.expected_version},
        after_state={"status": target_status, "version": updated.version},
    )
    result = WorkflowTransitionResult(
        workflow_id=updated.workflow_id,
        recommendation_type=kind.value,
        previous_status=prev_status,
        new_status=target_status,
        version=updated.version,
        decision=ApprovalDecisionView.model_validate(decision),
        audit_event_id=audit_entry.event_id,
    )
    save_idempotency_record(
        session,
        user_id=actor.id,
        endpoint=endpoint,
        idempotency_key=idempotency_key,
        request_fingerprint=fp,
        status_code=200,
        response_body_json=result.model_dump_json(),
    )
    session.commit()
    return result


def transition_workflow_stage(
    session: Session,
    *,
    actor: User,
    workflow_id: str,
    kind: WorkflowKind,
    target_status: str,
    audit_action: AuditAction,
    req: TransitionWorkflowRequest,
    idempotency_key: str,
    endpoint: str,
    request_id: str,
    require_receiving_facility_scope: bool = False,
) -> WorkflowTransitionResult:
    """Execute downstream simulated transitions (dispatch/complete/ordered/received)."""
    fp, cached = _begin_idempotent_write(
        session,
        user_id=actor.id,
        endpoint=endpoint,
        idempotency_key=idempotency_key,
        payload=req.model_dump(),
    )
    if cached is not None:
        return cached
    wf = session.scalar(
        select(WorkflowRecord).where(
            WorkflowRecord.workflow_id == workflow_id,
            WorkflowRecord.recommendation_type == kind.value,
        )
    )
    if wf is None:
        session.rollback()
        raise ResourceNotFoundError(code="WORKFLOW_NOT_FOUND", message="Workflow record not found.")

    if require_receiving_facility_scope and wf.to_facility_id is not None:
        try:
            enforce_facility_access(
                role=UserRole(actor.role),
                assigned_facility_id=actor.assigned_facility_id,
                target_facility_ids=(wf.to_facility_id,),
            )
        except PermissionError as exc:
            session.rollback()
            raise ForbiddenError(code="FACILITY_ACCESS_DENIED", message=str(exc)) from exc

    try:
        _assert_transition_allowed(
            kind=kind, current_status=wf.current_status, target_status=target_status
        )
    except WorkflowConflictError:
        session.rollback()
        raise

    prev_status = wf.current_status
    updated = _optimistic_transition_or_rollback(
        session,
        workflow_id=wf.workflow_id,
        expected_version=req.expected_version,
        new_status=target_status,
        decided_by_user_id=actor.id,
    )
    if target_status == TransferWorkflowStatus.COMPLETED.value:
        update_reservation_status(session, workflow_id=updated.workflow_id, new_status="CONSUMED")

    decision = ApprovalDecision(
        decision_id=f"DEC-{secrets.token_hex(8).upper()}",
        workflow_id=updated.workflow_id,
        actor_user_id=actor.id,
        actor_role=actor.role,
        decision_type=target_status,
        reason=req.note,
        rejection_category=None,
        reviewed_quantity=updated.original_quantity,
        decided_at=utc_now(),
        prior_status=prev_status,
        new_status=target_status,
        source_version=req.expected_version,
        resulting_version=updated.version,
        idempotency_key=idempotency_key,
    )
    session.add(decision)
    session.flush()
    audit_entry = append_audit_event(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action=audit_action,
        entity_type="WorkflowRecord",
        entity_id=updated.workflow_id,
        previous_status=prev_status,
        new_status=target_status,
        reason=req.note,
        request_id=request_id,
        idempotency_key=idempotency_key,
        before_state={"status": prev_status, "version": req.expected_version},
        after_state={"status": target_status, "version": updated.version},
    )
    result = WorkflowTransitionResult(
        workflow_id=updated.workflow_id,
        recommendation_type=kind.value,
        previous_status=prev_status,
        new_status=target_status,
        version=updated.version,
        decision=ApprovalDecisionView.model_validate(decision),
        audit_event_id=audit_entry.event_id,
    )
    save_idempotency_record(
        session,
        user_id=actor.id,
        endpoint=endpoint,
        idempotency_key=idempotency_key,
        request_fingerprint=fp,
        status_code=200,
        response_body_json=result.model_dump_json(),
    )
    session.commit()
    return result


def approve_procurement_workflow(
    session: Session,
    *,
    actor: User,
    workflow_id: str,
    req: ApproveWorkflowRequest,
    idempotency_key: str,
    endpoint: str,
    request_id: str,
) -> WorkflowTransitionResult:
    """Revalidate Module 04 committed procurement against live state and approve atomically."""
    fp, cached = _begin_idempotent_write(
        session,
        user_id=actor.id,
        endpoint=endpoint,
        idempotency_key=idempotency_key,
        payload=req.model_dump(),
    )
    if cached is not None:
        return cached
    wf = session.scalar(
        select(WorkflowRecord).where(
            WorkflowRecord.workflow_id == workflow_id,
            WorkflowRecord.recommendation_type == WorkflowKind.PROCUREMENT.value,
        )
    )
    if wf is None:
        session.rollback()
        raise ResourceNotFoundError(
            code="WORKFLOW_NOT_FOUND", message="Procurement workflow not found."
        )

    try:
        _assert_transition_allowed(
            kind=WorkflowKind.PROCUREMENT,
            current_status=wf.current_status,
            target_status=ProcurementWorkflowStatus.APPROVED.value,
        )
    except WorkflowConflictError:
        session.rollback()
        raise

    if wf.version != req.expected_version:
        append_audit_event(
            session,
            actor_user_id=actor.id,
            actor_role=actor.role,
            action=AuditAction.WORKFLOW_CONFLICT,
            entity_type="WorkflowRecord",
            entity_id=wf.workflow_id,
            previous_status=wf.current_status,
            new_status=wf.current_status,
            reason=f"Version mismatch: expected {req.expected_version}, found {wf.version}.",
            request_id=request_id,
        )
        session.commit()
        raise WorkflowConflictError(
            code="WORKFLOW_CONFLICT",
            message="Procurement workflow changed concurrently; refresh and retry.",
        )

    reval = revalidate_procurement_at_approval(
        session,
        workflow=wf,
        reviewed_quantity=req.reviewed_quantity,
        source_recommendation_id=req.source_recommendation_id,
    )
    if not reval.passed:
        _ = update_workflow_optimistic(
            session,
            workflow_id=wf.workflow_id,
            expected_version=wf.version,
            new_status=ProcurementWorkflowStatus.REQUIRES_REVIEW.value,
        )
        append_audit_event(
            session,
            actor_user_id=actor.id,
            actor_role=actor.role,
            action=AuditAction.WORKFLOW_REVALIDATION_FAILED,
            entity_type="WorkflowRecord",
            entity_id=wf.workflow_id,
            previous_status=wf.current_status,
            new_status=ProcurementWorkflowStatus.REQUIRES_REVIEW.value,
            reason=reval.detail,
            request_id=request_id,
            idempotency_key=idempotency_key,
            after_state={"failure_code": reval.failure_code},
        )
        session.commit()
        raise WorkflowConflictError(
            code=reval.failure_code or "REVALIDATION_FAILED",
            message=reval.detail,
            details={"new_status": ProcurementWorkflowStatus.REQUIRES_REVIEW.value},
        )

    prev_status = wf.current_status
    updated = update_workflow_optimistic(
        session,
        workflow_id=wf.workflow_id,
        expected_version=req.expected_version,
        new_status=ProcurementWorkflowStatus.APPROVED.value,
        decided_by_user_id=actor.id,
    )
    decision = ApprovalDecision(
        decision_id=f"DEC-{secrets.token_hex(8).upper()}",
        workflow_id=updated.workflow_id,
        actor_user_id=actor.id,
        actor_role=actor.role,
        decision_type="APPROVE",
        reason=req.note,
        rejection_category=None,
        reviewed_quantity=req.reviewed_quantity,
        decided_at=utc_now(),
        prior_status=prev_status,
        new_status=ProcurementWorkflowStatus.APPROVED.value,
        source_version=req.expected_version,
        resulting_version=updated.version,
        idempotency_key=idempotency_key,
    )
    session.add(decision)
    session.flush()
    audit_entry = append_audit_event(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action=AuditAction.PROCUREMENT_APPROVED,
        entity_type="WorkflowRecord",
        entity_id=updated.workflow_id,
        previous_status=prev_status,
        new_status=ProcurementWorkflowStatus.APPROVED.value,
        reason=req.note,
        request_id=request_id,
        idempotency_key=idempotency_key,
        before_state={"status": prev_status, "version": req.expected_version},
        after_state={
            "status": updated.current_status,
            "version": updated.version,
            "committed_order_quantity": req.reviewed_quantity,
        },
    )
    result = WorkflowTransitionResult(
        workflow_id=updated.workflow_id,
        recommendation_type=WorkflowKind.PROCUREMENT.value,
        previous_status=prev_status,
        new_status=updated.current_status,
        version=updated.version,
        decision=ApprovalDecisionView.model_validate(decision),
        audit_event_id=audit_entry.event_id,
    )
    save_idempotency_record(
        session,
        user_id=actor.id,
        endpoint=endpoint,
        idempotency_key=idempotency_key,
        request_fingerprint=fp,
        status_code=200,
        response_body_json=result.model_dump_json(),
    )
    session.commit()
    return result
