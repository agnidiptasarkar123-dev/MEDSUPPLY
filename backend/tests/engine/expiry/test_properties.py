import datetime

import pytest
from app.engine.expiry import (
    ExpiryBatch,
    ExpiryConfig,
    ExpiryInput,
    ExpiryMedicineInfo,
    ExpiryRiskTier,
    ExpiryValidationError,
    RecommendationType,
    analyze_facility_medicine_expiry,
    simulate_fefo,
)
from app.engine.forecasting import (
    ConfidenceStatus,
    Criticality,
    DailyForecastPoint,
    FacilityInfo,
    ForecastResponse,
    InventoryBatch,
    ReasoningTrace,
    RiskTier,
)
from hypothesis import given
from hypothesis import strategies as st

AS_OF_DATES = st.dates(
    min_value=datetime.date(2025, 1, 1),
    max_value=datetime.date(2028, 12, 31),
)
DEMAND_VALS = st.floats(min_value=0.0, max_value=500.0, allow_nan=False, allow_infinity=False)


def _forecast_points(
    as_of: datetime.date,
    demands: list[float],
    spread: float = 1.0,
) -> tuple[DailyForecastPoint, ...]:
    return tuple(
        DailyForecastPoint(
            forecast_date=as_of + datetime.timedelta(days=i),
            weekday=(as_of + datetime.timedelta(days=i)).weekday(),
            weekday_name="Day",
            weekday_factor=1.0,
            predicted_units=d,
            lower_prediction_bound=max(0.0, d - spread),
            upper_prediction_bound=d + spread,
        )
        for i, d in enumerate(demands)
    )


def _forecast_response(
    as_of: datetime.date,
    demands: list[float],
    *,
    confidence: ConfidenceStatus = ConfidenceStatus.HIGH,
) -> ForecastResponse:
    pts = _forecast_points(as_of, demands)
    mean_d = sum(demands[:7]) / 7.0 if len(demands) >= 7 else None
    return ForecastResponse(
        facility_id="FAC-P",
        facility_name="Prop Fac",
        medicine_id="MED-P",
        medicine_name="Prop Med",
        unit="units",
        criticality=Criticality.ESSENTIAL,
        as_of_date=as_of,
        usable_stock=100,
        expired_stock=0,
        forecast_daily_demand=mean_d,
        demand_std=1.0 if mean_d is not None else None,
        demand_lower_bound=max(0.0, mean_d - 1.0) if mean_d is not None else None,
        demand_upper_bound=mean_d + 1.0 if mean_d is not None else None,
        days_of_cover=None,
        predicted_stockout_date=None,
        risk_tier=RiskTier.UNKNOWN if mean_d is None else RiskTier.MEDIUM,
        observation_count=90,
        observation_coverage=1.0,
        confidence_status=confidence,
        data_quality_warnings=(),
        forecast_horizon_days=len(pts),
        daily_forecasts=pts,
        reasoning_trace=ReasoningTrace(
            inputs_used="x",
            historical_period="x",
            usable_inventory_calculation="x",
            smoothing_alpha="x",
            weekday_adjustment_method="x",
            forecast_daily_demand="x",
            confidence_interval_methodology="x",
            days_of_cover_formula="x",
            risk_threshold_applied="x",
            predicted_stockout_date="x",
            data_quality_warnings=(),
        ),
    )


@st.composite
def batches_strategy(
    draw: st.DrawFn,
    as_of: datetime.date,
    min_size: int = 0,
    max_size: int = 8,
) -> tuple[InventoryBatch, ...]:
    size = draw(st.integers(min_value=min_size, max_value=max_size))
    batches: list[InventoryBatch] = []
    for idx in range(size):
        offset = draw(st.integers(min_value=-10, max_value=45))
        qty = draw(st.integers(min_value=0, max_value=500))
        batches.append(
            InventoryBatch(
                batch_id=f"B-{idx:02d}",
                quantity=qty,
                expiry_date=as_of + datetime.timedelta(days=offset),
            )
        )
    return tuple(batches)


