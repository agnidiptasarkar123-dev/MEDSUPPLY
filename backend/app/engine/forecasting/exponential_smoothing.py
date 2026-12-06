import datetime
import math
from collections.abc import Sequence

from app.engine.forecasting.constants import (
    DAYS_IN_WEEK,
    DEFAULT_SMOOTHING_ALPHA,
    PREDICTION_INTERVAL_Z_SCORE_95,
    WEEKDAY_NAMES,
)
from app.engine.forecasting.domain import DailyForecastPoint, SmoothingResult
from app.engine.forecasting.validation import (
    ForecastValidationError,
    validate_alpha,
    validate_date_value,
    validate_forecast_horizon,
    validate_non_negative_finite_float,
)


def run_simple_exponential_smoothing(
    deseasonalised_values: Sequence[float],
    actual_values: Sequence[float],
    observation_dates: Sequence[datetime.date],
    weekday_factors: Sequence[float],
    alpha: float = DEFAULT_SMOOTHING_ALPHA,
) -> SmoothingResult:
    """Run Simple Exponential Smoothing (SES) on deseasonalised daily demand.

    Initializes ``L(0) = X(0)`` using the first valid deseasonalised observation and
    iteratively updates:
        ``L(t) = alpha * X(t) + (1 - alpha) * L(t - 1)``

    One-step-ahead forecasts and residuals are evaluated in original units using the
    target date's weekday factor:
        ``y_hat(t) = L(t - 1) * factor[date(t).weekday()]``
        ``e(t) = actual(t) - y_hat(t)``

    Args:
        deseasonalised_values: Chronological deseasonalised observations ``X(t)``.
        actual_values: Original observed demand values ``y(t)``.
        observation_dates: Calendar dates aligned with ``deseasonalised_values``.
        weekday_factors: Sequence of 7 weekday factors.
        alpha: Smoothing factor in ``(0.0, 1.0]``.

    Returns:
        Immutable ``SmoothingResult`` containing smoothed levels and residuals.

    Raises:
        ForecastValidationError: If inputs are empty, mismatched in length, or invalid.
    """
    validated_alpha = validate_alpha(alpha)
    if not deseasonalised_values:
        raise ForecastValidationError("Cannot run SES on empty observations.")
    if not (len(deseasonalised_values) == len(actual_values) == len(observation_dates)):
        raise ForecastValidationError(
            "deseasonalised_values, actual_values, and observation_dates must have equal length."
        )
    if len(weekday_factors) != DAYS_IN_WEEK or any(factor <= 0.0 for factor in weekday_factors):
        raise ForecastValidationError("weekday_factors must contain 7 strictly positive numbers.")

    level = validate_non_negative_finite_float(deseasonalised_values[0], "deseasonalised_values[0]")
    _ = validate_non_negative_finite_float(actual_values[0], "actual_values[0]")
    initial_level = level
    smoothed_levels: list[float] = [level]
    one_step_forecasts: list[float] = []
    residuals: list[float] = []

    for idx in range(1, len(deseasonalised_values)):
        deseason_val = validate_non_negative_finite_float(
            deseasonalised_values[idx], f"deseasonalised_values[{idx}]"
        )
        actual_val = validate_non_negative_finite_float(actual_values[idx], f"actual_values[{idx}]")
        obs_date = observation_dates[idx]

        factor = weekday_factors[obs_date.weekday()]
        one_step_pred = level * factor
        one_step_forecasts.append(one_step_pred)
        residuals.append(actual_val - one_step_pred)

        level = validated_alpha * deseason_val + (1.0 - validated_alpha) * level
        smoothed_levels.append(level)

    return SmoothingResult(
        initial_level=initial_level,
        final_level=level,
        smoothed_levels=tuple(smoothed_levels),
        one_step_forecasts=tuple(one_step_forecasts),
        residuals=tuple(residuals),
    )


def generate_daily_forecasts(
    smoothed_level: float,
    weekday_factors: Sequence[float],
    residual_std: float,
    as_of_date: datetime.date,
    horizon_days: int,
    z_score: float = PREDICTION_INTERVAL_Z_SCORE_95,
) -> tuple[DailyForecastPoint, ...]:
    """Generate deterministic daily demand forecasts and approximate 95% intervals.

    Forecast dates span ``[as_of_date, as_of_date + horizon_days - 1]`` chronologically.
    Horizon-dependent prediction intervals use:
        ``predicted_mean +/- z_score * residual_std * sqrt(horizon_step)``
    with non-negative clamping at 0.0.

    Args:
        smoothed_level: Final SES deseasonalised demand level ``L(T)``.
        weekday_factors: Sequence of 7 positive weekday factors.
        residual_std: Estimated one-step-ahead residual standard deviation.
        as_of_date: First day of the forecast horizon.
        horizon_days: Number of days to forecast.
        z_score: Normal quantile multiplier (default 1.96 for approximate 95% band).

    Returns:
        Chronologically ordered tuple of ``DailyForecastPoint`` objects.

    Raises:
        ForecastValidationError: If parameters fail validation.
    """
    ref_date = validate_date_value(as_of_date, "as_of_date")
    validated_horizon = validate_forecast_horizon(horizon_days)
    validated_level = validate_non_negative_finite_float(smoothed_level, "smoothed_level")
    validated_std = validate_non_negative_finite_float(residual_std, "residual_std")
    validated_z = validate_non_negative_finite_float(z_score, "z_score")
    if len(weekday_factors) != DAYS_IN_WEEK or any(factor <= 0.0 for factor in weekday_factors):
        raise ForecastValidationError("weekday_factors must contain 7 strictly positive numbers.")

    points: list[DailyForecastPoint] = []
    for step in range(1, validated_horizon + 1):
        forecast_date = ref_date + datetime.timedelta(days=step - 1)
        weekday = forecast_date.weekday()
        factor = weekday_factors[weekday]
        predicted = max(0.0, validated_level * factor)
        margin = validated_z * validated_std * math.sqrt(step)
        lower = max(0.0, predicted - margin)
        upper = max(predicted, predicted + margin)
        points.append(
            DailyForecastPoint(
                forecast_date=forecast_date,
                weekday=weekday,
                weekday_name=WEEKDAY_NAMES[weekday],
                weekday_factor=factor,
                predicted_units=predicted,
                lower_prediction_bound=lower,
                upper_prediction_bound=upper,
            )
        )
    return tuple(points)
