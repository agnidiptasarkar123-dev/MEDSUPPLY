from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class AuditAction(StrEnum):
    """Standardized audit event types matching Section 25."""

    USER_CREATED = "USER_CREATED"
    USER_UPDATED = "USER_UPDATED"
    USER_DEACTIVATED = "USER_DEACTIVATED"
    USER_ROLE_CHANGED = "USER_ROLE_CHANGED"
    USER_SESSIONS_REVOKED = "USER_SESSIONS_REVOKED"
    REGISTRATION_SUBMITTED = "REGISTRATION_SUBMITTED"
    REGISTRATION_EMAIL_VERIFIED = "REGISTRATION_EMAIL_VERIFIED"
    REGISTRATION_INFO_REQUESTED = "REGISTRATION_INFO_REQUESTED"
    REGISTRATION_APPROVED = "REGISTRATION_APPROVED"
    REGISTRATION_REJECTED = "REGISTRATION_REJECTED"
    REGISTRATION_CANCELLED = "REGISTRATION_CANCELLED"
    LOGIN_SUCCEEDED = "LOGIN_SUCCEEDED"
    LOGIN_FAILED = "LOGIN_FAILED"
    LOGOUT = "LOGOUT"
    PASSWORD_CHANGED = "PASSWORD_CHANGED"
    TRANSFER_REQUEST_CREATED = "TRANSFER_REQUEST_CREATED"
    TRANSFER_APPROVED = "TRANSFER_APPROVED"
    TRANSFER_REJECTED = "TRANSFER_REJECTED"
    TRANSFER_DISPATCHED_SIMULATED = "TRANSFER_DISPATCHED_SIMULATED"
    TRANSFER_RECEIVED_SIMULATED = "TRANSFER_RECEIVED_SIMULATED"
    PROCUREMENT_APPROVED = "PROCUREMENT_APPROVED"
    PROCUREMENT_REJECTED = "PROCUREMENT_REJECTED"
    PROCUREMENT_ORDERED_SIMULATED = "PROCUREMENT_ORDERED_SIMULATED"
    PROCUREMENT_RECEIVED_SIMULATED = "PROCUREMENT_RECEIVED_SIMULATED"
    WORKFLOW_REVALIDATION_FAILED = "WORKFLOW_REVALIDATION_FAILED"
    WORKFLOW_CONFLICT = "WORKFLOW_CONFLICT"
    SIMULATOR_RESET = "SIMULATOR_RESET"
    SETTINGS_UPDATED = "SETTINGS_UPDATED"
    SECURITY_POLICY_REJECTION = "SECURITY_POLICY_REJECTION"


class AuditFailureType(StrEnum):
    """Tamper-evident failure classifications reported by chain verification."""

    HASH_MISMATCH = "HASH_MISMATCH"
    BROKEN_PREVIOUS_HASH = "BROKEN_PREVIOUS_HASH"
    SEQUENCE_GAP = "SEQUENCE_GAP"
    INVALID_GENESIS_LINK = "INVALID_GENESIS_LINK"


class AuditLogEntryView(BaseModel):
    """Read-only API representation of one hash-chained audit event."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    sequence_number: int
    event_id: str
    actor_user_id: str | None
    actor_role: str
    action: str
    entity_type: str
    entity_id: str
    previous_status: str | None
    new_status: str | None
    reason: str | None
    event_timestamp_iso: str
    request_id: str
    idempotency_key: str | None
    before_state_json: str
    after_state_json: str
    previous_hash: str
    current_hash: str


class PaginatedAuditLogResponse(BaseModel):
    """Paginated audit trail query result."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    items: tuple[AuditLogEntryView, ...]
    total: int
    page: int
    page_size: int


class AuditVerificationResult(BaseModel):
    """Read-only tamper-evident chain verification summary."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    verified: bool
    total_entries_checked: int
    first_invalid_sequence: int | None
    verification_failure_type: AuditFailureType | None
    chain_head_hash: str | None
    last_verified_sequence: int | None
    verification_timestamp: str
