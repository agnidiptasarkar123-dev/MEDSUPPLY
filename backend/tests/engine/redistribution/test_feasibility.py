import datetime

from app.engine.expiry import ExpiryBatch, ExpiryRiskTier, RecommendationType
from app.engine.forecasting import ConfidenceStatus, InventoryBatch, RiskTier
from app.engine.redistribution import (
    ConfirmedInboundShipment,
    DonorBatchCandidate,
    DonorCandidate,
    ReceiverCandidate,
    RedistributionConfig,
    RejectionReason,
    TransitLink,
    evaluate_candidate_feasibility,
    evaluate_receiver_absorption_capacity,
)

from tests.engine.redistribution.helpers import make_forecast, make_medicine


def test_evaluate_receiver_absorption_capacity_handles_expiry_and_post_arrival_confirmed():
    as_of = datetime.date(2026, 4, 1)
    fc = make_forecast(
        facility_id="R1",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=20,
        daily_demands=[10.0] * 31,
    )
    existing = (
        InventoryBatch(
            batch_id="R-EXIST", quantity=20, expiry_date=as_of + datetime.timedelta(days=20)
        ),
    )
    cfg = RedistributionConfig()

    assert (
        evaluate_receiver_absorption_capacity(
            receiver_forecast=fc,
            receiver_existing_batches=existing,
            receiver_confirmed_inbound=(),
            arrival_date=as_of + datetime.timedelta(days=1),
            candidate_batch_expiry=as_of + datetime.timedelta(days=15),
            candidate_quantity=0,
            config=cfg,
        )
        == 0
    )
    assert (
        evaluate_receiver_absorption_capacity(
            receiver_forecast=fc,
            receiver_existing_batches=existing,
            receiver_confirmed_inbound=(),
            arrival_date=as_of + datetime.timedelta(days=5),
            candidate_batch_expiry=as_of + datetime.timedelta(days=3),
            candidate_quantity=10,
            config=cfg,
        )
        == 0
    )

    # Arrival on day 1 (Apr 2), candidate expires Apr 16 (15 days: Apr 2..16 = 150 demand,
    # existing 10 left at arrival expires Apr 21 -> candidate consumed first up to 150)
    cap_within = evaluate_receiver_absorption_capacity(
        receiver_forecast=fc,
        receiver_existing_batches=existing,
        receiver_confirmed_inbound=(),
        arrival_date=as_of + datetime.timedelta(days=1),
        candidate_batch_expiry=as_of + datetime.timedelta(days=15),
        candidate_quantity=200,
        config=cfg,
    )
    assert cap_within == 150

    # With post-arrival confirmed inbound expiring sooner (Apr 10), capacity drops accordingly
    post_confirmed = (
        ConfirmedInboundShipment(
            shipment_id="C1",
            to_facility_id="R1",
            medicine_id="M1",
            quantity=50,
            arrival_date=as_of + datetime.timedelta(days=2),
            expiry_date=as_of + datetime.timedelta(days=10),
        ),
    )
    cap_with_confirmed = evaluate_receiver_absorption_capacity(
        receiver_forecast=fc,
        receiver_existing_batches=existing,
        receiver_confirmed_inbound=post_confirmed,
        arrival_date=as_of + datetime.timedelta(days=1),
        candidate_batch_expiry=as_of + datetime.timedelta(days=15),
        candidate_quantity=200,
        config=cfg,
    )
    assert cap_with_confirmed == 100

    # Zero-demand forecast beyond arrival -> 0 absorption -> rejected
    zero_fc = make_forecast(
        facility_id="R1",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=20,
        daily_demands=[0.0] * 31,
        risk_override=RiskTier.HIGH,
    )
    assert (
        evaluate_receiver_absorption_capacity(
            receiver_forecast=zero_fc,
            receiver_existing_batches=existing,
            receiver_confirmed_inbound=(),
            arrival_date=as_of + datetime.timedelta(days=1),
            candidate_batch_expiry=as_of + datetime.timedelta(days=60),
            candidate_quantity=20,
            config=cfg,
        )
        == 0
    )


