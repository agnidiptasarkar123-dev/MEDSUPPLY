import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.core.security.permissions import UserRole


class LoginRequest(BaseModel):
    """Credential submission payload."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=1024)
    remember_me: bool = False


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
    display_name: str | None = None
    job_title: str | None = None
    sandbox_id: str | None = None
    expires_at: datetime.datetime | None = None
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


class DemoPortalInfo(BaseModel):
    """Public catalog entry describing an isolated demonstration portal."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    role: UserRole
    title: str
    job_title: str
    description: str
    landing_route: str


class DemoConfigResponse(BaseModel):
    """Server-enforced public demo availability indicator and role portal options."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    demo_mode: bool
    environment_badge: str
    ttl_minutes: int
    role_label: str
    portals: tuple[DemoPortalInfo, ...] = ()


class DemoAccessRequest(BaseModel):
    """Optional role & regeneration handle requested from unified login page."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    role: UserRole = UserRole.DEMO_REVIEWER
    regeneration_token: str | None = Field(default=None, max_length=512)


class DemoAccessCredentialsResponse(BaseModel):
    """Short-lived isolated demo portal credentials (returned once, no-store)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    display_name: str
    job_title: str
    username: str
    password: str
    role: UserRole
    assigned_facility_id: str | None = None
    sandbox_id: str | None = None
    landing_route: str = "/"
    environment_badge: str
    expires_at: datetime.datetime
    ttl_seconds: int
    regeneration_token: str = ""
