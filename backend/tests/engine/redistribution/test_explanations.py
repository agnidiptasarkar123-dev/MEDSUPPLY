import datetime

from app.engine.expiry import ExpiryRiskTier, RecommendationType
from app.engine.forecasting import ConfidenceStatus, RiskTier
from app.engine.redistribution import (
    CandidateFeasibilityResult,
    ConstraintStatus,
    DonorBatchCandidate,
    DonorCandidate,
    ProposalStatus,
    ReceiverCandidate,
    RejectedCandidate,
    RejectionReason,
    SafetyStockResult,
    SafetyStockStatus,
    build_deterministic_proposal_id,
    build_proposal_reason_trace,
)


def test_proposal_id_and_reason_trace_generation():
    as_of = datetime.date(2026, 12, 6)
    pid = build_deterministic_proposal_id(
        as_of_date=as_of,
        medicine_id="MEDX",
        from_facility_id="FACB",
        to_facility_id="FACA",
        sequence_index=1,
    )
    assert pid == "TRF-20261206-MEDX-FACB-FACA-001"

    donor = DonorCandidate(
        facility_id="FACB",
        medicine_id="MEDX",
        eligible=True,
        usable_stock=100,
        safety_stock_units=15,
        protection_horizon_demand=35.0,
        protected_reserve=35.0,
        safe_surplus_units=65,
        risk_tier=RiskTier.LOW,
        confidence_status=ConfidenceStatus.HIGH,
        eligible_batches=(),
        rejected_batch_reasons=(),
        rejection_reason=None,
        explanation="donor ok",
    )
    batch = DonorBatchCandidate(
        facility_id="FACB",
        medicine_id="MEDX",
        batch_id="B1",
        quantity=65,
        expiry_date=datetime.date(2026, 12, 25),
        days_until_expiry=19,
        projected_wastage=25.0,
        expiry_risk=ExpiryRiskTier.MEDIUM,
        recommendation_type=RecommendationType.REVIEW_TRANSFER_OUT,
        is_transfer_out_priority=True,
    )
    receiver = ReceiverCandidate(
        facility_id="FACA",
        medicine_id="MEDX",
        eligible=True,
        current_risk_tier=RiskTier.CRITICAL,
        confidence_status=ConfidenceStatus.HIGH,
        current_usable_stock=10,
        predicted_stockout_date=datetime.date(2026, 12, 9),
        baseline_need_units=60,
        rejection_reason=None,
        explanation="receiver critical",
    )
    feas = CandidateFeasibilityResult(
        from_facility_id="FACB",
        to_facility_id="FACA",
        medicine_id="MEDX",
        batch_id="B1",
        link_id="L1",
        transit_days=2,
        arrival_date=datetime.date(2026, 12, 8),
        feasible=True,
        max_feasible_quantity=60,
        receiver_absorption_capacity=60,
        remaining_shelf_life_on_arrival=17,
        donor_projected_stock_before_transfer=100,
        donor_protected_reserve=35.0,
        donor_surplus_before_allocation=65,
        receiver_projected_stock_at_arrival=2.0,
        receiver_need_at_arrival=60,
        projected_wastage_avoided_cap=25.0,
        rejection_reason=None,
        explanation="feasible",
    )
    ss = SafetyStockResult(
        facility_id="FACB",
        medicine_id="MEDX",
        status=SafetyStockStatus.CALCULATED,
        safety_stock_units=15,
        daily_demand_std=2.4,
        observation_count=90,
        protection_horizon_days=14,
        z_score=1.645,
        explanation="safety ok",
    )
    rej = RejectedCandidate(
        from_facility_id="FACC",
        to_facility_id="FACA",
        medicine_id="MEDX",
        batch_id=None,
        link_id=None,
        rejection_reason=RejectionReason.NO_DIRECT_TRANSIT_LINK,
        detail="no link",
    )

    trace = build_proposal_reason_trace(
        proposal_id=pid,
        donor=donor,
        batch=batch,
        receiver=receiver,
        feasibility=feas,
        safety_stock=ss,
        quantity=60,
        donor_surplus_after=5,
        wastage_avoided=25.0,
        rejected_alternatives=(rej,),
    )
    assert trace.decision == ProposalStatus.PROPOSED
    assert trace.constraints.donor_safety == ConstraintStatus.PASS
    assert trace.calculations.projected_wastage_avoided == 25.0
    assert "NO_DIRECT_TRANSIT_LINK" in trace.rejected_alternatives_summary[0]
