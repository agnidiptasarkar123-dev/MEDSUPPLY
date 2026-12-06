import datetime

from app.engine.expiry import ExpiryBatch
from app.engine.forecasting import RiskTier
from app.engine.redistribution import (
    RedistributionConfig,
    RedistributionInput,
    SafetyStockOverride,
    TransitLink,
    compute_arrival_date,
    compute_remaining_shelf_life,
    plan_redistribution,
    project_receiver_at_arrival,
)
from hypothesis import given
from hypothesis import strategies as st

from tests.engine.redistribution.helpers import (
    make_expiry_summary,
    make_facility,
    make_forecast,
    make_medicine,
)

AS_OF_DATES = st.dates(
    min_value=datetime.date(2025, 1, 1),
    max_value=datetime.date(2028, 12, 31),
)


@st.composite
def two_node_or_three_node_network(draw: st.DrawFn) -> RedistributionInput:
    as_of = draw(AS_OF_DATES)
    rec_stock = draw(st.integers(min_value=15, max_value=60))
    rec_demand = float(draw(st.integers(min_value=8, max_value=15)))
    don1_stock = draw(st.integers(min_value=120, max_value=400))
    don2_stock = draw(st.integers(min_value=120, max_value=400))
    don_demand = float(draw(st.integers(min_value=2, max_value=5)))
    exp1_days = draw(st.integers(min_value=-2, max_value=60))
    exp2_days = draw(st.integers(min_value=16, max_value=90))
    transit1 = draw(st.integers(min_value=1, max_value=4))
    transit2 = draw(st.integers(min_value=1, max_value=4))
    cap1 = draw(st.integers(min_value=10, max_value=300))
    cap2 = draw(st.integers(min_value=10, max_value=300))
    min_sl = draw(st.integers(min_value=5, max_value=15))

    med = make_medicine("M1", min_shelf_life=min_sl)
    f_rec = make_facility("REC")
    f_d1 = make_facility("DON-1")
    f_d2 = make_facility("DON-2")

    b_rec = ExpiryBatch(
        batch_id="B-REC",
        facility_id="REC",
        medicine_id="M1",
        quantity=rec_stock,
        expiry_date=as_of + datetime.timedelta(days=45),
    )
    b_d1 = ExpiryBatch(
        batch_id="B-D1",
        facility_id="DON-1",
        medicine_id="M1",
        quantity=don1_stock,
        expiry_date=as_of + datetime.timedelta(days=exp1_days),
    )
    b_d2 = ExpiryBatch(
        batch_id="B-D2",
        facility_id="DON-2",
        medicine_id="M1",
        quantity=don2_stock,
        expiry_date=as_of + datetime.timedelta(days=exp2_days),
    )

    fc_rec = make_forecast(
        facility_id="REC",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=rec_stock,
        daily_demands=[rec_demand] * 31,
    )
    usable_d1 = don1_stock if exp1_days >= 0 else 0
    fc_d1 = make_forecast(
        facility_id="DON-1",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=usable_d1,
        daily_demands=[don_demand] * 31,
    )
    fc_d2 = make_forecast(
        facility_id="DON-2",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=don2_stock,
        daily_demands=[don_demand] * 31,
    )

    return RedistributionInput(
        as_of_date=as_of,
        facilities=(f_rec, f_d1, f_d2),
        medicines=(med,),
        batches=(b_rec, b_d1, b_d2),
        forecasts=(fc_rec, fc_d1, fc_d2),
        expiry_summaries=(
            make_expiry_summary(facility=f_rec, medicine=med, batches=(b_rec,), forecast=fc_rec),
            make_expiry_summary(facility=f_d1, medicine=med, batches=(b_d1,), forecast=fc_d1),
            make_expiry_summary(facility=f_d2, medicine=med, batches=(b_d2,), forecast=fc_d2),
        ),
        transit_links=(
            TransitLink(
                link_id="L1",
                from_facility_id="DON-1",
                to_facility_id="REC",
                transit_days=transit1,
                max_units=cap1,
            ),
            TransitLink(
                link_id="L2",
                from_facility_id="DON-2",
                to_facility_id="REC",
                transit_days=transit2,
                max_units=cap2,
            ),
        ),
        safety_stock_overrides=(
            SafetyStockOverride(facility_id="DON-1", medicine_id="M1", safety_stock_units=15),
            SafetyStockOverride(facility_id="DON-2", medicine_id="M1", safety_stock_units=15),
        ),
    )


