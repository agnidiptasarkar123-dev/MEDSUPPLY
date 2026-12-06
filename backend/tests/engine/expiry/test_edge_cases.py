import datetime

import pytest
from app.engine.expiry import (
    ExpiryBatch,
    ExpiryConfig,
    ExpiryInput,
    ExpiryMedicineInfo,
    ExpiryRiskTier,
    RecommendationType,
    analyze_expiry_batch,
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


def _forecasts(
    as_of: datetime.date, units_list: list[float], spread: float = 1.0
) -> tuple[DailyForecastPoint, ...]:
    return tuple(
        DailyForecastPoint(
            forecast_date=as_of + datetime.timedelta(days=i),
            weekday=(as_of + datetime.timedelta(days=i)).weekday(),
            weekday_name="Day",
            weekday_factor=1.0,
            predicted_units=u,
            lower_prediction_bound=max(0.0, u - spread),
            upper_prediction_bound=u + spread,
        )
        for i, u in enumerate(units_list)
    )


def _forecast_resp(
    as_of: datetime.date,
    units_list: list[float],
    *,
    facility_id: str = "FAC-1",
    medicine_id: str = "MED-1",
    confidence: ConfidenceStatus = ConfidenceStatus.HIGH,
    demand_std: float | None = 1.0,
) -> ForecastResponse:
    pts = _forecasts(as_of, units_list)
    mean_u = sum(units_list[:7]) / 7.0 if len(units_list) >= 7 else None
    return ForecastResponse(
        facility_id=facility_id,
        facility_name=facility_id,
        medicine_id=medicine_id,
        medicine_name=medicine_id,
        unit="units",
        criticality=Criticality.ESSENTIAL,
        as_of_date=as_of,
        usable_stock=100,
        expired_stock=0,
        forecast_daily_demand=mean_u,
        demand_std=demand_std,
        demand_lower_bound=max(0.0, mean_u - 1.0) if mean_u is not None else None,
        demand_upper_bound=mean_u + 1.0 if mean_u is not None else None,
        days_of_cover=None if not mean_u else 10.0,
        predicted_stockout_date=None if not mean_u else as_of + datetime.timedelta(days=10),
        risk_tier=RiskTier.MEDIUM if mean_u else RiskTier.UNKNOWN,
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


def test_mandatory_scenarios_1_to_10():
    as_of = datetime.date(2026, 4, 1)
    pts = _forecasts(as_of, [10.0] * 31)
    end = as_of + datetime.timedelta(days=30)

    # 1 & 2: Earliest expiry consumed first, later untouched while earlier exists
    p12 = simulate_fefo(
        [
            InventoryBatch(
                batch_id="LATE", quantity=20, expiry_date=as_of + datetime.timedelta(days=20)
            ),
            InventoryBatch(
                batch_id="EARLY", quantity=15, expiry_date=as_of + datetime.timedelta(days=5)
            ),
        ],
        pts[:2],
        as_of,
        as_of + datetime.timedelta(days=1),
    )
    assert [a.batch_id for a in p12.daily_ledger[0].batches_consumed] == ["EARLY"]
    assert p12.daily_ledger[0].batches_consumed[0].quantity_consumed == pytest.approx(10.0)

    # 3 & 4: Consumed on expiry date, remaining expiry-day stock becomes wastage
    p34 = simulate_fefo(
        [InventoryBatch(batch_id="SAME", quantity=15, expiry_date=as_of)],
        pts[:2],
        as_of,
        as_of + datetime.timedelta(days=1),
    )
    assert p34.batch_outcomes[0].projected_consumed == pytest.approx(10.0)
    assert p34.batch_outcomes[0].projected_wastage == pytest.approx(5.0)
    assert p34.daily_ledger[1].actual_projected_consumption == 0.0

    # 5: Already-expired excluded
    p5 = simulate_fefo(
        [
            InventoryBatch(
                batch_id="OLD", quantity=50, expiry_date=as_of - datetime.timedelta(days=1)
            )
        ],
        pts[:1],
        as_of,
        as_of,
    )
    assert p5.opening_usable_inventory == 0
    assert p5.already_expired_inventory == 50

    # 6, 7, 8: Fully consumed -> 0 wastage; partial -> partial; untouched -> full wastage
    p678 = simulate_fefo(
        [
            InventoryBatch(
                batch_id="FULL", quantity=10, expiry_date=as_of + datetime.timedelta(days=1)
            ),
            InventoryBatch(
                batch_id="PART", quantity=25, expiry_date=as_of + datetime.timedelta(days=2)
            ),
            InventoryBatch(
                batch_id="UNTOUCHED", quantity=40, expiry_date=as_of + datetime.timedelta(days=2)
            ),
        ],
        pts[:3],
        as_of,
        as_of + datetime.timedelta(days=2),
    )
    out = {o.batch_id: o for o in p678.batch_outcomes}
    assert out["FULL"].projected_wastage == 0.0
    assert out["PART"].projected_wastage == pytest.approx(5.0)
    assert out["UNTOUCHED"].projected_wastage == pytest.approx(40.0)

    # 9: Empty inventory -> zero opening stock
    p9 = simulate_fefo([], pts, as_of, end)
    assert p9.opening_usable_inventory == 0
    assert p9.total_unmet_demand == pytest.approx(310.0)

    # 10: Zero demand -> full wastage for expiring batches
    zero_pts = _forecasts(as_of, [0.0] * 31, spread=0.0)
    p10 = simulate_fefo(
        [
            InventoryBatch(
                batch_id="Z1", quantity=30, expiry_date=as_of + datetime.timedelta(days=5)
            )
        ],
        zero_pts,
        as_of,
        end,
    )
    assert p10.total_projected_wastage == pytest.approx(30.0)


def test_mandatory_scenarios_11_to_20():
    as_of = datetime.date(2026, 4, 1)

    # 11: Demand > inventory creates unmet demand
    p11 = simulate_fefo(
        [
            InventoryBatch(
                batch_id="B1", quantity=12, expiry_date=as_of + datetime.timedelta(days=5)
            )
        ],
        _forecasts(as_of, [10.0, 10.0]),
        as_of,
        as_of + datetime.timedelta(days=1),
    )
    assert p11.total_projected_consumption == pytest.approx(12.0)
    assert p11.total_unmet_demand == pytest.approx(8.0)

    # 12 & 13: Incomplete forecasts (30 days instead of 31) & insufficient confidence -> UNKNOWN
    med = ExpiryMedicineInfo(
        medicine_id="MED-1",
        medicine_name="Med 1",
        unit="units",
        criticality=Criticality.ESSENTIAL,
    )
    req_incomplete = ExpiryInput(
        facility=FacilityInfo(facility_id="FAC-1", facility_name="Fac 1"),
        medicine=med,
        batches=(
            ExpiryBatch(
                batch_id="B1",
                facility_id="FAC-1",
                medicine_id="MED-1",
                quantity=50,
                expiry_date=as_of + datetime.timedelta(days=10),
            ),
        ),
        forecast=_forecast_resp(as_of, [5.0] * 30),
    )
    res_inc = analyze_facility_medicine_expiry(req_incomplete)
    assert res_inc.overall_expiry_status == ExpiryRiskTier.UNKNOWN
    assert res_inc.total_projected_wastage is None

    # 14: Stable ordering for identical expiry dates
    p14 = simulate_fefo(
        [
            InventoryBatch(
                batch_id="B-C", quantity=5, expiry_date=as_of + datetime.timedelta(days=3)
            ),
            InventoryBatch(
                batch_id="B-A", quantity=5, expiry_date=as_of + datetime.timedelta(days=3)
            ),
            InventoryBatch(
                batch_id="B-B", quantity=5, expiry_date=as_of + datetime.timedelta(days=3)
            ),
        ],
        _forecasts(as_of, [6.0]),
        as_of,
        as_of,
    )
    assert [a.batch_id for a in p14.daily_ledger[0].batches_consumed] == ["B-A", "B-B"]

    # 15 & 16: Multiple facilities and multiple medicines remain isolated
    req_f1_m1 = ExpiryInput(
        facility=FacilityInfo(facility_id="FAC-1", facility_name="Fac 1"),
        medicine=med,
        batches=(
            ExpiryBatch(
                batch_id="B-F1",
                facility_id="FAC-1",
                medicine_id="MED-1",
                quantity=100,
                expiry_date=as_of + datetime.timedelta(days=5),
            ),
        ),
        forecast=_forecast_resp(as_of, [5.0] * 31, facility_id="FAC-1", medicine_id="MED-1"),
    )
    med2 = ExpiryMedicineInfo(
        medicine_id="MED-2",
        medicine_name="Med 2",
        unit="units",
        criticality=Criticality.STANDARD,
    )
    req_f2_m2 = ExpiryInput(
        facility=FacilityInfo(facility_id="FAC-2", facility_name="Fac 2"),
        medicine=med2,
        batches=(
            ExpiryBatch(
                batch_id="B-F2",
                facility_id="FAC-2",
                medicine_id="MED-2",
                quantity=10,
                expiry_date=as_of + datetime.timedelta(days=20),
            ),
        ),
        forecast=_forecast_resp(as_of, [5.0] * 31, facility_id="FAC-2", medicine_id="MED-2"),
    )
    batch_res = analyze_expiry_batch([req_f1_m1, req_f2_m2])
    assert batch_res[0].facility_id == "FAC-1"
    assert batch_res[0].total_projected_wastage == pytest.approx(70.0)
    assert batch_res[1].facility_id == "FAC-2"
    assert batch_res[1].total_projected_wastage == pytest.approx(0.0)

    # 17: Aggregate wastage == sum of batch wastage; 18: Unchanged; 19: Zero denom; 20: Sensitivity
    batches_list = [
        ExpiryBatch(
            batch_id="B-ZERO",
            facility_id="FAC-1",
            medicine_id="MED-1",
            quantity=0,
            expiry_date=as_of + datetime.timedelta(days=5),
        ),
        ExpiryBatch(
            batch_id="B-MAIN",
            facility_id="FAC-1",
            medicine_id="MED-1",
            quantity=80,
            expiry_date=as_of + datetime.timedelta(days=10),
        ),
    ]
    snapshot = list(batches_list)
    res20 = analyze_facility_medicine_expiry(
        ExpiryInput(
            facility=FacilityInfo(facility_id="FAC-1", facility_name="Fac 1"),
            medicine=med,
            batches=batches_list,
            forecast=_forecast_resp(as_of, [5.0] * 31),
            config=ExpiryConfig(),
        )
    )
    assert batches_list == snapshot
    assert res20.total_projected_wastage == pytest.approx(
        sum(b.projected_wastage for b in res20.batch_results if b.projected_wastage is not None)
    )
    zero_res = next(b for b in res20.batch_results if b.batch_id == "B-ZERO")
    assert zero_res.projected_wastage_percentage is None
    assert zero_res.recommendation.recommendation_type == RecommendationType.NO_ACTION
    assert res20.sensitivity_scenarios.available is True
    assert (
        res20.sensitivity_scenarios.high_demand_wastage  # type: ignore[operator]
        <= res20.sensitivity_scenarios.expected_demand_wastage
        <= res20.sensitivity_scenarios.low_demand_wastage
    )
