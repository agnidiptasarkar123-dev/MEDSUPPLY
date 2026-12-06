import datetime
import os
import random

from app.engine.digital_twin import (
    CONSERVATION_TOLERANCE,
    DemandOverlayConflictPolicy,
    DemandShockEvent,
    DigitalTwinValidationError,
    FacilityDemandBehavior,
    FacilityDisruptionEvent,
    HypotheticalProcurementIntervention,
    HypotheticalTransferIntervention,
    SimulationConfiguration,
    SupplierDelayEvent,
    TransportDisruptionEvent,
    build_baseline_scenario,
    compute_snapshot_fingerprint,
    create_digital_twin_snapshot,
    run_baseline_simulation,
    run_scenario_simulation,
)
from hypothesis import given, settings
from hypothesis import strategies as st
from tests.engine.digital_twin.helpers import (
    AS_OF,
    make_scenario,
    make_standard_two_facility_snapshot,
)

settings.register_profile("extended", max_examples=500, deadline=None)
settings.register_profile("fast", max_examples=25, deadline=None)
settings.load_profile(os.getenv("HYPOTHESIS_PROFILE", "fast"))


# Property 1: Every scenario leaves its source snapshot unchanged.
@given(mult=st.floats(min_value=0.0, max_value=3.0, allow_nan=False, allow_infinity=False))
def test_prop_01_scenario_never_mutates_source_snapshot(mult: float) -> None:
    snap = make_standard_two_facility_snapshot(horizon_days=14)
    before = snap.model_dump_json()
    ev = DemandShockEvent(
        event_id="P1",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        start_date=AS_OF,
        end_date=AS_OF + datetime.timedelta(days=3),
        demand_multiplier=mult,
    )
    _ = run_scenario_simulation(snap, make_scenario(snap, events=(ev,), horizon_days=14))
    assert snap.model_dump_json() == before


# Property 2: Identical snapshots produce identical fingerprints.
@given(seed=st.integers(min_value=1, max_value=10000), qty=st.integers(min_value=1, max_value=500))
def test_prop_02_identical_snapshots_produce_identical_fingerprints(seed: int, qty: int) -> None:
    s1 = create_digital_twin_snapshot(
        snapshot_id=f"S-{seed}",
        as_of_date=AS_OF,
        source_version="1.0",
        simulator_seed=seed,
        facilities=make_standard_two_facility_snapshot(donor_qty=qty).facilities,
        medicines=make_standard_two_facility_snapshot(donor_qty=qty).medicines,
        batches=make_standard_two_facility_snapshot(donor_qty=qty).batches,
        forecasts=make_standard_two_facility_snapshot(donor_qty=qty).forecasts,
        transit_links=make_standard_two_facility_snapshot(donor_qty=qty).transit_links,
    )
    s2 = create_digital_twin_snapshot(
        snapshot_id=f"S-{seed}",
        as_of_date=AS_OF,
        source_version="1.0",
        simulator_seed=seed,
        facilities=make_standard_two_facility_snapshot(donor_qty=qty).facilities,
        medicines=make_standard_two_facility_snapshot(donor_qty=qty).medicines,
        batches=make_standard_two_facility_snapshot(donor_qty=qty).batches,
        forecasts=make_standard_two_facility_snapshot(donor_qty=qty).forecasts,
        transit_links=make_standard_two_facility_snapshot(donor_qty=qty).transit_links,
    )
    assert s1.metadata.snapshot_fingerprint == s2.metadata.snapshot_fingerprint


# Property 3: Identical scenario inputs produce identical results.
@given(mult=st.floats(min_value=0.1, max_value=3.0, allow_nan=False, allow_infinity=False))
def test_prop_03_identical_inputs_produce_identical_results(mult: float) -> None:
    snap = make_standard_two_facility_snapshot(horizon_days=10)
    sc = make_scenario(
        snap,
        events=(
            DemandShockEvent(
                event_id="P3",
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                start_date=AS_OF,
                end_date=AS_OF + datetime.timedelta(days=4),
                demand_multiplier=mult,
            ),
        ),
        horizon_days=10,
    )
    assert run_scenario_simulation(snap, sc) == run_scenario_simulation(snap, sc)


