import datetime

import pytest
from app.engine.expiry import ExpiryBatch
from app.engine.forecasting import ConfidenceStatus
from app.engine.redistribution import (
    RedistributionConfig,
    RedistributionInput,
    RejectionReason,
    SafetyStockOverride,
    TransitLink,
    plan_redistribution,
)

from tests.engine.redistribution.helpers import (
    make_expiry_summary,
    make_facility,
    make_forecast,
    make_medicine,
)


def test_critical_before_high_shared_donor_batch_and_link_budgets():
    as_of = datetime.date(2026, 4, 1)
    med1 = make_medicine("M1", min_shelf_life=10)
    med2 = make_medicine("M2", min_shelf_life=10)
    f_crit = make_facility("F-CRIT")
    f_high = make_facility("F-HIGH")
    f_don = make_facility("F-DON")

    # Donor has 150 usable in one expiring batch, demand 5/day -> 14d reserve=70 -> surplus=80
    b_don = ExpiryBatch(
        batch_id="B-DON-SHARED",
        facility_id="F-DON",
        medicine_id="M1",
        quantity=150,
        expiry_date=as_of + datetime.timedelta(days=20),
    )
    # Also isolated M2 stock that must never mix with M1
    b_don_m2 = ExpiryBatch(
        batch_id="B-DON-M2",
        facility_id="F-DON",
        medicine_id="M2",
        quantity=100,
        expiry_date=as_of + datetime.timedelta(days=20),
    )
    b_crit = ExpiryBatch(
        batch_id="B-CRIT",
        facility_id="F-CRIT",
        medicine_id="M1",
        quantity=20,
        expiry_date=as_of + datetime.timedelta(days=30),
    )
    b_high = ExpiryBatch(
        batch_id="B-HIGH",
        facility_id="F-HIGH",
        medicine_id="M1",
        quantity=50,
        expiry_date=as_of + datetime.timedelta(days=30),
    )

    fc_crit = make_forecast(
        facility_id="F-CRIT",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=20,
        daily_demands=[10.0] * 31,
    )
    fc_high = make_forecast(
        facility_id="F-HIGH",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=50,
        daily_demands=[10.0] * 31,
    )
    fc_don = make_forecast(
        facility_id="F-DON",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=150,
        daily_demands=[5.0] * 31,
    )
    fc_don_m2 = make_forecast(
        facility_id="F-DON",
        medicine_id="M2",
        as_of_date=as_of,
        usable_stock=100,
        daily_demands=[5.0] * 31,
        confidence=ConfidenceStatus.LOW,
    )

    req = RedistributionInput(
        as_of_date=as_of,
        facilities=(f_crit, f_high, f_don),
        medicines=(med1, med2),
        batches=(b_don, b_don_m2, b_crit, b_high),
        forecasts=(fc_crit, fc_high, fc_don, fc_don_m2),
        expiry_summaries=(
            make_expiry_summary(
                facility=f_crit, medicine=med1, batches=(b_crit,), forecast=fc_crit
            ),
            make_expiry_summary(
                facility=f_high, medicine=med1, batches=(b_high,), forecast=fc_high
            ),
            make_expiry_summary(facility=f_don, medicine=med1, batches=(b_don,), forecast=fc_don),
            make_expiry_summary(
                facility=f_don, medicine=med2, batches=(b_don_m2,), forecast=fc_don_m2
            ),
        ),
        transit_links=(
            TransitLink(
                link_id="L-CRIT",
                from_facility_id="F-DON",
                to_facility_id="F-CRIT",
                transit_days=1,
                max_units=50,
            ),
            TransitLink(
                link_id="L-HIGH",
                from_facility_id="F-DON",
                to_facility_id="F-HIGH",
                transit_days=1,
                max_units=100,
            ),
        ),
        safety_stock_overrides=(
            SafetyStockOverride(facility_id="F-DON", medicine_id="M1", safety_stock_units=20),
            SafetyStockOverride(facility_id="F-DON", medicine_id="M2", safety_stock_units=20),
        ),
    )
    summary = plan_redistribution(req)
    # F-CRIT is ranked first and takes 50 (link cap), leaving 30 surplus for F-HIGH!
    assert [(p.to_facility_id, p.quantity, p.medicine_id) for p in summary.proposals] == [
        ("F-CRIT", 50, "M1"),
        ("F-HIGH", 30, "M1"),
    ]
    assert summary.proposed_transfer_units == 80


