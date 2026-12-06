import datetime
import math
from collections.abc import Sequence
from typing import Protocol

from app.engine.forecasting.constants import (
    MAX_FORECAST_HORIZON_DAYS,
    MAX_SMOOTHING_ALPHA,
    MIN_SMOOTHING_ALPHA,
)


class ForecastValidationError(ValueError):
    """Raised when forecasting input data violates domain or schema constraints."""


class ConsumptionRecordLike(Protocol):
    """Structural protocol for daily consumption records."""

    @property
    def date(self) -> datetime.date:
        """Return the calendar date of the consumption record."""

    @property
    def units_used(self) -> float:
        """Return the units consumed on that calendar date."""


class InventoryBatchLike(Protocol):
    """Structural protocol for inventory batch records."""

    @property
    def batch_id(self) -> str:
        """Return the unique batch identifier."""

    @property
    def quantity(self) -> int:
        """Return the integer quantity remaining in the batch."""

    @property
    def expiry_date(self) -> datetime.date:
        """Return the inclusive expiry date of the batch."""


def validate_non_empty_text(value: object, field_name: str) -> str:
    """Validate that a value is a non-empty, non-whitespace string.

    Args:
        value: Input value to validate.
        field_name: Name of the field for diagnostic error messages.

    Returns:
        Stripped non-empty string.

    Raises:
        ForecastValidationError: If the value is not a string or is blank.
    """
    if not isinstance(value, str):
        raise ForecastValidationError(f"{field_name} must be a string.")
    stripped = value.strip()
    if not stripped:
        raise ForecastValidationError(f"{field_name} must not be empty or whitespace.")
    return stripped


def validate_date_value(value: object, field_name: str) -> datetime.date:
    """Validate and normalize a calendar date value.

    Accepts ``datetime.date`` instances (excluding ``datetime.datetime``) and
    strict ISO-8601 calendar date strings (``YYYY-MM-DD``).

    Args:
        value: Input value to parse as a date.
        field_name: Name of the field for diagnostic error messages.

    Returns:
        Validated ``datetime.date`` instance.

    Raises:
        ForecastValidationError: If the value is a datetime, invalid string, or wrong type.
    """
    if isinstance(value, datetime.datetime):
        raise ForecastValidationError(
            f"{field_name} must be a calendar date (datetime.date), not datetime."
        )
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, str):
        stripped = value.strip()
        try:
            return datetime.date.fromisoformat(stripped)
        except ValueError as exc:
            raise ForecastValidationError(
                f"{field_name} must be a valid ISO date (YYYY-MM-DD), got {value!r}."
            ) from exc
    raise ForecastValidationError(f"{field_name} must be a datetime.date or ISO date string.")


def validate_non_negative_int(value: object, field_name: str) -> int:
    """Validate that a value is a strict non-negative integer.

    Rejects booleans, floats, NaN/Inf, and negative integers.

    Args:
        value: Input value to validate.
        field_name: Name of the field for diagnostic error messages.

    Returns:
        Validated non-negative integer.

    Raises:
        ForecastValidationError: If the value is not an integer or is negative.
    """
    if isinstance(value, bool) or not isinstance(value, int):
        raise ForecastValidationError(
            f"{field_name} must be an integer, got {type(value).__name__}."
        )
    if value < 0:
        raise ForecastValidationError(f"{field_name} must be non-negative, got {value}.")
    return value


