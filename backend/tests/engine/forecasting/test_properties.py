import datetime

import pytest
from app.engine.forecasting import (
    Criticality,
    DailyConsumptionRecord,
    FacilityInfo,
    ForecastInput,
    InventoryBatch,
    MedicineInfo,
    RiskTier,
    calculate_days_of_cover,
    calculate_usable_stock,
    classify_risk,
    extract_demand_window,
    forecast_facility_medicine,
)
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

AS_OF_DATES = st.dates(
    min_value=datetime.date(2025, 1, 1),
    max_value=datetime.date(2028, 12, 31),
)
POSITIVE_UNITS = st.floats(min_value=0.01, max_value=5000.0, allow_nan=False, allow_infinity=False)
NON_NEGATIVE_UNITS = st.floats(
    min_value=0.0, max_value=5000.0, allow_nan=False, allow_infinity=False
)
BATCH_QTY = st.integers(min_value=0, max_value=100_000)


def _facility() -> FacilityInfo:
    return FacilityInfo(facility_id="FAC-PROP", facility_name="Property Test Facility")


def _medicine() -> MedicineInfo:
    return MedicineInfo(
        medicine_id="MED-PROP",
        medicine_name="Property Test Med",
        unit="tablets",
        criticality=Criticality.ESSENTIAL,
    )


@st.composite
def history_strategy(
    draw: st.DrawFn,
    as_of_date: datetime.date,
    min_days: int = 28,
    max_days: int = 90,
    unit_strategy: st.SearchStrategy[float] = NON_NEGATIVE_UNITS,
) -> tuple[DailyConsumptionRecord, ...]:
    offsets = draw(
        st.lists(
            st.integers(min_value=1, max_value=90),
            min_size=min_days,
            max_size=max_days,
            unique=True,
        )
    )
    values = draw(st.lists(unit_strategy, min_size=len(offsets), max_size=len(offsets)))
    return tuple(
        DailyConsumptionRecord(
            date=as_of_date - datetime.timedelta(days=offset),
            units_used=val,
        )
        for offset, val in zip(offsets, values, strict=True)
    )


@st.composite
def batches_strategy(
    draw: st.DrawFn,
    as_of_date: datetime.date,
    min_size: int = 0,
    max_size: int = 8,
) -> tuple[InventoryBatch, ...]:
    size = draw(st.integers(min_value=min_size, max_value=max_size))
    batches: list[InventoryBatch] = []
    for idx in range(size):
        offset = draw(st.integers(min_value=-30, max_value=365))
        qty = draw(BATCH_QTY)
        batches.append(
            InventoryBatch(
                batch_id=f"B-{idx}",
                quantity=qty,
                expiry_date=as_of_date + datetime.timedelta(days=offset),
            )
        )
    return tuple(batches)


# PROPERTY 1, 7, 8, 15: Non-negative demand, bounds ordering (lower <= pred <= upper), usable >= 0
@given(data=st.data(), as_of=AS_OF_DATES)
def test_property_non_negative_and_prediction_bounds_ordering(
    data: st.DataObject, as_of: datetime.date
):
    history = data.draw(history_strategy(as_of, min_days=0, max_days=90))
    batches = data.draw(batches_strategy(as_of))
    alpha = data.draw(
        st.floats(min_value=0.05, max_value=1.0, allow_nan=False, allow_infinity=False)
    )
    horizon = data.draw(st.integers(min_value=1, max_value=45))

    req = ForecastInput(
        facility=_facility(),
        medicine=_medicine(),
        as_of_date=as_of,
        consumption_history=history,
        inventory_batches=batches,
        forecast_horizon_days=horizon,
        alpha=alpha,
    )
    resp = forecast_facility_medicine(req)

    # Property 15: Usable inventory is never negative
    assert resp.usable_stock >= 0

    if resp.forecast_daily_demand is not None:
        # Property 1: Forecasted demand is never negative
        assert resp.forecast_daily_demand >= 0.0
        assert resp.demand_lower_bound is not None
        assert resp.demand_upper_bound is not None
        # Properties 7 & 8 at summary level
        assert resp.demand_lower_bound <= resp.forecast_daily_demand + 1e-12
        assert resp.demand_upper_bound >= resp.forecast_daily_demand - 1e-12

    for point in resp.daily_forecasts:
        assert point.predicted_units >= 0.0
        assert point.lower_prediction_bound >= 0.0
        assert point.lower_prediction_bound <= point.predicted_units + 1e-12
        assert point.upper_prediction_bound >= point.predicted_units - 1e-12