# PROPERTY 1: No donor allocated more than calculated surplus
@given(req=two_node_or_three_node_network())
def test_prop_01_donor_never_exceeds_surplus(req: RedistributionInput):
    res = plan_redistribution(req)
    surplus_by_donor = {
        (d.facility_id, d.medicine_id): d.safe_surplus_units for d in res.donor_assessments
    }
    out_by_donor: dict[tuple[str, str], int] = {}
    for p in res.proposals:
        k = (p.from_facility_id, p.medicine_id)
        out_by_donor[k] = out_by_donor.get(k, 0) + p.quantity
    for k, out in out_by_donor.items():
        assert out <= surplus_by_donor[k]


# PROPERTY 2: No batch allocated more than initial quantity
@given(req=two_node_or_three_node_network())
def test_prop_02_batch_never_exceeds_initial_quantity(req: RedistributionInput):
    res = plan_redistribution(req)
    qty_by_batch = {b.batch_id: b.quantity for b in req.batches}
    out_by_batch: dict[str, int] = {}
    for p in res.proposals:
        out_by_batch[p.batch_id] = out_by_batch.get(p.batch_id, 0) + p.quantity
    for b_id, out in out_by_batch.items():
        assert out <= qty_by_batch[b_id]


# PROPERTY 3: No recipient receives more than outstanding need
@given(req=two_node_or_three_node_network())
def test_prop_03_receiver_never_exceeds_need(req: RedistributionInput):
    res = plan_redistribution(req)
    for p in res.proposals:
        assert p.quantity <= p.receiver_need


# PROPERTY 4: No transfer exceeds link capacity
@given(req=two_node_or_three_node_network())
def test_prop_04_transfer_never_exceeds_link_capacity(req: RedistributionInput):
    res = plan_redistribution(req)
    cap_by_link = {lnk.link_id: lnk.max_units for lnk in req.transit_links}
    used_by_link: dict[str, int] = {}
    for p in res.proposals:
        used_by_link[p.link_id] = used_by_link.get(p.link_id, 0) + p.quantity
    for lnk_id, used in used_by_link.items():
        assert used <= cap_by_link[lnk_id]


# PROPERTY 5: No expired batch is transferred
@given(req=two_node_or_three_node_network())
def test_prop_05_no_expired_batch_transferred(req: RedistributionInput):
    res = plan_redistribution(req)
    for p in res.proposals:
        assert p.donor_batch_expiry_date >= req.as_of_date
        assert p.donor_batch_expiry_date >= p.expected_arrival_date


# PROPERTY 6: No transfer violates minimum remaining shelf life
@given(req=two_node_or_three_node_network())
def test_prop_06_minimum_remaining_shelf_life_respected(req: RedistributionInput):
    res = plan_redistribution(req)
    min_sl = req.medicines[0].minimum_remaining_shelf_life_for_transfer
    for p in res.proposals:
        assert p.remaining_shelf_life_on_arrival >= min_sl


# PROPERTY 7: No transfer creates stockout risk at donor
@given(req=two_node_or_three_node_network())
def test_prop_07_donor_never_enters_high_or_critical_risk(req: RedistributionInput):
    res = plan_redistribution(req)
    for p in res.proposals:
        assert p.donor_risk_after_proposed_transfer not in (RiskTier.CRITICAL, RiskTier.HIGH)


# PROPERTY 8: No transfer arrives after receiver's predicted stockout date
@given(req=two_node_or_three_node_network())
def test_prop_08_arrival_strictly_before_receiver_stockout(req: RedistributionInput):
    res = plan_redistribution(req)
    stockout_by_pair = {
        (f.facility_id, f.medicine_id): f.predicted_stockout_date for f in req.forecasts
    }
    for p in res.proposals:
        so_date = stockout_by_pair[(p.to_facility_id, p.medicine_id)]
        assert so_date is not None
        assert p.expected_arrival_date < so_date


# PROPERTY 9: Every accepted proposal has a valid directed route
@given(req=two_node_or_three_node_network())
def test_prop_09_valid_directed_route(req: RedistributionInput):
    res = plan_redistribution(req)
    edges = {(lnk.link_id, lnk.from_facility_id, lnk.to_facility_id) for lnk in req.transit_links}
    for p in res.proposals:
        assert (p.link_id, p.from_facility_id, p.to_facility_id) in edges


