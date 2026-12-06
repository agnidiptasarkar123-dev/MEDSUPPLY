import datetime

import pytest
from app.engine.forecasting import (
    ConfidenceStatus,
    Criticality,
    DailyConsumptionRecord,
    FacilityInfo,
    ForecastInput,
    InventoryBatch,
    MedicineInfo,
    RiskTier,
    forecast_facility_medicine,
)
from pydantic import ValidationError


def _facility() -> FacilityInfo:
    return FacilityInfo(facility_id="FAC-EDGE", facility_name="Edge Clinic")


def _medicine() -> MedicineInfo:
    return MedicineInfo(
        medicine_id="MED-EDGE",
        medicine_name="Test Med",
        unit="units",
        criticality=Criticality.STANDARD,
    )


def _make_history(
    as_of: datetime.date,
    offsets_and_values: list[tuple[int, float]],
) -> tuple[DailyConsumptionRecord, ...]:
    return tuple(
        DailyConsumptionRecord(
            date=as_of - datetime.timedelta(days=offset),
            units_used=val,
        )
        for offset, val in offsets_and_values
    )


def test_edge_case_empty_and_all_expired_and_same_day_expiry():
    as_of = datetime.date(2026, 4, 1)
    history = _make_history(as_of, [(i, 10.0) for i in range(1, 91)])

    # Empty batch list -> 0 usable stock -> immediate stockout
    empty_resp = forecast_facility_medicine(
        ForecastInput(
            facility=_facility(),
            medicine=_medicine(),
            as_of_date=as_of,
            consumption_history=history,
            inventory_batches=(),
        )
    )
    assert empty_resp.usable_stock == 0
    assert empty_resp.days_of_cover == 0.0
    assert empty_resp.predicted_stockout_date == as_of
    assert empty_resp.risk_tier == RiskTier.CRITICAL

    # All-expired inventory -> 0 usable stock -> immediate stockout
    expired_resp = forecast_facility_medicine(
        ForecastInput(
            facility=_facility(),
            medicine=_medicine(),
            as_of_date=as_of,
            consumption_history=history,
            inventory_batches=(
                InventoryBatch(
                    batch_id="EXP1", quantity=200, expiry_date=datetime.date(2026, 3, 31)
                ),
            ),
        )
    )
    assert expired_resp.usable_stock == 0
    assert expired_resp.expired_stock == 200
    assert expired_resp.risk_tier == RiskTier.CRITICAL

    # Same-day expiry -> usable today
    same_day_resp = forecast_facility_medicine(
        ForecastInput(
            facility=_facility(),
            medicine=_medicine(),
            as_of_date=as_of,
            consumption_history=history,
            inventory_batches=(InventoryBatch(batch_id="SD1", quantity=50, expiry_date=as_of),),
        )
    )
    assert same_day_resp.usable_stock == 50
    assert same_day_resp.days_of_cover == pytest.approx(5.0)
    assert same_day_resp.risk_tier == RiskTier.HIGH


def test_edge_case_all_zero_historical_demand():
    as_of = datetime.date(2026, 4, 1)
    history = _make_history(as_of, [(i, 0.0) for i in range(1, 91)])
    resp = forecast_facility_medicine(
        ForecastInput(
            facility=_facility(),
            medicine=_medicine(),
            as_of_date=as_of,
            consumption_history=history,
            inventory_batches=(
                InventoryBatch(batch_id="B1", quantity=50, expiry_date=datetime.date(2026, 8, 1)),
            ),
        )
    )
    assert resp.forecast_daily_demand == 0.0
    assert resp.days_of_cover is None
    assert resp.predicted_stockout_date is None
    assert resp.risk_tier == RiskTier.UNKNOWN
    assert resp.confidence_status == ConfidenceStatus.INSUFFICIENT_DATA


def test_edge_case_one_extreme_consumption_spike():
    as_of = datetime.date(2026, 4, 1)
    pairs = [(i, 10.0) for i in range(2, 91)] + [(1, 1000.0)]
    resp = forecast_facility_medicine(
        ForecastInput(
            facility=_facility(),
            medicine=_medicine(),
            as_of_date=as_of,
            consumption_history=_make_history(as_of, pairs),
            inventory_batches=(
                InventoryBatch(batch_id="B1", quantity=500, expiry_date=datetime.date(2026, 8, 1)),
            ),
        )
    )
    assert any("Extreme consumption spike" in w for w in resp.data_quality_warnings)
    assert resp.confidence_status != ConfidenceStatus.HIGH


