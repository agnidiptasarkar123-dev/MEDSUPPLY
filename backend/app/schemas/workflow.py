import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.workflow import WorkflowKind


class WorkflowRecordView(BaseModel):
    """API view of a persisted simulated transfer or procurement workflow."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    workflow_id: str
    source_recommendation_id: str
    recommendation_type: WorkflowKind
    source_module: str
    facility_id: str
    to_facility_id: str | None
    medicine_id: str
    batch_id: str | None
    original_quantity: int
    current_status: str
    version: int
    created_by_user_id: str | None
    decided_by_user_id: str | None
    created_at: datetime.datetime
    updated_at: datetime.datetime
    source_snapshot_fingerprint: str
    reasoning_trace_ref: str


class PaginatedWorkflowsResponse(BaseModel):
    """Paginated workflow listing."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    items: tuple[WorkflowRecordView, ...]
    total: int
    page: int
    page_size: int


class CreatePharmacistTransferRequest(BaseModel):
    """Scoped facility pharmacist request raising a proposed transfer (cannot self-approve)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_recommendation_id: str = Field(min_length=1, max_length=128)
    from_facility_id: str = Field(min_length=1, max_length=64)
    to_facility_id: str = Field(min_length=1, max_length=64)
    medicine_id: str = Field(min_length=1, max_length=64)
    batch_id: str = Field(min_length=1, max_length=64)
    quantity: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=500)


class SimulatorResetRequest(BaseModel):
    """Admin-only simulator reset confirmation preserving all audit logs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    reason: str = Field(min_length=5, max_length=500)
    reseed_demo: bool = False


class SimulatorResetResponse(BaseModel):
    """Outcome of resetting simulated operational workflows while preserving audit history."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    workflows_cleared: int
    reservations_cleared: int
    audit_entries_preserved: int
    demo_workflows_seeded: int = 0