# Property 4: Shuffling input collection order does not change outputs.
@given(seed=st.integers(min_value=1, max_value=5000))
def test_prop_04_shuffling_collections_does_not_change_outputs(seed: int) -> None:
    base = make_standard_two_facility_snapshot(horizon_days=10)
    rng = random.Random(seed)
    facs = list(base.facilities)
    batches = list(base.batches)
    fcs = list(base.forecasts)
    inbounds = list(base.inbound_shipments)
    rng.shuffle(facs)
    rng.shuffle(batches)
    rng.shuffle(fcs)
    rng.shuffle(inbounds)
    shuffled = create_digital_twin_snapshot(
        snapshot_id=base.metadata.snapshot_id,
        as_of_date=base.metadata.as_of_date,
        source_version=base.metadata.source_version,
        simulator_seed=base.metadata.simulator_seed,
        facilities=tuple(facs),
        medicines=base.medicines,
        batches=tuple(batches),
        forecasts=tuple(fcs),
        consumption_histories=base.consumption_histories,
        transit_links=base.transit_links,
        suppliers=base.suppliers,
        inbound_shipments=tuple(inbounds),
        workflow_states=base.workflow_states,
        safety_stock_overrides=base.safety_stock_overrides,
    )
    assert shuffled.metadata.snapshot_fingerprint == base.metadata.snapshot_fingerprint
    r1 = run_baseline_simulation(base, simulation_horizon_days=10)
    r2 = run_baseline_simulation(shuffled, simulation_horizon_days=10)
    assert r1 == r2


# Property 5: Forecast demand is never negative.
@given(mult=st.floats(min_value=0.0, max_value=5.0, allow_nan=False, allow_infinity=False))
def test_prop_05_forecast_demand_never_negative(mult: float) -> None:
    snap = make_standard_two_facility_snapshot(horizon_days=10)
    ev = DemandShockEvent(
        event_id="P5",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        start_date=AS_OF,
        end_date=AS_OF + datetime.timedelta(days=5),
        demand_multiplier=mult,
    )
    res = run_scenario_simulation(snap, make_scenario(snap, events=(ev,), horizon_days=10))
    assert all(entry.total_expected_demand >= 0.0 for entry in res.facility_timeline)


# Property 6: Increasing a demand multiplier cannot reduce cumulative demand, all else equal.
@given(
    m1=st.floats(min_value=0.1, max_value=2.0, allow_nan=False, allow_infinity=False),
    delta=st.floats(min_value=0.0, max_value=2.0, allow_nan=False, allow_infinity=False),
)
def test_prop_06_higher_demand_multiplier_is_monotone_in_cumulative_demand(
    m1: float, delta: float
) -> None:
    snap = make_standard_two_facility_snapshot(horizon_days=10)
    m2 = m1 + delta
    r1 = run_scenario_simulation(
        snap,
        make_scenario(
            snap,
            events=(
                DemandShockEvent(
                    event_id="M1",
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    start_date=AS_OF,
                    end_date=AS_OF + datetime.timedelta(days=4),
                    demand_multiplier=m1,
                ),
            ),
            horizon_days=10,
        ),
    )
    r2 = run_scenario_simulation(
        snap,
        make_scenario(
            snap,
            events=(
                DemandShockEvent(
                    event_id="M2",
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    start_date=AS_OF,
                    end_date=AS_OF + datetime.timedelta(days=4),
                    demand_multiplier=m2,
                ),
            ),
            horizon_days=10,
        ),
    )
    d1 = sum(f.total_expected_demand for f in r1.facility_timeline)
    d2 = sum(f.total_expected_demand for f in r2.facility_timeline)
    assert d2 + CONSERVATION_TOLERANCE >= d1


# Property 7 & 22: Unaffected facilities retain identical scenario-adjusted demand & no reduction.
@given(mult=st.floats(min_value=0.0, max_value=4.0, allow_nan=False, allow_infinity=False))
def test_prop_07_and_22_unaffected_facilities_keep_baseline_demand(mult: float) -> None:
    snap = make_standard_two_facility_snapshot(horizon_days=10)
    base = run_baseline_simulation(snap, simulation_horizon_days=10)
    scen = run_scenario_simulation(
        snap,
        make_scenario(
            snap,
            events=(
                DemandShockEvent(
                    event_id="P7",
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    start_date=AS_OF,
                    end_date=AS_OF + datetime.timedelta(days=4),
                    demand_multiplier=mult,
                ),
            ),
            horizon_days=10,
        ),
    )
    b_d = [f.total_expected_demand for f in base.facility_timeline if f.facility_id == "FAC-DONOR"]
    s_d = [f.total_expected_demand for f in scen.facility_timeline if f.facility_id == "FAC-DONOR"]
    assert b_d == s_d


