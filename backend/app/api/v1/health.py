from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AppContainer, get_container, get_db, get_request_id
from app.core.time_utils import current_utc_timestamp
from app.engine.reporting.export.pdf_export import detect_pdf_capability
from app.models.regional_platform import RegionalStateRecord
from app.schemas.common import ApiSuccessResponse
from app.schemas.platform import HealthResponse
from app.services.demo_seed_service import REGIONAL_STATE_KEY

router = APIRouter(prefix="/health", tags=["health"])


@router.get("", response_model=ApiSuccessResponse[HealthResponse])
def get_health(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    container: Annotated[AppContainer, Depends(get_container)],
) -> ApiSuccessResponse[HealthResponse]:
    """Return service readiness without exposing internal configuration or secrets."""
    row = db.scalar(
        select(RegionalStateRecord.state_key).where(
            RegionalStateRecord.state_key == REGIONAL_STATE_KEY
        )
    )
    return ApiSuccessResponse(
        data=HealthResponse(
            status="ok",
            environment=container.settings.environment,
            database_ready=True,
            regional_state_seeded=row is not None,
            pdf_capability=detect_pdf_capability(),
            server_time_utc=current_utc_timestamp(),
            display_timezone=container.settings.display_timezone,
            demo_mode=container.settings.demo_mode,
        ),
        request_id=get_request_id(request),
    )
