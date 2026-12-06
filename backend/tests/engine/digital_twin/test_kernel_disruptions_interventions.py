import datetime

import pytest
from app.engine.digital_twin import (
    DemandShockEvent,
    DigitalTwinValidationError,
    FacilityDemandBehavior,
    FacilityDisruptionEvent,
    HypotheticalProcurementIntervention,
    HypotheticalTransferIntervention,
    InventoryDisruptionEvent,
    SupplierDelayEvent,
    TransportDisruptionEvent,
    compare_scenarios,
    run_baseline_simulation,
    run_scenario_simulation,
)
from app.models.approval_decision import ApprovalDecision
from app.models.audit_log import AuditLogEntry
from app.models.user import User
from app.models.workflow import InventoryReservation, WorkflowRecord
from sqlalchemy import func, select
from tests.engine.digital_twin.helpers import (
    AS_OF,
    make_scenario,
    make_standard_two_facility_snapshot,
)
from tests.module06_helpers import build_test_app_with_users, seed_transfer_and_state


def test_demand_shock_affects_target_only_and_preserves_unaffected_facility() -> None:
    snap = make_standard_two_facility_snapshot(donor_qty=400, recv_qty=100, include_inbound=False)
    shock = DemandShockEvent(
        event_id="DS-1",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        start_date=AS_OF,
        end_date=AS_OF + datetime.timedelta(days=6),
        demand_multiplier=1.5,
    )
    res = run_scenario_simulation(snap, make_scenario(snap, events=(shock,), horizon_days=14))

    # Baseline FAC-RECV has 100 stock, 10/day * 14 = 140 demand -> 40 unmet.
    assert abs(res.baseline_metrics.total_unmet_demand_units - 40.0) < 1e-6
    # With +50% for 7 days = 7 * 15 + 7 * 10 = 175 demand -> 75 unmet.
    assert abs(res.scenario_metrics.total_unmet_demand_units - 75.0) < 1e-6

    # Unaffected facility FAC-DONOR retains 5.0/day expected demand across all 14 days
    base_res = run_baseline_simulation(snap, simulation_horizon_days=14)
    donor_base = [f for f in base_res.facility_timeline if f.facility_id == "FAC-DONOR"]
    donor_scen = [f for f in res.facility_timeline if f.facility_id == "FAC-DONOR"]
    assert [d.total_expected_demand for d in donor_base] == [
        d.total_expected_demand for d in donor_scen
    ]
    assert [d.total_consumed_units for d in donor_base] == [
        d.total_consumed_units for d in donor_scen
    ]


def test_supplier_delay_shifts_confirmed_arrival_and_ignores_completed() -> None:
    snap = make_standard_two_facility_snapshot(donor_qty=400, recv_qty=30, include_inbound=True)
    # INB-CON-1 arrives day +3 (qty=50); over 6d baseline stock=80 covers 60 demand (0 unmet).
    # Delaying +4d pushes arrival to day +7 (beyond 6d horizon) -> unmet jumps to 30 units!
    delay = SupplierDelayEvent(
        event_id="SD-1",
        supplier_id="SUP-1",
        inbound_shipment_id="INB-CON-1",
        effective_date=AS_OF,
        additional_delay_days=4,
    )
    res = run_scenario_simulation(snap, make_scenario(snap, events=(delay,), horizon_days=6))
    assert res.scenario_metrics.delayed_delivery_count == 1
    assert res.baseline_metrics.total_unmet_demand_units == 0.0
    assert res.scenario_metrics.total_unmet_demand_units > 0.0

    # Completed delivery cannot be delayed / has zero operational delay impact
    delay_done = SupplierDelayEvent(
        event_id="SD-DONE",
        supplier_id="SUP-1",
        inbound_shipment_id="INB-DONE-1",
        effective_date=AS_OF,
        additional_delay_days=5,
    )
    res_done = run_scenario_simulation(
        snap, make_scenario(snap, scenario_id="SD-DONE-SC", events=(delay_done,), horizon_days=14)
    )
    assert res_done.scenario_metrics.delayed_delivery_count == 0
    assert (
        res_done.scenario_metrics.total_unmet_demand_units
        == res_done.baseline_metrics.total_unmet_demand_units
    )


