import datetime
import math

import numpy as np
import pytest
from app.engine.redistribution import (
    SafetyStockOverride,
    SafetyStockStatus,
    calculate_safety_stock,
)

from tests.engine.redistribution.helpers import make_history_series


def test_calculate_safety_stock_uses_historical_ddof1_and_ceil():
    as_of = datetime.date(2026, 4, 1)
    values = [10.0, 20.0] * 15  # 30 records
    series = make_history_series(
        facility_id="F1", medicine_id="M1", as_of_date=as_of, values=values
    )
    res = calculate_safety_stock(
        facility_id="F1",
        medicine_id="M1",
        as_of_date=as_of,
        historical_records=series.records,
        z_score=1.645,
        protection_horizon_days=14,
    )
    expected_std = float(np.std(np.array(values), ddof=1))
    expected_units = int(math.ceil(1.645 * expected_std * math.sqrt(14)))
    assert res.status == SafetyStockStatus.CALCULATED
    assert res.daily_demand_std == pytest.approx(expected_std)
    assert res.safety_stock_units == expected_units


def test_calculate_safety_stock_missing_insufficient_and_override():
    as_of = datetime.date(2026, 4, 1)

    missing = calculate_safety_stock(
        facility_id="F1",
        medicine_id="M1",
        as_of_date=as_of,
        historical_records=None,
    )
    assert missing.status == SafetyStockStatus.UNKNOWN
    assert missing.safety_stock_units is None

    short_series = make_history_series(
        facility_id="F1", medicine_id="M1", as_of_date=as_of, values=[10.0] * 20
    )
    insufficient = calculate_safety_stock(
        facility_id="F1",
        medicine_id="M1",
        as_of_date=as_of,
        historical_records=short_series.records,
    )
    assert insufficient.status == SafetyStockStatus.UNKNOWN
    assert insufficient.safety_stock_units is None

    override_res = calculate_safety_stock(
        facility_id="F1",
        medicine_id="M1",
        as_of_date=as_of,
        historical_records=None,
        override=SafetyStockOverride(facility_id="F1", medicine_id="M1", safety_stock_units=25),
    )
    assert override_res.status == SafetyStockStatus.OVERRIDE
    assert override_res.safety_stock_units == 25
