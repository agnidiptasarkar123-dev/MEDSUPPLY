import datetime
from collections.abc import Sequence

import numpy as np

from app.engine.forecasting.constants import (
    DAYS_IN_WEEK,
    MAX_WEEKDAY_FACTOR,
    MIN_OBSERVATIONS_FOR_BASELINE,
    MIN_POSITIVE_DEMAND_THRESHOLD,
    MIN_WEEKDAY_FACTOR,
    MIN_WEEKDAY_OBSERVATIONS,
    NEUTRAL_WEEKDAY_FACTOR,
    WEEKDAY_FACTOR_NORMALIZATION_ITERATIONS,
    WEEKDAY_SHRINKAGE_PRIOR_STRENGTH,
)
from app.engine.forecasting.domain import DailyConsumptionRecord, SeasonalityResult
from app.engine.forecasting.validation import ForecastValidationError


def _normalize_bounded_factors(
    raw_factors: Sequence[float],
    min_factor: float,
    max_factor: float,
) -> tuple[float, ...]:
    """Scale and clip positive factors so their arithmetic mean is 1.0 within bounds."""
    low = 0.0
    high = max_factor / min(raw_factors)
    mid = 1.0

    for _ in range(WEEKDAY_FACTOR_NORMALIZATION_ITERATIONS):
        mid = 0.5 * (low + high)
        scaled = [min(max_factor, max(min_factor, mid * factor)) for factor in raw_factors]
        mean_scaled = sum(scaled) / len(scaled)
        if mean_scaled < 1.0:
            low = mid
        else:
            high = mid

    final_scale = 0.5 * (low + high)
    return tuple(min(max_factor, max(min_factor, final_scale * factor)) for factor in raw_factors)


def estimate_weekday_factors(
    records: Sequence[DailyConsumptionRecord],
    min_total_observations: int = MIN_OBSERVATIONS_FOR_BASELINE,
    min_weekday_observations: int = MIN_WEEKDAY_OBSERVATIONS,
    shrinkage_strength: float = WEEKDAY_SHRINKAGE_PRIOR_STRENGTH,
    min_factor: float = MIN_WEEKDAY_FACTOR,
    max_factor: float = MAX_WEEKDAY_FACTOR,
) -> SeasonalityResult:
    """Estimate bounded, shrunk day-of-week demand factors normalized around mean 1.0.

    Uses Python's ``date.weekday()`` convention (0=Monday .. 6=Sunday).
    For any weekday with fewer than ``min_weekday_observations`` valid records, or when
    fewer than ``min_total_observations`` total observations exist, or when global mean
    demand is non-positive, the factor defaults to neutral ``1.0``.

    Sufficient weekdays are shrunk towards the global mean:
        ``shrunk_mean_w = (n_w * mean_w + k * global_mean) / (n_w + k)``
    bounded to ``[min_factor, max_factor]``, and normalized across sufficient weekdays
    so both the sufficient subset and all 7 weekdays average ``1.0``.

    Args:
        records: Validated historical consumption records.
        min_total_observations: Minimum total records required to apply seasonality.
        min_weekday_observations: Minimum records per weekday required for estimation.
        shrinkage_strength: Prior weight ``k`` pulling sparse weekday means toward global mean.
        min_factor: Lower bound on seasonal adjustment factor.
        max_factor: Upper bound on seasonal adjustment factor.

    Returns:
        Immutable ``SeasonalityResult`` containing 7 weekday factors and counts.

    Raises:
        ForecastValidationError: If seasonality bounds or shrinkage settings are invalid.
    """
    if (
        min_factor <= 0.0
        or min_factor > NEUTRAL_WEEKDAY_FACTOR
        or max_factor < NEUTRAL_WEEKDAY_FACTOR
    ):
        raise ForecastValidationError(
            "Seasonality bounds must satisfy 0 < min_factor <= 1.0 <= max_factor."
        )
    if shrinkage_strength < 0.0:
        raise ForecastValidationError("shrinkage_strength must be non-negative.")

    buckets: list[list[float]] = [[] for _ in range(DAYS_IN_WEEK)]
    for record in records:
        buckets[record.date.weekday()].append(record.units_used)

    weekday_counts = tuple(len(bucket) for bucket in buckets)
    fallback_weekdays = tuple(
        wd for wd in range(DAYS_IN_WEEK) if weekday_counts[wd] < min_weekday_observations
    )
    neutral_factors = tuple(NEUTRAL_WEEKDAY_FACTOR for _ in range(DAYS_IN_WEEK))

    total_count = len(records)
    if total_count == 0 or total_count < min_total_observations:
        return SeasonalityResult(
            weekday_factors=neutral_factors,
            weekday_counts=weekday_counts,
            fallback_weekdays=tuple(range(DAYS_IN_WEEK)),
            applied=False,
        )

    global_mean = float(
        np.mean(
            np.fromiter(
                (record.units_used for record in records),
                dtype=np.float64,
                count=total_count,
            )
        )
    )
    if global_mean <= MIN_POSITIVE_DEMAND_THRESHOLD:
        return SeasonalityResult(
            weekday_factors=neutral_factors,
            weekday_counts=weekday_counts,
            fallback_weekdays=tuple(range(DAYS_IN_WEEK)),
            applied=False,
        )

    sufficient_weekdays = [
        wd for wd in range(DAYS_IN_WEEK) if weekday_counts[wd] >= min_weekday_observations
    ]
    if len(sufficient_weekdays) <= 1:
        return SeasonalityResult(
            weekday_factors=neutral_factors,
            weekday_counts=weekday_counts,
            fallback_weekdays=fallback_weekdays,
            applied=False,
        )

    raw_sufficient: list[float] = []
    for wd in sufficient_weekdays:
        n_w = weekday_counts[wd]
        weekday_mean = float(np.mean(np.asarray(buckets[wd], dtype=np.float64)))
        shrunk_mean = (n_w * weekday_mean + shrinkage_strength * global_mean) / (
            n_w + shrinkage_strength
        )
        raw_factor = shrunk_mean / global_mean
        raw_sufficient.append(min(max_factor, max(min_factor, raw_factor)))

    normalized_sufficient = _normalize_bounded_factors(
        raw_sufficient,
        min_factor=min_factor,
        max_factor=max_factor,
    )

    factors = [NEUTRAL_WEEKDAY_FACTOR] * DAYS_IN_WEEK
    for wd, factor in zip(sufficient_weekdays, normalized_sufficient, strict=True):
        factors[wd] = factor

    return SeasonalityResult(
        weekday_factors=tuple(factors),
        weekday_counts=weekday_counts,
        fallback_weekdays=fallback_weekdays,
        applied=True,
    )