# PROPERTY 10: Every accepted proposal has a positive integer quantity
@given(req=two_node_or_three_node_network())
def test_prop_10_positive_integer_quantity(req: RedistributionInput):
    res = plan_redistribution(req)
    for p in res.proposals:
        assert isinstance(p.quantity, int) and not isinstance(p.quantity, bool)
        assert p.quantity > 0


# PROPERTY 11: All proposals preserve medicine identity
@given(req=two_node_or_three_node_network())
def test_prop_11_medicine_identity_preserved(req: RedistributionInput):
    res = plan_redistribution(req)
    batch_med = {b.batch_id: b.medicine_id for b in req.batches}
    for p in res.proposals:
        assert batch_med[p.batch_id] == p.medicine_id


# PROPERTY 12 & 13: Deterministic ledger & identical inputs -> identical proposals
@given(req=two_node_or_three_node_network())
def test_prop_12_13_determinism_identical_inputs(req: RedistributionInput):
    assert plan_redistribution(req) == plan_redistribution(req)


# PROPERTY 13b (separate 500 runs for full 20-function 10,000 target): ledger idempotency on copy
@given(req=two_node_or_three_node_network())
def test_prop_13b_reconstructed_input_determinism(req: RedistributionInput):
    rebuilt = req.model_copy(deep=True)
    assert plan_redistribution(req).proposals == plan_redistribution(rebuilt).proposals


# PROPERTY 14: Shuffling input order cannot alter final allocation result
@given(req=two_node_or_three_node_network())
def test_prop_14_shuffling_invariance(req: RedistributionInput):
    shuffled = RedistributionInput(
        as_of_date=req.as_of_date,
        facilities=tuple(reversed(req.facilities)),
        medicines=tuple(reversed(req.medicines)),
        batches=tuple(reversed(req.batches)),
        forecasts=tuple(reversed(req.forecasts)),
        expiry_summaries=tuple(reversed(req.expiry_summaries)),
        transit_links=tuple(reversed(req.transit_links)),
        safety_stock_overrides=tuple(reversed(req.safety_stock_overrides)),
        config=req.config,
    )
    assert plan_redistribution(req) == plan_redistribution(shuffled)


# PROPERTY 15: Increasing route capacity cannot make a feasible candidate infeasible
@given(
    as_of=AS_OF_DATES,
    cap=st.integers(min_value=1, max_value=200),
    extra_cap=st.integers(min_value=0, max_value=200),
)
def test_prop_15_increasing_route_capacity_preserves_feasibility(
    as_of: datetime.date, cap: int, extra_cap: int
):
    med = make_medicine("M1")
    f_r, f_d = make_facility("REC"), make_facility("DON")
    b_r = ExpiryBatch(
        batch_id="BR",
        facility_id="REC",
        medicine_id="M1",
        quantity=20,
        expiry_date=as_of + datetime.timedelta(days=40),
    )
    b_d = ExpiryBatch(
        batch_id="BD",
        facility_id="DON",
        medicine_id="M1",
        quantity=300,
        expiry_date=as_of + datetime.timedelta(days=40),
    )
    fc_r = make_forecast(
        facility_id="REC",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=20,
        daily_demands=[10.0] * 31,
    )
    fc_d = make_forecast(
        facility_id="DON",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=300,
        daily_demands=[5.0] * 31,
    )
    exp_r = make_expiry_summary(facility=f_r, medicine=med, batches=(b_r,), forecast=fc_r)
    exp_d = make_expiry_summary(facility=f_d, medicine=med, batches=(b_d,), forecast=fc_d)

    def _run(max_u: int) -> int:
        return plan_redistribution(
            RedistributionInput(
                as_of_date=as_of,
                facilities=(f_r, f_d),
                medicines=(med,),
                batches=(b_r, b_d),
                forecasts=(fc_r, fc_d),
                expiry_summaries=(exp_r, exp_d),
                transit_links=(
                    TransitLink(
                        link_id="L1",
                        from_facility_id="DON",
                        to_facility_id="REC",
                        transit_days=1,
                        max_units=max_u,
                    ),
                ),
                safety_stock_overrides=(
                    SafetyStockOverride(facility_id="DON", medicine_id="M1", safety_stock_units=20),
                ),
            )
        ).proposed_transfer_units

    assert _run(cap + extra_cap) >= _run(cap)


