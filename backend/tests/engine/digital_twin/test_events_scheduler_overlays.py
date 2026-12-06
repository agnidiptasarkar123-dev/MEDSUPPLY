import datetime

import pytest
from app.engine.digital_twin import (
    DemandOverlayConflictPolicy,
    DemandShockEvent,
    DigitalTwinValidationError,
    EventKind,
    FacilityDemandBehavior,
    FacilityDisruptionEvent,
    HypotheticalProcurementIntervention,
    HypotheticalTransferIntervention,
    InventoryDisruptionEvent,
    SimulationConfiguration,
    SupplierDelayEvent,
    TransportDisruptionEvent,
    event_ordering_key,
    intervention_ordering_key,
    run_scenario_simulation,
    validate_and_schedule_scenario,
)
from app.engine.forecasting.domain import ConfidenceStatus, RiskTier
from pydantic import ValidationError
from tests.engine.digital_twin.helpers import (
    AS_OF,
    make_scenario,
    make_standard_two_facility_snapshot,
)


def test_deterministic_event_and_intervention_ordering() -> None:
    snap = make_standard_two_facility_snapshot()
    d_ev = DemandShockEvent(
        event_id="EV-D1",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        start_date=AS_OF,
        end_date=AS_OF + datetime.timedelta(days=2),
        demand_multiplier=1.3,
    )
    f_ev = FacilityDisruptionEvent(
        event_id="EV-F1",
        facility_id="FAC-RECV",
        start_date=AS_OF,
        end_date=AS_OF,
        can_receive_shipments=True,
        can_dispatch_shipments=True,
        dispensing_available=True,
        demand_behavior=FacilityDemandBehavior.CONTINUE,
    )
    t_ev = TransportDisruptionEvent(
        event_id="EV-T1",
        transit_link_id="LNK-D-TO-R",
        start_date=AS_OF,
        end_date=AS_OF,
        route_blocked=False,
        additional_transit_days=1,
        capacity_multiplier=0.5,
    )
    s_ev = SupplierDelayEvent(
        event_id="EV-S1",
        supplier_id="SUP-1",
        inbound_shipment_id="INB-CON-1",
        effective_date=AS_OF,
        additional_delay_days=2,
    )
    i_ev = InventoryDisruptionEvent(
        event_id="EV-I1",
        facility_id="FAC-DONOR",
        medicine_id="MED-1",
        effective_date=AS_OF,
        quantity_removed=10,
        reason="Simulated expiry hold check",
    )

    iv_proc = HypotheticalProcurementIntervention(
        intervention_id="IV-P1",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        supplier_id="SUP-1",
        quantity=40,
        assumed_order_date=AS_OF,
    )
    iv_xfer = HypotheticalTransferIntervention(
        intervention_id="IV-X1",
        from_facility_id="FAC-DONOR",
        to_facility_id="FAC-RECV",
        medicine_id="MED-1",
        batch_id="B-DONOR-1",
        link_id="LNK-D-TO-R",
        quantity=20,
        scheduled_dispatch_date=AS_OF,
    )

    sc = make_scenario(
        snap,
        events=(d_ev, i_ev, s_ev, t_ev, f_ev),
        interventions=(iv_proc, iv_xfer),
    )
    plan = validate_and_schedule_scenario(snap, sc)
    assert [e.event_kind for e in plan.ordered_events] == [
        EventKind.FACILITY_DISRUPTION,
        EventKind.TRANSPORT_DISRUPTION,
        EventKind.SUPPLIER_DELAY,
        EventKind.INVENTORY_DISRUPTION,
        EventKind.DEMAND_SHOCK,
    ]
    assert [iv.intervention_id for iv in plan.ordered_interventions] == ["IV-X1", "IV-P1"]
    assert event_ordering_key(f_ev) < event_ordering_key(d_ev)
    assert intervention_ordering_key(iv_xfer) < intervention_ordering_key(iv_proc)


