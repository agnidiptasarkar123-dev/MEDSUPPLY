import datetime
import hashlib
import secrets
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.base import ensure_utc, utc_now
from app.models.idempotency import IdempotencyRecord
from app.services.audit_service import canonicalize_json
from app.services.exceptions import WorkflowConflictError


@dataclass(frozen=True, slots=True)
class IdempotencyReplay:
    """Stored response recovered safely for a matching idempotent retry."""

    status_code: int
    response_body_json: str


def compute_request_fingerprint(payload: object) -> str:
    """Hash canonical request body via SHA-256 to detect conflicting key reuse."""
    return hashlib.sha256(canonicalize_json(payload).encode("utf-8")).hexdigest()


def check_idempotency(
    session: Session,
    *,
    user_id: str,
    endpoint: str,
    idempotency_key: str,
    request_fingerprint: str,
) -> IdempotencyReplay | None:
    """Replay response for identical active key+payload or reject conflicting reuse."""
    existing = session.scalar(
        select(IdempotencyRecord).where(
            IdempotencyRecord.user_id == user_id,
            IdempotencyRecord.endpoint == endpoint,
            IdempotencyRecord.idempotency_key == idempotency_key,
        )
    )
    if existing is None:
        return None
    if ensure_utc(existing.expires_at) <= utc_now():
        session.delete(existing)
        session.flush()
        return None
    if existing.request_fingerprint != request_fingerprint:
        raise WorkflowConflictError(
            code="IDEMPOTENCY_CONFLICT",
            message="Idempotency-Key was reused with a different request payload.",
            details={"endpoint": endpoint},
        )
    return IdempotencyReplay(
        status_code=existing.response_status_code,
        response_body_json=existing.response_body_json,
    )


def save_idempotency_record(
    session: Session,
    *,
    user_id: str,
    endpoint: str,
    idempotency_key: str,
    request_fingerprint: str,
    status_code: int,
    response_body_json: str,
    ttl_hours: int = 24,
) -> IdempotencyRecord:
    """Persist idempotency record inside caller's atomic transaction."""
    now = utc_now()
    rec = IdempotencyRecord(
        id=f"IDEM-{secrets.token_hex(8).upper()}",
        idempotency_key=idempotency_key,
        user_id=user_id,
        endpoint=endpoint,
        request_fingerprint=request_fingerprint,
        response_status_code=status_code,
        response_body_json=response_body_json,
        created_at=now,
        expires_at=now + datetime.timedelta(hours=ttl_hours),
    )
    session.add(rec)
    session.flush()
    return rec
