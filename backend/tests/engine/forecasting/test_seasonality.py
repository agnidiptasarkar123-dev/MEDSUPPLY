import datetime

import pytest
from app.engine.forecasting.domain import DailyConsumptionRecord
from app.engine.forecasting.seasonality import (
    deseasonalise_observations,
    estimate_weekday_factors,
    reseasonalise_value,
)
from app.engine.forecasting.validation import ForecastValidationError


def _make_90_day_records(
    as_of: datetime.date,
    weekday_values: dict[int, float],
) -> list[DailyConsumptionRecord]:
    start = as_of - datetime.timedelta(days=90)
    return [
        DailyConsumptionRecord(
            date=(d := start + datetime.timedelta(days=offset)),
            units_used=weekday_values[d.weekday()],
        )
        for offset in range(90)
    ]


def test_estimate_weekday_factors_insufficient_or_zero_demand():
    as_of = datetime.date(2026, 4, 1)
    assert estimate_weekday_factors([]).applied is False

    few_records = [
        DailyConsumptionRecord(date=as_of - datetime.timedelta(days=i + 1), units_used=10.0)
        for i in range(27)
    ]
    res_few = estimate_weekday_factors(few_records)
    assert res_few.applied is False
    assert res_few.weekday_factors == (1.0,) * 7

    zero_records = _make_90_day_records(as_of, {wd: 0.0 for wd in range(7)})
    res_zero = estimate_weekday_factors(zero_records)
    assert res_zero.applied is False
    assert res_zero.weekday_factors == (1.0,) * 7


def test_estimate_weekday_factors_only_one_sufficient_weekday_falls_back():
    start = datetime.date(2026, 1, 5)  # Monday
    records = [
        DailyConsumptionRecord(
            date=start + datetime.timedelta(days=7 * week),
            units_used=20.0,
        )
        for week in range(30)
    ]
    res = estimate_weekday_factors(records, min_total_observations=28, min_weekday_observations=4)
    assert res.applied is False
    assert res.weekday_factors == (1.0,) * 7


def test_estimate_weekday_factors_shrinkage_bounds_and_normalization():
    as_of = datetime.date(2026, 4, 1)
    # High weekdays, very low Sunday (0.0) -> tests clamping and normalization
    weekday_values = {0: 40.0, 1: 40.0, 2: 40.0, 3: 40.0, 4: 40.0, 5: 20.0, 6: 0.0}
    records = _make_90_day_records(as_of, weekday_values)
    res = estimate_weekday_factors(records)
    assert res.applied is True
    assert res.fallback_weekdays == ()
    assert sum(res.weekday_factors) / 7.0 == pytest.approx(1.0, abs=1e-9)
    assert all(0.25 <= f <= 2.50 for f in res.weekday_factors)
    assert res.weekday_factors[0] > res.weekday_factors[6]


def test_estimate_weekday_factors_partial_weekday_fallback_keeps_sparse_weekday_at_one():
    as_of = datetime.date(2026, 4, 1)
    records = [
        r
        for r in _make_90_day_records(
            as_of, {0: 30.0, 1: 10.0, 2: 20.0, 3: 20.0, 4: 20.0, 5: 20.0, 6: 20.0}
        )
        if r.date.weekday() != 6
    ]
    # Add only 2 Sundays (< 4)
    sundays = [
        r
        for r in _make_90_day_records(as_of, {wd: 5.0 for wd in range(7)})
        if r.date.weekday() == 6
    ][:2]
    res = estimate_weekday_factors(records + sundays)
    assert res.applied is True
    assert res.fallback_weekdays == (6,)
    assert res.weekday_factors[6] == 1.0
    assert sum(res.weekday_factors) / 7.0 == pytest.approx(1.0, abs=1e-9)


def test_deseasonalise_and_reseasonalise_round_trip():
    factors = (1.2, 1.0, 1.0, 1.0, 1.0, 0.9, 0.9)
    monday = datetime.date(2026, 3, 30)  # weekday() == 0
    records = [DailyConsumptionRecord(date=monday, units_used=24.0)]
    deseas = deseasonalise_observations(records, factors)
    assert deseas == (pytest.approx(20.0),)
    assert reseasonalise_value(deseas[0], monday, factors) == pytest.approx(24.0)


def test_seasonality_validation_errors():
    with pytest.raises(ForecastValidationError):
        estimate_weekday_factors([], min_factor=0.0)
    with pytest.raises(ForecastValidationError):
        estimate_weekday_factors([], shrinkage_strength=-1.0)
    with pytest.raises(ForecastValidationError):
        deseasonalise_observations([], [1.0, 1.0])
    with pytest.raises(ForecastValidationError):
        reseasonalise_value(10.0, datetime.date(2026, 4, 1), [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.0])
