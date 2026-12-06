from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.api.deps import (
    AppContainer,
    AuthContext,
    enforce_write_rate_limit,
    get_container,
    get_db,
    get_request_id,
    require_idempotency_key,
    require_permission,
)
from app.core.security.permissions import Permission
from app.models.workflow import ProcurementWorkflowStatus, WorkflowKind
from app.schemas.approvals import (
    ApproveWorkflowRequest,
    RejectWorkflowRequest,
    TransitionWorkflowRequest,
    WorkflowTransitionResult,
)
from app.schemas.audit import AuditAction
from app.schemas.common import ApiSuccessResponse
from app.schemas.platform import ProcurementOverviewResponse
from app.schemas.workflow import PaginatedWorkflowsResponse, WorkflowRecordView
from app.services.approval_service import (
    approve_procurement_workflow,
    get_workflow_for_actor,
    list_workflows,
    reject_workflow,
    transition_workflow_stage,
)
from app.services.platform_service import (
    get_procurement_overview,
    queue_procurement_suggestion_workflow,
)

router = APIRouter(prefix="/procurement/workflows", tags=["procurement"])
suggestions_router = APIRouter(prefix="/procurement", tags=["procurement"])


@suggestions_router.get(
    "/suggestions", response_model=ApiSuccessResponse[ProcurementOverviewResponse]
)
def read_procurement_suggestions(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.PROCUREMENT_READ))],
    db: Annotated[Session, Depends(get_db)],
    facility_id: Annotated[str | None, Query(max_length=64)] = None,
    medicine_id: Annotated[str | None, Query(max_length=64)] = None,
) -> ApiSuccessResponse[ProcurementOverviewResponse]:
    """Return Module 04 Scenario A/B/C procurement analysis scoped by caller role/facility."""
    data = get_procurement_overview(
        db, actor=auth.user, facility_id=facility_id, medicine_id=medicine_id
    )
    return ApiSuccessResponse(data=data, request_id=get_request_id(request))


@suggestions_router.post(
    "/suggestions/{suggestion_id}/workflows",
    response_model=ApiSuccessResponse[WorkflowRecordView],
)
def post_queue_procurement_suggestion(
    suggestion_id: str,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.PROCUREMENT_APPROVE))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[WorkflowRecordView]:
    """Queue a Module 04 Scenario B procurement suggestion for explicit human review."""
    enforce_write_rate_limit(bucket="procurement.queue", auth=auth, container=container)
    wf = queue_procurement_suggestion_workflow(db, actor=auth.user, suggestion_id=suggestion_id)
    return ApiSuccessResponse(data=wf, request_id=get_request_id(request))


@router.get("", response_model=ApiSuccessResponse[PaginatedWorkflowsResponse])
def get_procurement_workflows(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.PROCUREMENT_READ))],
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ApiSuccessResponse[PaginatedWorkflowsResponse]:
    """List procurement approval workflows scoped by role and facility."""
    return ApiSuccessResponse(
        data=list_workflows(
            db,
            actor=auth.user,
            kind=WorkflowKind.PROCUREMENT,
            page=page,
            page_size=page_size,
        ),
        request_id=get_request_id(request),
    )


