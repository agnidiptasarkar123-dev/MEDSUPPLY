import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RejectionCategory(StrEnum):
    """Mandatory rejection taxonomy matching Section 30."""

    STOCK_CHANGED = "STOCK_CHANGED"
    DONOR_RESERVE_VIOLATION = "DONOR_RESERVE_VIOLATION"
    RECIPIENT_NEED_CHANGED = "RECIPIENT_NEED_CHANGED"
    EXPIRED_BATCH = "EXPIRED_BATCH"
    TRANSIT_CONSTRAINT = "TRANSIT_CONSTRAINT"
    INSUFFICIENT_SHELF_LIFE = "INSUFFICIENT_SHELF_LIFE"
    PROCUREMENT_NOT_REQUIRED = "PROCUREMENT_NOT_REQUIRED"
    DUPLICATE_RECOMMENDATION = "DUPLICATE_RECOMMENDATION"
    DATA_QUALITY_CONCERN = "DATA_QUALITY_CONCERN"
    OTHER = "OTHER"


class ApproveWorkflowRequest(BaseModel):
    """Explicit human approval payload enforcing reviewed snapshot version and quantity."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_recommendation_id: str = Field(min_length=1, max_length=128)
    reviewed_quantity: int = Field(ge=1)
    expected_version: int = Field(ge=1)
    note: str = Field(default="Reviewed and approved against current snapshot.", max_length=500)


class RejectWorkflowRequest(BaseModel):
    """Explicit rejection payload enforcing mandatory category and non-blank reason."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rejection_category: RejectionCategory
    reason: str = Field(min_length=3, max_length=500)
    expected_version: int = Field(ge=1)

    @field_validator("reason", mode="before")
    @classmethod
    def _reject_blank(cls, value: object) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Rejection reason cannot be blank.")
        return value.strip()


class TransitionWorkflowRequest(BaseModel):
    """Simulated dispatch/completion/ordered/received transition payload."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    expected_version: int = Field(ge=1)
    note: str = Field(min_length=1, max_length=500)


class ApprovalDecisionView(BaseModel):
    """Immutable decision history record."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    decision_id: str
    workflow_id: str
    actor_user_id: str
    actor_role: str
    decision_type: str
    reason: str
    rejection_category: str | None
    reviewed_quantity: int
    decided_at: datetime.datetime
    prior_status: str
    new_status: str
    source_version: int
    resulting_version: int
    idempotency_key: str | None


class WorkflowTransitionResult(BaseModel):
    """Authoritative response after an atomic workflow + audit transaction."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    workflow_id: str
    recommendation_type: str
    previous_status: str
    new_status: str
    version: int
    decision: ApprovalDecisionView | None
    audit_event_id: str
    reservation_id: str | None = None
