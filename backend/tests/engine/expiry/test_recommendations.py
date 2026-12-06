import datetime

from app.engine.expiry import (
    ExpiryConfig,
    ExpiryMedicineInfo,
    ExpiryRiskTier,
    RecommendationType,
    SupplierReturnPolicy,
    UrgencyLevel,
    build_batch_recommendation,
    detect_expiring_batches,
)
from app.engine.expiry.domain import ExpiryBatch, ExpiryInput
from app.engine.expiry.service import analyze_facility_medicine_expiry
from app.engine.forecasting import ConfidenceStatus, Criticality, FacilityInfo

from tests.engine.expiry.test_projection import _make_forecast_response


def _medicine(min_shelf_life: int = 14) -> ExpiryMedicineInfo:
    return ExpiryMedicineInfo(
        medicine_id="MED-1",
        medicine_name="Amoxicillin 500mg",
        unit="tablets",
        criticality=Criticality.ESSENTIAL,
        minimum_remaining_shelf_life_for_transfer=min_shelf_life,
    )


def test_build_batch_recommendation_all_action_types():
    cfg = ExpiryConfig()
    med = _medicine(min_shelf_life=14)

    rec_exp = build_batch_recommendation(
        facility_id="FAC-1",
        medicine=med,
        batch_id="B-EXP",
        original_quantity=20,
        days_until_expiry=-2,
        projected_consumed=0.0,
        projected_wastage=0.0,
        expiry_risk=ExpiryRiskTier.EXPIRED,
        confidence_status=ConfidenceStatus.HIGH,
        config=cfg,
    )
    assert rec_exp.recommendation_type == RecommendationType.DATA_REVIEW_REQUIRED
    assert rec_exp.urgency == UrgencyLevel.IMMEDIATE

    rec_unk = build_batch_recommendation(
        facility_id="FAC-1",
        medicine=med,
        batch_id="B-UNK",
        original_quantity=20,
        days_until_expiry=10,
        projected_consumed=None,
        projected_wastage=None,
        expiry_risk=ExpiryRiskTier.UNKNOWN,
        confidence_status=ConfidenceStatus.INSUFFICIENT_DATA,
        config=cfg,
    )
    assert rec_unk.recommendation_type == RecommendationType.DATA_REVIEW_REQUIRED
    assert rec_unk.urgency == UrgencyLevel.MEDIUM

    rec_zero = build_batch_recommendation(
        facility_id="FAC-1",
        medicine=med,
        batch_id="B-ZERO",
        original_quantity=0,
        days_until_expiry=5,
        projected_consumed=0.0,
        projected_wastage=0.0,
        expiry_risk=ExpiryRiskTier.LOW,
        confidence_status=ConfidenceStatus.HIGH,
        config=cfg,
    )
    assert rec_zero.recommendation_type == RecommendationType.NO_ACTION

    rec_ret = build_batch_recommendation(
        facility_id="FAC-1",
        medicine=med,
        batch_id="B-RET",
        original_quantity=50,
        days_until_expiry=20,
        projected_consumed=10.0,
        projected_wastage=40.0,
        expiry_risk=ExpiryRiskTier.MEDIUM,
        confidence_status=ConfidenceStatus.HIGH,
        config=cfg,
        supplier_return_policy=SupplierReturnPolicy(
            eligible=True, minimum_days_before_expiry=15, policy_reference="SUP-POL-1"
        ),
    )
    assert rec_ret.recommendation_type == RecommendationType.REVIEW_SUPPLIER_RETURN
    assert "SUP-POL-1" in rec_ret.reason

    rec_xfer = build_batch_recommendation(
        facility_id="FAC-1",
        medicine=med,
        batch_id="B-XFER",
        original_quantity=50,
        days_until_expiry=16,
        projected_consumed=20.0,
        projected_wastage=30.0,
        expiry_risk=ExpiryRiskTier.MEDIUM,
        confidence_status=ConfidenceStatus.HIGH,
        config=cfg,
    )
    assert rec_xfer.recommendation_type == RecommendationType.REVIEW_TRANSFER_OUT

    rec_prio_waste = build_batch_recommendation(
        facility_id="FAC-1",
        medicine=med,
        batch_id="B-PRIO-W",
        original_quantity=50,
        days_until_expiry=5,
        projected_consumed=20.0,
        projected_wastage=30.0,
        expiry_risk=ExpiryRiskTier.CRITICAL,
        confidence_status=ConfidenceStatus.HIGH,
        config=cfg,
    )
    assert rec_prio_waste.recommendation_type == RecommendationType.PRIORITISE_USE
    assert "FEFO is already assumed" in rec_prio_waste.reason

    rec_high_urgency = build_batch_recommendation(
        facility_id="FAC-1",
        medicine=med,
        batch_id="B-HIGH-URG",
        original_quantity=50,
        days_until_expiry=14,
        projected_consumed=20.0,
        projected_wastage=30.0,
        expiry_risk=ExpiryRiskTier.HIGH,
        confidence_status=ConfidenceStatus.HIGH,
        config=cfg,
    )
    assert rec_high_urgency.urgency == UrgencyLevel.HIGH
    assert rec_high_urgency.recommendation_type == RecommendationType.REVIEW_TRANSFER_OUT

    rec_zero_demand_short = build_batch_recommendation(
        facility_id="FAC-1",
        medicine=med,
        batch_id="B-SHORT-0",
        original_quantity=50,
        days_until_expiry=5,
        projected_consumed=0.0,
        projected_wastage=50.0,
        expiry_risk=ExpiryRiskTier.CRITICAL,
        confidence_status=ConfidenceStatus.HIGH,
        config=cfg,
    )
    assert rec_zero_demand_short.recommendation_type == RecommendationType.DATA_REVIEW_REQUIRED

    rec_prio_ok = build_batch_recommendation(
        facility_id="FAC-1",
        medicine=med,
        batch_id="B-PRIO-OK",
        original_quantity=50,
        days_until_expiry=12,
        projected_consumed=50.0,
        projected_wastage=0.0,
        expiry_risk=ExpiryRiskTier.LOW,
        confidence_status=ConfidenceStatus.HIGH,
        config=cfg,
    )
    assert rec_prio_ok.recommendation_type == RecommendationType.PRIORITISE_USE

    rec_low_extended = build_batch_recommendation(
        facility_id="FAC-1",
        medicine=med,
        batch_id="B-LOW-EXT",
        original_quantity=50,
        days_until_expiry=35,
        projected_consumed=10.0,
        projected_wastage=40.0,
        expiry_risk=ExpiryRiskTier.LOW,
        confidence_status=ConfidenceStatus.HIGH,
        config=ExpiryConfig(analysis_horizon_days=45),
    )
    assert rec_low_extended.urgency == UrgencyLevel.LOW
    assert rec_low_extended.recommendation_type == RecommendationType.REVIEW_TRANSFER_OUT

    rec_ok = build_batch_recommendation(
        facility_id="FAC-1",
        medicine=med,
        batch_id="B-OK",
        original_quantity=50,
        days_until_expiry=25,
        projected_consumed=50.0,
        projected_wastage=0.0,
        expiry_risk=ExpiryRiskTier.LOW,
        confidence_status=ConfidenceStatus.HIGH,
        config=cfg,
    )
    assert rec_ok.recommendation_type == RecommendationType.NO_ACTION