@router.get("/{workflow_id}", response_model=ApiSuccessResponse[WorkflowRecordView])
def get_procurement_workflow(
    workflow_id: str,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.PROCUREMENT_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> ApiSuccessResponse[WorkflowRecordView]:
    """Retrieve a single procurement workflow enforcing facility access boundaries."""
    wf = get_workflow_for_actor(
        db, actor=auth.user, workflow_id=workflow_id, kind=WorkflowKind.PROCUREMENT
    )
    return ApiSuccessResponse(data=wf, request_id=get_request_id(request))


@router.post("/{workflow_id}/approve", response_model=ApiSuccessResponse[WorkflowTransitionResult])
def approve_procurement(
    workflow_id: str,
    payload: ApproveWorkflowRequest,
    request: Request,
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    auth: Annotated[AuthContext, Depends(require_permission(Permission.PROCUREMENT_APPROVE))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[WorkflowTransitionResult]:
    """Approve authoritative Scenario B procurement after live Module 04 revalidation."""
    enforce_write_rate_limit(bucket="procurement.approve", auth=auth, container=container)
    res = approve_procurement_workflow(
        db,
        actor=auth.user,
        workflow_id=workflow_id,
        req=payload,
        idempotency_key=idempotency_key,
        endpoint=f"POST:/procurement/workflows/{workflow_id}/approve",
        request_id=get_request_id(request),
    )
    return ApiSuccessResponse(data=res, request_id=get_request_id(request))


@router.post("/{workflow_id}/reject", response_model=ApiSuccessResponse[WorkflowTransitionResult])
def reject_procurement(
    workflow_id: str,
    payload: RejectWorkflowRequest,
    request: Request,
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    auth: Annotated[AuthContext, Depends(require_permission(Permission.PROCUREMENT_REJECT))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[WorkflowTransitionResult]:
    """Reject a pending procurement recommendation with mandatory category and reason."""
    enforce_write_rate_limit(bucket="procurement.reject", auth=auth, container=container)
    res = reject_workflow(
        db,
        actor=auth.user,
        workflow_id=workflow_id,
        kind=WorkflowKind.PROCUREMENT,
        req=payload,
        idempotency_key=idempotency_key,
        endpoint=f"POST:/procurement/workflows/{workflow_id}/reject",
        request_id=get_request_id(request),
    )
    return ApiSuccessResponse(data=res, request_id=get_request_id(request))


@router.post(
    "/{workflow_id}/mark-ordered", response_model=ApiSuccessResponse[WorkflowTransitionResult]
)
def mark_procurement_ordered(
    workflow_id: str,
    payload: TransitionWorkflowRequest,
    request: Request,
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    auth: Annotated[
        AuthContext, Depends(require_permission(Permission.PROCUREMENT_SIMULATED_ORDER))
    ],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[WorkflowTransitionResult]:
    """Record simulated order dispatch internally (never submits external PO or payment)."""
    enforce_write_rate_limit(bucket="procurement.order", auth=auth, container=container)
    res = transition_workflow_stage(
        db,
        actor=auth.user,
        workflow_id=workflow_id,
        kind=WorkflowKind.PROCUREMENT,
        target_status=ProcurementWorkflowStatus.SIMULATED_ORDERED.value,
        audit_action=AuditAction.PROCUREMENT_ORDERED_SIMULATED,
        req=payload,
        idempotency_key=idempotency_key,
        endpoint=f"POST:/procurement/workflows/{workflow_id}/mark-ordered",
        request_id=get_request_id(request),
    )
    return ApiSuccessResponse(data=res, request_id=get_request_id(request))


@router.post(
    "/{workflow_id}/mark-received", response_model=ApiSuccessResponse[WorkflowTransitionResult]
)
def mark_procurement_received(
    workflow_id: str,
    payload: TransitionWorkflowRequest,
    request: Request,
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    auth: Annotated[
        AuthContext, Depends(require_permission(Permission.PROCUREMENT_SIMULATED_RECEIVE))
    ],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[WorkflowTransitionResult]:
    """Record internal simulated receipt completing the procurement lifecycle."""
    enforce_write_rate_limit(bucket="procurement.receive", auth=auth, container=container)
    res = transition_workflow_stage(
        db,
        actor=auth.user,
        workflow_id=workflow_id,
        kind=WorkflowKind.PROCUREMENT,
        target_status=ProcurementWorkflowStatus.SIMULATED_RECEIVED.value,
        audit_action=AuditAction.PROCUREMENT_RECEIVED_SIMULATED,
        req=payload,
        idempotency_key=idempotency_key,
        endpoint=f"POST:/procurement/workflows/{workflow_id}/mark-received",
        request_id=get_request_id(request),
    )
    return ApiSuccessResponse(data=res, request_id=get_request_id(request))
