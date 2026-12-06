import datetime

from app.engine.procurement import (
    calculate_lead_time_demand,
    calculate_target_cover_demand,
)

from tests.engine.procurement.helpers import make_forecast


def test_lead_time_and_target_cover_sum_exact_forecast_dates() -> None:
    as_of = datetime.date(2026, 4, 1)
    demands = [10.0, 20.0, 30.0, 5.0, 5.0, 5.0, 5.0, 5.0]
    forecast = make_forecast(as_of_date=as_of, daily_demands=demands)

    # Lead time = 3 -> days 0, 1, 2 => 10 + 20 + 30 = 60
    ltd = calculate_lead_time_demand(
        daily_forecasts=forecast.daily_forecasts,
        as_of_date=as_of,
        lead_time_days=3,
    )
    assert ltd == 60.0

    # Arrival = day 3 (2026-04-04), target cover = 4 -> days 3, 4, 5, 6 => 20
    tcd = calculate_target_cover_demand(
        daily_forecasts=forecast.daily_forecasts,
        as_of_date=as_of,
        expected_arrival_date=as_of + datetime.timedelta(days=3),
        target_cover_days=4,
    )
    assert tcd == 20.0


def test_missing_or_short_forecast_horizon_returns_none() -> None:
    as_of = datetime.date(2026, 4, 1)
    forecast = make_forecast(as_of_date=as_of, daily_demands=[10.0, 10.0, 10.0])

    assert (
        calculate_lead_time_demand(
            daily_forecasts=forecast.daily_forecasts,
            as_of_date=as_of,
            lead_time_days=5,
        )
        is None
    )
    assert (
        calculate_target_cover_demand(
            daily_forecasts=forecast.daily_forecasts,
            as_of_date=as_of,
            expected_arrival_date=as_of + datetime.timedelta(days=2),
            target_cover_days=3,
        )
        is None
    )
