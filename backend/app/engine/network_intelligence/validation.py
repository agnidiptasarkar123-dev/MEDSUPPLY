import datetime
import hashlib
import json
import math
from collections.abc import Mapping
from typing import TypeGuard

from app.engine.digital_twin.fingerprints import canonicalize_json_value
from app.engine.network_intelligence.constants import (
    FLOAT_TOLERANCE,
    SENSITIVE_KEY_MARKERS,
)


class NetworkIntelligenceValidationError(ValueError):
    """Raised when input contracts, dates, identifiers, or invariants fail validation."""


class NetworkIntelligenceIsolationError(ValueError):
    """Raised when forbidden credentials, tokens, or sensitive workflow fields appear."""


class NetworkIntelligenceInvariantError(RuntimeError):
    """Raised when internal deterministic invariants or conservation rules are violated."""


def validate_text_id(value: object, field_name: str, *, max_length: int = 256) -> str:
    """Validate that ``value`` is a non-empty, stripped identifier string."""
    if not isinstance(value, str):
        raise NetworkIntelligenceValidationError(f"{field_name} must be a string.")
    cleaned = value.strip()
    if not cleaned:
        raise NetworkIntelligenceValidationError(f"{field_name} cannot be blank.")
    if len(cleaned) > max_length:
        raise NetworkIntelligenceValidationError(
            f"{field_name} length ({len(cleaned)}) exceeds maximum {max_length}."
        )
    return cleaned


def validate_optional_text_id(
    value: object, field_name: str, *, max_length: int = 256
) -> str | None:
    """Validate an optional string identifier, preserving ``None`` cleanly."""
    if value is None:
        return None
    return validate_text_id(value, field_name, max_length=max_length)


def validate_date_value(value: object, field_name: str) -> datetime.date:
    """Validate a strict ``datetime.date`` value (rejecting datetimes and non-dates)."""
    if isinstance(value, datetime.datetime) or not isinstance(value, datetime.date):
        raise NetworkIntelligenceValidationError(f"{field_name} must be a valid datetime.date.")
    return value


def validate_date_span(start_date: datetime.date, end_date: datetime.date) -> None:
    """Ensure an inclusive observation/analysis date range is ordered chronologically."""
    if end_date < start_date:
        raise NetworkIntelligenceValidationError(
            f"end_date ({end_date.isoformat()}) cannot precede "
            f"start_date ({start_date.isoformat()})."
        )


def validate_non_negative_int(
    value: object, field_name: str, *, max_value: int = 10_000_000
) -> int:
    """Validate an integer >= 0 (strictly rejecting bools and out-of-range numbers)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise NetworkIntelligenceValidationError(f"{field_name} must be an integer.")
    if value < 0 or value > max_value:
        raise NetworkIntelligenceValidationError(
            f"{field_name} ({value}) must be within [0, {max_value}]."
        )
    return value


def validate_positive_int(value: object, field_name: str, *, max_value: int = 10_000_000) -> int:
    """Validate an integer >= 1 (strictly rejecting bools and zero/negative values)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise NetworkIntelligenceValidationError(f"{field_name} must be an integer.")
    if value < 1 or value > max_value:
        raise NetworkIntelligenceValidationError(
            f"{field_name} ({value}) must be within [1, {max_value}]."
        )
    return value


def validate_finite_float(
    value: object,
    field_name: str,
    *,
    min_value: float = 0.0,
    max_value: float = 1e12,
) -> float:
    """Validate a finite numeric scalar within closed ``[min_value, max_value]``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise NetworkIntelligenceValidationError(f"{field_name} must be a real number.")
    parsed = float(value)
    if not math.isfinite(parsed):
        raise NetworkIntelligenceValidationError(f"{field_name} must be finite.")
    if parsed + FLOAT_TOLERANCE < min_value or parsed - FLOAT_TOLERANCE > max_value:
        raise NetworkIntelligenceValidationError(
            f"{field_name} ({parsed}) must fall within [{min_value}, {max_value}]."
        )
    return min(max(parsed, min_value), max_value)


def validate_unit_interval_float(value: object, field_name: str) -> float:
    """Validate a finite probability/share float in ``[0.0, 1.0]``."""
    return validate_finite_float(value, field_name, min_value=0.0, max_value=1.0)


def ensure_unique_ids(values: list[str] | tuple[str, ...], entity_label: str) -> None:
    """Reject duplicate identifiers with an explicit error message."""
    seen: set[str] = set()
    for item in values:
        if item in seen:
            raise NetworkIntelligenceValidationError(
                f"Duplicate {entity_label} identifier detected: {item!r}."
            )
        seen.add(item)


def verify_no_sensitive_value(value: str, field_name: str) -> None:
    """Block accidental leakage of JWTs, secrets, passwords, or session credentials."""
    lowered = value.lower()
    if any(marker in lowered for marker in ("bearer ", "eyj", "password", "secret", "csrf")):
        raise NetworkIntelligenceIsolationError(
            f"Forbidden credential-like content detected in {field_name!r}."
        )


def _is_object_mapping(obj: object) -> TypeGuard[Mapping[object, object]]:
    """Narrow arbitrary objects to mappings with ``object`` keys/values."""
    return isinstance(obj, Mapping)


def _is_object_sequence(obj: object) -> TypeGuard[list[object] | tuple[object, ...]]:
    """Narrow arbitrary objects to list or tuple containers."""
    return isinstance(obj, (list, tuple))


def verify_no_sensitive_keys(payload: object) -> None:
    """Recursively reject forbidden credential/auth keys anywhere in dict/list inputs."""
    if _is_object_mapping(payload):
        for raw_key, nested in payload.items():
            key_lower = str(raw_key).lower()
            if any(marker in key_lower for marker in SENSITIVE_KEY_MARKERS):
                raise NetworkIntelligenceIsolationError(
                    f"Forbidden sensitive key {str(raw_key)!r} detected in Module 08 input."
                )
            verify_no_sensitive_keys(nested)
    elif _is_object_sequence(payload):
        for item in payload:
            verify_no_sensitive_keys(item)


def compute_canonical_sha256(payload: object, *, prefix: str, length: int = 16) -> str:
    """Compute a deterministic canonical SHA-256 identifier with the requested prefix."""
    canonical = canonicalize_json_value(payload)
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:length].upper()
    return f"{prefix}-{digest}"


def safe_divide(numerator: float, denominator: float) -> float | None:
    """Return ``numerator / denominator`` or ``None`` when denominator is effectively zero."""
    if abs(denominator) <= FLOAT_TOLERANCE:
        return None
    return numerator / denominator
