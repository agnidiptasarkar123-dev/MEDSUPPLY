from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_db, get_request_id, require_permission
from app.core.security.permissions import Permission
from app.engine.expiry.domain import ExpiryRiskTier
from app.schemas.common import ApiSuccessResponse
from app.schemas.platform import ExpiryOverviewResponse
from app.services.platform_service import get_expiry_overview

router = APIRouter(prefix="/expiry", tags=["expiry"])


@router.get("", response_model=ApiSuccessResponse[ExpiryOverviewResponse])
def read_expiry_overview(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.EXPIRY_READ))],
    db: Annotated[Session, Depends(get_db)],
    facility_id: Annotated[str | None, Query(max_length=64)] = None,
    medicine_id: Annotated[str | None, Query(max_length=64)] = None,
    risk_tier: Annotated[ExpiryRiskTier | None, Query()] = None,
) -> ApiSuccessResponse[ExpiryOverviewResponse]:
    """Return Module 02 FEFO projections, wastage sensitivity, and batch expiry alerts."""
    data = get_expiry_overview(
        db,
        actor=auth.user,
        facility_id=facility_id,
        medicine_id=medicine_id,
        risk_tier=risk_tier,
    )
    return ApiSuccessResponse(data=data, request_id=get_request_id(request))
