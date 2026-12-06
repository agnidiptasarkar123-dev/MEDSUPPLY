import datetime

import pytest
from app.engine.forecasting.demand import (
    detect_irregular_consumption,
    extract_demand_window,
    get_history_window_bounds,
)
from app.engine.forecasting.domain import DailyConsumptionRecord
from app.engine.forecasting.validation import ForecastValidationError


def test_get_history_window_bounds_90_days():
    as_of = datetime.date(2026, 4, 1)
    start, end = get_history_window_bounds(as_of)
    assert start == datetime.date(2026, 1, 1)
    assert end == datetime.date(2026, 3, 31)
    assert (end - start).days + 1 == 90


def test_get_history_window_bounds_rejects_invalid_window_days():
    with pytest.raises(ForecastValidationError, match="at least 1"):
        get_history_window_bounds(datetime.date(2026, 4, 1), window_days=0)


def test_extract_demand_window_tracks_missing_zeros_and_out_of_window():
    as_of = datetime.date(2026, 4, 1)
    records = [
        DailyConsumptionRecord(date=datetime.date(2025, 12, 31), units_used=99.0),  # D-91 excluded
        DailyConsumptionRecord(date=datetime.date(2026, 1, 1), units_used=0.0),  # D-90 included
        DailyConsumptionRecord(date=datetime.date(2026, 3, 31), units_used=10.0),  # D-1 included
    ]
    summary = extract_demand_window(records, as_of)
    assert summary.window_start == datetime.date(2026, 1, 1)
    assert summary.window_end == datetime.date(2026, 3, 31)
    assert summary.expected_days == 90
    assert len(summary.observed_records) == 2
    assert len(summary.missing_dates) == 88
    assert summary.zero_consumption_count == 1
    assert summary.out_of_window_count == 1
    assert summary.global_mean == pytest.approx(5.0)


def test_extract_demand_window_empty_records():
    as_of = datetime.date(2026, 4, 1)
    summary = extract_demand_window([], as_of)
    assert summary.observed_records == ()
    assert len(summary.missing_dates) == 90
    assert summary.global_mean is None


def test_detect_irregular_consumption():
    assert detect_irregular_consumption([10.0, 10.0, 10.0]) is None
    assert detect_irregular_consumption([5.0] * 10) is None
    assert detect_irregular_consumption([10.0, 11.0, 9.0, 10.0, 11.0, 10.0]) is None
    warning = detect_irregular_consumption([10.0] * 29 + [500.0])
    assert warning is not None
    assert "Extreme consumption spike detected" in warning
