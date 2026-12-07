import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.api.deps import (
    AppContainer,
    AuthContext,
    get_container,
    get_db,
    get_request_id,
    require_permission,
)
from app.core.security.permissions import Permission
from app.schemas.common import ApiSuccessResponse
from app.schemas.platform import DashboardSummaryResponse, DashboardTimeSeriesResponse
from app.services.platform_service import get_dashboard_summary, get_dashboard_timeseries

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary", response_model=ApiSuccessResponse[DashboardSummaryResponse])
def read_dashboard_summary(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.DASHBOARD_READ))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[DashboardSummaryResponse]:
    """Return command center KPIs, risk matrix, top actions, and explanation."""
    summary = get_dashboard_summary(
        db, actor=auth.user, display_timezone=container.settings.display_timezone
    )
    return ApiSuccessResponse(data=summary, request_id=get_request_id(request))


@router.get("/timeseries", response_model=ApiSuccessResponse[DashboardTimeSeriesResponse])
def read_dashboard_timeseries(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.DASHBOARD_READ))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
    facility_id: Annotated[str | None, Query(max_length=64)] = None,
    medicine_id: Annotated[str | None, Query(max_length=64)] = None,
    range_key: Annotated[Literal["7D", "1M", "6M", "1Y", "CUSTOM"], Query(alias="range")] = "1M",
    start_date: Annotated[datetime.date | None, Query()] = None,
    end_date: Annotated[datetime.date | None, Query()] = None,
) -> ApiSuccessResponse[DashboardTimeSeriesResponse]:
    """Return aggregated real historical and forecast time-series points by time range."""
    series = get_dashboard_timeseries(
        db,
        actor=auth.user,
        facility_id=facility_id,
        medicine_id=medicine_id,
        range_key=range_key,
        start_date=start_date,
        end_date=end_date,
        display_timezone=container.settings.display_timezone,
    )
    return ApiSuccessResponse(data=series, request_id=get_request_id(request))
