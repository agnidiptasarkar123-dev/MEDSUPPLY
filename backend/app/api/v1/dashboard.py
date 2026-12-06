from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_db, get_request_id, require_permission
from app.core.security.permissions import Permission
from app.schemas.common import ApiSuccessResponse
from app.schemas.platform import DashboardSummaryResponse
from app.services.platform_service import get_dashboard_summary

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary", response_model=ApiSuccessResponse[DashboardSummaryResponse])
def read_dashboard_summary(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.DASHBOARD_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> ApiSuccessResponse[DashboardSummaryResponse]:
    """Return command center KPIs, risk matrix, top actions, and explanation."""
    summary = get_dashboard_summary(db, actor=auth.user)
    return ApiSuccessResponse(data=summary, request_id=get_request_id(request))