def _validate_weekday_factors(weekday_factors: Sequence[float]) -> None:
    if len(weekday_factors) != DAYS_IN_WEEK:
        raise ForecastValidationError(
            f"weekday_factors must have {DAYS_IN_WEEK} elements, got {len(weekday_factors)}."
        )
    if any(factor <= 0.0 for factor in weekday_factors):
        raise ForecastValidationError("All weekday_factors must be strictly positive.")


def deseasonalise_observations(
    records: Sequence[DailyConsumptionRecord],
    weekday_factors: Sequence[float],
) -> tuple[float, ...]:
    """Remove day-of-week seasonality from observed consumption values.

    Formula:
        ``X(t) = units_used(t) / factor[date(t).weekday()]``

    Args:
        records: Chronological daily consumption records.
        weekday_factors: Sequence of 7 positive weekday factors.

    Returns:
        Tuple of deseasonalised demand values aligned with ``records``.

    Raises:
        ForecastValidationError: If ``weekday_factors`` is malformed.
    """
    _validate_weekday_factors(weekday_factors)
    return tuple(record.units_used / weekday_factors[record.date.weekday()] for record in records)


def reseasonalise_value(
    deseasonalised_value: float,
    forecast_date: datetime.date,
    weekday_factors: Sequence[float],
) -> float:
    """Apply the weekday seasonality factor to a deseasonalised demand level.

    Args:
        deseasonalised_value: Smoothed deseasonalised demand level.
        forecast_date: Target forecast calendar date.
        weekday_factors: Sequence of 7 positive weekday factors.

    Returns:
        Non-negative reseasonalised demand prediction.

    Raises:
        ForecastValidationError: If ``weekday_factors`` is malformed.
    """
    _validate_weekday_factors(weekday_factors)
    return max(0.0, deseasonalised_value * weekday_factors[forecast_date.weekday()])