def test_evaluate_candidate_feasibility_all_rejection_branches_and_cache():
    as_of = datetime.date(2026, 4, 1)
    med = make_medicine("M1", min_shelf_life=14)
    fc = make_forecast(
        facility_id="R1",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=20,
        daily_demands=[10.0] * 31,
    )
    r_cand = ReceiverCandidate(
        facility_id="R1",
        medicine_id="M1",
        eligible=True,
        current_risk_tier=RiskTier.CRITICAL,
        confidence_status=ConfidenceStatus.HIGH,
        current_usable_stock=20,
        predicted_stockout_date=fc.predicted_stockout_date,
        baseline_need_units=120,
        rejection_reason=None,
        explanation="ok",
    )
    donor = DonorCandidate(
        facility_id="D1",
        medicine_id="M1",
        eligible=True,
        usable_stock=300,
        safety_stock_units=20,
        protection_horizon_demand=140.0,
        protected_reserve=140.0,
        safe_surplus_units=160,
        risk_tier=RiskTier.LOW,
        confidence_status=ConfidenceStatus.HIGH,
        eligible_batches=(),
        rejected_batch_reasons=(),
        rejection_reason=None,
        explanation="ok",
    )
    link = TransitLink(
        link_id="L1", from_facility_id="D1", to_facility_id="R1", transit_days=1, max_units=100
    )
    cfg = RedistributionConfig()

    def _batch(exp_days: int, qty: int = 100) -> DonorBatchCandidate:
        return DonorBatchCandidate(
            facility_id="D1",
            medicine_id="M1",
            batch_id="B1",
            quantity=qty,
            expiry_date=as_of + datetime.timedelta(days=exp_days),
            days_until_expiry=exp_days,
            projected_wastage=0.0,
            expiry_risk=ExpiryRiskTier.LOW,
            recommendation_type=RecommendationType.NO_ACTION,
            is_transfer_out_priority=False,
        )

    r_batches = (
        ExpiryBatch(
            batch_id="RB1",
            facility_id="R1",
            medicine_id="M1",
            quantity=20,
            expiry_date=as_of + datetime.timedelta(days=30),
        ),
    )

    # Expired before arrival
    res_exp = evaluate_candidate_feasibility(
        donor=donor,
        batch=_batch(0),
        receiver=r_cand,
        link=link,
        medicine=med,
        receiver_forecast=fc,
        receiver_existing_batches=r_batches,
        receiver_confirmed_inbound=(),
        donor_remaining_surplus=160,
        batch_remaining_quantity=100,
        link_remaining_capacity=100,
        receiver_already_allocated_units=0,
        config=cfg,
    )
    assert res_exp.rejection_reason == RejectionReason.BATCH_EXPIRED

    # Insufficient shelf life on arrival (exp day 10 - arrival day 1 = 9 < 14)
    res_sl = evaluate_candidate_feasibility(
        donor=donor,
        batch=_batch(10),
        receiver=r_cand,
        link=link,
        medicine=med,
        receiver_forecast=fc,
        receiver_existing_batches=r_batches,
        receiver_confirmed_inbound=(),
        donor_remaining_surplus=160,
        batch_remaining_quantity=100,
        link_remaining_capacity=100,
        receiver_already_allocated_units=0,
        config=cfg,
    )
    assert res_sl.rejection_reason == RejectionReason.INSUFFICIENT_SHELF_LIFE

    # Exhausted link / surplus / batch
    for kwargs, expected_reason in [
        ({"link_remaining_capacity": 0}, RejectionReason.INSUFFICIENT_LINK_CAPACITY),
        ({"donor_remaining_surplus": 0}, RejectionReason.INSUFFICIENT_DONOR_SURPLUS),
        ({"batch_remaining_quantity": 0}, RejectionReason.DUPLICATE_ALLOCATION),
    ]:
        res = evaluate_candidate_feasibility(
            donor=donor,
            batch=_batch(30),
            receiver=r_cand,
            link=link,
            medicine=med,
            receiver_forecast=fc,
            receiver_existing_batches=r_batches,
            receiver_confirmed_inbound=(),
            donor_remaining_surplus=int(kwargs.get("donor_remaining_surplus", 160)),
            batch_remaining_quantity=int(kwargs.get("batch_remaining_quantity", 100)),
            link_remaining_capacity=int(kwargs.get("link_remaining_capacity", 100)),
            receiver_already_allocated_units=0,
            config=cfg,
        )
        assert res.rejection_reason == expected_reason

    # Feasible + arrival cache hit
    cache = {}
    res_ok1 = evaluate_candidate_feasibility(
        donor=donor,
        batch=_batch(30),
        receiver=r_cand,
        link=link,
        medicine=med,
        receiver_forecast=fc,
        receiver_existing_batches=r_batches,
        receiver_confirmed_inbound=(),
        donor_remaining_surplus=160,
        batch_remaining_quantity=100,
        link_remaining_capacity=100,
        receiver_already_allocated_units=0,
        config=cfg,
        arrival_cache=cache,
    )
    res_ok2 = evaluate_candidate_feasibility(
        donor=donor,
        batch=_batch(45),
        receiver=r_cand,
        link=link,
        medicine=med,
        receiver_forecast=fc,
        receiver_existing_batches=r_batches,
        receiver_confirmed_inbound=(),
        donor_remaining_surplus=160,
        batch_remaining_quantity=100,
        link_remaining_capacity=100,
        receiver_already_allocated_units=0,
        config=cfg,
        arrival_cache=cache,
    )
    assert res_ok1.feasible and res_ok2.feasible
    assert res_ok1.max_feasible_quantity == 100

    # Receiver has 0 demand during candidate batch's remaining shelf life (days 1..5),
    # then 10/day later (days 6..15) -> positive need, 0 absorption!
    dip_demands = [10.0, 0.0, 0.0, 0.0, 0.0, 0.0] + [10.0] * 25
    dip_fc = make_forecast(
        facility_id="R1",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=20,
        daily_demands=dip_demands,
        risk_override=RiskTier.CRITICAL,
    ).model_copy(update={"predicted_stockout_date": as_of + datetime.timedelta(days=6)})
    res_no_abs = evaluate_candidate_feasibility(
        donor=donor,
        batch=_batch(5),
        receiver=r_cand.model_copy(
            update={"predicted_stockout_date": as_of + datetime.timedelta(days=6)}
        ),
        link=link,
        medicine=make_medicine("M1", min_shelf_life=2),
        receiver_forecast=dip_fc,
        receiver_existing_batches=(
            InventoryBatch(
                batch_id="R0",
                quantity=10,
                expiry_date=as_of + datetime.timedelta(days=30),
            ),
        ),
        receiver_confirmed_inbound=(),
        donor_remaining_surplus=160,
        batch_remaining_quantity=100,
        link_remaining_capacity=100,
        receiver_already_allocated_units=0,
        config=cfg,
    )
    assert res_no_abs.rejection_reason == RejectionReason.RECEIVER_CANNOT_ABSORB_QUANTITY
