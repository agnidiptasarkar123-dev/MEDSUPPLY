import datetime
from collections.abc import Sequence
from typing import Protocol

from app.engine.expiry.constants import MAX_ANALYSIS_HORIZON_DAYS
from app.engine.forecasting.domain import DailyForecastPoint
from app.engine.forecasting.validation import (
    ForecastValidationError,
    InventoryBatchLike,
    validate_date_value,
    validate_non_empty_text,
    validate_non_negative_finite_float,
    validate_non_negative_int,
)


class ExpiryValidationError(ForecastValidationError):
    """Raised when expiry simulation inputs violate domain or schema invariants."""


class ExpiryInvariantError(RuntimeError):
    """Raised when internal inventory conservation or FEFO invariants fail."""


class OwnedBatchLike(InventoryBatchLike, Protocol):
    """Structural protocol for batches carrying explicit facility and medicine ownership."""

    @property
    def facility_id(self) -> str:
        """Return the owning facility identifier."""

    @property
    def medicine_id(self) -> str:
        """Return the medicine identifier."""


def validate_unique_batch_ids[BatchT: InventoryBatchLike](
    batches: Sequence[BatchT],
) -> tuple[BatchT, ...]:
    """Validate batch primitives and reject duplicate ``batch_id`` values without mutation.

    Args:
        batches: Input sequence of inventory batch records.

    Returns:
        Immutable tuple of validated batches in original order.

    Raises:
        ExpiryValidationError: If any batch field is invalid or duplicate IDs exist.
    """
    seen_ids: set[str] = set()
    validated: list[BatchT] = []
    for batch in batches:
        batch_id = validate_non_empty_text(batch.batch_id, "batch_id")
        _ = validate_non_negative_int(batch.quantity, "quantity")
        _ = validate_date_value(batch.expiry_date, "expiry_date")
        if batch_id in seen_ids:
            raise ExpiryValidationError(f"Duplicate batch_id in inventory snapshot: {batch_id!r}.")
        seen_ids.add(batch_id)
        validated.append(batch)
    return tuple(validated)


def validate_owned_batches[OwnedT: OwnedBatchLike](
    batches: Sequence[OwnedT],
    expected_facility_id: str,
    expected_medicine_id: str,
) -> tuple[OwnedT, ...]:
    """Validate batch uniqueness, fields, and facility-medicine ownership.

    Args:
        batches: Sequence of batches belonging to one facility-medicine snapshot.
        expected_facility_id: Expected facility identifier for all batches.
        expected_medicine_id: Expected medicine identifier for all batches.

    Returns:
        Immutable tuple of validated batches.

    Raises:
        ExpiryValidationError: On duplicate batch IDs or mismatched ownership.
    """
    facility_id = validate_non_empty_text(expected_facility_id, "facility_id")
    medicine_id = validate_non_empty_text(expected_medicine_id, "medicine_id")
    validated = validate_unique_batch_ids(batches)
    for batch in validated:
        batch_facility = validate_non_empty_text(batch.facility_id, "batch.facility_id")
        batch_medicine = validate_non_empty_text(batch.medicine_id, "batch.medicine_id")
        if batch_facility != facility_id:
            raise ExpiryValidationError(
                f"Batch {batch.batch_id!r} belongs to facility {batch_facility!r}, "
                f"expected {facility_id!r}."
            )
        if batch_medicine != medicine_id:
            raise ExpiryValidationError(
                f"Batch {batch.batch_id!r} belongs to medicine {batch_medicine!r}, "
                f"expected {medicine_id!r}."
            )
    return validated


