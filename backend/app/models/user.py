import datetime

from sqlalchemy import CheckConstraint, DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, utc_now


class User(Base):
    """Persisted application user with Argon2id credentials and role/facility bindings."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("token_version >= 1", name="ck_users_token_version_pos"),
        CheckConstraint("version >= 1", name="ck_users_version_pos"),
        CheckConstraint(
            "role IN ('VIEWER', 'DEMO_REVIEWER', 'DEMO_VIEWER', 'DEMO_PHARMACIST', "
            "'DEMO_SUPPLY_MANAGER', 'DEMO_ADMIN', 'PHARMACIST', 'SUPPLY_MANAGER', 'ADMIN')",
            name="ck_users_valid_role",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    username: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    role: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    assigned_facility_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    job_title: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sandbox_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    expires_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True), index=True, nullable=True
    )
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )
    password_changed_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    token_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
