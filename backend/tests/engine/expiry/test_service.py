import datetime
from dataclasses import dataclass

import pytest
from app.engine.expiry import (
    ExpiryBatch,
    ExpiryInput,
    ExpiryMedicineInfo,
    ExpiryRiskTier,
    RecommendationType,
    analyze_expiry_batch,
    analyze_facility_medicine_expiry,
    detect_expiring_batches_across_summaries,
)
from app.engine.forecasting import ConfidenceStatus, Criticality, FacilityInfo

from tests.engine.expiry.test_projection import _make_forecast_response


def test_analyze_facility_medicine_expiry_complete_and_aggregate_consistency():
    as_of = datetime.date(2026, 4, 1)
    forecast = _make_forecast_response(as_of, num_days=31)
    batches = (
        ExpiryBatch(
            batch_id="B-EXP",
            facility_id="FAC-1",
            medicine_id="MED-1",
            quantity=25,
            expiry_date=as_of - datetime.timedelta(days=2),
        ),
        ExpiryBatch(
            batch_id="B-1",
            facility_id="FAC-1",
            medicine_id="MED-1",
            quantity=60,
            expiry_date=as_of + datetime.timedelta(days=5),
        ),
        ExpiryBatch(
            batch_id="B-2",
            facility_id="FAC-1",
            medicine_id="MED-1",
            quantity=150,
            expiry_date=as_of + datetime.timedelta(days=60),
        ),
    )
    req = ExpiryInput(
        facility=FacilityInfo(facility_id="FAC-1", facility_name="Clinic 1"),
        medicine=ExpiryMedicineInfo(
            medicine_id="MED-1",
            medicine_name="Med 1",
            unit="tablets",
            criticality=Criticality.ESSENTIAL,
        ),
        batches=batches,
        forecast=forecast,
    )
    summary = analyze_facility_medicine_expiry(req)
    assert summary.opening_usable_inventory == 210
    assert summary.already_expired_inventory == 25
    # 5/day for days 0..5 (6 days) -> 30 consumed from B-1, 30 wasted at day 5
    # Days 6..30 (25 days) -> 125 consumed from B-2, 25 closing
    assert summary.projected_consumption == pytest.approx(155.0)
    assert summary.total_projected_wastage == pytest.approx(30.0)
    assert summary.closing_usable_inventory == pytest.approx(25.0)
    assert summary.wastage_rate == pytest.approx(30.0 / 210.0)
    assert summary.expiring_batch_count == 1
    assert summary.at_risk_batch_count == 1
    assert summary.overall_expiry_status == ExpiryRiskTier.EXPIRED
    assert summary.simulation_period == (as_of, as_of + datetime.timedelta(days=30))
    assert summary.sensitivity_scenarios.available is True

    by_id = {b.batch_id: b for b in summary.batch_results}
    assert by_id["B-1"].reasoning_trace.method == "FEFO"
    assert by_id["B-1"].reasoning_trace.remaining_at_expiry == pytest.approx(30.0)
    assert by_id["B-EXP"].reasoning_trace.expiry_risk == ExpiryRiskTier.EXPIRED


def test_analyze_facility_medicine_expiry_incomplete_forecast_and_batch_api():
    as_of = datetime.date(2026, 4, 1)
    short_forecast = _make_forecast_response(
        as_of,
        num_days=0,
        confidence=ConfidenceStatus.INSUFFICIENT_DATA,
        forecast_daily_demand=None,
    )
    req = ExpiryInput(
        facility=FacilityInfo(facility_id="FAC-1", facility_name="Clinic 1"),
        medicine=ExpiryMedicineInfo(
            medicine_id="MED-1",
            medicine_name="Med 1",
            unit="tablets",
            criticality=Criticality.ESSENTIAL,
        ),
        batches=(
            ExpiryBatch(
                batch_id="B-1",
                facility_id="FAC-1",
                medicine_id="MED-1",
                quantity=50,
                expiry_date=as_of + datetime.timedelta(days=10),
            ),
        ),
        forecast=short_forecast,
    )
    summaries = analyze_expiry_batch([req])
    assert len(summaries) == 1
    summary = summaries[0]
    assert summary.overall_expiry_status == ExpiryRiskTier.UNKNOWN
    assert summary.projected_consumption is None
    assert summary.total_projected_wastage is None
    assert summary.batch_results[0].projected_wastage is None
    assert summary.batch_results[0].recommendation.recommendation_type == (
        RecommendationType.DATA_REVIEW_REQUIRED
    )

    alerts = detect_expiring_batches_across_summaries(summaries)
    assert len(alerts) == 1
    assert alerts[0].expiry_risk == ExpiryRiskTier.UNKNOWN


def test_sqlalchemy_orm_attribute_validation_compatibility():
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
        minimum_remaining_shelf_life_for_transfer: int

    @dataclass
    class OrmBatch:
        batch_id: str
        facility_id: str
        medicine_id: str
        quantity: int
        expiry_date: datetime.date

    as_of = datetime.date(2026, 4, 1)
    orm_fac = FacilityInfo.model_validate(OrmFacility("FAC-ORM", "ORM Clinic"))
    orm_med = ExpiryMedicineInfo.model_validate(
        OrmMedicine("MED-ORM", "ORM Med", "vials", "essential", 14)
    )
    orm_batch = ExpiryBatch.model_validate(
        OrmBatch("B-ORM", "FAC-ORM", "MED-ORM", 40, as_of + datetime.timedelta(days=12))
    )
    assert orm_fac.facility_id == "FAC-ORM"
    assert orm_med.minimum_remaining_shelf_life_for_transfer == 14
    assert orm_batch.quantity == 40
