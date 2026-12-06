import datetime
from dataclasses import dataclass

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
    forecast_batch,
    forecast_facility_medicine,
)


def _build_history(
    as_of: datetime.date,
    days: int = 90,
    daily_units: float = 10.0,
) -> tuple[DailyConsumptionRecord, ...]:
    start = as_of - datetime.timedelta(days=days)
    return tuple(
        DailyConsumptionRecord(
            date=start + datetime.timedelta(days=i),
            units_used=daily_units,
        )
        for i in range(days)
    )


def test_forecast_service_complete_pipeline_and_reasoning_trace():
    as_of = datetime.date(2026, 4, 1)
    request = ForecastInput(
        facility=FacilityInfo(facility_id="FAC-001", facility_name="Rural PHC North"),
        medicine=MedicineInfo(
            medicine_id="MED-AMOX-500",
            medicine_name="Amoxicillin 500mg",
            unit="tablets",
            criticality=Criticality.ESSENTIAL,
        ),
        as_of_date=as_of,
        consumption_history=_build_history(as_of, days=90, daily_units=20.0),
        inventory_batches=(
            InventoryBatch(
                batch_id="B-EXP",
                quantity=50,
                expiry_date=datetime.date(2026, 3, 20),
            ),
            InventoryBatch(
                batch_id="B-OK",
                quantity=100,
                expiry_date=datetime.date(2026, 12, 31),
            ),
        ),
    )

    resp = forecast_facility_medicine(request)
    assert resp.facility_id == "FAC-001"
    assert resp.medicine_id == "MED-AMOX-500"
    assert resp.usable_stock == 100
    assert resp.expired_stock == 50
    assert resp.forecast_daily_demand == pytest.approx(20.0)
    assert resp.demand_std == pytest.approx(0.0)
    assert resp.days_of_cover == pytest.approx(5.0)
    assert resp.predicted_stockout_date == datetime.date(2026, 4, 6)
    assert resp.risk_tier == RiskTier.HIGH
    assert resp.observation_count == 90
    assert resp.observation_coverage == pytest.approx(1.0)
    assert resp.confidence_status == ConfidenceStatus.HIGH
    assert resp.forecast_horizon_days == 30
    assert len(resp.daily_forecasts) == 30
    assert resp.daily_forecasts[0].forecast_date == as_of
    assert resp.daily_forecasts[-1].forecast_date == as_of + datetime.timedelta(days=29)

    trace = resp.reasoning_trace
    assert "FAC-001" in trace.inputs_used
    assert "2026-01-01 through 2026-03-31" in trace.historical_period
    assert "USABLE_STOCK = 100 tablets" in trace.usable_inventory_calculation
    assert "alpha = 0.30" in trace.smoothing_alpha
    assert "Empirical Bayes" in trace.weekday_adjustment_method
    assert "20.0000 tablets/day" in trace.forecast_daily_demand
    assert "1.96" in trace.confidence_interval_methodology
    assert "100 / 20.0000 = 5.0000" in trace.days_of_cover_formula
    assert "HIGH" in trace.risk_threshold_applied
    assert "2026-04-06" in trace.predicted_stockout_date
    assert len(trace.data_quality_warnings) == 1


def test_forecast_service_insufficient_data_returns_unknown_without_fabricated_forecast():
    as_of = datetime.date(2026, 4, 1)
    request = ForecastInput(
        facility=FacilityInfo(facility_id="FAC-002", facility_name="Clinic B"),
        medicine=MedicineInfo(
            medicine_id="MED-ORS",
            medicine_name="Oral Rehydration Salts",
            unit="sachets",
            criticality=Criticality.ESSENTIAL,
        ),
        as_of_date=as_of,
        consumption_history=_build_history(as_of, days=27, daily_units=10.0),
        inventory_batches=(
            InventoryBatch(batch_id="B1", quantity=100, expiry_date=datetime.date(2026, 8, 1)),
        ),
    )

    resp = forecast_facility_medicine(request)
    assert resp.risk_tier == RiskTier.UNKNOWN
    assert resp.confidence_status == ConfidenceStatus.INSUFFICIENT_DATA
    assert resp.forecast_daily_demand is None
    assert resp.demand_std is None
    assert resp.demand_lower_bound is None
    assert resp.demand_upper_bound is None
    assert resp.days_of_cover is None
    assert resp.predicted_stockout_date is None
    assert resp.daily_forecasts == ()
    assert resp.observation_count == 27
    assert any("Insufficient historical observations" in w for w in resp.data_quality_warnings)
    assert "Not applied" in resp.reasoning_trace.weekday_adjustment_method
    assert "UNKNOWN" in resp.reasoning_trace.days_of_cover_formula


def test_forecast_service_sqlalchemy_orm_attribute_compatibility_and_batch():
    @dataclass
    class OrmFacility:
        facility_id: str
        facility_name: str

    @dataclass
    class OrmMedicine:
        medicine_id: str
        medicine_name: str
        unit: str
        criticality: str

    @dataclass
    class OrmRecord:
        date: datetime.date
        units_used: float

    @dataclass
    class OrmBatch:
        batch_id: str
        quantity: int
        expiry_date: datetime.date

    @dataclass
    class OrmForecastJob:
        facility: OrmFacility
        medicine: OrmMedicine
        as_of_date: datetime.date
        consumption_history: list[OrmRecord]
        inventory_batches: list[OrmBatch]

    as_of = datetime.date(2026, 4, 1)
    orm_obj = OrmForecastJob(
        facility=OrmFacility("FAC-ORM", "District Hospital"),
        medicine=OrmMedicine("MED-INS", "Insulin", "vials", "essential"),
        as_of_date=as_of,
        consumption_history=[
            OrmRecord(as_of - datetime.timedelta(days=i + 1), 10.0) for i in range(40)
        ],
        inventory_batches=[OrmBatch("B-ORM", 0, datetime.date(2026, 5, 1))],
    )
    validated = ForecastInput.model_validate(orm_obj)
    responses = forecast_batch([validated])
    assert len(responses) == 1
    assert responses[0].usable_stock == 0
    assert responses[0].days_of_cover == 0.0
    assert responses[0].predicted_stockout_date == as_of
    assert responses[0].risk_tier == RiskTier.CRITICAL
