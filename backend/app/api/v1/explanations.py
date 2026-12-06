from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_db, get_request_id, require_permission
from app.core.security.permissions import Permission
from app.engine.decision_intelligence.domain import ExplanationDepth
from app.schemas.common import ApiSuccessResponse
from app.schemas.platform import ExplanationQueryResponse
from app.services.platform_service import get_entity_explanation

router = APIRouter(prefix="/explanations", tags=["explanations"])


@router.get(
    "/{entity_type}/{entity_id}", response_model=ApiSuccessResponse[ExplanationQueryResponse]
)
def read_explanation(
    entity_type: str,
    entity_id: str,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.EXPLANATIONS_READ))],
    db: Annotated[Session, Depends(get_db)],
    depth: Annotated[ExplanationDepth, Query()] = ExplanationDepth.STANDARD,
) -> ApiSuccessResponse[ExplanationQueryResponse]:
    """Return Module 05 evidence-grounded explanation with full provenance and uncertainty."""
    exp = get_entity_explanation(
        db,
        actor=auth.user,
        entity_type=entity_type,
        entity_id=entity_id,
        depth=depth,
    )
    return ApiSuccessResponse(
        data=ExplanationQueryResponse(explanation=exp, depth=depth),
        request_id=get_request_id(request),
    )