# PROPERTIES 1, 2, 3, 4, 5, 6, 13, 18, 19, 20
@given(
    data=st.data(),
    as_of=AS_OF_DATES,
    horizon_days=st.integers(min_value=0, max_value=30),
)
def test_property_fefo_invariants_and_conservation(
    data: st.DataObject,
    as_of: datetime.date,
    horizon_days: int,
):
    batches = data.draw(batches_strategy(as_of))
    demands = data.draw(st.lists(DEMAND_VALS, min_size=horizon_days + 1, max_size=horizon_days + 1))
    forecasts = _forecast_points(as_of, demands)
    end_date = as_of + datetime.timedelta(days=horizon_days)

    proj = simulate_fefo(batches, forecasts, as_of, end_date)
    expiry_by_id = {b.batch_id: b.expiry_date for b in batches}

    # Property 4: Total projected wastage cannot be negative
    assert proj.total_projected_wastage >= 0.0
    # Property 5: Projected consumption cannot exceed opening usable inventory
    assert proj.total_projected_consumption <= proj.opening_usable_inventory + 1e-6
    # Property 6 & 20: Inventory conservation holds & simulation never creates stock
    assert (
        proj.total_projected_consumption
        + proj.total_projected_wastage
        + proj.closing_usable_inventory
    ) == pytest.approx(proj.opening_usable_inventory, abs=1e-6)
    # Property 18: Aggregate wastage equals sum of individual batch wastage
    assert proj.total_projected_wastage == pytest.approx(
        sum(o.projected_wastage for o in proj.batch_outcomes), abs=1e-9
    )
    # Property 19: Unmet demand is never included as consumed inventory
    assert proj.total_projected_consumption + proj.total_unmet_demand == pytest.approx(
        proj.total_expected_demand, abs=1e-6
    )

    for outcome in proj.batch_outcomes:
        # Property 2: No expired batch is consumed
        if outcome.is_already_expired:
            assert outcome.projected_consumed == 0.0
            assert outcome.projected_wastage == 0.0

    for day_rec in proj.daily_ledger:
        # Properties 1, 3, 13: Earliest-expiring eligible batch first, never consumed after expiry
        alloc_keys = [(alloc.expiry_date, alloc.batch_id) for alloc in day_rec.batches_consumed]
        assert alloc_keys == sorted(alloc_keys)
        for alloc in day_rec.batches_consumed:
            assert expiry_by_id[alloc.batch_id] >= day_rec.forecast_date
            assert alloc.expiry_date >= day_rec.forecast_date


# PROPERTY 7: Increasing a batch's expiry date cannot increase cumulative FEFO wastage
@given(
    as_of=AS_OF_DATES,
    qty=st.integers(min_value=0, max_value=500),
    exp_offset=st.integers(min_value=0, max_value=20),
    extra_days=st.integers(min_value=0, max_value=20),
    data=st.data(),
)
def test_property_extending_expiry_never_increases_wastage(
    as_of: datetime.date,
    qty: int,
    exp_offset: int,
    extra_days: int,
    data: st.DataObject,
):
    demands = data.draw(st.lists(DEMAND_VALS, min_size=31, max_size=31))
    forecasts = _forecast_points(as_of, demands)
    end_date = as_of + datetime.timedelta(days=30)

    b1 = [
        InventoryBatch(
            batch_id="B1", quantity=qty, expiry_date=as_of + datetime.timedelta(days=exp_offset)
        )
    ]
    b2 = [
        InventoryBatch(
            batch_id="B1",
            quantity=qty,
            expiry_date=as_of + datetime.timedelta(days=exp_offset + extra_days),
        )
    ]
    p1 = simulate_fefo(b1, forecasts, as_of, end_date)
    p2 = simulate_fefo(b2, forecasts, as_of, end_date)
    assert p2.batch_outcomes[0].projected_wastage <= p1.batch_outcomes[0].projected_wastage + 1e-6


# PROPERTY 8: Increasing demand cannot increase total projected wastage
@given(data=st.data(), as_of=AS_OF_DATES)
def test_property_increasing_demand_never_increases_wastage(
    data: st.DataObject, as_of: datetime.date
):
    batches = data.draw(batches_strategy(as_of))
    base_demands = data.draw(st.lists(DEMAND_VALS, min_size=31, max_size=31))
    deltas = data.draw(st.lists(DEMAND_VALS, min_size=31, max_size=31))
    higher_demands = [b + d for b, d in zip(base_demands, deltas, strict=True)]

    end_date = as_of + datetime.timedelta(days=30)
    p1 = simulate_fefo(batches, _forecast_points(as_of, base_demands), as_of, end_date)
    p2 = simulate_fefo(batches, _forecast_points(as_of, higher_demands), as_of, end_date)
    assert p2.total_projected_wastage <= p1.total_projected_wastage + 1e-6


# PROPERTY 9: Increasing inventory cannot decrease projected wastage under fixed demand/expiry
@given(
    data=st.data(),
    as_of=AS_OF_DATES,
    extra_qty=st.integers(min_value=0, max_value=500),
    extra_offset=st.integers(min_value=0, max_value=30),
)
def test_property_increasing_inventory_never_decreases_wastage(
    data: st.DataObject,
    as_of: datetime.date,
    extra_qty: int,
    extra_offset: int,
):
    batches = data.draw(batches_strategy(as_of))
    demands = data.draw(st.lists(DEMAND_VALS, min_size=31, max_size=31))
    end_date = as_of + datetime.timedelta(days=30)
    forecasts = _forecast_points(as_of, demands)

    p1 = simulate_fefo(batches, forecasts, as_of, end_date)
    extra = InventoryBatch(
        batch_id="B-EXTRA",
        quantity=extra_qty,
        expiry_date=as_of + datetime.timedelta(days=extra_offset),
    )
    p2 = simulate_fefo((*batches, extra), forecasts, as_of, end_date)
    assert p2.total_projected_wastage + 1e-6 >= p1.total_projected_wastage


