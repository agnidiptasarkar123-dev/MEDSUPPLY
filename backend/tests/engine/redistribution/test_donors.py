import datetime

from app.engine.expiry import ExpiryBatch
from app.engine.forecasting import ConfidenceStatus, RiskTier
from app.engine.redistribution import (
    RedistributionConfig,
    RejectionReason,
    SafetyStockOverride,
    assess_donor_candidate,
)

from tests.engine.redistribution.helpers import (
    make_expiry_summary,
    make_facility,
    make_forecast,
    make_history_series,
    make_medicine,
)


def test_assess_donor_candidate_surplus_post_transfer_safety_and_batch_priority():
    as_of = datetime.date(2026, 4, 1)
    fac = make_facility("DONOR-1")
    med = make_medicine("MED-1", min_shelf_life=14)
    batches = (
        ExpiryBatch(
            batch_id="B-EXP",
            facility_id="DONOR-1",
            medicine_id="MED-1",
            quantity=10,
            expiry_date=as_of - datetime.timedelta(days=1),
        ),
        ExpiryBatch(
            batch_id="B-SHORT",
            facility_id="DONOR-1",
            medicine_id="MED-1",
            quantity=15,
            expiry_date=as_of + datetime.timedelta(days=5),
        ),
        ExpiryBatch(
            batch_id="B-ZERO",
            facility_id="DONOR-1",
            medicine_id="MED-1",
            quantity=0,
            expiry_date=as_of + datetime.timedelta(days=25),
        ),
        ExpiryBatch(
            batch_id="B-WASTE",
            facility_id="DONOR-1",
            medicine_id="MED-1",
            quantity=250,
            expiry_date=as_of + datetime.timedelta(days=20),
        ),
        ExpiryBatch(
            batch_id="B-SAFE",
            facility_id="DONOR-1",
            medicine_id="MED-1",
            quantity=150,
            expiry_date=as_of + datetime.timedelta(days=90),
        ),
    )
    # Usable = 415, demand = 10/day -> 14d protection demand = 140
    # History with low std -> safety stock < 140 -> reserve = 140 -> surplus = 415 - 140 = 275
    fc = make_forecast(
        facility_id="DONOR-1",
        medicine_id="MED-1",
        as_of_date=as_of,
        usable_stock=415,
        daily_demands=[10.0] * 31,
    )
    exp = make_expiry_summary(facility=fac, medicine=med, batches=batches, forecast=fc)
    hist = make_history_series(
        facility_id="DONOR-1",
        medicine_id="MED-1",
        as_of_date=as_of,
        values=[10.0] * 90,
    )

    donor = assess_donor_candidate(
        forecast=fc,
        expiry_summary=exp,
        medicine=med,
        historical_records=hist.records,
        safety_stock_override=None,
        config=RedistributionConfig(),
    )
    assert donor.eligible is True
    assert donor.safe_surplus_units == 275
    assert [b.batch_id for b in donor.eligible_batches] == ["B-WASTE", "B-SAFE"]
    assert donor.eligible_batches[0].is_transfer_out_priority is True
    assert {r[1] for r in donor.rejected_batch_reasons} == {
        RejectionReason.BATCH_EXPIRED,
        RejectionReason.INSUFFICIENT_SHELF_LIFE,
    }


