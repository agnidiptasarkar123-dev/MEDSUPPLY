import math
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_db, get_request_id, require_permission
from app.core.security.permissions import Permission
from app.engine.forecasting.domain import ForecastResponse, RiskTier
from app.schemas.common import ApiSuccessResponse, PaginationMeta, ResponseMeta
from app.schemas.platform import PaginatedForecastsResponse
from app.services.platform_service import get_single_forecast, list_forecasts

router = APIRouter(prefix="/forecasts", tags=["forecasts"])


@router.get("", response_model=ApiSuccessResponse[PaginatedForecastsResponse])
def read_forecasts(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.FORECASTS_READ))],
    db: Annotated[Session, Depends(get_db)],
    facility_id: Annotated[str | None, Query(max_length=64)] = None,
    medicine_id: Annotated[str | None, Query(max_length=64)] = None,
    risk_tier: Annotated[RiskTier | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ApiSuccessResponse[PaginatedForecastsResponse]:
    """List Module 01 stockout forecasts and confidence bounds scoped by facility."""
    data = list_forecasts(
        db,
        actor=auth.user,
        facility_id=facility_id,
        medicine_id=medicine_id,
        risk_tier=risk_tier,
        page=page,
        page_size=page_size,
    )
    req_id = get_request_id(request)
    total_pages = max(1, math.ceil(data.total / data.page_size))
    return ApiSuccessResponse(
        data=data,
        request_id=req_id,
        meta=ResponseMeta(
            request_id=req_id,
            pagination=PaginationMeta(
                total=data.total,
                page=data.page,
                page_size=data.page_size,
                total_pages=total_pages,
            ),
        ),
    )


@router.get("/{facility_id}/{medicine_id}", response_model=ApiSuccessResponse[ForecastResponse])
def read_forecast_pair(
    facility_id: str,
    medicine_id: str,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.FORECASTS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> ApiSuccessResponse[ForecastResponse]:
    """Return full daily forecast series and reasoning trace for a single facility/medicine."""
    data = get_single_forecast(
        db, actor=auth.user, facility_id=facility_id, medicine_id=medicine_id
    )
    return ApiSuccessResponse(data=data, request_id=get_request_id(request))
