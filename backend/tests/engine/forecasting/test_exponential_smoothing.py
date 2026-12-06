import datetime
import math

import pytest
from app.engine.forecasting.exponential_smoothing import (
    generate_daily_forecasts,
    run_simple_exponential_smoothing,
)
from app.engine.forecasting.validation import ForecastValidationError


def test_run_simple_exponential_smoothing_exact_math():
    dates = [
        datetime.date(2026, 3, 29),
        datetime.date(2026, 3, 30),
        datetime.date(2026, 3, 31),
    ]
    actuals = [10.0, 20.0, 15.0]
    factors = (1.0,) * 7
    result = run_simple_exponential_smoothing(
        deseasonalised_values=actuals,
        actual_values=actuals,
        observation_dates=dates,
        weekday_factors=factors,
        alpha=0.3,
    )
    assert result.initial_level == pytest.approx(10.0)
    # t=1: pred=10, resid=10, L1 = 0.3*20 + 0.7*10 = 13.0
    # t=2: pred=13, resid=2,  L2 = 0.3*15 + 0.7*13 = 13.6
    assert result.one_step_forecasts == pytest.approx((10.0, 13.0))
    assert result.residuals == pytest.approx((10.0, 2.0))
    assert result.smoothed_levels == pytest.approx((10.0, 13.0, 13.6))
    assert result.final_level == pytest.approx(13.6)


def test_run_ses_rejects_invalid_inputs():
    d = [datetime.date(2026, 3, 31)]
    factors = (1.0,) * 7
    with pytest.raises(ForecastValidationError):
        run_simple_exponential_smoothing([], [], [], factors)
    with pytest.raises(ForecastValidationError):
        run_simple_exponential_smoothing([1.0], [1.0, 2.0], d, factors)
    with pytest.raises(ForecastValidationError):
        run_simple_exponential_smoothing([1.0], [1.0], d, (1.0, 0.0, 1.0, 1.0, 1.0, 1.0, 1.0))


def test_generate_daily_forecasts_horizon_and_intervals():
    as_of = datetime.date(2026, 4, 1)  # Wednesday (weekday 2)
    factors = (1.0, 1.0, 1.5, 1.0, 1.0, 0.5, 1.0)
    points = generate_daily_forecasts(
        smoothed_level=10.0,
        weekday_factors=factors,
        residual_std=2.0,
        as_of_date=as_of,
        horizon_days=5,
    )
    assert len(points) == 5
    assert [p.forecast_date for p in points] == [
        as_of + datetime.timedelta(days=i) for i in range(5)
    ]
    assert points[0].weekday == 2
    assert points[0].weekday_name == "Wednesday"
    assert points[0].predicted_units == pytest.approx(15.0)
    assert points[0].lower_prediction_bound == pytest.approx(15.0 - 1.96 * 2.0 * 1.0)
    assert points[0].upper_prediction_bound == pytest.approx(15.0 + 1.96 * 2.0 * 1.0)

    # Step 4 (Saturday, factor 0.5): predicted=5.0, margin=1.96*2*sqrt(4)=7.84 -> clamped to 0.0
    assert points[3].predicted_units == pytest.approx(5.0)
    assert points[3].lower_prediction_bound == 0.0
    assert points[3].upper_prediction_bound == pytest.approx(5.0 + 1.96 * 2.0 * math.sqrt(4))


def test_generate_daily_forecasts_rejects_bad_weekday_factors():
    with pytest.raises(ForecastValidationError):
        generate_daily_forecasts(
            smoothed_level=10.0,
            weekday_factors=(1.0, 1.0),
            residual_std=1.0,
            as_of_date=datetime.date(2026, 4, 1),
            horizon_days=5,
        )
