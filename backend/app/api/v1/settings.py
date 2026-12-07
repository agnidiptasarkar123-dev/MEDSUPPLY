from typing import Annotated

from fastapi import APIRouter, Depends, Request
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
from app.core.security.permissions import Permission, UserRole
from app.schemas.common import ApiSuccessResponse
from app.schemas.platform import PlatformSettingsView, UpdatePlatformSettingsRequest
from app.services.exceptions import ForbiddenError
from app.services.platform_service import get_platform_settings, update_platform_settings

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("", response_model=ApiSuccessResponse[PlatformSettingsView])
def read_settings(
    request: Request,
    _: Annotated[AuthContext, Depends(require_permission(Permission.SETTINGS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> ApiSuccessResponse[PlatformSettingsView]:
    """Return current platform engine settings and simulator metadata."""
    data = get_platform_settings(db)
    return ApiSuccessResponse(data=data, request_id=get_request_id(request))


@router.patch("", response_model=ApiSuccessResponse[PlatformSettingsView])
def patch_settings(
    payload: UpdatePlatformSettingsRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.SETTINGS_UPDATE))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[PlatformSettingsView]:
    """Admin-only audited mutation of tunable forecast, expiry, and safety settings."""
    enforce_write_rate_limit(bucket="settings.update", auth=auth, container=container)
    if auth.user.role == UserRole.DEMO_ADMIN.value:
        raise ForbiddenError(
            code="SANDBOX_ISOLATION_VIOLATION",
            message="Demo administrator cannot alter global production engine settings.",
        )
    updated = update_platform_settings(
        db,
        admin_user=auth.user,
        payload=payload,
        request_id=get_request_id(request),
    )
    return ApiSuccessResponse(data=updated, request_id=get_request_id(request))
