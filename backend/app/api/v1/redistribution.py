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
    require_any_permission,
    require_idempotency_key,
    require_permission,
)
from app.core.security.permissions import Permission
from app.models.workflow import TransferWorkflowStatus, WorkflowKind
from app.schemas.approvals import (
    ApproveWorkflowRequest,
    RejectWorkflowRequest,
    TransitionWorkflowRequest,
    WorkflowTransitionResult,
)
from app.schemas.audit import AuditAction
from app.schemas.common import ApiSuccessResponse
from app.schemas.platform import RedistributionOverviewResponse
from app.schemas.workflow import (
    CreatePharmacistTransferRequest,
    PaginatedWorkflowsResponse,
    WorkflowRecordView,
)
from app.services.approval_service import (
    approve_transfer_workflow,
    create_pharmacist_transfer_request,
    get_workflow_for_actor,
    list_workflows,
    reject_workflow,
    transition_workflow_stage,
)
from app.services.platform_service import (
    get_redistribution_overview,
    queue_transfer_proposal_workflow,
)

router = APIRouter(prefix="/redistribution/workflows", tags=["redistribution"])
proposals_router = APIRouter(prefix="/redistribution", tags=["redistribution"])


@proposals_router.get(
    "/proposals", response_model=ApiSuccessResponse[RedistributionOverviewResponse]
)
def read_redistribution_proposals(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.REDISTRIBUTION_READ))],
    db: Annotated[Session, Depends(get_db)],
    facility_id: Annotated[str | None, Query(max_length=64)] = None,
    medicine_id: Annotated[str | None, Query(max_length=64)] = None,
) -> ApiSuccessResponse[RedistributionOverviewResponse]:
    """Return Module 03 redistribution proposals and rejected routes within caller scope."""
    data = get_redistribution_overview(
        db, actor=auth.user, facility_id=facility_id, medicine_id=medicine_id
    )
    return ApiSuccessResponse(data=data, request_id=get_request_id(request))


@proposals_router.post(
    "/proposals/{proposal_id}/workflows",
    response_model=ApiSuccessResponse[WorkflowRecordView],
)
def post_queue_redistribution_proposal(
    proposal_id: str,
    request: Request,
    auth: Annotated[
        AuthContext,
        Depends(
            require_any_permission(
                Permission.TRANSFER_REQUESTS_CREATE,
                Permission.REDISTRIBUTION_APPROVE,
            )
        ),
    ],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[WorkflowRecordView]:
    """Register a Module 03 proposal into Module 06 approval queue without auto-approving."""
    enforce_write_rate_limit(bucket="redistribution.queue", auth=auth, container=container)
    wf = queue_transfer_proposal_workflow(db, actor=auth.user, proposal_id=proposal_id)
    return ApiSuccessResponse(data=wf, request_id=get_request_id(request))


@router.get("", response_model=ApiSuccessResponse[PaginatedWorkflowsResponse])
def get_transfer_workflows(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.REDISTRIBUTION_READ))],
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ApiSuccessResponse[PaginatedWorkflowsResponse]:
    """List transfer workflows scoped by role and assigned facility."""
    return ApiSuccessResponse(
        data=list_workflows(
            db,
            actor=auth.user,
            kind=WorkflowKind.TRANSFER,
            page=page,
            page_size=page_size,
        ),
        request_id=get_request_id(request),
    )


@router.post("", response_model=ApiSuccessResponse[WorkflowRecordView])
def post_pharmacist_transfer_request(
    payload: CreatePharmacistTransferRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.TRANSFER_REQUESTS_CREATE))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[WorkflowRecordView]:
    """Create a facility-scoped transfer proposal awaiting manager review."""
    enforce_write_rate_limit(bucket="redistribution.create", auth=auth, container=container)
    created = create_pharmacist_transfer_request(
        db, actor=auth.user, req=payload, request_id=get_request_id(request)
    )
    return ApiSuccessResponse(data=created, request_id=get_request_id(request))