def test_edge_case_missing_weekday_records_and_min_observation_threshold():
    as_of = datetime.date(2026, 4, 1)
    # Exactly 28 observations -> forecasting runs
    history_28 = _make_history(as_of, [(i, 10.0) for i in range(1, 29)])
    resp_28 = forecast_facility_medicine(
        ForecastInput(
            facility=_facility(),
            medicine=_medicine(),
            as_of_date=as_of,
            consumption_history=history_28,
            inventory_batches=(
                InventoryBatch(batch_id="B1", quantity=70, expiry_date=datetime.date(2026, 8, 1)),
            ),
            forecast_horizon_days=3,  # Test horizon < 7 still computes 7-day average demand
        )
    )
    assert resp_28.risk_tier == RiskTier.HIGH
    assert len(resp_28.daily_forecasts) == 3

    # Drop Sundays across 90 days -> Sunday falls back to 1.0
    non_sundays = [
        DailyConsumptionRecord(date=d, units_used=12.0)
        for offset in range(1, 91)
        if (d := as_of - datetime.timedelta(days=offset)).weekday() != 6
    ]
    resp_no_sun = forecast_facility_medicine(
        ForecastInput(
            facility=_facility(),
            medicine=_medicine(),
            as_of_date=as_of,
            consumption_history=non_sundays,
            inventory_batches=(
                InventoryBatch(batch_id="B1", quantity=100, expiry_date=datetime.date(2026, 8, 1)),
            ),
        )
    )
    assert any("Sunday" in w for w in resp_no_sun.data_quality_warnings)
    assert resp_no_sun.confidence_status == ConfidenceStatus.MEDIUM


def test_edge_case_risk_boundary_stock_values():
    as_of = datetime.date(2026, 4, 1)
    history = _make_history(as_of, [(i, 10.0) for i in range(1, 91)])

    for qty, expected_tier in [
        (30, RiskTier.CRITICAL),  # 3.0 days
        (31, RiskTier.HIGH),  # 3.1 days
        (70, RiskTier.HIGH),  # 7.0 days
        (71, RiskTier.MEDIUM),  # 7.1 days
        (140, RiskTier.MEDIUM),  # 14.0 days
        (141, RiskTier.LOW),  # 14.1 days
    ]:
        resp = forecast_facility_medicine(
            ForecastInput(
                facility=_facility(),
                medicine=_medicine(),
                as_of_date=as_of,
                consumption_history=history,
                inventory_batches=(
                    InventoryBatch(
                        batch_id="B1",
                        quantity=qty,
                        expiry_date=datetime.date(2026, 8, 1),
                    ),
                ),
            )
        )
        assert resp.risk_tier == expected_tier


def test_edge_case_invalid_alpha_and_horizon_in_forecast_input():
    as_of = datetime.date(2026, 4, 1)
    for bad_alpha in [0.0, -0.5, 1.5]:
        with pytest.raises(ValidationError):
            ForecastInput(
                facility=_facility(),
                medicine=_medicine(),
                as_of_date=as_of,
                alpha=bad_alpha,
            )
    for bad_horizon in [0, -1, 366]:
        with pytest.raises(ValidationError):
            ForecastInput(
                facility=_facility(),
                medicine=_medicine(),
                as_of_date=as_of,
                forecast_horizon_days=bad_horizon,
            )


def test_edge_case_very_large_integer_quantities_and_leap_year_date_boundaries():
    as_of = datetime.date(2024, 3, 1)  # Leap year boundary: includes 2024-02-29
    history = _make_history(as_of, [(i, 1.0) for i in range(1, 91)])
    assert any(r.date == datetime.date(2024, 2, 29) for r in history)

    resp = forecast_facility_medicine(
        ForecastInput(
            facility=_facility(),
            medicine=_medicine(),
            as_of_date=as_of,
            consumption_history=history,
            inventory_batches=(
                InventoryBatch(
                    batch_id="HUGE",
                    quantity=10**12,
                    expiry_date=datetime.date(2025, 1, 1),
                ),
            ),
        )
    )
    assert resp.usable_stock == 10**12
    assert resp.risk_tier == RiskTier.LOW
    assert resp.predicted_stockout_date is None
    assert any("date.max" in w for w in resp.data_quality_warnings)


def test_edge_case_floating_point_subthreshold_demand():
    as_of = datetime.date(2026, 4, 1)
    # 89 zeros followed by 1e-12 only at the start -> decayed final level < 1e-9
    pairs = [(90, 1e-9)] + [(i, 0.0) for i in range(1, 90)]
    resp = forecast_facility_medicine(
        ForecastInput(
            facility=_facility(),
            medicine=_medicine(),
            as_of_date=as_of,
            consumption_history=_make_history(as_of, pairs),
            inventory_batches=(
                InventoryBatch(batch_id="B1", quantity=10, expiry_date=datetime.date(2026, 8, 1)),
            ),
        )
    )
    assert resp.days_of_cover is None
    assert resp.risk_tier == RiskTier.UNKNOWN
