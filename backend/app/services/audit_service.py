import datetime
import hashlib
import json
import secrets
from collections.abc import Callable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.base import utc_now
from app.models.audit_log import AuditLogEntry
from app.schemas.audit import (
    AuditAction,
    AuditFailureType,
    AuditLogEntryView,
    AuditVerificationResult,
    PaginatedAuditLogResponse,
)

GENESIS_HASH: str = hashlib.sha256(b"MEDSUPPLY_MODULE06_AUDIT_GENESIS_V1").hexdigest()
_SENSITIVE_KEY_MARKERS: frozenset[str] = frozenset(
    {"password", "password_hash", "secret", "jwt", "token", "csrf", "cookie", "api_key"}
)

AuditScalar = str | int | float | bool | None
AuditState = dict[str, AuditScalar]


class AuditImmutableError(PermissionError):
    """Raised if any application code attempts to mutate or delete audit entries."""


def _sanitize_state(state: AuditState | None) -> AuditState:
    if not state:
        return {}
    clean: AuditState = {}
    for key in sorted(state):
        low = key.lower()
        val = state[key]
        if any(marker in low for marker in _SENSITIVE_KEY_MARKERS):
            clean[key] = "[REDACTED]"
        elif isinstance(val, float):
            clean[key] = round(val, 6)
        else:
            clean[key] = val
    return clean


