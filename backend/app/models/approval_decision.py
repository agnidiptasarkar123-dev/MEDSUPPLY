import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, utc_now


class ApprovalDecision(Base):
    """Immutable append-only record of every human decision against a workflow record."""

    __tablename__ = "approval_decisions"
    __table_args__ = (
        CheckConstraint("reviewed_quantity > 0", name="ck_decision_qty_pos"),
        CheckConstraint("source_version >= 1", name="ck_decision_src_ver_pos"),
        CheckConstraint("resulting_version >= 1", name="ck_decision_res_ver_pos"),
    )

    decision_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workflow_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("workflow_records.workflow_id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    actor_user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    decision_type: Mapped[str] = mapped_column(String(48), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    rejection_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reviewed_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    decided_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    prior_status: Mapped[str] = mapped_column(String(32), nullable=False)
    new_status: Mapped[str] = mapped_column(String(32), nullable=False)
    source_version: Mapped[int] = mapped_column(Integer, nullable=False)
    resulting_version: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