# PROPERTY 2: Increasing usable stock cannot decrease days of cover
@given(
    stock_a=st.integers(min_value=0, max_value=100_000),
    delta=st.integers(min_value=0, max_value=100_000),
    demand=POSITIVE_UNITS,
)
def test_property_increasing_stock_never_decreases_days_of_cover(
    stock_a: int, delta: int, demand: float
):
    doc_a = calculate_days_of_cover(stock_a, demand)
    doc_b = calculate_days_of_cover(stock_a + delta, demand)
    assert doc_a is not None and doc_b is not None
    assert doc_b >= doc_a


# PROPERTY 3: Increasing demand cannot increase days of cover
@given(
    stock=st.integers(min_value=0, max_value=100_000),
    demand_a=POSITIVE_UNITS,
    delta=st.floats(min_value=0.0, max_value=5000.0, allow_nan=False, allow_infinity=False),
)
def test_property_increasing_demand_never_increases_days_of_cover(
    stock: int, demand_a: float, delta: float
):
    doc_a = calculate_days_of_cover(stock, demand_a)
    doc_b = calculate_days_of_cover(stock, demand_a + delta)
    assert doc_a is not None and doc_b is not None
    assert doc_b <= doc_a


# PROPERTY 4: Expired batches cannot increase usable stock
@given(
    data=st.data(),
    as_of=AS_OF_DATES,
    expired_qty=st.integers(min_value=0, max_value=100_000),
    days_past=st.integers(min_value=1, max_value=3650),
)
def test_property_expired_batches_never_increase_usable_stock(
    data: st.DataObject, as_of: datetime.date, expired_qty: int, days_past: int
):
    batches = data.draw(batches_strategy(as_of))
    base_stock = calculate_usable_stock(batches, as_of)
    expired_batch = InventoryBatch(
        batch_id="EXP-EXTRA",
        quantity=expired_qty,
        expiry_date=as_of - datetime.timedelta(days=days_past),
    )
    updated_stock = calculate_usable_stock((*batches, expired_batch), as_of)
    assert updated_stock == base_stock


# PROPERTY 5: Adding a zero-quantity batch cannot change the forecast
@given(data=st.data(), as_of=AS_OF_DATES, expiry_offset=st.integers(min_value=-30, max_value=365))
def test_property_zero_quantity_batch_cannot_change_forecast(
    data: st.DataObject, as_of: datetime.date, expiry_offset: int
):
    history = data.draw(history_strategy(as_of, min_days=28, max_days=60))
    batches = data.draw(batches_strategy(as_of, min_size=0, max_size=4))
    req1 = ForecastInput(
        facility=_facility(),
        medicine=_medicine(),
        as_of_date=as_of,
        consumption_history=history,
        inventory_batches=batches,
    )
    zero_batch = InventoryBatch(
        batch_id="ZERO-BATCH",
        quantity=0,
        expiry_date=as_of + datetime.timedelta(days=expiry_offset),
    )
    req2 = ForecastInput(
        facility=_facility(),
        medicine=_medicine(),
        as_of_date=as_of,
        consumption_history=history,
        inventory_batches=(*batches, zero_batch),
    )
    r1 = forecast_facility_medicine(req1)
    r2 = forecast_facility_medicine(req2)
    assert r1 == r2


