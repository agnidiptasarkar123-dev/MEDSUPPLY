import datetime
import hashlib
import json
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Protocol, TypeGuard

from app.engine.reporting.constants import (
    FLOAT_TOLERANCE,
    SENSITIVE_KEY_MARKERS,
    ComparisonPolarity,
    DeltaAssessment,
)


class _ShareRecordLike(Protocol):
    @property
    def supply_share(self) -> float: ...


def resolve_medicine_hhi(
    shares: Sequence[_ShareRecordLike],
    network_hhi_map: Mapping[str, float | None],
    medicine_id: str,
) -> float | None:
    """Return authoritative Module 08 HHI or compute from normalized comparable shares."""
    if medicine_id in network_hhi_map:
        return network_hhi_map[medicine_id]
    if not shares:
        return None
    total_share = sum(s.supply_share for s in shares)
    if abs(total_share - 1.0) > 1e-4:
        return None
    return round(sum(s.supply_share**2 for s in shares), 6)


_JWT_LIKE_PATTERN = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")
_SECRET_VALUE_MARKERS: tuple[str, ...] = (
    "$argon2",
    "bearer ",
    "password_hash",
    "-----begin ",
)


class ReportingValidationError(ValueError):
    """Raised when reporting inputs, filters, pagination, or contracts violate invariants."""


class ReportingCompatibilityError(ValueError):
    """Raised when comparing or combining incompatible snapshots, dates, or versions."""


class ReportingAuthorizationError(PermissionError):
    """Raised when a report request attempts to access unauthorized facilities or audit scope."""


class ReportingSecurityError(ValueError):
    """Raised when secret material, JWTs, or forbidden fields reach a reporting contract."""


def is_object_mapping(value: object) -> TypeGuard[Mapping[object, object]]:
    """Type guard narrowing arbitrary objects to read-only mappings."""
    return isinstance(value, Mapping)


def is_object_sequence(value: object) -> TypeGuard[Sequence[object]]:
    """Type guard narrowing sequence containers while excluding strings and bytes."""
    return isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray))


def validate_text_id(value: object, field_name: str, *, max_length: int = 256) -> str:
    """Validate non-blank bounded identifier text rejecting booleans and control gaps."""
    if not isinstance(value, str):
        raise ReportingValidationError(f"{field_name} must be a non-empty string.")
    cleaned = value.strip()
    if not cleaned:
        raise ReportingValidationError(f"{field_name} cannot be blank.")
    if len(cleaned) > max_length:
        raise ReportingValidationError(
            f"{field_name} exceeds maximum allowed length of {max_length} characters."
        )
    return cleaned


def validate_optional_text_id(
    value: object,
    field_name: str,
    *,
    max_length: int = 256,
) -> str | None:
    """Validate optional non-blank text identifier."""
    if value is None:
        return None
    return validate_text_id(value, field_name, max_length=max_length)


def validate_date_value(value: object, field_name: str) -> datetime.date:
    """Validate strict calendar dates without silently casting datetimes."""
    if isinstance(value, datetime.datetime):
        raise ReportingValidationError(
            f"{field_name} must be a datetime.date (ISO YYYY-MM-DD), not datetime."
        )
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, str):
        try:
            return datetime.date.fromisoformat(value.strip())
        except ValueError as exc:
            raise ReportingValidationError(
                f"{field_name} must be a valid ISO date string, got {value!r}."
            ) from exc
    raise ReportingValidationError(f"{field_name} must be a datetime.date.")


def validate_date_span(start_date: datetime.date, end_date: datetime.date) -> None:
    """Ensure reporting or observation period boundaries satisfy start <= end."""
    if start_date > end_date:
        raise ReportingValidationError(
            f"Period start date ({start_date.isoformat()}) cannot exceed "
            f"end date ({end_date.isoformat()})."
        )


def validate_positive_int(
    value: object,
    field_name: str,
    *,
    max_value: int | None = None,
) -> int:
    """Validate strictly positive integer rejecting booleans."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ReportingValidationError(f"{field_name} must be an integer > 0.")
    if value <= 0:
        raise ReportingValidationError(f"{field_name} must be > 0, got {value}.")
    if max_value is not None and value > max_value:
        raise ReportingValidationError(f"{field_name} cannot exceed {max_value}, got {value}.")
    return value


def validate_non_negative_int(
    value: object,
    field_name: str,
    *,
    max_value: int | None = None,
) -> int:
    """Validate non-negative integer rejecting booleans."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ReportingValidationError(f"{field_name} must be an integer >= 0.")
    if value < 0:
        raise ReportingValidationError(f"{field_name} cannot be negative, got {value}.")
    if max_value is not None and value > max_value:
        raise ReportingValidationError(f"{field_name} cannot exceed {max_value}, got {value}.")
    return value