def test_detect_expiring_batches_deterministic_sorting():
    as_of = datetime.date(2026, 4, 1)
    forecast = _make_forecast_response(as_of, num_days=31)
    batches = (
        ExpiryBatch(
            batch_id="B-ZERO",
            facility_id="FAC-1",
            medicine_id="MED-1",
            quantity=0,
            expiry_date=as_of + datetime.timedelta(days=2),
        ),
        ExpiryBatch(
            batch_id="B-MED",
            facility_id="FAC-1",
            medicine_id="MED-1",
            quantity=200,
            expiry_date=as_of + datetime.timedelta(days=20),
        ),
        ExpiryBatch(
            batch_id="B-CRIT",
            facility_id="FAC-1",
            medicine_id="MED-1",
            quantity=100,
            expiry_date=as_of + datetime.timedelta(days=5),
        ),
        ExpiryBatch(
            batch_id="B-OUT",
            facility_id="FAC-1",
            medicine_id="MED-1",
            quantity=100,
            expiry_date=as_of + datetime.timedelta(days=45),
        ),
    )
    summary = analyze_facility_medicine_expiry(
        ExpiryInput(
            facility=FacilityInfo(facility_id="FAC-1", facility_name="Clinic 1"),
            medicine=_medicine(),
            batches=batches,
            forecast=forecast,
        )
    )
    alerts = detect_expiring_batches(summary.batch_results)
    assert [a.batch_id for a in alerts] == ["B-CRIT", "B-MED"]

    alerts_with_zero = detect_expiring_batches(summary.batch_results, include_zero_quantity=True)
    assert [a.batch_id for a in alerts_with_zero] == ["B-CRIT", "B-MED", "B-ZERO"]
