import datetime

import pytest
from app.engine.expiry import ExpiryBatch, ExpiryRiskTier, RecommendationType
from app.engine.forecasting import ConfidenceStatus, RiskTier
from app.engine.redistribution import (
    DonorBatchCandidate,
    DonorCandidate,
    RedistributionConfig,
    RedistributionFacility,
    RedistributionInput,
    RedistributionInvariantError,
    RejectionReason,
    SafetyStockOverride,
    TransitLink,
    plan_redistribution,
    verify_redistribution_invariants,
)

from tests.engine.redistribution.helpers import (
    make_expiry_summary,
    make_facility,
    make_forecast,
    make_medicine,
)


def _setup_network(
    *,
    donor_specs: list[tuple[str, int, int]],  # (fac_id, stock, link_cap)
    receiver_stock: int = 20,
    receiver_demand: float = 10.0,
    config: RedistributionConfig | None = None,
) -> RedistributionInput:
    as_of = datetime.date(2026, 4, 1)
    med = make_medicine("M1", min_shelf_life=14)
    facilities: list[RedistributionFacility] = [make_facility("REC-1")]
    batches: list[ExpiryBatch] = [
        ExpiryBatch(
            batch_id="RB-1",
            facility_id="REC-1",
            medicine_id="M1",
            quantity=receiver_stock,
            expiry_date=as_of + datetime.timedelta(days=40),
        )
    ]
    rec_fc = make_forecast(
        facility_id="REC-1",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=receiver_stock,
        daily_demands=[receiver_demand] * 31,
    )
    forecasts = [rec_fc]
    summaries = [
        make_expiry_summary(
            facility=facilities[0], medicine=med, batches=(batches[0],), forecast=rec_fc
        )
    ]
    links: list[TransitLink] = []
    overrides: list[SafetyStockOverride] = []

    for idx, (d_id, d_stock, cap) in enumerate(donor_specs):
        fac = make_facility(d_id)
        facilities.append(fac)
        b = ExpiryBatch(
            batch_id=f"DB-{idx}",
            facility_id=d_id,
            medicine_id="M1",
            quantity=d_stock,
            expiry_date=as_of + datetime.timedelta(days=40),
        )
        batches.append(b)
        fc = make_forecast(
            facility_id=d_id,
            medicine_id="M1",
            as_of_date=as_of,
            usable_stock=d_stock,
            daily_demands=[5.0] * 31,
        )
        forecasts.append(fc)
        summaries.append(make_expiry_summary(facility=fac, medicine=med, batches=(b,), forecast=fc))
        links.append(
            TransitLink(
                link_id=f"L-{idx}",
                from_facility_id=d_id,
                to_facility_id="REC-1",
                transit_days=1,
                max_units=cap,
            )
        )
        overrides.append(
            SafetyStockOverride(facility_id=d_id, medicine_id="M1", safety_stock_units=20)
        )

    return RedistributionInput(
        as_of_date=as_of,
        facilities=tuple(facilities),
        medicines=(med,),
        batches=tuple(batches),
        forecasts=tuple(forecasts),
        expiry_summaries=tuple(summaries),
        transit_links=tuple(links),
        safety_stock_overrides=tuple(overrides),
        config=config if config is not None else RedistributionConfig(),
    )


def test_single_donor_preference_and_multi_donor_splitting():
    # Single donor D-FULL (300 stock -> 230 surplus) preferred over splitting D-PART1 + D-PART2
    req_single = _setup_network(
        donor_specs=[("D-PART1", 150, 80), ("D-FULL", 300, 200), ("D-PART2", 150, 80)]
    )
    res_single = plan_redistribution(req_single)
    assert len(res_single.proposals) == 1
    assert res_single.proposals[0].from_facility_id == "D-FULL"
    assert res_single.proposals[0].quantity == 130

    # No single donor can fulfill 130 -> splits across D1 (80) and D2 (50)
    req_split = _setup_network(donor_specs=[("D1", 150, 80), ("D2", 150, 80)])
    res_split = plan_redistribution(req_split)
    assert len(res_split.proposals) == 2
    assert sum(p.quantity for p in res_split.proposals) == 130

    # Disabling multi-donor splitting stops after first donor
    req_no_split = _setup_network(
        donor_specs=[("D1", 150, 80), ("D2", 150, 80)],
        config=RedistributionConfig(allow_multi_donor_splitting=False),
    )
    res_no_split = plan_redistribution(req_no_split)
    assert len(res_no_split.proposals) == 1
    assert res_no_split.unresolved_shortage_units == 50

    # Splitting with an extra unlinked donor & max_proposals=1 limit
    req_split_extra = _setup_network(
        donor_specs=[("D1", 150, 80), ("D2", 150, 80), ("D-NOLINK", 200, 100)]
    )
    req_split_extra = req_split_extra.model_copy(
        update={
            "transit_links": tuple(
                lnk for lnk in req_split_extra.transit_links if lnk.from_facility_id != "D-NOLINK"
            )
        }
    )
    res_split_extra = plan_redistribution(req_split_extra)
    assert len(res_split_extra.proposals) == 2

    req_cap1 = req_split.model_copy(update={"config": RedistributionConfig(max_proposals=1)})
    res_cap1 = plan_redistribution(req_cap1)
    assert len(res_cap1.proposals) == 1