def validate_finite_float(
    value: object,
    field_name: str,
    *,
    min_value: float | None = None,
    max_value: float | None = None,
) -> float:
    """Validate finite numeric value rejecting booleans, NaN, and Inf."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ReportingValidationError(f"{field_name} must be a finite numeric value.")
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ReportingValidationError(f"{field_name} must be finite, got {value!r}.")
    if min_value is not None and parsed < min_value:
        raise ReportingValidationError(f"{field_name} must be >= {min_value}, got {parsed}.")
    if max_value is not None and parsed > max_value:
        raise ReportingValidationError(f"{field_name} must be <= {max_value}, got {parsed}.")
    return parsed


def ensure_unique_ids(items: Iterable[str], label: str) -> None:
    """Reject duplicate identifiers inside snapshot collections."""
    seen: set[str] = set()
    for item in items:
        if item in seen:
            raise ReportingValidationError(f"Duplicate {label} detected: {item!r}.")
        seen.add(item)


def verify_no_sensitive_value(text: str, field_name: str) -> None:
    """Reject credential hashes, JWTs, bearer headers, and private keys."""
    lowered = text.lower()
    if _JWT_LIKE_PATTERN.search(text):
        raise ReportingSecurityError(
            f"Forbidden JWT-like token detected inside reporting field {field_name!r}."
        )
    for marker in _SECRET_VALUE_MARKERS:
        if marker in lowered:
            raise ReportingSecurityError(
                f"Forbidden secret material ({marker.strip()}) detected in {field_name!r}."
            )


def verify_no_sensitive_keys(obj: object, *, path: str = "root") -> None:
    """Recursively reject secret field keys or JWT/hash values in nested metadata."""
    if is_object_mapping(obj):
        for raw_key, child in obj.items():
            key_text = str(raw_key)
            key_norm = key_text.strip().lower()
            if key_norm in SENSITIVE_KEY_MARKERS or any(
                marker in key_norm
                for marker in (
                    "password",
                    "secret",
                    "token",
                    "cookie",
                    "csrf",
                    "session_id",
                    "authorization",
                    "api_key",
                    "private_key",
                )
            ):
                raise ReportingSecurityError(
                    f"Forbidden sensitive key {key_text!r} found at {path}.{key_text}."
                )
            verify_no_sensitive_keys(child, path=f"{path}.{key_text}")
        return
    if is_object_sequence(obj):
        for idx, item in enumerate(obj):
            verify_no_sensitive_keys(item, path=f"{path}[{idx}]")
        return
    if isinstance(obj, str):
        verify_no_sensitive_value(obj, path)


def safe_divide(numerator: float, denominator: float) -> float | None:
    """Compute division safely, returning None when the denominator is zero or non-finite."""
    if not (math.isfinite(numerator) and math.isfinite(denominator)):
        return None
    if abs(denominator) <= FLOAT_TOLERANCE:
        return None
    return numerator / denominator


def compute_delta_values(
    current: float | None,
    previous: float | None,
    polarity: ComparisonPolarity,
) -> tuple[float | None, float | None, DeltaAssessment]:
    """Compute absolute delta, safe percentage delta, and interpreted polarity assessment."""
    if current is None or previous is None:
        return None, None, DeltaAssessment.UNDEFINED
    if not (math.isfinite(current) and math.isfinite(previous)):
        return None, None, DeltaAssessment.UNDEFINED

    abs_delta = round(current - previous, 6)
    pct_delta: float | None = None
    if abs(previous) > FLOAT_TOLERANCE:
        pct_delta = round((abs_delta / abs(previous)) * 100.0, 4)

    if abs(abs_delta) <= FLOAT_TOLERANCE:
        return 0.0, pct_delta, DeltaAssessment.UNCHANGED

    if polarity == ComparisonPolarity.CONTEXTUAL:
        return abs_delta, pct_delta, DeltaAssessment.CONTEXTUAL_CHANGE

    if polarity == ComparisonPolarity.LOWER_IS_BETTER:
        assessment = DeltaAssessment.IMPROVED if abs_delta < 0.0 else DeltaAssessment.REGRESSED
    else:
        assessment = DeltaAssessment.IMPROVED if abs_delta > 0.0 else DeltaAssessment.REGRESSED
    return abs_delta, pct_delta, assessment


def canonicalize_for_hash(value: object) -> object:
    """Convert dates, enums, mappings, and sequences deterministically for SHA-256."""
    if isinstance(value, datetime.date):
        return value.isoformat()
    if is_object_mapping(value):
        return {
            str(k): canonicalize_for_hash(value[k])
            for k in sorted(value.keys(), key=lambda x: str(x))
        }
    if is_object_sequence(value):
        return [canonicalize_for_hash(item) for item in value]
    if isinstance(value, set):
        return sorted((canonicalize_for_hash(item) for item in value), key=str)
    return value


def compute_canonical_sha256(prefix: str, payload: object, *, hex_length: int = 16) -> str:
    """Produce a deterministic prefixed SHA-256 identifier over canonical JSON."""
    serialized = json.dumps(
        canonicalize_for_hash(payload),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=str,
    )
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:hex_length].upper()
    return f"{prefix}-{digest}"
