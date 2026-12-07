import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, utc_now


class RegistrationStatus(StrEnum):
    """Explicit registration lifecycle state machine."""

    DRAFT = "DRAFT"
    EMAIL_VERIFICATION_PENDING = "EMAIL_VERIFICATION_PENDING"
    PENDING_ADMIN_APPROVAL = "PENDING_ADMIN_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"


class UserRegistrationRequest(Base):
    """Persisted onboarding access request requiring explicit ADMIN approval before activation."""

    __tablename__ = "user_registration_requests"
    __table_args__ = (
        CheckConstraint("version >= 1", name="ck_reg_version_pos"),
        CheckConstraint(
            "requested_role IN ('VIEWER', 'PHARMACIST', 'SUPPLY_MANAGER', 'ADMIN')",
            name="ck_reg_valid_req_role",
        ),
        CheckConstraint(
            "status IN ('DRAFT', 'EMAIL_VERIFICATION_PENDING', 'PENDING_ADMIN_APPROVAL', "
            "'APPROVED', 'REJECTED', 'EXPIRED', 'CANCELLED')",
            name="ck_reg_valid_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    full_name: Mapped[str] = mapped_column(String(128), nullable=False)
    work_email: Mapped[str] = mapped_column(String(256), index=True, nullable=False)
    requested_username: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    job_title: Mapped[str] = mapped_column(String(128), nullable=False)
    organization: Mapped[str] = mapped_column(String(160), nullable=False)
    requested_role: Mapped[str] = mapped_column(String(32), nullable=False)
    requested_facility_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[str] = mapped_column(
        String(40),
        index=True,
        default=RegistrationStatus.PENDING_ADMIN_APPROVAL.value,
        nullable=False,
    )
    email_verified: Mapped[bool] = mapped_column(default=False, nullable=False)
    email_delivery_mode: Mapped[str] = mapped_column(
        String(32), default="IN_APP_QUEUE", nullable=False
    )
    verification_token_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lookup_secret_hash: Mapped[str] = mapped_column(String(128), nullable=False)

    more_info_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    applicant_followup_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    approved_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    approved_facility_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decided_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    sandbox_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    expires_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
