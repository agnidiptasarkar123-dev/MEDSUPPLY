import datetime
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.security.permissions import UserRole
from app.models.registration import RegistrationStatus

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_ALLOWED_REQUEST_ROLES = (
    UserRole.VIEWER,
    UserRole.PHARMACIST,
    UserRole.SUPPLY_MANAGER,
    UserRole.ADMIN,
)


class CreateRegistrationRequest(BaseModel):
    """Public self-signup access request requiring Admin review before activation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    full_name: str = Field(min_length=2, max_length=128)
    work_email: str = Field(min_length=5, max_length=256)
    password: str = Field(min_length=12, max_length=1024)
    job_title: str = Field(min_length=2, max_length=128)
    organization: str = Field(min_length=2, max_length=160)
    requested_role: UserRole = UserRole.VIEWER
    requested_facility_id: str | None = Field(default=None, max_length=64)
    explanation: str | None = Field(default=None, max_length=1000)
    submit_as_draft: bool = False
    require_email_verification: bool = False

    @field_validator("work_email")
    @classmethod
    def _validate_email(cls, val: str) -> str:
        cleaned = val.strip().lower()
        if not _EMAIL_RE.match(cleaned):
            raise ValueError("Enter a valid work email address.")
        return cleaned

    @field_validator("requested_role")
    @classmethod
    def _validate_requested_role(cls, val: UserRole) -> UserRole:
        if val not in _ALLOWED_REQUEST_ROLES:
            raise ValueError(
                "Requested role must be one of VIEWER, PHARMACIST, SUPPLY_MANAGER, or ADMIN."
            )
        return val


class RegistrationStatusLookupRequest(BaseModel):
    """Applicant lookup/update credential pairing request_id and issued lookup_secret."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    lookup_secret: str = Field(min_length=8, max_length=256)
    action: str = Field(
        default="STATUS",
        pattern="^(STATUS|SUBMIT|VERIFY_EMAIL|RESPOND_INFO|CANCEL)$",
    )
    verification_code: str | None = Field(default=None, max_length=128)
    followup_note: str | None = Field(default=None, max_length=1000)


class ApproveRegistrationRequest(BaseModel):
    """Explicit Administrator approval payload confirming final granted role and facility scope."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    confirm_authorized: bool = True
    assigned_role: UserRole
    assigned_facility_id: str | None = Field(default=None, max_length=64)
    reason: str = Field(min_length=5, max_length=500)
    expected_version: int = Field(ge=1)

    @field_validator("assigned_role")
    @classmethod
    def _validate_assigned_role(cls, val: UserRole) -> UserRole:
        if val not in _ALLOWED_REQUEST_ROLES:
            raise ValueError(
                "Assigned role must be one of VIEWER, PHARMACIST, SUPPLY_MANAGER, or ADMIN."
            )
        return val


class RejectRegistrationRequest(BaseModel):
    """Explicit Administrator rejection payload requiring an auditable reason."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    reason: str = Field(min_length=5, max_length=500)
    expected_version: int = Field(ge=1)


class RequestMoreInfoRequest(BaseModel):
    """Administrator prompt keeping the registration pending while requesting clarification."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    prompt: str = Field(min_length=5, max_length=500)
    expected_version: int = Field(ge=1)


class RegistrationPublicView(BaseModel):
    """Safe persisted view omitting password hashes and verification digests."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    id: str
    full_name: str
    work_email: str
    requested_username: str
    job_title: str
    organization: str
    requested_role: str
    requested_facility_id: str | None
    explanation: str | None
    status: RegistrationStatus
    email_verified: bool
    email_delivery_mode: str
    more_info_prompt: str | None
    applicant_followup_note: str | None
    approved_role: str | None
    approved_facility_id: str | None
    decision_reason: str | None
    decided_by_user_id: str | None
    decided_at: datetime.datetime | None
    created_user_id: str | None
    sandbox_id: str | None
    expires_at: datetime.datetime | None
    created_at: datetime.datetime
    updated_at: datetime.datetime
    version: int


class RegistrationSubmissionReceipt(BaseModel):
    """Response returned once after submitting a new registration request."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    registration: RegistrationPublicView
    lookup_secret: str
    verification_code: str | None = None
    notice: str


class PaginatedRegistrationsResponse(BaseModel):
    """Paginated administrator access request queue."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    items: tuple[RegistrationPublicView, ...]
    total: int
    page: int
    page_size: int