def canonicalize_json(obj: object) -> str:
    """Serialize data stably with sorted keys, UTF-8, explicit nulls, and zero whitespace."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def build_audit_canonical_payload(
    *,
    sequence_number: int,
    event_id: str,
    actor_user_id: str | None,
    actor_role: str,
    action: str,
    entity_type: str,
    entity_id: str,
    previous_status: str | None,
    new_status: str | None,
    reason: str | None,
    event_timestamp_iso: str,
    request_id: str,
    idempotency_key: str | None,
    before_state_json: str,
    after_state_json: str,
    previous_hash: str,
) -> str:
    """Construct exact canonical string hashed by SHA-256 for chain verification."""
    payload = {
        "sequence_number": sequence_number,
        "event_id": event_id,
        "actor_user_id": actor_user_id,
        "actor_role": actor_role,
        "action": action,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "previous_status": previous_status,
        "new_status": new_status,
        "reason": reason,
        "event_timestamp_iso": event_timestamp_iso,
        "request_id": request_id,
        "idempotency_key": idempotency_key,
        "before_state_json": before_state_json,
        "after_state_json": after_state_json,
        "previous_hash": previous_hash,
    }
    return canonicalize_json(payload)


def compute_audit_hash(canonical_payload: str) -> str:
    """Return SHA-256 hex digest over canonical audit payload."""
    return hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()


def append_audit_event(
    session: Session,
    *,
    actor_user_id: str | None,
    actor_role: str,
    action: AuditAction,
    entity_type: str,
    entity_id: str,
    previous_status: str | None,
    new_status: str | None,
    reason: str | None,
    request_id: str,
    idempotency_key: str | None = None,
    before_state: AuditState | None = None,
    after_state: AuditState | None = None,
    clock: Callable[[], datetime.datetime] | None = None,
) -> AuditLogEntry:
    """Append one hash-chained audit entry inside the active transaction without committing."""
    now = (clock or utc_now)().astimezone(datetime.UTC)
    ts_iso = now.isoformat()

    last_entry = session.scalar(
        select(AuditLogEntry).order_by(AuditLogEntry.sequence_number.desc()).limit(1)
    )
    if last_entry is None:
        next_seq = 1
        prev_hash = GENESIS_HASH
    else:
        next_seq = last_entry.sequence_number + 1
        prev_hash = last_entry.current_hash

    event_id = f"AUD-{next_seq:08d}-{secrets.token_hex(6).upper()}"
    before_json = canonicalize_json(_sanitize_state(before_state))
    after_json = canonicalize_json(_sanitize_state(after_state))
    canonical = build_audit_canonical_payload(
        sequence_number=next_seq,
        event_id=event_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action=action.value,
        entity_type=entity_type,
        entity_id=entity_id,
        previous_status=previous_status,
        new_status=new_status,
        reason=reason,
        event_timestamp_iso=ts_iso,
        request_id=request_id,
        idempotency_key=idempotency_key,
        before_state_json=before_json,
        after_state_json=after_json,
        previous_hash=prev_hash,
    )
    curr_hash = compute_audit_hash(canonical)
    entry = AuditLogEntry(
        sequence_number=next_seq,
        event_id=event_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action=action.value,
        entity_type=entity_type,
        entity_id=entity_id,
        previous_status=previous_status,
        new_status=new_status,
        reason=reason,
        event_timestamp_iso=ts_iso,
        request_id=request_id,
        idempotency_key=idempotency_key,
        before_state_json=before_json,
        after_state_json=after_json,
        previous_hash=prev_hash,
        current_hash=curr_hash,
    )
    session.add(entry)
    session.flush()
    return entry


def verify_audit_chain(
    session: Session,
    *,
    clock: Callable[[], datetime.datetime] | None = None,
) -> AuditVerificationResult:
    """Verify full SHA-256 chain continuity read-only without mutating any records."""
    verified_at = (clock or utc_now)().astimezone(datetime.UTC).isoformat()
    expected_seq = 1
    expected_prev_hash = GENESIS_HASH
    checked = 0
    last_good_seq: int | None = None
    last_good_hash: str | None = None

    stmt = (
        select(AuditLogEntry)
        .order_by(AuditLogEntry.sequence_number.asc())
        .execution_options(populate_existing=True)
    )
    for entry in session.scalars(stmt):
        checked += 1
        if entry.sequence_number != expected_seq:
            return AuditVerificationResult(
                verified=False,
                total_entries_checked=checked,
                first_invalid_sequence=expected_seq,
                verification_failure_type=AuditFailureType.SEQUENCE_GAP,
                chain_head_hash=last_good_hash,
                last_verified_sequence=last_good_seq,
                verification_timestamp=verified_at,
            )

        if entry.previous_hash != expected_prev_hash:
            fail_type = (
                AuditFailureType.INVALID_GENESIS_LINK
                if expected_seq == 1
                else AuditFailureType.BROKEN_PREVIOUS_HASH
            )
            return AuditVerificationResult(
                verified=False,
                total_entries_checked=checked,
                first_invalid_sequence=entry.sequence_number,
                verification_failure_type=fail_type,
                chain_head_hash=last_good_hash,
                last_verified_sequence=last_good_seq,
                verification_timestamp=verified_at,
            )

        reconstructed = build_audit_canonical_payload(
            sequence_number=entry.sequence_number,
            event_id=entry.event_id,
            actor_user_id=entry.actor_user_id,
            actor_role=entry.actor_role,
            action=entry.action,
            entity_type=entry.entity_type,
            entity_id=entry.entity_id,
            previous_status=entry.previous_status,
            new_status=entry.new_status,
            reason=entry.reason,
            event_timestamp_iso=entry.event_timestamp_iso,
            request_id=entry.request_id,
            idempotency_key=entry.idempotency_key,
            before_state_json=entry.before_state_json,
            after_state_json=entry.after_state_json,
            previous_hash=entry.previous_hash,
        )
        computed_hash = compute_audit_hash(reconstructed)
        if computed_hash != entry.current_hash:
            return AuditVerificationResult(
                verified=False,
                total_entries_checked=checked,
                first_invalid_sequence=entry.sequence_number,
                verification_failure_type=AuditFailureType.HASH_MISMATCH,
                chain_head_hash=last_good_hash,
                last_verified_sequence=last_good_seq,
                verification_timestamp=verified_at,
            )

        last_good_seq = entry.sequence_number
        last_good_hash = entry.current_hash
        expected_prev_hash = entry.current_hash
        expected_seq += 1

    return AuditVerificationResult(
        verified=True,
        total_entries_checked=checked,
        first_invalid_sequence=None,
        verification_failure_type=None,
        chain_head_hash=last_good_hash,
        last_verified_sequence=last_good_seq,
        verification_timestamp=verified_at,
    )


def list_audit_events(
    session: Session,
    *,
    page: int = 1,
    page_size: int = 50,
) -> PaginatedAuditLogResponse:
    """Return bounded paginated audit entries (newest sequence first)."""
    total = int(session.scalar(select(func.count()).select_from(AuditLogEntry)) or 0)
    offset = (page - 1) * page_size
    rows = session.scalars(
        select(AuditLogEntry)
        .order_by(AuditLogEntry.sequence_number.desc())
        .offset(offset)
        .limit(page_size)
    ).all()
    return PaginatedAuditLogResponse(
        items=tuple(AuditLogEntryView.model_validate(row) for row in rows),
        total=total,
        page=page,
        page_size=page_size,
    )


def get_audit_event(session: Session, *, event_id: str) -> AuditLogEntryView | None:
    """Fetch a single audit event by canonical ``event_id``."""
    row = session.scalar(select(AuditLogEntry).where(AuditLogEntry.event_id == event_id))
    return AuditLogEntryView.model_validate(row) if row is not None else None
