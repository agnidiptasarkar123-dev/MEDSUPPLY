import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, Date, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, utc_now


class WorkflowKind(StrEnum):
    """Supported persisted workflow categories matching Modules 03 and 04."""

    TRANSFER = "TRANSFER"
    PROCUREMENT = "PROCUREMENT"


class TransferWorkflowStatus(StrEnum):
    """Application-layer lifecycle states for simulated medicine redistribution."""

    PROPOSED = "PROPOSED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    IN_TRANSIT = "IN_TRANSIT"
    COMPLETED = "COMPLETED"
    REQUIRES_REVIEW = "REQUIRES_REVIEW"


class ProcurementWorkflowStatus(StrEnum):
    """Application-layer lifecycle states for simulated medicine procurement."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    SIMULATED_ORDERED = "SIMULATED_ORDERED"
    SIMULATED_RECEIVED = "SIMULATED_RECEIVED"
    REQUIRES_REVIEW = "REQUIRES_REVIEW"


class WorkflowRecord(Base):
    """Persisted human review workflow record linked to a Module 03 or Module 04 output."""

    __tablename__ = "workflow_records"
    __table_args__ = (
        CheckConstraint("original_quantity > 0", name="ck_workflow_qty_pos"),
        CheckConstraint("version >= 1", name="ck_workflow_version_pos"),
        CheckConstraint(
            "recommendation_type IN ('TRANSFER', 'PROCUREMENT')",
            name="ck_workflow_valid_kind",
        ),
    )

    workflow_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    source_recommendation_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    recommendation_type: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    source_module: Mapped[str] = mapped_column(String(64), nullable=False)
    facility_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    to_facility_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    medicine_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    batch_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    original_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    current_status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_by_user_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="RESTRICT"), index=True, nullable=True
    )
    decided_by_user_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="RESTRICT"), index=True, nullable=True
    )
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )
    source_snapshot_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False)
    reasoning_trace_ref: Mapped[str] = mapped_column(String(256), nullable=False)
    payload_snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)


class InventoryReservation(Base):
    """Simulated stock reservation ledger preventing double allocation across approvals."""

    __tablename__ = "inventory_reservations"
    __table_args__ = (
        CheckConstraint("reserved_quantity > 0", name="ck_res_qty_pos"),
        CheckConstraint(
            "status IN ('ACTIVE', 'CONSUMED', 'RELEASED')",
            name="ck_res_valid_status",
        ),
    )

    reservation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workflow_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("workflow_records.workflow_id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
    )
    facility_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    medicine_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    batch_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    reserved_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), index=True, default="ACTIVE", nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class SimulatedOperationalState(Base):
    """Persisted simulated batch & forecast parameters for approval-time revalidation."""

    __tablename__ = "simulated_operational_states"
    __table_args__ = (CheckConstraint("quantity >= 0", name="ck_sim_qty_non_neg"),)

    state_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    facility_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    medicine_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    batch_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    expiry_date: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    as_of_date: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    daily_demand: Mapped[float] = mapped_column(Float, nullable=False)
    safety_stock_units: Mapped[int] = mapped_column(Integer, nullable=False)
    protection_horizon_days: Mapped[int] = mapped_column(Integer, default=14, nullable=False)
    target_cover_days: Mapped[int] = mapped_column(Integer, default=14, nullable=False)
    min_shelf_life_days: Mapped[int] = mapped_column(Integer, default=14, nullable=False)
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )
