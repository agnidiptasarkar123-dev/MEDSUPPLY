import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.core.security.permissions import UserRole


class CreateUserRequest(BaseModel):
    """Admin-only user provisioning payload (no public registration)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    username: str = Field(min_length=3, max_length=128)
    password: str = Field(min_length=12, max_length=1024)
    role: UserRole
    assigned_facility_id: str | None = Field(default=None, max_length=64)


class UpdateUserRequest(BaseModel):
    """Admin-only role/facility update payload with optimistic version check."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    role: UserRole | None = None
    assigned_facility_id: str | None = Field(default=None, max_length=64)
    clear_facility_assignment: bool = False
    expected_version: int = Field(ge=1)


class UserPublicView(BaseModel):
    """Safe persisted user contract omitting ``password_hash``."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    id: str
    username: str
    role: UserRole
    assigned_facility_id: str | None
    display_name: str | None = None
    job_title: str | None = None
    sandbox_id: str | None = None
    expires_at: datetime.datetime | None = None
    is_active: bool
    created_at: datetime.datetime
    updated_at: datetime.datetime
    token_version: int
    version: int


class PermissionMatrixRow(BaseModel):
    """Authoritative backend capability matrix row."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    permission_key: str
    capability: str
    notes: str
    viewer: bool
    pharmacist: bool
    supply_manager: bool
    admin: bool


class PermissionMatrixResponse(BaseModel):
    """Backend-enforced role capability matrix."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rows: tuple[PermissionMatrixRow, ...]


class RevokeSessionsResponse(BaseModel):
    """Confirmation of forced session revocation for a target user."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    user_id: str
    sessions_revoked: int
    new_token_version: int


class PaginatedUsersResponse(BaseModel):
    """Paginated administrative user listing."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    items: tuple[UserPublicView, ...]
    total: int
    page: int
    page_size: int
