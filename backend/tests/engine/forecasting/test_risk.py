import datetime
import math

import pytest
from app.engine.forecasting.domain import DailyForecastPoint, RiskTier
from app.engine.forecasting.risk import (
    calculate_average_daily_demand,
    calculate_days_of_cover,
    calculate_stockout_date,
    classify_risk,
)
from app.engine.forecasting.validation import ForecastValidationError


def test_calculate_average_daily_demand():
    as_of = datetime.date(2026, 4, 1)
    points = [
        DailyForecastPoint(
            forecast_date=as_of + datetime.timedelta(days=i),
            weekday=(as_of + datetime.timedelta(days=i)).weekday(),
            weekday_name="Day",
            weekday_factor=1.0,
            predicted_units=float(i + 1),
            lower_prediction_bound=0.0,
            upper_prediction_bound=float(i + 2),
        )
        for i in range(7)
    ]
    assert calculate_average_daily_demand(points) == pytest.approx(4.0)
    assert calculate_average_daily_demand(points[:3], window_days=7) is None
    with pytest.raises(ForecastValidationError):
        calculate_average_daily_demand(points, window_days=0)


def test_calculate_days_of_cover_cases():
    assert calculate_days_of_cover(100, None) is None
    assert calculate_days_of_cover(100, 0.0) is None
    assert calculate_days_of_cover(100, 1e-12) is None
    assert calculate_days_of_cover(0, 5.0) == 0.0
    assert calculate_days_of_cover(35, 10.0) == pytest.approx(3.5)

    with pytest.raises(ForecastValidationError):
        calculate_days_of_cover(-1, 5.0)
    with pytest.raises(ForecastValidationError):
        calculate_days_of_cover(10, math.inf)
    with pytest.raises(ForecastValidationError):
        calculate_days_of_cover(10, math.nan)


def test_calculate_stockout_date_cases():
    as_of = datetime.date(2026, 4, 1)
    assert calculate_stockout_date(as_of, 10, None) == (None, None)
    assert calculate_stockout_date(as_of, 0, 0.0) == (as_of, None)
    assert calculate_stockout_date(as_of, 31, 3.1) == (datetime.date(2026, 4, 5), None)
    assert calculate_stockout_date(as_of, 30, 3.0) == (datetime.date(2026, 4, 4), None)

    huge_date, warning = calculate_stockout_date(as_of, 10**12, 1e10)
    assert huge_date is None
    assert warning is not None
    assert "date.max" in warning

    with pytest.raises(ForecastValidationError):
        calculate_stockout_date(as_of, 10, -1.0)
    with pytest.raises(ForecastValidationError):
        calculate_stockout_date(as_of, 10, math.nan)


@pytest.mark.parametrize(
    ("days_of_cover", "expected_tier"),
    [
        (None, RiskTier.UNKNOWN),
        (0.0, RiskTier.CRITICAL),
        (2.9999, RiskTier.CRITICAL),
        (3.0, RiskTier.CRITICAL),
        (3.0001, RiskTier.HIGH),
        (7.0, RiskTier.HIGH),
        (7.0001, RiskTier.MEDIUM),
        (14.0, RiskTier.MEDIUM),
        (14.0001, RiskTier.LOW),
        (120.0, RiskTier.LOW),
    ],
)
def test_classify_risk_exact_thresholds(days_of_cover, expected_tier):
    assert classify_risk(days_of_cover) == expected_tier


@pytest.mark.parametrize("bad_doc", [-0.001, math.nan, math.inf, True])
def test_classify_risk_rejects_invalid_values(bad_doc):
    with pytest.raises(ForecastValidationError):
        classify_risk(bad_doc)