def test_facility_disruption_outages_and_demand_behaviors() -> None:
    snap = make_standard_two_facility_snapshot(donor_qty=400, recv_qty=20, include_inbound=True)

    # 1. Receiving outage on day +3 defers INB-CON-1 until day +5
    fac_norecv = FacilityDisruptionEvent(
        event_id="FD-RECV",
        facility_id="FAC-RECV",
        start_date=AS_OF + datetime.timedelta(days=3),
        end_date=AS_OF + datetime.timedelta(days=4),
        can_receive_shipments=False,
        can_dispatch_shipments=True,
        dispensing_available=True,
        demand_behavior=FacilityDemandBehavior.CONTINUE,
    )
    res_nr = run_scenario_simulation(
        snap, make_scenario(snap, scenario_id="NR", events=(fac_norecv,), horizon_days=10)
    )
    recv_day3 = [
        f
        for f in res_nr.facility_timeline
        if f.facility_id == "FAC-RECV" and f.date == AS_OF + datetime.timedelta(days=3)
    ][0]
    recv_day5 = [
        f
        for f in res_nr.facility_timeline
        if f.facility_id == "FAC-RECV" and f.date == AS_OF + datetime.timedelta(days=5)
    ][0]
    assert recv_day3.inbound_arrived_units == 0.0
    assert recv_day5.inbound_arrived_units == 50.0

    # 2. SUPPRESS demand + dispensing closed -> 0 expected demand and 0 unmet on closed days
    fac_sup = FacilityDisruptionEvent(
        event_id="FD-SUP",
        facility_id="FAC-RECV",
        start_date=AS_OF,
        end_date=AS_OF + datetime.timedelta(days=1),
        can_receive_shipments=True,
        can_dispatch_shipments=True,
        dispensing_available=False,
        demand_behavior=FacilityDemandBehavior.SUPPRESS,
    )
    res_sup = run_scenario_simulation(
        snap, make_scenario(snap, scenario_id="SUP", events=(fac_sup,), horizon_days=10)
    )
    d0 = [f for f in res_sup.facility_timeline if f.facility_id == "FAC-RECV" and f.date == AS_OF][
        0
    ]
    assert d0.total_expected_demand == 0.0
    assert d0.total_unmet_demand == 0.0

    # 3. Dispatch outage stops transfer queued later if dispatch closed on day 0
    fac_nodisp = FacilityDisruptionEvent(
        event_id="FD-DISP",
        facility_id="FAC-DONOR",
        start_date=AS_OF,
        end_date=AS_OF,
        can_receive_shipments=True,
        can_dispatch_shipments=False,
        dispensing_available=True,
        demand_behavior=FacilityDemandBehavior.MULTIPLIED,
        demand_multiplier=1.2,
    )
    xfer = HypotheticalTransferIntervention(
        intervention_id="XT-1",
        from_facility_id="FAC-DONOR",
        to_facility_id="FAC-RECV",
        medicine_id="MED-1",
        batch_id="B-DONOR-1",
        link_id="LNK-D-TO-R",
        quantity=30,
        scheduled_dispatch_date=AS_OF,
    )
    with pytest.raises(DigitalTwinValidationError):
        run_scenario_simulation(
            snap, make_scenario(snap, events=(fac_nodisp,), interventions=(xfer,))
        )


def test_transport_disruption_in_transit_delay_capacity_and_fefo_expiry_preservation() -> None:
    # Check FEFO + expiry preservation across virtual transfer & procurement + route delay
    snap = make_standard_two_facility_snapshot(
        donor_qty=400,
        recv_qty=10,
        include_inbound=False,
        donor_expiry_days=20,
        recv_expiry_days=5,
    )
    # Transfer dispatched on AS_OF (base transit 2d), transport disruption on day+1
    # extends in-transit arrival to day+4 while preserving expiry date AS_OF+20d.
    xfer = HypotheticalTransferIntervention(
        intervention_id="X-TR",
        from_facility_id="FAC-DONOR",
        to_facility_id="FAC-RECV",
        medicine_id="MED-1",
        batch_id="B-DONOR-1",
        link_id="LNK-D-TO-R",
        quantity=40,
        scheduled_dispatch_date=AS_OF,
    )
    trans_dis = TransportDisruptionEvent(
        event_id="TD-INT",
        transit_link_id="LNK-D-TO-R",
        start_date=AS_OF + datetime.timedelta(days=1),
        end_date=AS_OF + datetime.timedelta(days=2),
        route_blocked=False,
        additional_transit_days=2,
        capacity_multiplier=0.5,
        affects_in_transit_shipments=True,
    )
    proc = HypotheticalProcurementIntervention(
        intervention_id="P-PO",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        supplier_id="SUP-1",
        quantity=50,
        assumed_order_date=AS_OF,
    )
    res = run_scenario_simulation(
        snap,
        make_scenario(snap, events=(trans_dis,), interventions=(xfer, proc), horizon_days=14),
    )
    tr_act = [t for t in res.transfer_activity if t.intervention_id == "X-TR"][0]
    assert tr_act.executed is True
    assert tr_act.batch_expiry_date == AS_OF + datetime.timedelta(days=20)
    # Arrives on AS_OF + 4 due to in-transit delay event
    arr_day4 = [
        f
        for f in res.facility_timeline
        if f.facility_id == "FAC-RECV" and f.date == AS_OF + datetime.timedelta(days=4)
    ][0]
    assert arr_day4.inbound_arrived_units >= 40.0
    assert res.scenario_metrics.hypothetical_transfer_units == 40
    assert res.scenario_metrics.hypothetical_procurement_units == 50

    # Route capacity dynamically rejecting second transfer on same day
    xfer_a = HypotheticalTransferIntervention(
        intervention_id="X-CAP-1",
        from_facility_id="FAC-DONOR",
        to_facility_id="FAC-RECV",
        medicine_id="MED-1",
        batch_id="B-DONOR-1",
        link_id="LNK-D-TO-R",
        quantity=40,
        scheduled_dispatch_date=AS_OF,
    )
    xfer_b = HypotheticalTransferIntervention(
        intervention_id="X-CAP-2",
        from_facility_id="FAC-DONOR",
        to_facility_id="FAC-RECV",
        medicine_id="MED-1",
        batch_id="B-DONOR-1",
        link_id="LNK-D-TO-R",
        quantity=40,
        scheduled_dispatch_date=AS_OF,
    )
    cap_ev = TransportDisruptionEvent(
        event_id="TD-CAP",
        transit_link_id="LNK-D-TO-R",
        start_date=AS_OF,
        end_date=AS_OF,
        route_blocked=False,
        capacity_multiplier=0.5,
    )
    res_cap = run_scenario_simulation(
        snap,
        make_scenario(
            snap,
            scenario_id="CAP-LIMIT",
            events=(cap_ev,),
            interventions=(xfer_a, xfer_b),
            horizon_days=14,
        ),
    )
    assert res_cap.scenario_metrics.hypothetical_transfer_count == 1
    assert res_cap.scenario_metrics.infeasible_transfer_count == 1


