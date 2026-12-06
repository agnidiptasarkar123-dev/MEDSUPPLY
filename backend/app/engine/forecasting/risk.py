import datetime
import math
from collections.abc import Sequence

from app.engine.forecasting.constants import (
    CRITICAL_DAYS_OF_COVER_MAX,
    DAYS_OF_COVER_HORIZON_DAYS,
    HIGH_DAYS_OF_COVER_MAX,
    MEDIUM_DAYS_OF_COVER_MAX,
    MIN_POSITIVE_DEMAND_THRESHOLD,
)
from app.engine.forecasting.domain import DailyForecastPoint, RiskTier
from app.engine.forecasting.validation import (
    ForecastValidationError,
    validate_date_value,
    validate_non_negative_int,
)


def calculate_average_daily_demand(
    daily_forecasts: Sequence[DailyForecastPoint],
    window_days: int = DAYS_OF_COVER_HORIZON_DAYS,
) -> float | None:
    """Compute average predicted daily demand over the next ``window_days`` calendar days.

    Args:
        daily_forecasts: Chronological daily forecast points starting at ``as_of_date``.
        window_days: Horizon window for averaging daily demand (default 7 days).

    Returns:
        Mean predicted units per day, or ``None`` if insufficient forecast points exist.

    Raises:
        ForecastValidationError: If ``window_days < 1``.
    """
    validated_window = validate_non_negative_int(window_days, "window_days")
    if validated_window < 1:
        raise ForecastValidationError("window_days must be at least 1.")
    if len(daily_forecasts) < validated_window:
        return None
    horizon_slice = daily_forecasts[:validated_window]
    return sum(point.predicted_units for point in horizon_slice) / validated_window


def calculate_days_of_cover(
    usable_stock: int,
    forecast_daily_demand: float | None,
) -> float | None:
    """Calculate Days of Cover as ``USABLE_STOCK / FORECAST_DAILY_DEMAND``.

    Returns ``None`` when ``forecast_daily_demand`` is ``None`` or non-positive so
    downstream modules never treat zero/unknown demand as infinite cover.
    Returns ``0.0`` when ``usable_stock == 0`` and demand is positive.

    Args:
        usable_stock: Non-negative integer count of non-expired units.
        forecast_daily_demand: Average 7-day predicted daily demand, or ``None``.

    Returns:
        Non-negative days of cover, or ``None`` when demand is unavailable/non-positive.

    Raises:
        ForecastValidationError: If ``usable_stock < 0`` or ``forecast_daily_demand`` is NaN/Inf.
    """
    validated_stock = validate_non_negative_int(usable_stock, "usable_stock")
    if forecast_daily_demand is None:
        return None
    if not math.isfinite(forecast_daily_demand):
        raise ForecastValidationError(
            f"forecast_daily_demand must be finite, got {forecast_daily_demand!r}."
        )
    if forecast_daily_demand <= MIN_POSITIVE_DEMAND_THRESHOLD:
        return None
    if validated_stock == 0:
        return 0.0
    return validated_stock / forecast_daily_demand


def calculate_stockout_date(
    as_of_date: datetime.date,
    usable_stock: int,
    days_of_cover: float | None,
) -> tuple[datetime.date | None, str | None]:
    """Calculate the estimated stockout date ``AS_OF_DATE + ceil(DAYS_OF_COVER)``.

    Returns ``(as_of_date, None)`` when ``usable_stock == 0`` and ``days_of_cover == 0.0``.
    Returns ``(None, None)`` when ``days_of_cover is None``.
    Safely avoids ``OverflowError`` if ``ceil(days_of_cover)`` exceeds ``datetime.date.max``.

    Args:
        as_of_date: Reference date ``D``.
        usable_stock: Non-negative usable inventory units.
        days_of_cover: Calculated days of cover, or ``None``.

    Returns:
        Tuple ``(predicted_stockout_date, optional_overflow_warning)``.
    """
    ref_date = validate_date_value(as_of_date, "as_of_date")
    validated_stock = validate_non_negative_int(usable_stock, "usable_stock")

    if days_of_cover is None:
        return (None, None)
    if not math.isfinite(days_of_cover) or days_of_cover < 0.0:
        raise ForecastValidationError(
            f"days_of_cover must be finite and non-negative, got {days_of_cover!r}."
        )
    if validated_stock == 0 and days_of_cover == 0.0:
        return (ref_date, None)

    days_offset = math.ceil(days_of_cover)
    max_offset = (datetime.date.max - ref_date).days
    if days_offset > max_offset:
        return (
            None,
            f"Estimated stockout horizon ({days_offset} days) exceeds Python "
            "date.max (9999-12-31).",
        )
    return (ref_date + datetime.timedelta(days=days_offset), None)


def classify_risk(days_of_cover: float | None) -> RiskTier:
    """Classify stockout risk deterministically from Days of Cover.

    Thresholds:
    - ``CRITICAL``: ``days_of_cover <= 3``
    - ``HIGH``: ``3 < days_of_cover <= 7``
    - ``MEDIUM``: ``7 < days_of_cover <= 14``
    - ``LOW``: ``days_of_cover > 14``
    - ``UNKNOWN``: ``days_of_cover is None``

    Args:
        days_of_cover: Non-negative finite days of cover, or ``None``.

    Returns:
        Deterministic ``RiskTier`` enum member.

    Raises:
        ForecastValidationError: If ``days_of_cover`` is negative, NaN, or infinite.
    """
    if days_of_cover is None:
        return RiskTier.UNKNOWN
    if isinstance(days_of_cover, bool) or not math.isfinite(days_of_cover) or days_of_cover < 0.0:
        raise ForecastValidationError(
            f"days_of_cover must be finite and non-negative, got {days_of_cover!r}."
        )
    if days_of_cover <= CRITICAL_DAYS_OF_COVER_MAX:
        return RiskTier.CRITICAL
    if days_of_cover <= HIGH_DAYS_OF_COVER_MAX:
        return RiskTier.HIGH
    if days_of_cover <= MEDIUM_DAYS_OF_COVER_MAX:
        return RiskTier.MEDIUM
    return RiskTier.LOW