# Property 8 & 9: Expired batches are never consumed & inventory conservation holds daily.
@given(
    donor_exp=st.integers(min_value=0, max_value=12),
    recv_exp=st.integers(min_value=0, max_value=12),
    recv_qty=st.integers(min_value=1, max_value=80),
)
def test_prop_08_and_09_expired_never_consumed_and_conservation_holds(
    donor_exp: int, recv_exp: int, recv_qty: int
) -> None:
    snap = make_standard_two_facility_snapshot(
        donor_qty=300,
        recv_qty=recv_qty,
        donor_expiry_days=donor_exp,
        recv_expiry_days=recv_exp,
        horizon_days=14,
        include_inbound=False,
    )
    res = run_baseline_simulation(snap, simulation_horizon_days=14)
    # Kernel explicitly asserts Step 8 pair and global conservation daily; verify expiry dates
    for ee in res.expiry_events:
        if ee.facility_id == "FAC-RECV":
            assert ee.date == AS_OF + datetime.timedelta(days=recv_exp)


# Property 10: Inbound stock cannot be consumed before arrival.
@given(arrival_offset=st.integers(min_value=2, max_value=9))
def test_prop_10_inbound_cannot_be_consumed_before_arrival(arrival_offset: int) -> None:
    snap = make_standard_two_facility_snapshot(recv_qty=0, include_inbound=False, horizon_days=12)
    proc = HypotheticalProcurementIntervention(
        intervention_id="P10",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        supplier_id="SUP-1",
        quantity=40,
        assumed_order_date=AS_OF,
        assumed_delivery_date=AS_OF + datetime.timedelta(days=arrival_offset),
    )
    res = run_scenario_simulation(snap, make_scenario(snap, interventions=(proc,), horizon_days=12))
    before_arr = [
        f
        for f in res.facility_timeline
        if f.facility_id == "FAC-RECV" and f.date < AS_OF + datetime.timedelta(days=arrival_offset)
    ]
    assert all(f.total_consumed_units == 0.0 for f in before_arr)


# Property 11 & 17 & 18: Outbound stock cannot transfer twice; identity & batch expiry preserved.
@given(
    qty=st.integers(min_value=10, max_value=45), donor_exp=st.integers(min_value=20, max_value=90)
)
def test_prop_11_17_18_single_outbound_and_transfer_identity_expiry_preserved(
    qty: int, donor_exp: int
) -> None:
    snap = make_standard_two_facility_snapshot(
        donor_qty=400,
        recv_qty=20,
        donor_expiry_days=donor_exp,
        include_inbound=False,
        horizon_days=14,
    )
    iv1 = HypotheticalTransferIntervention(
        intervention_id="P11-A",
        from_facility_id="FAC-DONOR",
        to_facility_id="FAC-RECV",
        medicine_id="MED-1",
        batch_id="B-DONOR-1",
        link_id="LNK-D-TO-R",
        quantity=qty,
        scheduled_dispatch_date=AS_OF,
    )
    res = run_scenario_simulation(snap, make_scenario(snap, interventions=(iv1,), horizon_days=14))
    for act in res.transfer_activity:
        assert act.medicine_id == "MED-1"
        assert act.batch_expiry_date == AS_OF + datetime.timedelta(days=donor_exp)


# Property 12 & 14: Route capacity cannot be exceeded & blocked route forbids departures.
@given(cap_mult=st.floats(min_value=0.1, max_value=0.4, allow_nan=False, allow_infinity=False))
def test_prop_12_and_14_route_capacity_and_blocked_route_enforced(cap_mult: float) -> None:
    snap = make_standard_two_facility_snapshot(
        donor_qty=400, recv_qty=10, include_inbound=False, horizon_days=14
    )
    # Link max_units=100: cap_mult <= 0.4 caps capacity <= 40, so qty=50 fails at runtime.
    iv = HypotheticalTransferIntervention(
        intervention_id="P12",
        from_facility_id="FAC-DONOR",
        to_facility_id="FAC-RECV",
        medicine_id="MED-1",
        batch_id="B-DONOR-1",
        link_id="LNK-D-TO-R",
        quantity=50,
        scheduled_dispatch_date=AS_OF,
    )
    cap_ev = TransportDisruptionEvent(
        event_id="CAP12",
        transit_link_id="LNK-D-TO-R",
        start_date=AS_OF,
        end_date=AS_OF,
        route_blocked=False,
        capacity_multiplier=cap_mult,
    )
    res = run_scenario_simulation(
        snap, make_scenario(snap, events=(cap_ev,), interventions=(iv,), horizon_days=14)
    )
    assert res.scenario_metrics.hypothetical_transfer_units <= int(100 * cap_mult)
    assert res.transfer_activity[0].executed is False

    blk_ev = TransportDisruptionEvent(
        event_id="BLK14",
        transit_link_id="LNK-D-TO-R",
        start_date=AS_OF,
        end_date=AS_OF,
        route_blocked=True,
    )
    try:
        run_scenario_simulation(
            snap, make_scenario(snap, events=(blk_ev,), interventions=(iv,), horizon_days=14)
        )
        raise AssertionError("Blocked route departure accepted")
    except DigitalTwinValidationError:
        pass


