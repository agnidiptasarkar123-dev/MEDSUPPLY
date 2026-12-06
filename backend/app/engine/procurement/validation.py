from app.engine.forecasting.validation import (
    ForecastValidationError,
    validate_non_negative_int,
)
from app.engine.procurement.constants import MAX_PROCUREMENT_HORIZON_DAYS
from app.engine.redistribution.validation import (
    validate_non_negative_finite_z,
    validate_positive_int,
)


class ProcurementValidationError(ForecastValidationError):
    """Raised when procurement inputs violate domain, supplier, or inbound invariants."""


class ProcurementInvariantError(RuntimeError):
    """Raised when internal procurement conservation or quantity invariants fail."""


def validate_lead_time_days(value: object) -> int:
    """Validate supplier lead time in calendar days (``1 <= L <= MAX_PROCUREMENT_HORIZON_DAYS``)."""
    days = validate_positive_int(value, "lead_time_days")
    if days > MAX_PROCUREMENT_HORIZON_DAYS:
        raise ProcurementValidationError(
            f"lead_time_days must be <= {MAX_PROCUREMENT_HORIZON_DAYS}, got {days}."
        )
    return days


def validate_order_multiple(value: object) -> int:
    """Validate supplier order multiple (strictly positive integer >= 1)."""
    return validate_positive_int(value, "order_multiple")


def validate_moq(value: object) -> int:
    """Validate supplier minimum order quantity (non-negative integer >= 0)."""
    return validate_non_negative_int(value, "minimum_order_quantity")


def validate_max_order_quantity(
    max_qty: object,
    *,
    minimum_order_quantity: int,
) -> int | None:
    """Validate optional maximum order quantity against positivity and MOQ."""
    if max_qty is None:
        return None
    validated = validate_positive_int(max_qty, "maximum_order_quantity")
    if validated < minimum_order_quantity:
        raise ProcurementValidationError(
            f"maximum_order_quantity ({validated}) cannot be less than "
            f"minimum_order_quantity ({minimum_order_quantity})."
        )
    return validated


def validate_z_score(value: object) -> float:
    """Validate service-level z-score as finite and non-negative."""
    return validate_non_negative_finite_z(value, "default_z_score")
