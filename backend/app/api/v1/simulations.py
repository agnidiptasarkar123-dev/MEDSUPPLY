import math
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
from app.engine.digital_twin.domain import (
    DigitalTwinSimulationResult,
    MultiScenarioComparisonResult,
)
from app.schemas.common import ApiSuccessResponse, PaginationMeta, ResponseMeta
from app.schemas.platform import (
    CompareScenariosRequest,
    PaginatedSimulationRunsResponse,
    RunSimulationRequest,
    SimulationBaselineResponse,
)
from app.services.platform_service import (
    execute_scenario_comparison,
    execute_what_if_simulation,
    get_simulation_baseline,
    list_simulation_runs,
)

router = APIRouter(prefix="/simulations", tags=["simulations"])


@router.get("/baseline", response_model=ApiSuccessResponse[SimulationBaselineResponse])
def read_simulation_baseline(
    request: Request,
    _: Annotated[AuthContext, Depends(require_permission(Permission.SIMULATIONS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> ApiSuccessResponse[SimulationBaselineResponse]:
    """Return read-only Digital Twin baseline snapshot and catalog items."""
    data = get_simulation_baseline(db)
    return ApiSuccessResponse(data=data, request_id=get_request_id(request))


@router.get("/runs", response_model=ApiSuccessResponse[PaginatedSimulationRunsResponse])
def read_simulation_runs(
    request: Request,
    _: Annotated[AuthContext, Depends(require_permission(Permission.SIMULATIONS_READ))],
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> ApiSuccessResponse[PaginatedSimulationRunsResponse]:
    """List saved read-only Digital Twin simulation runs."""
    data = list_simulation_runs(db, page=page, page_size=page_size)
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


@router.post("/run", response_model=ApiSuccessResponse[DigitalTwinSimulationResult])
def post_run_simulation(
    payload: RunSimulationRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.SIMULATIONS_RUN))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[DigitalTwinSimulationResult]:
    """Run an isolated Digital Twin What-If simulation without mutating live operational state."""
    enforce_write_rate_limit(bucket="simulations.run", auth=auth, container=container)
    result = execute_what_if_simulation(db, actor=auth.user, req=payload)
    return ApiSuccessResponse(data=result, request_id=get_request_id(request))


@router.post("/compare", response_model=ApiSuccessResponse[MultiScenarioComparisonResult])
def post_compare_simulations(
    payload: CompareScenariosRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.SIMULATIONS_RUN))],
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[MultiScenarioComparisonResult]:
    """Compare multiple Digital Twin scenarios against an identical isolated baseline."""
    enforce_write_rate_limit(bucket="simulations.compare", auth=auth, container=container)
    result = execute_scenario_comparison(db, actor=auth.user, req=payload)
    return ApiSuccessResponse(data=result, request_id=get_request_id(request))