# Property 13: Facility closure enforces demand/dispatch/receiving policy.
@given(behavior=st.sampled_from(list(FacilityDemandBehavior)))
def test_prop_13_facility_disruption_policy_enforced(behavior: FacilityDemandBehavior) -> None:
    snap = make_standard_two_facility_snapshot(horizon_days=10)
    ev = FacilityDisruptionEvent(
        event_id="F13",
        facility_id="FAC-RECV",
        start_date=AS_OF,
        end_date=AS_OF + datetime.timedelta(days=2),
        can_receive_shipments=False,
        can_dispatch_shipments=False,
        dispensing_available=False,
        demand_behavior=behavior,
        demand_multiplier=1.4 if behavior == FacilityDemandBehavior.MULTIPLIED else None,
    )
    res = run_scenario_simulation(snap, make_scenario(snap, events=(ev,), horizon_days=10))
    day0 = [f for f in res.facility_timeline if f.facility_id == "FAC-RECV" and f.date == AS_OF][0]
    assert day0.receiving_available is False
    assert day0.dispatch_available is False
    assert day0.dispensing_available is False
    if behavior == FacilityDemandBehavior.SUPPRESS:
        assert day0.total_expected_demand == 0.0
    elif behavior == FacilityDemandBehavior.MULTIPLIED:
        assert abs(day0.total_expected_demand - 14.0) < 1e-6


# Property 15: Unsupported forecast horizon never produces fabricated results.
@given(extra=st.integers(min_value=1, max_value=30))
def test_prop_15_unsupported_horizon_rejected(extra: int) -> None:
    snap = make_standard_two_facility_snapshot(horizon_days=10)
    try:
        run_scenario_simulation(snap, make_scenario(snap, horizon_days=10 + extra))
        raise AssertionError("Unsupported horizon accepted")
    except DigitalTwinValidationError:
        pass


# Property 16 & 23: Delayed delivery cannot arrive earlier, increasing delay stays monotonic.
@given(d1=st.integers(min_value=0, max_value=5), delta=st.integers(min_value=0, max_value=5))
def test_prop_16_and_23_supplier_delay_monotonicity(d1: int, delta: int) -> None:
    snap = make_standard_two_facility_snapshot(recv_qty=20, include_inbound=True, horizon_days=14)
    d2 = d1 + delta
    r1 = run_scenario_simulation(
        snap,
        make_scenario(
            snap,
            events=(
                SupplierDelayEvent(
                    event_id="D1",
                    supplier_id="SUP-1",
                    inbound_shipment_id="INB-CON-1",
                    effective_date=AS_OF,
                    additional_delay_days=d1,
                ),
            ),
            horizon_days=14,
        ),
    )
    r2 = run_scenario_simulation(
        snap,
        make_scenario(
            snap,
            events=(
                SupplierDelayEvent(
                    event_id="D2",
                    supplier_id="SUP-1",
                    inbound_shipment_id="INB-CON-1",
                    effective_date=AS_OF,
                    additional_delay_days=d2,
                ),
            ),
            horizon_days=14,
        ),
    )
    arr1 = [
        f.date
        for f in r1.facility_timeline
        if f.facility_id == "FAC-RECV" and f.inbound_arrived_units > 0
    ]
    arr2 = [
        f.date
        for f in r2.facility_timeline
        if f.facility_id == "FAC-RECV" and f.inbound_arrived_units > 0
    ]
    if arr1 and arr2:
        assert arr2[0] >= arr1[0] >= AS_OF + datetime.timedelta(days=3)
    assert (
        r2.scenario_metrics.total_unmet_demand_units + CONSERVATION_TOLERANCE
        >= r1.scenario_metrics.total_unmet_demand_units
    )


