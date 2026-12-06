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
from app.schemas.common import ApiSuccessResponse
from app.schemas.users import (
    CreateUserRequest,
    PaginatedUsersResponse,
    UpdateUserRequest,
    UserPublicView,
)
from app.services.user_service import (
    create_user,
    deactivate_user,
    list_users,
    update_user,
)

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=ApiSuccessResponse[PaginatedUsersResponse])
def get_users(
    request: Request,
    _: Annotated[AuthContext, Depends(require_permission(Permission.USERS_READ))],
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ApiSuccessResponse[PaginatedUsersResponse]:
    """List persisted user accounts with pagination (ADMIN only)."""
    return ApiSuccessResponse(
        data=list_users(db, page=page, page_size=page_size),
        request_id=get_request_id(request),
    )


@router.post("", response_model=ApiSuccessResponse[UserPublicView])
def post_user(
    payload: CreateUserRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.USERS_CREATE))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[UserPublicView]:
    """Provision a new account via authorized administrator (no public registration)."""
    enforce_write_rate_limit(bucket="users.create", auth=auth, container=container)
    created = create_user(
        db,
        actor=auth.user,
        username=payload.username,
        password=payload.password,
        role=payload.role,
        assigned_facility_id=payload.assigned_facility_id,
        password_service=container.password_service,
        request_id=get_request_id(request),
    )
    return ApiSuccessResponse(data=created, request_id=get_request_id(request))


@router.patch("/{user_id}", response_model=ApiSuccessResponse[UserPublicView])
def patch_user(
    user_id: str,
    payload: UpdateUserRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.USERS_UPDATE))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[UserPublicView]:
    """Update user role or facility scope with self-escalation and version guards."""
    enforce_write_rate_limit(bucket="users.update", auth=auth, container=container)
    updated = update_user(
        db,
        actor=auth.user,
        target_user_id=user_id,
        role=payload.role,
        assigned_facility_id=payload.assigned_facility_id,
        clear_facility_assignment=payload.clear_facility_assignment,
        expected_version=payload.expected_version,
        request_id=get_request_id(request),
    )
    return ApiSuccessResponse(data=updated, request_id=get_request_id(request))


@router.post("/{user_id}/deactivate", response_model=ApiSuccessResponse[UserPublicView])
def post_deactivate_user(
    user_id: str,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.USERS_DEACTIVATE))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
    expected_version: Annotated[int, Query(ge=1)] = 1,
) -> ApiSuccessResponse[UserPublicView]:
    """Deactivate user account, revoke active sessions, and protect last active admin."""
    enforce_write_rate_limit(bucket="users.deactivate", auth=auth, container=container)
    deactivated = deactivate_user(
        db,
        actor=auth.user,
        target_user_id=user_id,
        expected_version=expected_version,
        request_id=get_request_id(request),
    )
    return ApiSuccessResponse(data=deactivated, request_id=get_request_id(request))