# PROPERTIES 10, 11, 12, 16, 17: Determinism, zero-qty, reordering, non-mutation
@given(data=st.data(), as_of=AS_OF_DATES, zero_offset=st.integers(min_value=-10, max_value=45))
def test_property_determinism_reordering_zero_batch_and_non_mutation(
    data: st.DataObject,
    as_of: datetime.date,
    zero_offset: int,
):
    raw_batches = data.draw(batches_strategy(as_of, min_size=1, max_size=6))
    owned = [
        ExpiryBatch(
            batch_id=b.batch_id,
            facility_id="FAC-P",
            medicine_id="MED-P",
            quantity=b.quantity,
            expiry_date=b.expiry_date,
        )
        for b in raw_batches
    ]
    snapshot = list(owned)
    demands = data.draw(st.lists(DEMAND_VALS, min_size=31, max_size=31))
    forecast = _forecast_response(as_of, demands)
    fac = FacilityInfo(facility_id="FAC-P", facility_name="Prop Fac")
    med = ExpiryMedicineInfo(
        medicine_id="MED-P",
        medicine_name="Prop Med",
        unit="units",
        criticality=Criticality.ESSENTIAL,
    )

    r1 = analyze_facility_medicine_expiry(
        ExpiryInput(facility=fac, medicine=med, batches=owned, forecast=forecast)
    )
    r2 = analyze_facility_medicine_expiry(
        ExpiryInput(facility=fac, medicine=med, batches=list(reversed(owned)), forecast=forecast)
    )
    assert r1 == r2
    assert owned == snapshot

    zero_batch = ExpiryBatch(
        batch_id="B-ZERO-ADD",
        facility_id="FAC-P",
        medicine_id="MED-P",
        quantity=0,
        expiry_date=as_of + datetime.timedelta(days=zero_offset),
    )
    r_zero = analyze_facility_medicine_expiry(
        ExpiryInput(facility=fac, medicine=med, batches=(*owned, zero_batch), forecast=forecast)
    )
    assert r_zero.opening_usable_inventory == r1.opening_usable_inventory
    assert r_zero.already_expired_inventory == r1.already_expired_inventory
    assert r_zero.total_projected_wastage == pytest.approx(r1.total_projected_wastage)
    assert r_zero.expiring_batch_count == r1.expiring_batch_count
    assert r_zero.at_risk_batch_count == r1.at_risk_batch_count
    assert r_zero.overall_expiry_status == r1.overall_expiry_status


# PROPERTIES 14 & 15: Missing/unknown forecasts never become confident zero-wastage
@given(data=st.data(), as_of=AS_OF_DATES, missing_count=st.integers(min_value=1, max_value=31))
def test_property_missing_or_unknown_forecasts_never_become_confident_zero_wastage(
    data: st.DataObject,
    as_of: datetime.date,
    missing_count: int,
):
    batches = data.draw(batches_strategy(as_of, min_size=1, max_size=5))
    available_days = 31 - missing_count
    demands = data.draw(st.lists(DEMAND_VALS, min_size=available_days, max_size=available_days))
    pts = _forecast_points(as_of, demands)

    # Pure FEFO refuses incomplete forecasts instead of filling missing days with zero
    with pytest.raises(ExpiryValidationError):
        simulate_fefo(batches, pts, as_of, as_of + datetime.timedelta(days=30))

    # Service returns UNKNOWN / DATA_REVIEW_REQUIRED for usable batches when forecast is incomplete
    owned = tuple(
        ExpiryBatch(
            batch_id=b.batch_id,
            facility_id="FAC-P",
            medicine_id="MED-P",
            quantity=b.quantity,
            expiry_date=b.expiry_date,
        )
        for b in batches
    )
    summary = analyze_facility_medicine_expiry(
        ExpiryInput(
            facility=FacilityInfo(facility_id="FAC-P", facility_name="Prop Fac"),
            medicine=ExpiryMedicineInfo(
                medicine_id="MED-P",
                medicine_name="Prop Med",
                unit="units",
                criticality=Criticality.ESSENTIAL,
            ),
            batches=owned,
            forecast=_forecast_response(
                as_of,
                demands,
                confidence=(
                    ConfidenceStatus.HIGH
                    if available_days >= 7
                    else ConfidenceStatus.INSUFFICIENT_DATA
                ),
            ),
            config=ExpiryConfig(),
        )
    )
    assert summary.total_projected_wastage is None
    for res in summary.batch_results:
        if res.days_until_expiry >= 0:
            assert res.expiry_risk == ExpiryRiskTier.UNKNOWN
            assert res.projected_wastage is None
            assert res.recommendation.recommendation_type == RecommendationType.DATA_REVIEW_REQUIRED