@router.get("/{workflow_id}", response_model=ApiSuccessResponse[WorkflowRecordView])
def get_transfer_workflow(
    workflow_id: str,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.REDISTRIBUTION_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> ApiSuccessResponse[WorkflowRecordView]:
    """Retrieve a single transfer workflow enforcing facility access boundary."""
    wf = get_workflow_for_actor(
        db, actor=auth.user, workflow_id=workflow_id, kind=WorkflowKind.TRANSFER
    )
    return ApiSuccessResponse(data=wf, request_id=get_request_id(request))


@router.post("/{workflow_id}/approve", response_model=ApiSuccessResponse[WorkflowTransitionResult])
def approve_transfer(
    workflow_id: str,
    payload: ApproveWorkflowRequest,
    request: Request,
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    auth: Annotated[AuthContext, Depends(require_permission(Permission.REDISTRIBUTION_APPROVE))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[WorkflowTransitionResult]:
    """Approve transfer after full revalidation, donor reservation, and audit commitment."""
    enforce_write_rate_limit(bucket="redistribution.approve", auth=auth, container=container)
    res = approve_transfer_workflow(
        db,
        actor=auth.user,
        workflow_id=workflow_id,
        req=payload,
        idempotency_key=idempotency_key,
        endpoint=f"POST:/redistribution/workflows/{workflow_id}/approve",
        request_id=get_request_id(request),
    )
    return ApiSuccessResponse(data=res, request_id=get_request_id(request))


@router.post("/{workflow_id}/reject", response_model=ApiSuccessResponse[WorkflowTransitionResult])
def reject_transfer(
    workflow_id: str,
    payload: RejectWorkflowRequest,
    request: Request,
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    auth: Annotated[AuthContext, Depends(require_permission(Permission.REDISTRIBUTION_REJECT))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[WorkflowTransitionResult]:
    """Reject a proposed transfer with mandatory reason and rejection category."""
    enforce_write_rate_limit(bucket="redistribution.reject", auth=auth, container=container)
    res = reject_workflow(
        db,
        actor=auth.user,
        workflow_id=workflow_id,
        kind=WorkflowKind.TRANSFER,
        req=payload,
        idempotency_key=idempotency_key,
        endpoint=f"POST:/redistribution/workflows/{workflow_id}/reject",
        request_id=get_request_id(request),
    )
    return ApiSuccessResponse(data=res, request_id=get_request_id(request))


@router.post("/{workflow_id}/dispatch", response_model=ApiSuccessResponse[WorkflowTransitionResult])
def dispatch_transfer(
    workflow_id: str,
    payload: TransitionWorkflowRequest,
    request: Request,
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    auth: Annotated[AuthContext, Depends(require_permission(Permission.REDISTRIBUTION_DISPATCH))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[WorkflowTransitionResult]:
    """Record simulated dispatch (APPROVED -> IN_TRANSIT) without physical movement."""
    enforce_write_rate_limit(bucket="redistribution.dispatch", auth=auth, container=container)
    res = transition_workflow_stage(
        db,
        actor=auth.user,
        workflow_id=workflow_id,
        kind=WorkflowKind.TRANSFER,
        target_status=TransferWorkflowStatus.IN_TRANSIT.value,
        audit_action=AuditAction.TRANSFER_DISPATCHED_SIMULATED,
        req=payload,
        idempotency_key=idempotency_key,
        endpoint=f"POST:/redistribution/workflows/{workflow_id}/dispatch",
        request_id=get_request_id(request),
    )
    return ApiSuccessResponse(data=res, request_id=get_request_id(request))


@router.post("/{workflow_id}/complete", response_model=ApiSuccessResponse[WorkflowTransitionResult])
def complete_transfer(
    workflow_id: str,
    payload: TransitionWorkflowRequest,
    request: Request,
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    auth: Annotated[AuthContext, Depends(require_permission(Permission.TRANSFER_RECEIPT_CONFIRM))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[WorkflowTransitionResult]:
    """Confirm simulated transfer receipt at assigned receiving facility."""
    enforce_write_rate_limit(bucket="redistribution.complete", auth=auth, container=container)
    res = transition_workflow_stage(
        db,
        actor=auth.user,
        workflow_id=workflow_id,
        kind=WorkflowKind.TRANSFER,
        target_status=TransferWorkflowStatus.COMPLETED.value,
        audit_action=AuditAction.TRANSFER_RECEIVED_SIMULATED,
        req=payload,
        idempotency_key=idempotency_key,
        endpoint=f"POST:/redistribution/workflows/{workflow_id}/complete",
        request_id=get_request_id(request),
        require_receiving_facility_scope=True,
    )
    return ApiSuccessResponse(data=res, request_id=get_request_id(request))