def test_reverse_link_not_assumed_and_max_proposals_limit():
    as_of = datetime.date(2026, 4, 1)
    med = make_medicine("M1")
    f_rec = make_facility("REC")
    f_don = make_facility("DON")
    b_rec = ExpiryBatch(
        batch_id="B-REC",
        facility_id="REC",
        medicine_id="M1",
        quantity=20,
        expiry_date=as_of + datetime.timedelta(days=40),
    )
    b_don = ExpiryBatch(
        batch_id="B-DON",
        facility_id="DON",
        medicine_id="M1",
        quantity=250,
        expiry_date=as_of + datetime.timedelta(days=40),
    )
    fc_rec = make_forecast(
        facility_id="REC",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=20,
        daily_demands=[10.0] * 31,
    )
    fc_don = make_forecast(
        facility_id="DON",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=250,
        daily_demands=[5.0] * 31,
    )
    # Link goes REC -> DON (reverse of DON -> REC), so NO_DIRECT_TRANSIT_LINK!
    req_rev = RedistributionInput(
        as_of_date=as_of,
        facilities=(f_rec, f_don),
        medicines=(med,),
        batches=(b_rec, b_don),
        forecasts=(fc_rec, fc_don),
        expiry_summaries=(
            make_expiry_summary(facility=f_rec, medicine=med, batches=(b_rec,), forecast=fc_rec),
            make_expiry_summary(facility=f_don, medicine=med, batches=(b_don,), forecast=fc_don),
        ),
        transit_links=(
            TransitLink(
                link_id="L-REV",
                from_facility_id="REC",
                to_facility_id="DON",
                transit_days=1,
                max_units=100,
            ),
        ),
        safety_stock_overrides=(
            SafetyStockOverride(facility_id="DON", medicine_id="M1", safety_stock_units=20),
        ),
    )
    res_rev = plan_redistribution(req_rev)
    assert res_rev.proposals_generated == 0
    assert res_rev.rejection_reason_counts[RejectionReason.NO_DIRECT_TRANSIT_LINK] == 1


def test_receiver_cannot_absorb_when_existing_stock_expires_earlier_in_window():
    as_of = datetime.date(2026, 4, 1)
    med = make_medicine("M1", min_shelf_life=5)
    f_rec = make_facility("REC")
    f_don = make_facility("DON")
    # Receiver has 20 units expiring in 2 days (days_of_cover = 2 -> CRITICAL)
    # Donor batch expires in 6 days, transit=1 -> arrives day 1 (5 days shelf life left)
    # Donor batch only has Apr 2..7 = 60 demand, need is 140 -> absorption caps at 50!
    b_rec = ExpiryBatch(
        batch_id="B-REC",
        facility_id="REC",
        medicine_id="M1",
        quantity=20,
        expiry_date=as_of + datetime.timedelta(days=2),
    )
    b_don = ExpiryBatch(
        batch_id="B-DON",
        facility_id="DON",
        medicine_id="M1",
        quantity=200,
        expiry_date=as_of + datetime.timedelta(days=6),
    )
    fc_rec = make_forecast(
        facility_id="REC",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=20,
        daily_demands=[10.0] * 31,
    )
    fc_don = make_forecast(
        facility_id="DON",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=200,
        daily_demands=[2.0] * 31,
    )
    req = RedistributionInput(
        as_of_date=as_of,
        facilities=(f_rec, f_don),
        medicines=(med,),
        batches=(b_rec, b_don),
        forecasts=(fc_rec, fc_don),
        expiry_summaries=(
            make_expiry_summary(facility=f_rec, medicine=med, batches=(b_rec,), forecast=fc_rec),
            make_expiry_summary(facility=f_don, medicine=med, batches=(b_don,), forecast=fc_don),
        ),
        transit_links=(
            TransitLink(
                link_id="L1",
                from_facility_id="DON",
                to_facility_id="REC",
                transit_days=1,
                max_units=200,
            ),
        ),
        safety_stock_overrides=(
            SafetyStockOverride(facility_id="DON", medicine_id="M1", safety_stock_units=10),
        ),
        config=RedistributionConfig(target_cover_days=14),
    )
    res = plan_redistribution(req)
    assert len(res.proposals) == 1
    assert res.proposals[0].quantity == 50
    assert res.proposals[0].projected_wastage_avoided == pytest.approx(50.0)
