import datetime

from app.engine.expiry import (
    ExpiryBatch,
    ExpiryInput,
    ExpiryMedicineInfo,
    FacilityMedicineExpirySummary,
    analyze_facility_medicine_expiry,
)
from app.engine.forecasting import (
    ConfidenceStatus,
    Criticality,
    DailyConsumptionRecord,
    DailyForecastPoint,
    ForecastResponse,
    ReasoningTrace,
    RiskTier,
    calculate_days_of_cover,
    calculate_stockout_date,
    classify_risk,
)
from app.engine.redistribution import (
    HistoricalConsumptionSeries,
    RedistributionFacility,
)


def make_facility(facility_id: str, facility_type: str = "clinic") -> RedistributionFacility:
    return RedistributionFacility(
        facility_id=facility_id,
        facility_name=f"Facility {facility_id}",
        facility_type=facility_type,
    )


def make_medicine(
    medicine_id: str = "MED-1",
    min_shelf_life: int = 14,
) -> ExpiryMedicineInfo:
    return ExpiryMedicineInfo(
        medicine_id=medicine_id,
        medicine_name=f"Medicine {medicine_id}",
        unit="tablets",
        criticality=Criticality.ESSENTIAL,
        minimum_remaining_shelf_life_for_transfer=min_shelf_life,
    )


def make_history_series(
    *,
    facility_id: str,
    medicine_id: str,
    as_of_date: datetime.date,
    values: list[float],
) -> HistoricalConsumptionSeries:
    start = as_of_date - datetime.timedelta(days=len(values))
    return HistoricalConsumptionSeries(
        facility_id=facility_id,
        medicine_id=medicine_id,
        records=tuple(
            DailyConsumptionRecord(
                date=start + datetime.timedelta(days=idx),
                units_used=val,
            )
            for idx, val in enumerate(values)
        ),
    )


def make_forecast(
    *,
    facility_id: str,
    medicine_id: str,
    as_of_date: datetime.date,
    usable_stock: int,
    daily_demands: list[float],
    expired_stock: int = 0,
    confidence: ConfidenceStatus = ConfidenceStatus.HIGH,
    risk_override: RiskTier | None = None,
    demand_std: float | None = 1.0,
) -> ForecastResponse:
    pts = tuple(
        DailyForecastPoint(
            forecast_date=as_of_date + datetime.timedelta(days=i),
            weekday=(as_of_date + datetime.timedelta(days=i)).weekday(),
            weekday_name="Day",
            weekday_factor=1.0,
            predicted_units=d,
            lower_prediction_bound=max(0.0, d - 1.0),
            upper_prediction_bound=d + 1.0,
        )
        for i, d in enumerate(daily_demands)
    )
    avg_demand = (
        sum(daily_demands[:7]) / 7.0
        if len(daily_demands) >= 7 and confidence != ConfidenceStatus.INSUFFICIENT_DATA
        else None
    )
    if avg_demand is not None and avg_demand > 1e-9:
        doc = calculate_days_of_cover(usable_stock, avg_demand)
        stockout_date, _ = calculate_stockout_date(as_of_date, usable_stock, doc)
        tier = classify_risk(doc)
    else:
        doc = None
        stockout_date = None
        tier = RiskTier.UNKNOWN
    if risk_override is not None:
        tier = risk_override

    return ForecastResponse(
        facility_id=facility_id,
        facility_name=f"Facility {facility_id}",
        medicine_id=medicine_id,
        medicine_name=f"Medicine {medicine_id}",
        unit="tablets",
        criticality=Criticality.ESSENTIAL,
        as_of_date=as_of_date,
        usable_stock=usable_stock,
        expired_stock=expired_stock,
        forecast_daily_demand=avg_demand,
        demand_std=demand_std if avg_demand is not None else None,
        demand_lower_bound=max(0.0, avg_demand - 1.0) if avg_demand is not None else None,
        demand_upper_bound=avg_demand + 1.0 if avg_demand is not None else None,
        days_of_cover=doc,
        predicted_stockout_date=stockout_date,
        risk_tier=tier,
        observation_count=90 if confidence != ConfidenceStatus.INSUFFICIENT_DATA else 10,
        observation_coverage=1.0 if confidence != ConfidenceStatus.INSUFFICIENT_DATA else 10 / 90.0,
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


def make_expiry_summary(
    *,
    facility: RedistributionFacility,
    medicine: ExpiryMedicineInfo,
    batches: tuple[ExpiryBatch, ...],
    forecast: ForecastResponse,
) -> FacilityMedicineExpirySummary:
    return analyze_facility_medicine_expiry(
        ExpiryInput(
            facility=facility,
            medicine=medicine,
            batches=batches,
            forecast=forecast,
        )
    )
