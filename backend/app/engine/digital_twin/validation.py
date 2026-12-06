import datetime
import math
from collections.abc import Sequence

from app.engine.digital_twin.constants import (
    MAX_DEMAND_MULTIPLIER,
    MAX_INVENTORY_REMOVAL_UNITS,
    MAX_SIMULATION_HORIZON_DAYS,
    MIN_DEMAND_MULTIPLIER,
    MIN_SIMULATION_HORIZON_DAYS,
)
from app.engine.forecasting.validation import (
    validate_date_value,
    validate_non_empty_text,
    validate_non_negative_int,
)


class DigitalTwinValidationError(ValueError):
    """Raised when snapshot, scenario, event, or horizon inputs fail strict validation."""


class DigitalTwinInvariantError(RuntimeError):
    """Raised if discrete-event conservation, FEFO, or timeline invariants are broken."""


class DigitalTwinIsolationError(RuntimeError):
    """Raised if live snapshot or workflow state mutation or sensitive fields are detected."""


def validate_finite_multiplier(
    value: object,
    field_name: str,
    *,
    max_value: float = MAX_DEMAND_MULTIPLIER,
) -> float:
    """Validate finite non-negative demand/capacity multiplier within configured bounds."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise DigitalTwinValidationError(f"{field_name} must be numeric, got {value!r}.")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise DigitalTwinValidationError(f"{field_name} must be finite, got {value!r}.")
    if numeric < MIN_DEMAND_MULTIPLIER or numeric > max_value:
        raise DigitalTwinValidationError(
            f"{field_name} must be between {MIN_DEMAND_MULTIPLIER} and {max_value}, got {numeric}."
        )
    return numeric


def validate_horizon_days(value: object) -> int:
    """Validate simulation horizon within bounded discrete-event calendar window."""
    days = validate_non_negative_int(value, "simulation_horizon_days")
    if days < MIN_SIMULATION_HORIZON_DAYS or days > MAX_SIMULATION_HORIZON_DAYS:
        raise DigitalTwinValidationError(
            f"simulation_horizon_days must be in "
            f"[{MIN_SIMULATION_HORIZON_DAYS}, {MAX_SIMULATION_HORIZON_DAYS}], got {days}."
        )
    return days


def validate_bounded_positive_int(
    value: object,
    field_name: str,
    *,
    max_value: int = MAX_INVENTORY_REMOVAL_UNITS,
) -> int:
    """Validate strictly positive bounded integer quantity or duration."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise DigitalTwinValidationError(f"{field_name} must be an integer, got {value!r}.")
    if value < 1 or value > max_value:
        raise DigitalTwinValidationError(f"{field_name} must be in [1, {max_value}], got {value}.")
    return value


def validate_bounded_non_neg_int(
    value: object,
    field_name: str,
    *,
    max_value: int,
) -> int:
    """Validate non-negative bounded integer parameter."""
    num = validate_non_negative_int(value, field_name)
    if num > max_value:
        raise DigitalTwinValidationError(f"{field_name} must be <= {max_value}, got {num}.")
    return num


def validate_date_span(
    start_date: object,
    end_date: object,
    *,
    start_field: str = "start_date",
    end_field: str = "end_date",
) -> tuple[datetime.date, datetime.date]:
    """Validate inclusive calendar date interval ``start_date <= end_date``."""
    start = validate_date_value(start_date, start_field)
    end = validate_date_value(end_date, end_field)
    if end < start:
        raise DigitalTwinValidationError(
            f"{end_field} ({end.isoformat()}) cannot precede {start_field} ({start.isoformat()})."
        )
    return start, end


def ensure_unique_ids(identifiers: Sequence[str], label: str) -> None:
    """Reject duplicate identifiers across snapshot or scenario collections."""
    seen: set[str] = set()
    for item in identifiers:
        if item in seen:
            raise DigitalTwinValidationError(f"Duplicate {label}: {item!r}.")
        seen.add(item)


def validate_text_id(value: object, field_name: str) -> str:
    """Validate non-empty stripped identifier using Module 01 semantics."""
    return validate_non_empty_text(value, field_name)