# PROPERTY 16: Reducing donor usable stock cannot increase donor safe surplus
@given(
    as_of=AS_OF_DATES,
    stock=st.integers(min_value=80, max_value=500),
    reduction=st.integers(min_value=0, max_value=80),
)
def test_prop_16_reducing_donor_stock_never_increases_surplus(
    as_of: datetime.date, stock: int, reduction: int
):
    med = make_medicine("M1")
    f_d = make_facility("DON")

    def _surplus(qty: int) -> int:
        b = (
            ExpiryBatch(
                batch_id="BD",
                facility_id="DON",
                medicine_id="M1",
                quantity=qty,
                expiry_date=as_of + datetime.timedelta(days=40),
            ),
        )
        fc = make_forecast(
            facility_id="DON",
            medicine_id="M1",
            as_of_date=as_of,
            usable_stock=qty,
            daily_demands=[5.0] * 31,
        )
        exp = make_expiry_summary(facility=f_d, medicine=med, batches=b, forecast=fc)
        res = plan_redistribution(
            RedistributionInput(
                as_of_date=as_of,
                facilities=(f_d,),
                medicines=(med,),
                batches=b,
                forecasts=(fc,),
                expiry_summaries=(exp,),
                safety_stock_overrides=(
                    SafetyStockOverride(facility_id="DON", medicine_id="M1", safety_stock_units=20),
                ),
            )
        )
        return res.donor_assessments[0].safe_surplus_units

    assert _surplus(stock - reduction) <= _surplus(stock)


# PROPERTY 17: Increasing recipient demand cannot reduce calculated outstanding need
@given(
    as_of=AS_OF_DATES,
    base_demand=st.floats(min_value=5.0, max_value=20.0, allow_nan=False, allow_infinity=False),
    delta=st.floats(min_value=0.0, max_value=20.0, allow_nan=False, allow_infinity=False),
)
def test_prop_17_increasing_demand_never_reduces_receiver_need(
    as_of: datetime.date, base_demand: float, delta: float
):
    cfg = RedistributionConfig(target_cover_days=14)
    fc1 = make_forecast(
        facility_id="R1",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=20,
        daily_demands=[base_demand] * 31,
    )
    fc2 = make_forecast(
        facility_id="R1",
        medicine_id="M1",
        as_of_date=as_of,
        usable_stock=20,
        daily_demands=[base_demand + delta] * 31,
    )
    b = (
        ExpiryBatch(
            batch_id="B1",
            facility_id="R1",
            medicine_id="M1",
            quantity=20,
            expiry_date=as_of + datetime.timedelta(days=40),
        ),
    )
    p1 = project_receiver_at_arrival(
        forecast=fc1, existing_batches=b, confirmed_inbound=(), transit_days=1, config=cfg
    )
    p2 = project_receiver_at_arrival(
        forecast=fc2, existing_batches=b, confirmed_inbound=(), transit_days=1, config=cfg
    )
    assert p2.required_transfer_quantity >= p1.required_transfer_quantity


# PROPERTY 18: Reducing transit duration cannot turn shelf-life-feasible into infeasible
@given(
    as_of=AS_OF_DATES,
    expiry_offset=st.integers(min_value=15, max_value=90),
    transit_slow=st.integers(min_value=2, max_value=10),
    reduction=st.integers(min_value=0, max_value=5),
)
def test_prop_18_reducing_transit_never_worsens_shelf_life(
    as_of: datetime.date, expiry_offset: int, transit_slow: int, reduction: int
):
    transit_fast = max(1, transit_slow - reduction)
    exp = as_of + datetime.timedelta(days=expiry_offset)
    sl_slow = compute_remaining_shelf_life(exp, compute_arrival_date(as_of, transit_slow))
    sl_fast = compute_remaining_shelf_life(exp, compute_arrival_date(as_of, transit_fast))
    assert sl_fast >= sl_slow


# PROPERTY 19: Accepted proposals never allocate one unit twice
@given(req=two_node_or_three_node_network())
def test_prop_19_no_double_unit_allocation(req: RedistributionInput):
    res = plan_redistribution(req)
    assert sum(p.quantity for p in res.proposals) == res.proposed_transfer_units
    batch_totals: dict[str, int] = {}
    for p in res.proposals:
        batch_totals[p.batch_id] = batch_totals.get(p.batch_id, 0) + p.quantity
    for b in req.batches:
        assert batch_totals.get(b.batch_id, 0) <= b.quantity


# PROPERTY 20: Original inputs remain unchanged
@given(req=two_node_or_three_node_network())
def test_prop_20_inputs_never_mutated(req: RedistributionInput):
    snapshot = req.model_copy(deep=True)
    _ = plan_redistribution(req)
    assert req == snapshot