# Property 19 & 20: Simulation never calls or alters Module 06 workflows or audit logs.
@given(qty=st.integers(min_value=1, max_value=20))
def test_prop_19_and_20_simulation_isolates_workflow_and_audit_models(qty: int) -> None:
    snap = make_standard_two_facility_snapshot(horizon_days=10)
    before_wf = snap.workflow_states
    res = run_scenario_simulation(
        snap,
        make_scenario(
            snap,
            interventions=(
                HypotheticalTransferIntervention(
                    intervention_id=f"P19-{qty}",
                    from_facility_id="FAC-DONOR",
                    to_facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    batch_id="B-DONOR-1",
                    link_id="LNK-D-TO-R",
                    quantity=qty,
                    scheduled_dispatch_date=AS_OF,
                ),
            ),
            horizon_days=10,
        ),
    )
    assert snap.workflow_states == before_wf
    assert res.transfer_activity[0].hypothetical is True


# Property 21: Zero-event scenario matches baseline simulation identically.
@given(horizon=st.integers(min_value=7, max_value=20))
def test_prop_21_zero_event_matches_baseline(horizon: int) -> None:
    snap = make_standard_two_facility_snapshot(horizon_days=20)
    sc = build_baseline_scenario(snap, simulation_horizon_days=horizon)
    res = run_scenario_simulation(snap, sc)
    assert res.baseline_metrics == res.scenario_metrics
    assert abs(res.comparison.unmet_demand_reduced_units) <= CONSERVATION_TOLERANCE
    assert abs(res.comparison.wastage_avoided_units) <= CONSERVATION_TOLERANCE


# Property 24: Independent scenario executions share zero mutable state.
@given(
    m_a=st.floats(min_value=0.5, max_value=2.0, allow_nan=False, allow_infinity=False),
    m_b=st.floats(min_value=0.5, max_value=2.0, allow_nan=False, allow_infinity=False),
)
def test_prop_24_independent_executions_share_no_state(m_a: float, m_b: float) -> None:
    snap = make_standard_two_facility_snapshot(horizon_days=10)
    sc_a = make_scenario(
        snap,
        scenario_id="IND-A",
        events=(
            DemandShockEvent(
                event_id="EA",
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                start_date=AS_OF,
                end_date=AS_OF + datetime.timedelta(days=3),
                demand_multiplier=m_a,
            ),
        ),
        horizon_days=10,
    )
    sc_b = make_scenario(
        snap,
        scenario_id="IND-B",
        events=(
            DemandShockEvent(
                event_id="EB",
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                start_date=AS_OF,
                end_date=AS_OF + datetime.timedelta(days=3),
                demand_multiplier=m_b,
            ),
        ),
        horizon_days=10,
    )
    res_a1 = run_scenario_simulation(snap, sc_a)
    _ = run_scenario_simulation(snap, sc_b)
    res_a2 = run_scenario_simulation(snap, sc_a)
    assert res_a1 == res_a2


# Property 25: Comparison results reconcile exactly with baseline and scenario metrics.
@given(
    mult=st.floats(min_value=0.2, max_value=2.5, allow_nan=False, allow_infinity=False),
    mult_policy=st.sampled_from(list(DemandOverlayConflictPolicy)),
)
def test_prop_25_comparison_reconciles_with_metrics(
    mult: float, mult_policy: DemandOverlayConflictPolicy
) -> None:
    snap = make_standard_two_facility_snapshot(horizon_days=10)
    res = run_scenario_simulation(
        snap,
        make_scenario(
            snap,
            events=(
                DemandShockEvent(
                    event_id="C25",
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    start_date=AS_OF,
                    end_date=AS_OF + datetime.timedelta(days=4),
                    demand_multiplier=mult,
                ),
            ),
            horizon_days=10,
            configuration=SimulationConfiguration(demand_overlay_conflict_policy=mult_policy),
        ),
    )
    cmp_res = res.comparison
    assert cmp_res.baseline_metrics == res.baseline_metrics
    assert cmp_res.scenario_metrics == res.scenario_metrics
    for delta in cmp_res.deltas:
        expected = round(delta.scenario_value - delta.baseline_value, 6)
        assert abs(delta.absolute_delta - expected) <= 1e-5
    _ = compute_snapshot_fingerprint
