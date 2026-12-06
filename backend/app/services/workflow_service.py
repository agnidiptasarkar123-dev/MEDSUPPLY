import json
import secrets

from sqlalchemy.orm import Session

from app.db.base import utc_now
from app.engine.procurement.domain import ProcurementSuggestion, SupplierOption
from app.engine.redistribution.domain import TransferProposal
from app.models.workflow import (
    ProcurementWorkflowStatus,
    TransferWorkflowStatus,
    WorkflowKind,
    WorkflowRecord,
)
from app.services.exceptions import WorkflowValidationError


def register_transfer_proposal_workflow(
    session: Session,
    *,
    proposal: TransferProposal,
    link_max_units: int = 1000,
    min_shelf_life_days: int = 14,
    snapshot_fingerprint: str = "ENGINE-M03",
) -> WorkflowRecord:
    """Persist an advisory Module 03 ``TransferProposal`` as a PROPOSED review workflow."""
    now = utc_now()
    wf = WorkflowRecord(
        workflow_id=f"WF-TRF-{secrets.token_hex(8).upper()}",
        source_recommendation_id=proposal.proposal_id,
        recommendation_type=WorkflowKind.TRANSFER.value,
        source_module="MODULE_03_REDISTRIBUTION",
        facility_id=proposal.from_facility_id,
        to_facility_id=proposal.to_facility_id,
        medicine_id=proposal.medicine_id,
        batch_id=proposal.batch_id,
        original_quantity=proposal.quantity,
        current_status=TransferWorkflowStatus.PROPOSED.value,
        version=1,
        created_by_user_id=None,
        decided_by_user_id=None,
        created_at=now,
        updated_at=now,
        source_snapshot_fingerprint=snapshot_fingerprint,
        reasoning_trace_ref=proposal.proposal_id,
        payload_snapshot_json=json.dumps(
            {
                "transit_days": proposal.transit_days,
                "link_max_units": link_max_units,
                "min_shelf_life_days": min_shelf_life_days,
            }
        ),
    )
    session.add(wf)
    session.flush()
    return wf


def register_procurement_suggestion_workflow(
    session: Session,
    *,
    suggestion: ProcurementSuggestion,
    supplier: SupplierOption,
    snapshot_fingerprint: str = "ENGINE-M04",
) -> WorkflowRecord:
    """Persist an authoritative Module 04 Scenario B suggestion as PENDING review."""
    committed_qty = suggestion.scenarios.committed_order_quantity
    if (
        suggestion.final_order_quantity is None
        or suggestion.final_order_quantity <= 0
        or committed_qty is None
        or committed_qty != suggestion.final_order_quantity
    ):
        raise WorkflowValidationError(
            code="NOT_COMMITTED_PROCUREMENT",
            message=(
                "Only actionable Module 04 Scenario B committed recommendations "
                "(final_order_quantity > 0) can enter procurement approval workflows."
            ),
        )

    now = utc_now()
    wf = WorkflowRecord(
        workflow_id=f"WF-PRC-{secrets.token_hex(8).upper()}",
        source_recommendation_id=suggestion.suggestion_id,
        recommendation_type=WorkflowKind.PROCUREMENT.value,
        source_module="MODULE_04_PROCUREMENT",
        facility_id=suggestion.facility_id,
        to_facility_id=None,
        medicine_id=suggestion.medicine_id,
        batch_id=None,
        original_quantity=suggestion.final_order_quantity,
        current_status=ProcurementWorkflowStatus.PENDING.value,
        version=1,
        created_by_user_id=None,
        decided_by_user_id=None,
        created_at=now,
        updated_at=now,
        source_snapshot_fingerprint=snapshot_fingerprint,
        reasoning_trace_ref=suggestion.suggestion_id,
        payload_snapshot_json=json.dumps(
            {
                "supplier_id": supplier.supplier_id,
                "supplier_name": supplier.supplier_name,
                "lead_time_days": supplier.lead_time_days,
                "minimum_order_quantity": supplier.minimum_order_quantity,
                "order_multiple": supplier.order_multiple,
                "maximum_order_quantity": supplier.maximum_order_quantity,
                "minimum_shelf_life_on_delivery": supplier.minimum_shelf_life_on_delivery,
                "committed_order_quantity": committed_qty,
                "conditional_order_quantity": suggestion.scenarios.conditional_order_quantity,
            }
        ),
    )
    session.add(wf)
    session.flush()
    return wf
