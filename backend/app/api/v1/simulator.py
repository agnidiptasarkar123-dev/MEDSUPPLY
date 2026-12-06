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
from app.core.security.permissions import Permission
from app.schemas.common import ApiSuccessResponse
from app.schemas.workflow import SimulatorResetRequest, SimulatorResetResponse
from app.services.simulator_service import reset_simulator_workflows

router = APIRouter(prefix="/simulator", tags=["simulator"])


@router.post("/reset", response_model=ApiSuccessResponse[SimulatorResetResponse])
def post_simulator_reset(
    payload: SimulatorResetRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.SIMULATOR_RESET))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[SimulatorResetResponse]:
    """Admin-only simulated workflow reset preserving all historical audit entries."""
    enforce_write_rate_limit(bucket="simulator.reset", auth=auth, container=container)
    result = reset_simulator_workflows(
        db,
        admin_user=auth.user,
        reason=payload.reason,
        request_id=get_request_id(request),
        reseed_demo=payload.reseed_demo,
    )
    return ApiSuccessResponse(data=result, request_id=get_request_id(request))
