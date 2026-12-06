import datetime

from app.engine.forecasting import ConfidenceStatus, RiskTier
from app.engine.redistribution import (
    ReceiverCandidate,
    donor_candidate_ranking_key,
    receiver_ranking_key,
)


def test_receiver_and_donor_ranking_keys():
    as_of = datetime.date(2026, 4, 1)
    r_crit = ReceiverCandidate(
        facility_id="F2",
        medicine_id="M1",
        eligible=True,
        current_risk_tier=RiskTier.CRITICAL,
        confidence_status=ConfidenceStatus.HIGH,
        current_usable_stock=10,
        predicted_stockout_date=as_of + datetime.timedelta(days=2),
        baseline_need_units=100,
        rejection_reason=None,
        explanation="c",
    )
    r_high = ReceiverCandidate(
        facility_id="F1",
        medicine_id="M1",
        eligible=True,
        current_risk_tier=RiskTier.HIGH,
        confidence_status=ConfidenceStatus.HIGH,
        current_usable_stock=50,
        predicted_stockout_date=as_of + datetime.timedelta(days=5),
        baseline_need_units=200,
        rejection_reason=None,
        explanation="h",
    )
    assert receiver_ranking_key(r_crit) < receiver_ranking_key(r_high)

    k_single = donor_candidate_ranking_key(
        can_single_donor_fulfill=True,
        shortage_reduction_units=100,
        wastage_avoided_units=20.0,
        donor_remaining_surplus=150,
        transit_days=2,
        single_donor_total_feasible=100,
        from_facility_id="D2",
        batch_id="B2",
        link_id="L2",
    )
    k_split = donor_candidate_ranking_key(
        can_single_donor_fulfill=False,
        shortage_reduction_units=80,
        wastage_avoided_units=50.0,
        donor_remaining_surplus=200,
        transit_days=1,
        single_donor_total_feasible=80,
        from_facility_id="D1",
        batch_id="B1",
        link_id="L1",
    )
    assert k_single < k_split
