import datetime

import pytest
from app.engine.expiry import (
    ExpiryBatch,
    ExpiryConfig,
    ExpiryInput,
    ExpiryMedicineInfo,
    evaluate_forecast_readiness,
    run_wastage_sensitivity_scenarios,
    simulate_fefo,
)
from app.engine.forecasting import (
    ConfidenceStatus,
    Criticality,
    DailyForecastPoint,
    FacilityInfo,
    ForecastResponse,
    ReasoningTrace,
    RiskTier,
)


def _make_forecast_response(
    as_of: datetime.date,
    *,
    num_days: int = 31,
    confidence: ConfidenceStatus = ConfidenceStatus.HIGH,
    demand_std: float | None = 1.0,
    forecast_daily_demand: float | None = 5.0,
) -> ForecastResponse:
    points = tuple(
        DailyForecastPoint(
            forecast_date=as_of + datetime.timedelta(days=i),
            weekday=(as_of + datetime.timedelta(days=i)).weekday(),
            weekday_name="Day",
            weekday_factor=1.0,
            predicted_units=5.0,
            lower_prediction_bound=4.0,
            upper_prediction_bound=6.0,
        )
        for i in range(num_days)
    )
    return ForecastResponse(
        facility_id="FAC-1",
        facility_name="Clinic 1",
        medicine_id="MED-1",
        medicine_name="Med 1",
        unit="tablets",
        criticality=Criticality.ESSENTIAL,
        as_of_date=as_of,
        usable_stock=100,
        expired_stock=0,
        forecast_daily_demand=forecast_daily_demand,
        demand_std=demand_std,
        demand_lower_bound=4.0 if demand_std is not None else None,
        demand_upper_bound=6.0 if demand_std is not None else None,
        days_of_cover=20.0 if forecast_daily_demand else None,
        predicted_stockout_date=as_of + datetime.timedelta(days=20),
        risk_tier=RiskTier.LOW,
        observation_count=90,
        observation_coverage=1.0,
        confidence_status=confidence,
        data_quality_warnings=(),
        forecast_horizon_days=num_days,
        daily_forecasts=points,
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


def _make_expiry_input(
    as_of: datetime.date,
    forecast: ForecastResponse,
    config: ExpiryConfig | None = None,
) -> ExpiryInput:
    return ExpiryInput(
        facility=FacilityInfo(facility_id="FAC-1", facility_name="Clinic 1"),
        medicine=ExpiryMedicineInfo(
            medicine_id="MED-1",
            medicine_name="Med 1",
            unit="tablets",
            criticality=Criticality.ESSENTIAL,
        ),
        batches=(
            ExpiryBatch(
                batch_id="B1",
                facility_id="FAC-1",
                medicine_id="MED-1",
                quantity=100,
                expiry_date=as_of + datetime.timedelta(days=10),
            ),
        ),
        forecast=forecast,
        config=config if config is not None else ExpiryConfig(),
    )


def test_evaluate_forecast_readiness_all_states():
    as_of = datetime.date(2026, 4, 1)

    insuff = _make_expiry_input(
        as_of,
        _make_forecast_response(
            as_of,
            num_days=0,
            confidence=ConfidenceStatus.INSUFFICIENT_DATA,
            forecast_daily_demand=None,
        ),
    )
    r_insuff = evaluate_forecast_readiness(insuff)
    assert r_insuff.is_ready is False
    assert any("insufficient" in w.lower() for w in r_insuff.warnings)

    short_30 = _make_expiry_input(as_of, _make_forecast_response(as_of, num_days=30))
    r_short = evaluate_forecast_readiness(short_30)
    assert r_short.is_ready is False
    assert any("31-day forecast" in w for w in r_short.warnings)

    ready_31 = _make_expiry_input(as_of, _make_forecast_response(as_of, num_days=31))
    r_ready = evaluate_forecast_readiness(ready_31)
    assert r_ready.is_ready is True


def test_run_wastage_sensitivity_scenarios_variants():
    as_of = datetime.date(2026, 4, 1)
    end_date = as_of + datetime.timedelta(days=30)

    req_none = _make_expiry_input(as_of, _make_forecast_response(as_of, num_days=31))
    s_none = run_wastage_sensitivity_scenarios(req_none, end_date, None)
    assert s_none.available is False

    proj = simulate_fefo(req_none.batches, req_none.forecast.daily_forecasts, as_of, end_date)

    req_disabled = _make_expiry_input(
        as_of,
        _make_forecast_response(as_of, num_days=31),
        config=ExpiryConfig(include_sensitivity_scenarios=False),
    )
    s_disabled = run_wastage_sensitivity_scenarios(req_disabled, end_date, proj)
    assert s_disabled.available is False
    assert s_disabled.expected_demand_wastage == pytest.approx(45.0)

    req_no_std = _make_expiry_input(
        as_of, _make_forecast_response(as_of, num_days=31, demand_std=None)
    )
    s_no_std = run_wastage_sensitivity_scenarios(req_no_std, end_date, proj)
    assert s_no_std.available is False

    s_ok = run_wastage_sensitivity_scenarios(req_none, end_date, proj)
    assert s_ok.available is True
    assert s_ok.high_demand_wastage <= s_ok.expected_demand_wastage <= s_ok.low_demand_wastage  # type: ignore[operator]