def validate_expiry_thresholds(
    *,
    expiry_window_days: int,
    critical_days: int,
    high_days: int,
    medium_days: int,
    analysis_horizon_days: int | None = None,
) -> None:
    """Validate centralized expiry window, horizon, and risk threshold ordering.

    Args:
        expiry_window_days: Inclusive forward expiry window in days (default 30).
        critical_days: Maximum days until expiry for CRITICAL risk.
        high_days: Maximum days until expiry for HIGH risk.
        medium_days: Maximum days until expiry for MEDIUM risk.
        analysis_horizon_days: Optional override for forward simulation days.

    Raises:
        ExpiryValidationError: If any threshold is invalid or out of monotonic order.
    """
    _ = validate_non_negative_int(expiry_window_days, "expiry_window_days")
    if expiry_window_days > MAX_ANALYSIS_HORIZON_DAYS:
        raise ExpiryValidationError(
            f"expiry_window_days must be <= {MAX_ANALYSIS_HORIZON_DAYS}, got {expiry_window_days}."
        )
    if analysis_horizon_days is not None:
        _ = validate_non_negative_int(analysis_horizon_days, "analysis_horizon_days")
        if analysis_horizon_days > MAX_ANALYSIS_HORIZON_DAYS:
            raise ExpiryValidationError(
                f"analysis_horizon_days must be <= {MAX_ANALYSIS_HORIZON_DAYS}, "
                f"got {analysis_horizon_days}."
            )
    c_days = validate_non_negative_int(critical_days, "critical_days_threshold")
    h_days = validate_non_negative_int(high_days, "high_days_threshold")
    m_days = validate_non_negative_int(medium_days, "medium_days_threshold")
    if not (c_days <= h_days <= m_days):
        raise ExpiryValidationError(
            "Risk thresholds must satisfy critical <= high <= medium, "
            f"got ({c_days}, {h_days}, {m_days})."
        )


def validate_daily_forecasts(
    daily_forecasts: Sequence[DailyForecastPoint],
    as_of_date: datetime.date,
) -> tuple[DailyForecastPoint, ...]:
    """Validate chronological ordering, uniqueness, and non-negativity of forecast points.

    Args:
        daily_forecasts: Sequence of Module 01 ``DailyForecastPoint`` objects.
        as_of_date: Reference snapshot date ``D``.

    Returns:
        Validated tuple of forecast points in original chronological order.

    Raises:
        ExpiryValidationError: If dates are unsorted, duplicated, precede ``as_of_date``,
            or contain invalid/negative demand values.
    """
    ref_date = validate_date_value(as_of_date, "as_of_date")
    prev_date: datetime.date | None = None
    seen_dates: set[datetime.date] = set()

    for point in daily_forecasts:
        f_date = validate_date_value(point.forecast_date, "forecast_date")
        _ = validate_non_negative_finite_float(point.predicted_units, "predicted_units")
        _ = validate_non_negative_finite_float(
            point.lower_prediction_bound, "lower_prediction_bound"
        )
        _ = validate_non_negative_finite_float(
            point.upper_prediction_bound, "upper_prediction_bound"
        )
        if f_date < ref_date:
            raise ExpiryValidationError(
                f"Forecast date {f_date.isoformat()} precedes as_of_date {ref_date.isoformat()}."
            )
        if f_date in seen_dates:
            raise ExpiryValidationError(f"Duplicate forecast date: {f_date.isoformat()}.")
        if prev_date is not None and f_date < prev_date:
            raise ExpiryValidationError(
                f"Forecast dates must be strictly chronological: "
                f"{f_date.isoformat()} followed {prev_date.isoformat()}."
            )
        seen_dates.add(f_date)
        prev_date = f_date

    return tuple(daily_forecasts)


def has_complete_forecast_coverage(
    daily_forecasts: Sequence[DailyForecastPoint],
    as_of_date: datetime.date,
    simulation_end_date: datetime.date,
) -> tuple[bool, tuple[datetime.date, ...]]:
    """Check whether validated forecasts cover every calendar day through ``simulation_end_date``.

    Never extrapolates or fills missing dates.

    Args:
        daily_forecasts: Validated chronological daily forecast points.
        as_of_date: Simulation start date.
        simulation_end_date: Inclusive simulation end date.

    Returns:
        Tuple ``(is_complete, missing_dates)``.
    """
    ref_date = validate_date_value(as_of_date, "as_of_date")
    end_date = validate_date_value(simulation_end_date, "simulation_end_date")
    if end_date < ref_date:
        raise ExpiryValidationError(
            f"simulation_end_date {end_date.isoformat()} cannot precede "
            f"as_of_date {ref_date.isoformat()}."
        )
    available = {point.forecast_date for point in daily_forecasts}
    total_days = (end_date - ref_date).days + 1
    missing = tuple(
        day
        for offset in range(total_days)
        if (day := ref_date + datetime.timedelta(days=offset)) not in available
    )
    return (len(missing) == 0, missing)
