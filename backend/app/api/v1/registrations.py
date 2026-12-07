from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.api.deps import (
    AppContainer,
    AuthContext,
    enforce_write_rate_limit,
    get_client_rate_key,
    get_container,
    get_db,
    get_request_id,
    require_idempotency_key,
    require_permission,
)
from app.core.security.csrf import CSRFValidationError
from app.core.security.permissions import Permission
from app.schemas.common import ApiSuccessResponse, PaginationMeta, ResponseMeta
from app.schemas.registrations import (
    ApproveRegistrationRequest,
    CreateRegistrationRequest,
    PaginatedRegistrationsResponse,
    RegistrationPublicView,
    RegistrationStatusLookupRequest,
    RegistrationSubmissionReceipt,
    RejectRegistrationRequest,
    RequestMoreInfoRequest,
)
from app.services.exceptions import ForbiddenError
from app.services.registration_service import (
    approve_registration_request,
    handle_applicant_status_or_action,
    list_registration_requests,
    reject_registration_request,
    request_more_info_for_registration,
    submit_registration_request,
)

router = APIRouter(prefix="/registrations", tags=["registrations"])


@router.post("", response_model=ApiSuccessResponse[RegistrationSubmissionReceipt])
def post_public_registration(
    payload: CreateRegistrationRequest,
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[RegistrationSubmissionReceipt]:
    """Submit an onboarding access request without granting any active role or session."""
    response.headers["Cache-Control"] = "no-store"
    try:
        container.csrf_service.validate_origin(
            origin=request.headers.get("Origin"),
            referer=request.headers.get("Referer"),
        )
    except CSRFValidationError as exc:
        raise ForbiddenError(code="INVALID_ORIGIN", message=str(exc)) from exc

    rate_key = get_client_rate_key(request, container, suffix="public-signup")
    container.rate_limiter.check_and_record(
        bucket="registrations.create",
        key=rate_key,
        limit=container.settings.login_rate_limit,
        window_seconds=container.settings.rate_limit_window_seconds,
    )
    receipt = submit_registration_request(
        db,
        payload=payload,
        password_service=container.password_service,
        request_id=get_request_id(request),
    )
    return ApiSuccessResponse(data=receipt, request_id=get_request_id(request))


@router.post(
    "/{registration_id}/applicant-action",
    response_model=ApiSuccessResponse[RegistrationPublicView],
)
def post_applicant_registration_action(
    registration_id: str,
    payload: RegistrationStatusLookupRequest,
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[RegistrationPublicView]:
    """Allow applicant with issued lookup_secret to check status, verify, reply, or cancel."""
    response.headers["Cache-Control"] = "no-store"
    try:
        container.csrf_service.validate_origin(
            origin=request.headers.get("Origin"),
            referer=request.headers.get("Referer"),
        )
    except CSRFValidationError as exc:
        raise ForbiddenError(code="INVALID_ORIGIN", message=str(exc)) from exc

    view = handle_applicant_status_or_action(
        db,
        registration_id=registration_id,
        lookup_secret=payload.lookup_secret,
        action=payload.action,
        verification_code=payload.verification_code,
        followup_note=payload.followup_note,
        request_id=get_request_id(request),
    )
    return ApiSuccessResponse(data=view, request_id=get_request_id(request))


@router.get("", response_model=ApiSuccessResponse[PaginatedRegistrationsResponse])
def get_registration_queue(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.REGISTRATION_REVIEW))],
    db: Annotated[Session, Depends(get_db)],
    status: Annotated[str | None, Query(max_length=40)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ApiSuccessResponse[PaginatedRegistrationsResponse]:
    """List pending and historical access requests (ADMIN or sandboxed DEMO_ADMIN only)."""
    data = list_registration_requests(
        db,
        actor=auth.user,
        status_filter=status,
        page=page,
        page_size=page_size,
    )
    req_id = get_request_id(request)
    total_pages = max(1, (data.total + page_size - 1) // page_size)
    return ApiSuccessResponse(
        data=data,
        request_id=req_id,
        meta=ResponseMeta(
            request_id=req_id,
            pagination=PaginationMeta(
                total=data.total,
                page=page,
                page_size=page_size,
                total_pages=total_pages,
            ),
        ),
    )


@router.post(
    "/{registration_id}/approve",
    response_model=ApiSuccessResponse[RegistrationPublicView],
)
def post_approve_registration(
    registration_id: str,
    payload: ApproveRegistrationRequest,
    request: Request,
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    auth: Annotated[AuthContext, Depends(require_permission(Permission.REGISTRATION_REVIEW))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[RegistrationPublicView]:
    """Atomically approve registration request and provision user with confirmed role."""
    enforce_write_rate_limit(bucket="registrations.approve", auth=auth, container=container)
    view = approve_registration_request(
        db,
        actor=auth.user,
        registration_id=registration_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request_id=get_request_id(request),
    )
    return ApiSuccessResponse(data=view, request_id=get_request_id(request))


@router.post("/{registration_id}/reject", response_model=ApiSuccessResponse[RegistrationPublicView])
def post_reject_registration(
    registration_id: str,
    payload: RejectRegistrationRequest,
    request: Request,
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    auth: Annotated[AuthContext, Depends(require_permission(Permission.REGISTRATION_REVIEW))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[RegistrationPublicView]:
    """Atomically reject registration request with auditable rationale and zero grants."""
    enforce_write_rate_limit(bucket="registrations.reject", auth=auth, container=container)
    view = reject_registration_request(
        db,
        actor=auth.user,
        registration_id=registration_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request_id=get_request_id(request),
    )
    return ApiSuccessResponse(data=view, request_id=get_request_id(request))


@router.post(
    "/{registration_id}/request-info",
    response_model=ApiSuccessResponse[RegistrationPublicView],
)
def post_request_more_info_registration(
    registration_id: str,
    payload: RequestMoreInfoRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.REGISTRATION_REVIEW))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[RegistrationPublicView]:
    """Request clarification from applicant while keeping registration pending."""
    enforce_write_rate_limit(bucket="registrations.request_info", auth=auth, container=container)
    view = request_more_info_for_registration(
        db,
        actor=auth.user,
        registration_id=registration_id,
        payload=payload,
        request_id=get_request_id(request),
    )
    return ApiSuccessResponse(data=view, request_id=get_request_id(request))
