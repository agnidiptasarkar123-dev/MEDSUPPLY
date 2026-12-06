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
    is_active: bool
    created_at: datetime.datetime
    updated_at: datetime.datetime
    token_version: int
    version: int


class PaginatedUsersResponse(BaseModel):
    """Paginated administrative user listing."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    items: tuple[UserPublicView, ...]
    total: int
    page: int
    page_size: int
