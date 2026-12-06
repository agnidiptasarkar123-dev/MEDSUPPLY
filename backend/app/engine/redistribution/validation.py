import datetime
import math
from collections.abc import Sequence

from app.engine.expiry.validation import validate_daily_forecasts
from app.engine.forecasting.domain import DailyForecastPoint
from app.engine.forecasting.validation import (
    ForecastValidationError,
    validate_date_value,
    validate_non_empty_text,
    validate_non_negative_int,
)


class RedistributionValidationError(ForecastValidationError):
    """Raised when regional redistribution inputs fail validation."""


class RedistributionInvariantError(RuntimeError):
    """Raised when post-allocation network conservation or safety invariants fail."""


def validate_positive_int(value: object, field_name: str) -> int:
    """Validate that a value is a strict positive integer (> 0, non-bool).

    Args:
        value: Input value to validate.
        field_name: Field name for error messages.

    Returns:
        Validated positive integer.

    Raises:
        RedistributionValidationError: If not a positive integer.
    """
    validated = validate_non_negative_int(value, field_name)
    if validated <= 0:
        raise RedistributionValidationError(
            f"{field_name} must be positive (> 0), got {validated}."
        )
    return validated


def validate_non_negative_finite_z(value: object, field_name: str) -> float:
    """Validate that a service factor / buffer multiplier is finite and non-negative.

    Args:
        value: Candidate multiplier.
        field_name: Field name for error messages.

    Returns:
        Validated finite non-negative float.

    Raises:
        RedistributionValidationError: If invalid, non-finite, or negative.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RedistributionValidationError(
            f"{field_name} must be a finite number, got {type(value).__name__}."
        )
    numeric = float(value)
    if not math.isfinite(numeric) or numeric < 0.0:
        raise RedistributionValidationError(
            f"{field_name} must be finite and non-negative, got {value!r}."
        )
    return numeric


def validate_forecast_window_coverage(
    daily_forecasts: Sequence[DailyForecastPoint],
    *,
    start_date: datetime.date,
    end_date: datetime.date,
) -> bool:
    """Return True if validated forecasts contain every calendar day in ``[start_date, end_date]``.

    Args:
        daily_forecasts: Module 01 daily forecast points.
        start_date: Inclusive start date.
        end_date: Inclusive end date.

    Returns:
        ``True`` if every calendar date in ``[start_date, end_date]`` is covered.
    """
    ref_start = validate_date_value(start_date, "start_date")
    ref_end = validate_date_value(end_date, "end_date")
    if ref_end < ref_start:
        raise RedistributionValidationError(
            f"end_date {ref_end.isoformat()} cannot precede start_date {ref_start.isoformat()}."
        )
    validated = validate_daily_forecasts(daily_forecasts, ref_start)
    available = {point.forecast_date for point in validated}
    total_days = (ref_end - ref_start).days + 1
    return all(
        (ref_start + datetime.timedelta(days=offset)) in available for offset in range(total_days)
    )


def validate_unique_identifiers(
    values: Sequence[str],
    entity_label: str,
) -> None:
    """Reject duplicate or blank identifiers in a sequence.

    Args:
        values: Sequence of identifier strings.
        entity_label: Human-readable entity label for errors.

    Raises:
        RedistributionValidationError: If any identifier is blank or duplicated.
    """
    seen: set[str] = set()
    for raw in values:
        cleaned = validate_non_empty_text(raw, entity_label)
        if cleaned in seen:
            raise RedistributionValidationError(f"Duplicate {entity_label}: {cleaned!r}.")
        seen.add(cleaned)