def validate_non_negative_finite_float(value: object, field_name: str) -> float:
    """Validate that a value is a finite, non-negative real number.

    Rejects booleans, NaN, Inf, non-numeric types, and negative numbers.

    Args:
        value: Input value to validate.
        field_name: Name of the field for diagnostic error messages.

    Returns:
        Validated non-negative finite float.

    Raises:
        ForecastValidationError: If the value is invalid, non-finite, or negative.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ForecastValidationError(
            f"{field_name} must be a finite real number, got {type(value).__name__}."
        )
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ForecastValidationError(f"{field_name} must be finite, got {value!r}.")
    if numeric < 0.0:
        raise ForecastValidationError(f"{field_name} must be non-negative, got {numeric}.")
    return numeric


def validate_alpha(value: object) -> float:
    """Validate the Simple Exponential Smoothing parameter alpha.

    Valid range is ``0.0 < alpha <= 1.0``.

    Args:
        value: Candidate smoothing factor.

    Returns:
        Validated finite float in ``(0.0, 1.0]``.

    Raises:
        ForecastValidationError: If alpha is not a finite number in ``(0.0, 1.0]``.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ForecastValidationError(f"alpha must be a finite number, got {type(value).__name__}.")
    alpha = float(value)
    if not math.isfinite(alpha) or alpha <= MIN_SMOOTHING_ALPHA or alpha > MAX_SMOOTHING_ALPHA:
        raise ForecastValidationError(
            f"alpha must be in ({MIN_SMOOTHING_ALPHA}, {MAX_SMOOTHING_ALPHA}], got {alpha!r}."
        )
    return alpha


def validate_forecast_horizon(value: object) -> int:
    """Validate the forecast horizon in calendar days.

    Args:
        value: Candidate horizon day count.

    Returns:
        Validated integer in ``[1, MAX_FORECAST_HORIZON_DAYS]``.

    Raises:
        ForecastValidationError: If horizon is not a valid integer in range.
    """
    if isinstance(value, bool) or not isinstance(value, int):
        raise ForecastValidationError(
            f"forecast_horizon_days must be an integer, got {type(value).__name__}."
        )
    if value <= 0 or value > MAX_FORECAST_HORIZON_DAYS:
        raise ForecastValidationError(
            f"forecast_horizon_days must be between 1 and {MAX_FORECAST_HORIZON_DAYS}, got {value}."
        )
    return value


def validate_consumption_history[RecordT: ConsumptionRecordLike](
    records: Sequence[RecordT],
    as_of_date: datetime.date,
) -> tuple[RecordT, ...]:
    """Validate daily consumption records against the as-of date without mutating inputs.

    Rejects:
    - Invalid dates or datetimes.
    - Negative, non-finite, or boolean consumption quantities.
    - Future-dated or uncompleted observations (``record.date >= as_of_date``).
    - Duplicate observation dates.

    Args:
        records: Input sequence of daily consumption records.
        as_of_date: Explicit reference date ``D``; valid history precedes ``D``.

    Returns:
        New tuple of records sorted strictly chronologically by ``date``.

    Raises:
        ForecastValidationError: If any record fails validation.
    """
    ref_date = validate_date_value(as_of_date, "as_of_date")
    seen_dates: set[datetime.date] = set()
    validated_pairs: list[tuple[datetime.date, RecordT]] = []

    for record in records:
        record_date = validate_date_value(record.date, "date")
        _ = validate_non_negative_finite_float(record.units_used, "units_used")
        if record_date >= ref_date:
            raise ForecastValidationError(
                f"Consumption observation on {record_date.isoformat()} cannot be on or after "
                f"as_of_date {ref_date.isoformat()}."
            )
        if record_date in seen_dates:
            raise ForecastValidationError(
                f"Duplicate consumption observation date: {record_date.isoformat()}."
            )
        seen_dates.add(record_date)
        validated_pairs.append((record_date, record))

    validated_pairs.sort(key=lambda item: item[0])
    return tuple(record for _, record in validated_pairs)


def validate_inventory_batches[BatchT: InventoryBatchLike](
    batches: Sequence[BatchT],
) -> tuple[BatchT, ...]:
    """Validate inventory batches without mutating the input collection.

    Args:
        batches: Input sequence of inventory batch records.

    Returns:
        Immutable tuple containing the validated batch records in original order.

    Raises:
        ForecastValidationError: If any batch has an invalid ID, quantity, or expiry date.
    """
    validated: list[BatchT] = []
    for batch in batches:
        _ = validate_non_empty_text(batch.batch_id, "batch_id")
        _ = validate_non_negative_int(batch.quantity, "quantity")
        _ = validate_date_value(batch.expiry_date, "expiry_date")
        validated.append(batch)
    return tuple(validated)