def test_verify_redistribution_invariants_catches_all_violations():
    req = _setup_network(donor_specs=[("D1", 300, 200)])
    summary = plan_redistribution(req)
    prop = summary.proposals[0]

    med = make_medicine("M1", min_shelf_life=14)
    donor = next(d for d in summary.donor_assessments if d.facility_id == "D1")
    batch = DonorBatchCandidate(
        facility_id="D1",
        medicine_id="M1",
        batch_id="DB-0",
        quantity=300,
        expiry_date=prop.donor_batch_expiry_date,
        days_until_expiry=40,
        projected_wastage=10.0,
        expiry_risk=ExpiryRiskTier.LOW,
        recommendation_type=RecommendationType.NO_ACTION,
        is_transfer_out_priority=False,
    )
    link = req.transit_links[0]
    base_kwargs = {
        "donors_by_key": {("D1", "M1"): donor},
        "batches_by_id": {"DB-0": batch},
        "links_by_id": {"L-0": link},
        "medicines_by_id": {"M1": med},
        "max_receiver_need_by_key": {("REC-1", "M1"): 130},
    }

    # Valid passes
    verify_redistribution_invariants(proposals=(prop,), **base_kwargs)

    # Bad quantity, self-transfer, shelf life, donor risk
    for bad_prop in [
        prop.model_copy(update={"quantity": 0}),
        prop.model_copy(update={"to_facility_id": "D1"}),
        prop.model_copy(update={"remaining_shelf_life_on_arrival": 5}),
        prop.model_copy(update={"donor_risk_after_proposed_transfer": RiskTier.HIGH}),
    ]:
        with pytest.raises(RedistributionInvariantError):
            verify_redistribution_invariants(proposals=(bad_prop,), **base_kwargs)

    # Donor surplus exceeded
    with pytest.raises(RedistributionInvariantError, match="over-allocated"):
        verify_redistribution_invariants(
            proposals=(prop.model_copy(update={"quantity": 500}),),
            **base_kwargs,
        )

    # Batch quantity exceeded
    with pytest.raises(RedistributionInvariantError, match="Batch DB-0 over-allocated"):
        verify_redistribution_invariants(
            proposals=(prop.model_copy(update={"quantity": 200}),),
            donors_by_key={
                ("D1", "M1"): DonorCandidate(
                    facility_id="D1",
                    medicine_id="M1",
                    eligible=True,
                    usable_stock=300,
                    safety_stock_units=20,
                    protection_horizon_demand=70.0,
                    protected_reserve=70.0,
                    safe_surplus_units=230,
                    risk_tier=RiskTier.LOW,
                    confidence_status=ConfidenceStatus.HIGH,
                    eligible_batches=(batch,),
                    rejected_batch_reasons=(),
                    rejection_reason=None,
                    explanation="ok",
                )
            },
            batches_by_id={"DB-0": batch.model_copy(update={"quantity": 100})},
            links_by_id={"L-0": link},
            medicines_by_id={"M1": med},
            max_receiver_need_by_key={("REC-1", "M1"): 300},
        )

    # Batch wastage avoided exceeded
    with pytest.raises(RedistributionInvariantError, match="wastage avoided"):
        verify_redistribution_invariants(
            proposals=(prop.model_copy(update={"projected_wastage_avoided": 50.0}),),
            **base_kwargs,
        )

    # Link capacity exceeded
    with pytest.raises(RedistributionInvariantError, match="TransitLink L-0 over-allocated"):
        verify_redistribution_invariants(
            proposals=(prop,),
            donors_by_key=base_kwargs["donors_by_key"],
            batches_by_id=base_kwargs["batches_by_id"],
            links_by_id={"L-0": link.model_copy(update={"max_units": 50})},
            medicines_by_id={"M1": med},
            max_receiver_need_by_key={("REC-1", "M1"): 130},
        )

    # Receiver over-supplied
    with pytest.raises(RedistributionInvariantError, match="over-supplied"):
        verify_redistribution_invariants(
            proposals=(prop,),
            donors_by_key=base_kwargs["donors_by_key"],
            batches_by_id=base_kwargs["batches_by_id"],
            links_by_id=base_kwargs["links_by_id"],
            medicines_by_id={"M1": med},
            max_receiver_need_by_key={("REC-1", "M1"): 10},
        )


def test_no_direct_transit_link_rejection_recorded():
    as_of = datetime.date(2026, 4, 1)
    med = make_medicine("M1")
    f1 = make_facility("REC")
    f2 = make_facility("DON")
    b1 = ExpiryBatch(
        batch_id="B1",
        facility_id="REC",
        medicine_id="M1",
        quantity=20,
        expiry_date=as_of + datetime.timedelta(days=30),
    )
    b2 = ExpiryBatch(
        batch_id="B2",
        facility_id="DON",
        medicine_id="M1",
        quantity=300,
        expiry_date=as_of + datetime.timedelta(days=30),
    )
    fc1 = make_forecast(
        facility_id="REC",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=20,
        daily_demands=[10.0] * 31,
    )
    fc2 = make_forecast(
        facility_id="DON",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=300,
        daily_demands=[5.0] * 31,
    )
    req = RedistributionInput(
        as_of_date=as_of,
        facilities=(f1, f2),
        medicines=(med,),
        batches=(b1, b2),
        forecasts=(fc1, fc2),
        expiry_summaries=(
            make_expiry_summary(facility=f1, medicine=med, batches=(b1,), forecast=fc1),
            make_expiry_summary(facility=f2, medicine=med, batches=(b2,), forecast=fc2),
        ),
        transit_links=(),
        safety_stock_overrides=(
            SafetyStockOverride(facility_id="DON", medicine_id="M1", safety_stock_units=20),
        ),
    )
    res = plan_redistribution(req)
    assert res.proposals_generated == 0
    assert res.rejection_reason_counts[RejectionReason.NO_DIRECT_TRANSIT_LINK] == 1
