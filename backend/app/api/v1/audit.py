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
    require_permission,
)
from app.core.security.permissions import Permission
from app.schemas.audit import (
    AuditLogEntryView,
    AuditVerificationResult,
    PaginatedAuditLogResponse,
)
from app.schemas.common import ApiSuccessResponse
from app.services.audit_service import (
    get_audit_event,
    list_audit_events,
    verify_audit_chain,
)
from app.services.exceptions import ResourceNotFoundError

router = APIRouter(prefix="/audit-log", tags=["audit"])


@router.get("", response_model=ApiSuccessResponse[PaginatedAuditLogResponse])
def get_audit_log(
    request: Request,
    _: Annotated[AuthContext, Depends(require_permission(Permission.AUDIT_READ))],
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ApiSuccessResponse[PaginatedAuditLogResponse]:
    """Return paginated hash-chained audit events (ADMIN only)."""
    return ApiSuccessResponse(
        data=list_audit_events(db, page=page, page_size=page_size),
        request_id=get_request_id(request),
    )


@router.get("/verify", response_model=ApiSuccessResponse[AuditVerificationResult])
def verify_audit_log_chain(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.AUDIT_VERIFY))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[AuditVerificationResult]:
    """Verify full SHA-256 chain continuity read-only without mutating audit records."""
    enforce_write_rate_limit(
        bucket="audit.verify",
        auth=auth,
        container=container,
        limit_override=container.settings.audit_verify_rate_limit,
    )
    return ApiSuccessResponse(
        data=verify_audit_chain(db),
        request_id=get_request_id(request),
    )


@router.get("/{event_id}", response_model=ApiSuccessResponse[AuditLogEntryView])
def get_single_audit_event(
    event_id: str,
    request: Request,
    _: Annotated[AuthContext, Depends(require_permission(Permission.AUDIT_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> ApiSuccessResponse[AuditLogEntryView]:
    """Retrieve one immutable audit entry by canonical ``event_id``."""
    entry = get_audit_event(db, event_id=event_id)
    if entry is None:
        raise ResourceNotFoundError(code="AUDIT_EVENT_NOT_FOUND", message="Audit event not found.")
    return ApiSuccessResponse(data=entry, request_id=get_request_id(request))
