import datetime

import pytest
from app.engine.expiry import (
    ExpiryBatch,
    ExpiryConfig,
    ExpiryInput,
    ExpiryMedicineInfo,
    ExpiryValidationError,
    has_complete_forecast_coverage,
    validate_daily_forecasts,
    validate_expiry_thresholds,
    validate_owned_batches,
    validate_unique_batch_ids,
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
from pydantic import ValidationError


def _forecast_point(day: datetime.date, units: float = 5.0) -> DailyForecastPoint:
    return DailyForecastPoint(
        forecast_date=day,
        weekday=day.weekday(),
        weekday_name="Day",
        weekday_factor=1.0,
        predicted_units=units,
        lower_prediction_bound=max(0.0, units - 1.0),
        upper_prediction_bound=units + 1.0,
    )


def _dummy_forecast(
    as_of: datetime.date,
    *,
    facility_id: str = "FAC-1",
    medicine_id: str = "MED-1",
    days: int = 31,
) -> ForecastResponse:
    points = tuple(_forecast_point(as_of + datetime.timedelta(days=i)) for i in range(days))
    return ForecastResponse(
        facility_id=facility_id,
        facility_name="Clinic 1",
        medicine_id=medicine_id,
        medicine_name="Med 1",
        unit="tablets",
        criticality=Criticality.ESSENTIAL,
        as_of_date=as_of,
        usable_stock=100,
        expired_stock=0,
        forecast_daily_demand=5.0,
        demand_std=1.0,
        demand_lower_bound=4.0,
        demand_upper_bound=6.0,
        days_of_cover=20.0,
        predicted_stockout_date=as_of + datetime.timedelta(days=20),
        risk_tier=RiskTier.LOW,
        observation_count=90,
        observation_coverage=1.0,
        confidence_status=ConfidenceStatus.HIGH,
        data_quality_warnings=(),
        forecast_horizon_days=days,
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


def test_validate_unique_batch_ids_and_owned_batches():
    d = datetime.date(2026, 4, 15)
    b1 = InventoryBatch(batch_id="B-1", quantity=10, expiry_date=d)
    b2 = InventoryBatch(batch_id="B-2", quantity=0, expiry_date=d)
    assert validate_unique_batch_ids([b1, b2]) == (b1, b2)

    with pytest.raises(ExpiryValidationError, match="Duplicate batch_id"):
        validate_unique_batch_ids([b1, b1])

    eb1 = ExpiryBatch(
        batch_id="B-1", facility_id="FAC-1", medicine_id="MED-1", quantity=10, expiry_date=d
    )
    assert validate_owned_batches([eb1], "FAC-1", "MED-1") == (eb1,)

    with pytest.raises(ExpiryValidationError, match="belongs to facility"):
        validate_owned_batches([eb1], "FAC-2", "MED-1")
    with pytest.raises(ExpiryValidationError, match="belongs to medicine"):
        validate_owned_batches([eb1], "FAC-1", "MED-2")


def test_validate_expiry_thresholds_and_config():
    validate_expiry_thresholds(
        expiry_window_days=30,
        critical_days=7,
        high_days=14,
        medium_days=30,
        analysis_horizon_days=30,
    )
    with pytest.raises(ExpiryValidationError):
        validate_expiry_thresholds(
            expiry_window_days=400, critical_days=7, high_days=14, medium_days=30
        )
    with pytest.raises(ExpiryValidationError):
        validate_expiry_thresholds(
            expiry_window_days=30,
            critical_days=7,
            high_days=14,
            medium_days=30,
            analysis_horizon_days=400,
        )
    with pytest.raises(ExpiryValidationError, match="critical <= high <= medium"):
        validate_expiry_thresholds(
            expiry_window_days=30, critical_days=15, high_days=14, medium_days=30
        )

    with pytest.raises(ValidationError):
        ExpiryConfig(fefo_enabled=False)
    cfg = ExpiryConfig(analysis_horizon_days=20)
    assert cfg.effective_horizon_days == 20


def test_validate_daily_forecasts_and_coverage():
    as_of = datetime.date(2026, 4, 1)
    p0 = _forecast_point(as_of)
    p1 = _forecast_point(as_of + datetime.timedelta(days=1))
    p2 = _forecast_point(as_of + datetime.timedelta(days=2))
    assert validate_daily_forecasts([p0, p1, p2], as_of) == (p0, p1, p2)

    with pytest.raises(ExpiryValidationError, match="precedes as_of_date"):
        validate_daily_forecasts([_forecast_point(as_of - datetime.timedelta(days=1))], as_of)
    with pytest.raises(ExpiryValidationError, match="Duplicate forecast date"):
        validate_daily_forecasts([p0, p0], as_of)
    with pytest.raises(ExpiryValidationError, match="strictly chronological"):
        validate_daily_forecasts([p1, p0], as_of)

    complete, missing = has_complete_forecast_coverage(
        [p0, p1, p2], as_of, as_of + datetime.timedelta(days=2)
    )
    assert complete is True
    assert missing == ()

    incomplete, missing_dates = has_complete_forecast_coverage(
        [p0, p2], as_of, as_of + datetime.timedelta(days=2)
    )
    assert incomplete is False
    assert missing_dates == (as_of + datetime.timedelta(days=1),)

    with pytest.raises(ExpiryValidationError):
        has_complete_forecast_coverage([p0], as_of, as_of - datetime.timedelta(days=1))


def test_expiry_input_rejects_mismatched_facility_or_medicine():
    as_of = datetime.date(2026, 4, 1)
    fac = FacilityInfo(facility_id="FAC-1", facility_name="Clinic 1")
    med = ExpiryMedicineInfo(
        medicine_id="MED-1",
        medicine_name="Med 1",
        unit="tablets",
        criticality=Criticality.ESSENTIAL,
    )
    with pytest.raises(ValidationError):
        ExpiryInput(
            facility=fac,
            medicine=med,
            batches=(),
            forecast=_dummy_forecast(as_of, facility_id="FAC-OTHER"),
        )
    with pytest.raises(ValidationError):
        ExpiryInput(
            facility=fac,
            medicine=med,
            batches=(),
            forecast=_dummy_forecast(as_of, medicine_id="MED-OTHER"),
        )
