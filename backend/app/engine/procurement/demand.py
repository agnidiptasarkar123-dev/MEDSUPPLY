import datetime
from collections.abc import Sequence

from app.engine.forecasting.domain import DailyForecastPoint
from app.engine.redistribution.validation import validate_forecast_window_coverage


def calculate_lead_time_demand(
    *,
    daily_forecasts: Sequence[DailyForecastPoint],
    as_of_date: datetime.date,
    lead_time_days: int,
) -> float | None:
    """Sum actual daily forecast demand across ``[as_of_date, as_of_date + lead_time_days - 1]``.

    Never multiplies a single daily average when daily forecasts are required and never
    extrapolates beyond covered forecast dates.

    Args:
        daily_forecasts: Module 01 ``DailyForecastPoint`` sequence.
        as_of_date: Snapshot reference date ``D``.
        lead_time_days: Supplier lead time ``L >= 1``.

    Returns:
        Exact float sum of predicted daily units over ``L`` days, or ``None`` if uncovered.
    """
    end_date = as_of_date + datetime.timedelta(days=lead_time_days - 1)
    if not validate_forecast_window_coverage(
        daily_forecasts, start_date=as_of_date, end_date=end_date
    ):
        return None
    return sum(
        point.predicted_units
        for point in daily_forecasts
        if as_of_date <= point.forecast_date <= end_date
    )


def calculate_target_cover_demand(
    *,
    daily_forecasts: Sequence[DailyForecastPoint],
    as_of_date: datetime.date,
    expected_arrival_date: datetime.date,
    target_cover_days: int,
) -> float | None:
    """Sum predicted demand across ``[expected_arrival_date, expected_arrival_date + cover - 1]``.

    Args:
        daily_forecasts: Module 01 ``DailyForecastPoint`` sequence.
        as_of_date: Planning reference date ``D``.
        expected_arrival_date: Supplier arrival date ``D + L``.
        target_cover_days: Target coverage horizon ``C >= 1`` in days.

    Returns:
        Exact float sum of post-arrival target cover demand, or ``None`` if uncovered.
    """
    target_end = expected_arrival_date + datetime.timedelta(days=target_cover_days - 1)
    if not validate_forecast_window_coverage(
        daily_forecasts, start_date=as_of_date, end_date=target_end
    ):
        return None
    return sum(
        point.predicted_units
        for point in daily_forecasts
        if expected_arrival_date <= point.forecast_date <= target_end
    )
