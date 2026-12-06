from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_db, get_request_id, require_permission
from app.core.security.permissions import Permission
from app.engine.network_intelligence.constants import FindingSeverity
from app.schemas.common import ApiSuccessResponse
from app.schemas.platform import NetworkOverviewResponse
from app.services.platform_service import get_network_overview

router = APIRouter(prefix="/network", tags=["network"])


@router.get("/overview", response_model=ApiSuccessResponse[NetworkOverviewResponse])
def read_network_overview(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.NETWORK_READ))],
    db: Annotated[Session, Depends(get_db)],
    severity: Annotated[FindingSeverity | None, Query()] = None,
) -> ApiSuccessResponse[NetworkOverviewResponse]:
    """Return Module 08 network topology graph and ranked bottleneck findings."""
    data = get_network_overview(db, actor=auth.user, severity=severity)
    return ApiSuccessResponse(data=data, request_id=get_request_id(request))
