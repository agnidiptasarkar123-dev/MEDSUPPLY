import math
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_db, get_request_id, require_permission
from app.core.security.permissions import Permission
from app.schemas.common import ApiSuccessResponse, PaginationMeta, ResponseMeta
from app.schemas.platform import PaginatedInventoryBatchesResponse
from app.services.platform_service import get_inventory_batches

router = APIRouter(prefix="/inventory", tags=["inventory"])


@router.get("", response_model=ApiSuccessResponse[PaginatedInventoryBatchesResponse])
@router.get("/batches", response_model=ApiSuccessResponse[PaginatedInventoryBatchesResponse])
def read_inventory_batches(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.INVENTORY_READ))],
    db: Annotated[Session, Depends(get_db)],
    facility_id: Annotated[str | None, Query(max_length=64)] = None,
    medicine_id: Annotated[str | None, Query(max_length=64)] = None,
    status: Annotated[Literal["usable", "expiring", "expired"] | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ApiSuccessResponse[PaginatedInventoryBatchesResponse]:
    """List FEFO batch inventory across authorized facilities with reservation details."""
    data = get_inventory_batches(
        db,
        actor=auth.user,
        facility_id=facility_id,
        medicine_id=medicine_id,
        status_filter=status,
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
