import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.core.security.permissions import UserRole


class LoginRequest(BaseModel):
    """Credential submission payload."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=1024)


class ChangePasswordRequest(BaseModel):
    """Authenticated password change payload triggering session invalidation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=12, max_length=1024)


class AuthenticatedUserView(BaseModel):
    """Public user representation returned by ``/auth/me`` and ``/auth/login``."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    id: str
    username: str
    role: UserRole
    assigned_facility_id: str | None
    is_active: bool
    token_version: int
    version: int


class CSRFTokenResponse(BaseModel):
    """CSRF token issued cleanly via ``GET /api/v1/auth/csrf``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    csrf_token: str


class LogoutResponse(BaseModel):
    """Session termination confirmation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    logged_out: bool
    revoked_session_id: str | None
    revoked_at: datetime.datetime
