import datetime

import pytest
from app.engine.expiry import (
    ExpiryRiskTier,
    RecommendationType,
    analyze_expiry_from_forecast_input,
)
from app.engine.forecasting import (
    ConfidenceStatus,
    Criticality,
    DailyConsumptionRecord,
    FacilityInfo,
    ForecastInput,
    InventoryBatch,
    MedicineInfo,
)


def test_integration_module_01_to_module_02_auto_requests_31_days():
    as_of = datetime.date(2026, 4, 1)
    start = as_of - datetime.timedelta(days=90)
    history = tuple(
        DailyConsumptionRecord(
            date=start + datetime.timedelta(days=i),
            units_used=10.0,
        )
        for i in range(90)
    )
    forecast_input = ForecastInput(
        facility=FacilityInfo(facility_id="FAC-INT", facility_name="Integration Clinic"),
        medicine=MedicineInfo(
            medicine_id="MED-INT",
            medicine_name="Paracetamol 500mg",
            unit="tablets",
            criticality=Criticality.ESSENTIAL,
        ),
        as_of_date=as_of,
        consumption_history=history,
        inventory_batches=(
            InventoryBatch(
                batch_id="B-SOON",
                quantity=100,
                # 5 days usable -> 50 consumed, 50 wasted
                expiry_date=as_of + datetime.timedelta(days=4),
            ),
            InventoryBatch(
                batch_id="B-LATER",
                quantity=300,
                expiry_date=as_of + datetime.timedelta(days=29),
            ),
        ),
        forecast_horizon_days=30,  # Module 01 default is 30; Module 02 integration requests 31
    )

    summary = analyze_expiry_from_forecast_input(forecast_input)
    assert summary.simulation_period == (as_of, as_of + datetime.timedelta(days=30))
    assert summary.confidence_status == ConfidenceStatus.HIGH
    assert summary.opening_usable_inventory == 400
    # B-SOON (days 0..4 = 50 consumed, 50 wasted); B-LATER (days 5..29 = 250 consumed, 50 wasted)
    assert summary.projected_consumption == pytest.approx(300.0)
    assert summary.total_projected_wastage == pytest.approx(100.0)
    assert summary.total_unmet_demand == pytest.approx(10.0)
    assert summary.closing_usable_inventory == pytest.approx(0.0)
    assert summary.overall_expiry_status == ExpiryRiskTier.CRITICAL


def test_integration_insufficient_module_01_history_yields_unknown_expiry():
    as_of = datetime.date(2026, 4, 1)
    history = tuple(
        DailyConsumptionRecord(
            date=as_of - datetime.timedelta(days=i + 1),
            units_used=10.0,
        )
        for i in range(20)
    )
    forecast_input = ForecastInput(
        facility=FacilityInfo(facility_id="FAC-LOW", facility_name="Low Data Clinic"),
        medicine=MedicineInfo(
            medicine_id="MED-LOW",
            medicine_name="Zinc 20mg",
            unit="tablets",
            criticality=Criticality.STANDARD,
        ),
        as_of_date=as_of,
        consumption_history=history,
        inventory_batches=(
            InventoryBatch(
                batch_id="B-1",
                quantity=50,
                expiry_date=as_of + datetime.timedelta(days=10),
            ),
        ),
    )

    summary = analyze_expiry_from_forecast_input(forecast_input)
    assert summary.confidence_status == ConfidenceStatus.INSUFFICIENT_DATA
    assert summary.overall_expiry_status == ExpiryRiskTier.UNKNOWN
    assert summary.total_projected_wastage is None
    assert summary.batch_results[0].recommendation.recommendation_type == (
        RecommendationType.DATA_REVIEW_REQUIRED
    )