def test_isolation_never_mutates_snapshot_or_module06_db_state() -> None:
    snap = make_standard_two_facility_snapshot(donor_qty=400, recv_qty=20)
    snap_before_json = snap.model_dump_json()

    # Seed actual Module 06 SQLite DB & verify Digital Twin touches zero rows
    _, _, _, factory, _ = build_test_app_with_users()
    with factory() as s:
        wf = seed_transfer_and_state(s)
        wf_id = wf.workflow_id
        before_wf_status = wf.current_status
        before_audit = s.scalar(select(func.count()).select_from(AuditLogEntry)) or 0
        before_dec = s.scalar(select(func.count()).select_from(ApprovalDecision)) or 0
        before_res = s.scalar(select(func.count()).select_from(InventoryReservation)) or 0
        before_usr = s.scalar(select(func.count()).select_from(User)) or 0

    xfer = HypotheticalTransferIntervention(
        intervention_id="ISO-X1",
        from_facility_id="FAC-DONOR",
        to_facility_id="FAC-RECV",
        medicine_id="MED-1",
        batch_id="B-DONOR-1",
        link_id="LNK-D-TO-R",
        quantity=40,
        scheduled_dispatch_date=AS_OF,
    )
    proc = HypotheticalProcurementIntervention(
        intervention_id="ISO-P1",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        supplier_id="SUP-1",
        quantity=60,
        assumed_order_date=AS_OF,
    )
    inv_dis = InventoryDisruptionEvent(
        event_id="ISO-INV",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        effective_date=AS_OF,
        quantity_removed=5,
        reason="Synthetic spoilage stress test",
    )

    sc_a = make_scenario(snap, scenario_id="ISO-A", events=(inv_dis,), interventions=(xfer,))
    sc_b = make_scenario(snap, scenario_id="ISO-B", interventions=(proc,))
    multi = compare_scenarios(snap, (sc_a, sc_b))
    assert len(multi.results) == 2

    # Failing scenario leaves snapshot intact (removal exceeds B-RECV-1 after consumption)
    sc_fail = make_scenario(
        snap,
        scenario_id="ISO-FAIL",
        events=(
            InventoryDisruptionEvent(
                event_id="TOO-MUCH-LATER",
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                effective_date=AS_OF + datetime.timedelta(days=5),
                quantity_removed=55,
                reason="Exceeds remaining stock after 5 days consumption",
            ),
        ),
    )
    with pytest.raises(DigitalTwinValidationError):
        run_scenario_simulation(snap, sc_fail)

    assert snap.model_dump_json() == snap_before_json

    with factory() as s_after:
        wf_after = s_after.get(WorkflowRecord, wf_id)
        assert wf_after is not None and wf_after.current_status == before_wf_status
        assert (
            s_after.scalar(select(func.count()).select_from(AuditLogEntry)) or 0
        ) == before_audit
        assert (
            s_after.scalar(select(func.count()).select_from(ApprovalDecision)) or 0
        ) == before_dec
        assert (
            s_after.scalar(select(func.count()).select_from(InventoryReservation)) or 0
        ) == before_res
        assert (s_after.scalar(select(func.count()).select_from(User)) or 0) == before_usr