def test_assess_donor_candidate_rejects_at_risk_missing_history_and_low_surplus():
    as_of = datetime.date(2026, 4, 1)
    fac = make_facility("D1")
    med = make_medicine("M1")
    b = (
        ExpiryBatch(
            batch_id="B1",
            facility_id="D1",
            medicine_id="M1",
            quantity=60,
            expiry_date=as_of + datetime.timedelta(days=40),
        ),
    )

    # HIGH/CRITICAL risk rejected
    fc_high = make_forecast(
        facility_id="D1",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=60,
        daily_demands=[10.0] * 31,
    )
    exp_high = make_expiry_summary(facility=fac, medicine=med, batches=b, forecast=fc_high)
    d_high = assess_donor_candidate(
        forecast=fc_high,
        expiry_summary=exp_high,
        medicine=med,
        historical_records=None,
        safety_stock_override=None,
        config=RedistributionConfig(),
    )
    assert d_high.rejection_reason == RejectionReason.DONOR_AT_RISK

    # INSUFFICIENT_DATA confidence rejected
    fc_insuff = make_forecast(
        facility_id="D1",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=60,
        daily_demands=[],
        confidence=ConfidenceStatus.INSUFFICIENT_DATA,
    )
    exp_insuff = make_expiry_summary(facility=fac, medicine=med, batches=b, forecast=fc_insuff)
    d_insuff = assess_donor_candidate(
        forecast=fc_insuff,
        expiry_summary=exp_insuff,
        medicine=med,
        historical_records=None,
        safety_stock_override=None,
        config=RedistributionConfig(),
    )
    assert d_insuff.rejection_reason == RejectionReason.FORECAST_CONFIDENCE_INSUFFICIENT

    # UNKNOWN expiry rejected (30-day forecast instead of 31-day)
    fc_30 = make_forecast(
        facility_id="D1",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=200,
        daily_demands=[10.0] * 30,
    )
    b200 = (
        ExpiryBatch(
            batch_id="B1",
            facility_id="D1",
            medicine_id="M1",
            quantity=200,
            expiry_date=as_of + datetime.timedelta(days=40),
        ),
    )
    exp_unk = make_expiry_summary(facility=fac, medicine=med, batches=b200, forecast=fc_30)
    d_unk = assess_donor_candidate(
        forecast=fc_30,
        expiry_summary=exp_unk,
        medicine=med,
        historical_records=None,
        safety_stock_override=None,
        config=RedistributionConfig(),
    )
    assert d_unk.rejection_reason == RejectionReason.EXPIRY_DATA_UNKNOWN

    # Donor protection horizon exceeds forecast coverage
    fc_31 = make_forecast(
        facility_id="D1",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=200,
        daily_demands=[10.0] * 31,
    )
    exp_ok = make_expiry_summary(facility=fac, medicine=med, batches=b200, forecast=fc_31)
    d_cov = assess_donor_candidate(
        forecast=fc_31,
        expiry_summary=exp_ok,
        medicine=med,
        historical_records=None,
        safety_stock_override=None,
        config=RedistributionConfig(donor_protection_horizon_days=40),
    )
    assert d_cov.rejection_reason == RejectionReason.INSUFFICIENT_FORECAST_COVERAGE

    # Missing historical safety stock without override rejected
    d_no_ss = assess_donor_candidate(
        forecast=fc_31,
        expiry_summary=exp_ok,
        medicine=med,
        historical_records=None,
        safety_stock_override=None,
        config=RedistributionConfig(),
    )
    assert d_no_ss.rejection_reason == RejectionReason.FORECAST_CONFIDENCE_INSUFFICIENT

    # Below safety stock
    d_below_ss = assess_donor_candidate(
        forecast=fc_31,
        expiry_summary=exp_ok,
        medicine=med,
        historical_records=None,
        safety_stock_override=SafetyStockOverride(
            facility_id="D1", medicine_id="M1", safety_stock_units=250
        ),
        config=RedistributionConfig(),
    )
    assert d_below_ss.rejection_reason == RejectionReason.BELOW_SAFETY_STOCK

    # Above safety stock (100) but <= protection horizon demand (240)
    d_low_surplus = assess_donor_candidate(
        forecast=fc_31,
        expiry_summary=exp_ok,
        medicine=med,
        historical_records=None,
        safety_stock_override=SafetyStockOverride(
            facility_id="D1", medicine_id="M1", safety_stock_units=100
        ),
        config=RedistributionConfig(donor_protection_horizon_days=24),
    )
    assert d_low_surplus.rejection_reason == RejectionReason.INSUFFICIENT_DONOR_SURPLUS

    # Short donor protection horizon (3 days) still caps surplus so post-transfer risk > 7 days!
    d_post_cap = assess_donor_candidate(
        forecast=fc_31,
        expiry_summary=exp_ok,
        medicine=med,
        historical_records=None,
        safety_stock_override=SafetyStockOverride(
            facility_id="D1", medicine_id="M1", safety_stock_units=10
        ),
        config=RedistributionConfig(donor_protection_horizon_days=3),
    )
    assert d_post_cap.eligible is True
    # 200 usable, 10/day -> retain >= 71 units (days_of_cover > 7.0) -> max surplus = 129
    assert d_post_cap.safe_surplus_units == 129
    assert d_post_cap.risk_tier == RiskTier.LOW

    # Float64 precision edge case: 7*10**16 + 1 rounds to 7*10**16 -> capped hits 0
    fc_huge = make_forecast(
        facility_id="D1",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=70_000_000_000_000_002,
        daily_demands=[float(10_000_000_000_000_000)] * 31,
        risk_override=RiskTier.LOW,
    )
    b_huge = (
        ExpiryBatch(
            batch_id="B-HUGE",
            facility_id="D1",
            medicine_id="M1",
            quantity=70_000_000_000_000_002,
            expiry_date=as_of + datetime.timedelta(days=40),
        ),
    )
    exp_huge = make_expiry_summary(facility=fac, medicine=med, batches=b_huge, forecast=fc_huge)
    d_huge = assess_donor_candidate(
        forecast=fc_huge,
        expiry_summary=exp_huge,
        medicine=med,
        historical_records=None,
        safety_stock_override=SafetyStockOverride(
            facility_id="D1", medicine_id="M1", safety_stock_units=10
        ),
        config=RedistributionConfig(donor_protection_horizon_days=3),
    )
    assert d_huge.eligible is False
    assert d_huge.rejection_reason == RejectionReason.INSUFFICIENT_DONOR_SURPLUS