def test_event_validation_rejects_contradictions_unsupported_horizon_and_bad_bounds() -> None:
    snap = make_standard_two_facility_snapshot(horizon_days=14)

    # Unsupported horizon exceeding snapshot forecast coverage -> rejected (no extrapolation)
    sc_long = make_scenario(snap, horizon_days=20)
    with pytest.raises(DigitalTwinValidationError):
        run_scenario_simulation(snap, sc_long)

    # Conflicting demand shocks under default REJECT_CONFLICTS -> rejected
    e1 = DemandShockEvent(
        event_id="E1",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        start_date=AS_OF,
        end_date=AS_OF + datetime.timedelta(days=3),
        demand_multiplier=1.3,
    )
    e2 = DemandShockEvent(
        event_id="E2",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        start_date=AS_OF + datetime.timedelta(days=2),
        end_date=AS_OF + datetime.timedelta(days=4),
        demand_multiplier=1.5,
    )
    with pytest.raises(DigitalTwinValidationError):
        run_scenario_simulation(snap, make_scenario(snap, events=(e1, e2)))

    # MULTIPLICATIVE policy composes them intentionally
    sc_mult = make_scenario(
        snap,
        events=(e1, e2),
        configuration=SimulationConfiguration(
            demand_overlay_conflict_policy=DemandOverlayConflictPolicy.MULTIPLICATIVE
        ),
    )
    res_mult = run_scenario_simulation(snap, sc_mult)
    assert (
        res_mult.scenario_metrics.total_unmet_demand_units
        > res_mult.baseline_metrics.total_unmet_demand_units
    )

    # Contradictory DemandShock + FacilityDisruption SUPPRESS
    f_sup = FacilityDisruptionEvent(
        event_id="FS1",
        facility_id="FAC-RECV",
        start_date=AS_OF,
        end_date=AS_OF + datetime.timedelta(days=2),
        can_receive_shipments=True,
        can_dispatch_shipments=True,
        dispensing_available=False,
        demand_behavior=FacilityDemandBehavior.SUPPRESS,
    )
    with pytest.raises(DigitalTwinValidationError):
        run_scenario_simulation(snap, make_scenario(snap, events=(e1, f_sup)))

    # Blocked route + scheduled transfer intervention on blocked day -> rejected
    t_blk = TransportDisruptionEvent(
        event_id="TB1",
        transit_link_id="LNK-D-TO-R",
        start_date=AS_OF,
        end_date=AS_OF + datetime.timedelta(days=1),
        route_blocked=True,
    )
    iv_xfer = HypotheticalTransferIntervention(
        intervention_id="IVB1",
        from_facility_id="FAC-DONOR",
        to_facility_id="FAC-RECV",
        medicine_id="MED-1",
        batch_id="B-DONOR-1",
        link_id="LNK-D-TO-R",
        quantity=20,
        scheduled_dispatch_date=AS_OF,
    )
    with pytest.raises(DigitalTwinValidationError):
        run_scenario_simulation(
            snap, make_scenario(snap, events=(t_blk,), interventions=(iv_xfer,))
        )

    # Facility receiving outage conflicting with scheduled intervention delivery date -> rejected
    f_norecv = FacilityDisruptionEvent(
        event_id="FNR",
        facility_id="FAC-RECV",
        start_date=AS_OF + datetime.timedelta(days=2),
        end_date=AS_OF + datetime.timedelta(days=2),
        can_receive_shipments=False,
        can_dispatch_shipments=True,
        dispensing_available=True,
        demand_behavior=FacilityDemandBehavior.CONTINUE,
    )
    with pytest.raises(DigitalTwinValidationError):
        run_scenario_simulation(
            snap, make_scenario(snap, events=(f_norecv,), interventions=(iv_xfer,))
        )

    # Inventory removal exceeding available stock -> rejected
    inv_too_big = InventoryDisruptionEvent(
        event_id="INV-BIG",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        effective_date=AS_OF,
        quantity_removed=999,
        reason="Over-removal test",
    )
    with pytest.raises(DigitalTwinValidationError):
        run_scenario_simulation(snap, make_scenario(snap, events=(inv_too_big,)))

    # Non-finite / negative demand multiplier & invalid facility demand config rejected
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        DemandShockEvent(
            event_id="EBAD",
            facility_id="FAC-RECV",
            medicine_id="MED-1",
            start_date=AS_OF,
            end_date=AS_OF,
            demand_multiplier=float("nan"),
        )
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        FacilityDisruptionEvent(
            event_id="FMUL-NO",
            facility_id="FAC-RECV",
            start_date=AS_OF,
            end_date=AS_OF,
            can_receive_shipments=True,
            can_dispatch_shipments=True,
            dispensing_available=True,
            demand_behavior=FacilityDemandBehavior.MULTIPLIED,
            demand_multiplier=None,
        )


def test_insufficient_data_forecast_preserves_unknown_tier() -> None:
    snap = make_standard_two_facility_snapshot(confidence_recv=ConfidenceStatus.INSUFFICIENT_DATA)
    res = run_scenario_simulation(snap, make_scenario(snap, horizon_days=14))
    assert RiskTier.UNKNOWN in {u.scenario_risk_tier for u in res.unresolved_shortages}
