import datetime
from collections.abc import Sequence

import numpy as np

from app.engine.forecasting.constants import (
    EXTREME_VOLATILITY_CV_THRESHOLD,
    HIGH_CONFIDENCE_MIN_COVERAGE,
    HIGH_VOLATILITY_CV_THRESHOLD,
    HISTORY_WINDOW_DAYS,
    MEDIUM_CONFIDENCE_MIN_COVERAGE,
    MIN_OBSERVATIONS_FOR_BASELINE,
    MIN_POSITIVE_DEMAND_THRESHOLD,
    MIN_RESIDUAL_OBSERVATIONS,
    WEEKDAY_NAMES,
)
from app.engine.forecasting.domain import ConfidenceStatus, UncertaintyAssessment
from app.engine.forecasting.validation import ForecastValidationError


def estimate_residual_std(
    residuals: Sequence[float],
    min_residuals: int = MIN_RESIDUAL_OBSERVATIONS,
) -> float | None:
    """Estimate sample standard deviation (ddof=1) of one-step-ahead forecast residuals.

    Args:
        residuals: Sequence of one-step-ahead residuals ``y(t) - y_hat(t)``.
        min_residuals: Minimum number of residuals required (must be at least 2).

    Returns:
        Sample standard deviation as float, or ``None`` if fewer than ``min_residuals`` exist.

    Raises:
        ForecastValidationError: If ``min_residuals < 2``.
    """
    if min_residuals < 2:
        raise ForecastValidationError("min_residuals must be at least 2 for ddof=1 estimation.")
    if len(residuals) < min_residuals:
        return None
    arr = np.asarray(residuals, dtype=np.float64)
    return float(np.std(arr, ddof=1))


def assess_confidence_and_quality(
    *,
    as_of_date: datetime.date,
    observation_count: int,
    missing_days_count: int,
    expected_window_days: int = HISTORY_WINDOW_DAYS,
    residual_count: int,
    residual_std: float | None,
    forecast_daily_demand: float | None,
    fallback_weekdays: Sequence[int],
    expired_stock: int,
    expired_batch_count: int,
    spike_warning: str | None = None,
    additional_warnings: Sequence[str] = (),
) -> UncertaintyAssessment:
    """Assess forecast confidence status and produce structured data-quality warnings.

    Confidence is never marked HIGH merely because a numerical result was produced.
    HIGH confidence requires strong historical coverage (>= 85%), complete weekday
    coverage (>= 4 observations per weekday), positive demand, valid residuals, and
    no extreme volatility or consumption spikes.

    Args:
        as_of_date: Reference date of the forecast.
        observation_count: Count of valid historical observations in the 90-day window.
        missing_days_count: Count of missing calendar dates inside the 90-day window.
        expected_window_days: Expected calendar days in history window (default 90).
        residual_count: Number of one-step-ahead residuals computed.
        residual_std: Estimated residual standard deviation, or ``None``.
        forecast_daily_demand: Average 7-day forecasted daily demand, or ``None``.
        fallback_weekdays: Weekdays that fell back to neutral factor 1.0 due to sparse data.
        expired_stock: Total units excluded due to expiry before ``as_of_date``.
        expired_batch_count: Number of expired batches.
        spike_warning: Optional extreme consumption spike warning.
        additional_warnings: Any extra upstream warnings (e.g. date overflow).

    Returns:
        Immutable ``UncertaintyAssessment`` with confidence tier and ordered reasons.
    """
    if expected_window_days < 1:
        raise ForecastValidationError("expected_window_days must be at least 1.")
    coverage = observation_count / expected_window_days
    warnings: list[str] = []

    if expired_stock > 0:
        warnings.append(
            f"Excluded {expired_stock} expired unit(s) across {expired_batch_count} batch(es) "
            f"with expiry_date < {as_of_date.isoformat()}."
        )

    if missing_days_count > 0:
        warnings.append(
            f"Missing {missing_days_count} of {expected_window_days} historical day(s) "
            f"({coverage:.1%} coverage); missing days were not treated as zero."
        )

    warnings.extend(additional_warnings)

    if observation_count < MIN_OBSERVATIONS_FOR_BASELINE:
        warnings.append(
            f"Insufficient historical observations ({observation_count} < "
            f"{MIN_OBSERVATIONS_FOR_BASELINE} required for baseline forecasting)."
        )
        return UncertaintyAssessment(
            residual_std=None,
            residual_count=residual_count,
            observation_count=observation_count,
            observation_coverage=coverage,
            confidence_status=ConfidenceStatus.INSUFFICIENT_DATA,
            degradation_reasons=tuple(warnings),
        )

    if residual_std is None:
        warnings.append(
            f"Insufficient residual observations ({residual_count} < {MIN_RESIDUAL_OBSERVATIONS}) "
            "to estimate forecast uncertainty."
        )
        return UncertaintyAssessment(
            residual_std=None,
            residual_count=residual_count,
            observation_count=observation_count,
            observation_coverage=coverage,
            confidence_status=ConfidenceStatus.INSUFFICIENT_DATA,
            degradation_reasons=tuple(warnings),
        )

    if forecast_daily_demand is None or forecast_daily_demand <= MIN_POSITIVE_DEMAND_THRESHOLD:
        warnings.append(
            "No positive baseline demand detected (forecast_daily_demand <= 0); "
            "days of cover and stockout risk are UNKNOWN."
        )
        return UncertaintyAssessment(
            residual_std=residual_std,
            residual_count=residual_count,
            observation_count=observation_count,
            observation_coverage=coverage,
            confidence_status=ConfidenceStatus.INSUFFICIENT_DATA,
            degradation_reasons=tuple(warnings),
        )

    if fallback_weekdays:
        day_names = ", ".join(WEEKDAY_NAMES[wd] for wd in fallback_weekdays)
        warnings.append(
            f"Neutral weekday factor (1.0) used for [{day_names}] due to fewer than "
            "4 observations per weekday."
        )

    if spike_warning is not None:
        warnings.append(spike_warning)

    cv = residual_std / forecast_daily_demand
    if cv > HIGH_VOLATILITY_CV_THRESHOLD:
        warnings.append(
            f"High demand residual variability (CV={cv:.2f} > "
            f"{HIGH_VOLATILITY_CV_THRESHOLD:.2f}); prediction intervals are wide."
        )

    if coverage < MEDIUM_CONFIDENCE_MIN_COVERAGE or cv > EXTREME_VOLATILITY_CV_THRESHOLD:
        status = ConfidenceStatus.LOW
    elif (
        coverage < HIGH_CONFIDENCE_MIN_COVERAGE
        or bool(fallback_weekdays)
        or spike_warning is not None
        or cv > HIGH_VOLATILITY_CV_THRESHOLD
    ):
        status = ConfidenceStatus.MEDIUM
    else:
        status = ConfidenceStatus.HIGH

    return UncertaintyAssessment(
        residual_std=residual_std,
        residual_count=residual_count,
        observation_count=observation_count,
        observation_coverage=coverage,
        confidence_status=status,
        degradation_reasons=tuple(warnings),
    )
