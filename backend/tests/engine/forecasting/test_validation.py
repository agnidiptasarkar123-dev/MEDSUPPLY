import datetime
import math
from dataclasses import dataclass

import pytest
from app.engine.forecasting.validation import (
    ForecastValidationError,
    validate_alpha,
    validate_consumption_history,
    validate_date_value,
    validate_forecast_horizon,
    validate_inventory_batches,
    validate_non_empty_text,
    validate_non_negative_finite_float,
    validate_non_negative_int,
)


@dataclass(frozen=True)
class RawRecord:
    date: object
    units_used: object


@dataclass(frozen=True)
class RawBatch:
    batch_id: object
    quantity: object
    expiry_date: object


def test_validate_non_empty_text_accepts_and_strips():
    assert validate_non_empty_text("  FAC-01  ", "facility_id") == "FAC-01"


@pytest.mark.parametrize("bad_value", [123, None, "", "   ", "\t\n"])
def test_validate_non_empty_text_rejects_invalid(bad_value):
    with pytest.raises(ForecastValidationError):
        validate_non_empty_text(bad_value, "facility_id")


def test_validate_date_value_accepts_date_and_iso_string():
    d = datetime.date(2026, 4, 1)
    assert validate_date_value(d, "as_of_date") == d
    assert validate_date_value("2026-04-01", "as_of_date") == d


@pytest.mark.parametrize(
    "bad_date",
    [
        datetime.datetime(2026, 4, 1, 12, 0),
        "2026-02-30",
        "2026-04-01T00:00:00",
        "not-a-date",
        20260401,
        None,
    ],
)
def test_validate_date_value_rejects_invalid(bad_date):
    with pytest.raises(ForecastValidationError):
        validate_date_value(bad_date, "date")


def test_validate_non_negative_int_valid_and_invalid():
    assert validate_non_negative_int(0, "quantity") == 0
    assert validate_non_negative_int(10**12, "quantity") == 10**12
    for bad in [-1, True, False, 1.5, "10", None]:
        with pytest.raises(ForecastValidationError):
            validate_non_negative_int(bad, "quantity")


def test_validate_non_negative_finite_float_valid_and_invalid():
    assert validate_non_negative_finite_float(0, "units_used") == 0.0
    assert validate_non_negative_finite_float(12.5, "units_used") == 12.5
    for bad in [-0.01, True, False, math.nan, math.inf, -math.inf, "12.5", None]:
        with pytest.raises(ForecastValidationError):
            validate_non_negative_finite_float(bad, "units_used")


def test_validate_alpha_valid_and_invalid():
    assert validate_alpha(0.3) == pytest.approx(0.3)
    assert validate_alpha(1.0) == pytest.approx(1.0)
    assert validate_alpha(1) == pytest.approx(1.0)
    for bad in [0.0, -0.1, 1.01, math.nan, math.inf, True, "0.3"]:
        with pytest.raises(ForecastValidationError):
            validate_alpha(bad)


def test_validate_forecast_horizon_valid_and_invalid():
    assert validate_forecast_horizon(1) == 1
    assert validate_forecast_horizon(30) == 30
    assert validate_forecast_horizon(365) == 365
    for bad in [0, -5, 366, True, 30.0, "30"]:
        with pytest.raises(ForecastValidationError):
            validate_forecast_horizon(bad)


def test_validate_consumption_history_sorts_without_mutating_input():
    as_of = datetime.date(2026, 4, 1)
    r2 = RawRecord(date=datetime.date(2026, 3, 2), units_used=5.0)
    r1 = RawRecord(date=datetime.date(2026, 3, 1), units_used=3.0)
    records = [r2, r1]
    result = validate_consumption_history(records, as_of)
    assert result == (r1, r2)
    assert records == [r2, r1]


def test_validate_consumption_history_rejects_future_same_day_and_duplicates():
    as_of = datetime.date(2026, 4, 1)
    with pytest.raises(ForecastValidationError, match="on or after as_of_date"):
        validate_consumption_history([RawRecord(date=as_of, units_used=1.0)], as_of)
    with pytest.raises(ForecastValidationError, match="on or after as_of_date"):
        validate_consumption_history(
            [RawRecord(date=as_of + datetime.timedelta(days=1), units_used=1.0)], as_of
        )
    d = datetime.date(2026, 3, 15)
    with pytest.raises(ForecastValidationError, match="Duplicate"):
        validate_consumption_history(
            [RawRecord(date=d, units_used=2.0), RawRecord(date=d, units_used=3.0)], as_of
        )


def test_validate_inventory_batches_accepts_and_rejects():
    batch = RawBatch(batch_id="B1", quantity=10, expiry_date=datetime.date(2026, 5, 1))
    assert validate_inventory_batches([batch]) == (batch,)

    with pytest.raises(ForecastValidationError):
        validate_inventory_batches(
            [RawBatch(batch_id="", quantity=10, expiry_date=datetime.date(2026, 5, 1))]
        )
    with pytest.raises(ForecastValidationError):
        validate_inventory_batches(
            [RawBatch(batch_id="B1", quantity=-1, expiry_date=datetime.date(2026, 5, 1))]
        )
    with pytest.raises(ForecastValidationError):
        validate_inventory_batches([RawBatch(batch_id="B1", quantity=10, expiry_date="bad")])
