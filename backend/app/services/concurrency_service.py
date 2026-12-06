import secrets

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.db.base import utc_now
from app.models.workflow import InventoryReservation, WorkflowRecord
from app.services.exceptions import WorkflowConflictError


def get_active_reserved_quantity(
    session: Session,
    *,
    facility_id: str,
    medicine_id: str,
    batch_id: str,
    exclude_workflow_id: str | None = None,
) -> int:
    """Sum active simulated inventory reservations against one facility-medicine-batch."""
    stmt = select(func.coalesce(func.sum(InventoryReservation.reserved_quantity), 0)).where(
        InventoryReservation.facility_id == facility_id,
        InventoryReservation.medicine_id == medicine_id,
        InventoryReservation.batch_id == batch_id,
        InventoryReservation.status == "ACTIVE",
    )
    if exclude_workflow_id is not None:
        stmt = stmt.where(InventoryReservation.workflow_id != exclude_workflow_id)
    return int(session.scalar(stmt) or 0)


def update_workflow_optimistic(
    session: Session,
    *,
    workflow_id: str,
    expected_version: int,
    new_status: str,
    decided_by_user_id: str | None = None,
) -> WorkflowRecord:
    """Perform optimistic version-checked workflow transition inside active transaction."""
    now = utc_now()
    values: dict[str, object] = {
        "current_status": new_status,
        "version": expected_version + 1,
        "updated_at": now,
    }
    if decided_by_user_id is not None:
        values["decided_by_user_id"] = decided_by_user_id

    result = session.execute(
        update(WorkflowRecord)
        .where(
            WorkflowRecord.workflow_id == workflow_id,
            WorkflowRecord.version == expected_version,
        )
        .values(**values)
    )
    if int(getattr(result, "rowcount", 0) or 0) != 1:
        raise WorkflowConflictError(
            code="WORKFLOW_CONFLICT",
            message=(
                f"Workflow {workflow_id!r} version {expected_version} is stale due to a "
                "concurrent modification."
            ),
            details={"workflow_id": workflow_id, "expected_version": expected_version},
        )
    session.expire_all()
    updated = session.scalar(
        select(WorkflowRecord).where(WorkflowRecord.workflow_id == workflow_id)
    )
    assert updated is not None
    return updated


def reserve_batch_stock(
    session: Session,
    *,
    workflow_id: str,
    facility_id: str,
    medicine_id: str,
    batch_id: str,
    quantity: int,
) -> InventoryReservation:
    """Create unique simulated reservation ledger entry for an approved transfer workflow."""
    now = utc_now()
    res = InventoryReservation(
        reservation_id=f"RES-{secrets.token_hex(8).upper()}",
        workflow_id=workflow_id,
        facility_id=facility_id,
        medicine_id=medicine_id,
        batch_id=batch_id,
        reserved_quantity=quantity,
        status="ACTIVE",
        created_at=now,
        updated_at=now,
    )
    session.add(res)
    session.flush()
    return res


def update_reservation_status(
    session: Session,
    *,
    workflow_id: str,
    new_status: str,
) -> None:
    """Transition an existing reservation (e.g., ACTIVE -> CONSUMED on simulated receipt)."""
    session.execute(
        update(InventoryReservation)
        .where(InventoryReservation.workflow_id == workflow_id)
        .values(status=new_status, updated_at=utc_now())
    )