# PROPERTY 6 & 10: Identical inputs always produce identical outputs & no input mutation
@given(data=st.data(), as_of=AS_OF_DATES)
def test_property_determinism_and_no_input_mutation(data: st.DataObject, as_of: datetime.date):
    history_list = list(data.draw(history_strategy(as_of, min_days=0, max_days=90)))
    batches_list = list(data.draw(batches_strategy(as_of)))
    history_snapshot = list(history_list)
    batches_snapshot = list(batches_list)

    req1 = ForecastInput(
        facility=_facility(),
        medicine=_medicine(),
        as_of_date=as_of,
        consumption_history=history_list,
        inventory_batches=batches_list,
    )
    req2 = ForecastInput(
        facility=_facility(),
        medicine=_medicine(),
        as_of_date=as_of,
        consumption_history=history_list,
        inventory_batches=batches_list,
    )
    out1 = forecast_facility_medicine(req1)
    out2 = forecast_facility_medicine(req2)
    assert out1 == out2
    assert history_list == history_snapshot
    assert batches_list == batches_snapshot


# PROPERTY 9: Risk classification obeys every exact threshold
@given(days=st.floats(min_value=0.0, max_value=1000.0, allow_nan=False, allow_infinity=False))
def test_property_risk_classification_obeys_thresholds(days: float):
    tier = classify_risk(days)
    if days <= 3.0:
        assert tier == RiskTier.CRITICAL
    elif days <= 7.0:
        assert tier == RiskTier.HIGH
    elif days <= 14.0:
        assert tier == RiskTier.MEDIUM
    else:
        assert tier == RiskTier.LOW


# PROPERTY 11: Missing observations are never silently converted into zero consumption
@given(data=st.data(), as_of=AS_OF_DATES)
def test_property_missing_observations_never_become_zero(data: st.DataObject, as_of: datetime.date):
    history = data.draw(
        history_strategy(as_of, min_days=1, max_days=89, unit_strategy=POSITIVE_UNITS)
    )
    summary = extract_demand_window(history, as_of)
    assert len(summary.observed_records) == len(history)
    assert len(summary.missing_dates) == 90 - len(history)
    assert summary.zero_consumption_count == 0


# PROPERTY 12: Negative consumption is rejected
@given(
    as_of=AS_OF_DATES,
    neg=st.floats(max_value=-1e-9, min_value=-1e6, allow_nan=False, allow_infinity=False),
)
def test_property_negative_consumption_rejected(as_of: datetime.date, neg: float):
    with pytest.raises(ValidationError):
        DailyConsumptionRecord(date=as_of - datetime.timedelta(days=1), units_used=neg)


# PROPERTY 13: Future-dated consumption is rejected
@given(as_of=AS_OF_DATES, future_offset=st.integers(min_value=0, max_value=365))
def test_property_future_dated_consumption_rejected(as_of: datetime.date, future_offset: int):
    future_date = as_of + datetime.timedelta(days=future_offset)
    with pytest.raises(ValidationError):
        ForecastInput(
            facility=_facility(),
            medicine=_medicine(),
            as_of_date=as_of,
            consumption_history=(DailyConsumptionRecord(date=future_date, units_used=5.0),),
        )


# PROPERTY 14: Duplicate consumption dates are rejected
@given(as_of=AS_OF_DATES, offset=st.integers(min_value=1, max_value=90))
def test_property_duplicate_consumption_dates_rejected(as_of: datetime.date, offset: int):
    dup_date = as_of - datetime.timedelta(days=offset)
    with pytest.raises(ValidationError):
        ForecastInput(
            facility=_facility(),
            medicine=_medicine(),
            as_of_date=as_of,
            consumption_history=(
                DailyConsumptionRecord(date=dup_date, units_used=5.0),
                DailyConsumptionRecord(date=dup_date, units_used=7.0),
            ),
        )


# PROPERTY 16: Zero inventory with positive demand produces immediate stockout risk
@given(data=st.data(), as_of=AS_OF_DATES)
def test_property_zero_inventory_positive_demand_immediate_stockout(
    data: st.DataObject, as_of: datetime.date
):
    history = data.draw(
        history_strategy(as_of, min_days=28, max_days=90, unit_strategy=POSITIVE_UNITS)
    )
    req = ForecastInput(
        facility=_facility(),
        medicine=_medicine(),
        as_of_date=as_of,
        consumption_history=history,
        inventory_batches=(),
    )
    resp = forecast_facility_medicine(req)
    assert resp.usable_stock == 0
    assert resp.days_of_cover == 0.0
    assert resp.predicted_stockout_date == as_of
    assert resp.risk_tier == RiskTier.CRITICAL
