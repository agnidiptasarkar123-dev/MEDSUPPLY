import datetime

import pytest
from app.engine.expiry import DemandScenario, ExpiryValidationError, simulate_fefo
from app.engine.forecasting import DailyForecastPoint, InventoryBatch


def _make_forecasts(
    as_of: datetime.date,
    daily_demands: list[float],
) -> tuple[DailyForecastPoint, ...]:
    return tuple(
        DailyForecastPoint(
            forecast_date=as_of + datetime.timedelta(days=i),
            weekday=(as_of + datetime.timedelta(days=i)).weekday(),
            weekday_name="Day",
            weekday_factor=1.0,
            predicted_units=d,
            lower_prediction_bound=max(0.0, d - 1.0),
            upper_prediction_bound=d + 1.0,
        )
        for i, d in enumerate(daily_demands)
    )


def test_fefo_consumes_earliest_expiry_first_and_retires_at_end_of_expiry_date():
    as_of = datetime.date(2026, 12, 6)
    # 5 days: Dec 6, 7, 8, 9, 10
    forecasts = _make_forecasts(as_of, [10.0, 10.0, 10.0, 10.0, 10.0])
    batches = [
        InventoryBatch(batch_id="B-LATE", quantity=40, expiry_date=datetime.date(2026, 12, 20)),
        InventoryBatch(batch_id="B-EXP", quantity=15, expiry_date=datetime.date(2026, 12, 5)),
        InventoryBatch(batch_id="B-EARLY", quantity=25, expiry_date=datetime.date(2026, 12, 7)),
    ]

    proj = simulate_fefo(batches, forecasts, as_of, datetime.date(2026, 12, 10))
    assert proj.opening_usable_inventory == 65
    assert proj.already_expired_inventory == 15

    outcomes = {o.batch_id: o for o in proj.batch_outcomes}
    # B-EARLY (25, exp Dec 7): Dec 6 consumes 10, Dec 7 consumes 10 -> 5 wasted at end of Dec 7!
    assert outcomes["B-EARLY"].projected_consumed == pytest.approx(20.0)
    assert outcomes["B-EARLY"].projected_wastage == pytest.approx(5.0)
    assert outcomes["B-EARLY"].closing_usable_quantity == pytest.approx(0.0)

    # B-LATE (40, exp Dec 20): Dec 8, 9, 10 consume 30 -> 10 closing usable
    assert outcomes["B-LATE"].projected_consumed == pytest.approx(30.0)
    assert outcomes["B-LATE"].projected_wastage == pytest.approx(0.0)
    assert outcomes["B-LATE"].closing_usable_quantity == pytest.approx(10.0)

    # Already expired B-EXP: excluded from usable, not combined into future wastage
    assert outcomes["B-EXP"].is_already_expired is True
    assert outcomes["B-EXP"].projected_consumed == 0.0
    assert outcomes["B-EXP"].projected_wastage == 0.0

    # Dec 7 ledger verifies 5 expired at end of Dec 7 and B-LATE untouched before Dec 8
    assert proj.daily_ledger[0].batches_consumed[0].batch_id == "B-EARLY"
    assert proj.daily_ledger[1].expired_at_end_of_day == pytest.approx(5.0)
    assert proj.daily_ledger[2].batches_consumed[0].batch_id == "B-LATE"


def test_fefo_tie_breaker_zero_quantity_and_unmet_demand():
    as_of = datetime.date(2026, 4, 1)
    forecasts = _make_forecasts(as_of, [15.0, 20.0])
    batches = [
        InventoryBatch(batch_id="B-2", quantity=10, expiry_date=datetime.date(2026, 4, 5)),
        InventoryBatch(batch_id="B-0", quantity=0, expiry_date=datetime.date(2026, 4, 3)),
        InventoryBatch(batch_id="B-1", quantity=10, expiry_date=datetime.date(2026, 4, 5)),
    ]

    proj = simulate_fefo(batches, forecasts, as_of, as_of + datetime.timedelta(days=1))
    assert proj.total_projected_consumption == pytest.approx(20.0)
    assert proj.total_unmet_demand == pytest.approx(15.0)
    # Day 1 consumes all of B-1 (10) and 5 of B-2 before B-2 finishes on Day 2
    assert [a.batch_id for a in proj.daily_ledger[0].batches_consumed] == ["B-1", "B-2"]


def test_fefo_demand_scenario_bounds_and_validation_errors():
    as_of = datetime.date(2026, 4, 1)
    forecasts = _make_forecasts(as_of, [5.0, 5.0])
    batches = [
        InventoryBatch(batch_id="B1", quantity=10, expiry_date=as_of + datetime.timedelta(days=1))
    ]

    low_proj = simulate_fefo(
        batches, forecasts, as_of, as_of + datetime.timedelta(days=1), DemandScenario.LOW
    )
    high_proj = simulate_fefo(
        batches, forecasts, as_of, as_of + datetime.timedelta(days=1), DemandScenario.HIGH
    )
    assert low_proj.total_projected_wastage == pytest.approx(2.0)
    assert high_proj.total_projected_wastage == pytest.approx(0.0)

    with pytest.raises(ExpiryValidationError, match="cannot precede"):
        simulate_fefo(batches, forecasts, as_of, as_of - datetime.timedelta(days=1))

    with pytest.raises(ExpiryValidationError, match="Incomplete forecast coverage"):
        simulate_fefo(batches, forecasts, as_of, as_of + datetime.timedelta(days=2))
