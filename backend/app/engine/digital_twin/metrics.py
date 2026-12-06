from app.engine.digital_twin.domain import ScenarioMetrics
from app.engine.digital_twin.engine import KernelExecutionOutput
from app.engine.digital_twin.events import (
    DemandShockEvent,
    FacilityDisruptionEvent,
    InventoryDisruptionEvent,
    ScenarioEvent,
    TransportDisruptionEvent,
)
from app.engine.digital_twin.snapshot import DigitalTwinSnapshot
from app.engine.forecasting.domain import RiskTier


def aggregate_scenario_metrics(
    *,
    snapshot: DigitalTwinSnapshot,
    kernel_output: KernelExecutionOutput,
    ordered_events: tuple[ScenarioEvent, ...],
) -> ScenarioMetrics:
    """Derive deterministic KPI metrics strictly from discrete-event outputs and Modules 01-04."""
    ship_by_id = {s.inbound_id: s for s in snapshot.inbound_shipments}
    forecasts = kernel_output.adjusted_forecasts.values()
    critical_count = sum(1 for fc in forecasts if fc.risk_tier == RiskTier.CRITICAL)
    high_count = sum(1 for fc in forecasts if fc.risk_tier == RiskTier.HIGH)
    stockout_risk_count = critical_count + high_count

    executed_transfers = [t for t in kernel_output.transfer_activity if t.executed]
    infeasible_transfers = [t for t in kernel_output.transfer_activity if not t.executed]

    redist = kernel_output.redistribution_summary
    feasible_proposals = redist.proposals_generated if redist is not None else 0

    proc = kernel_output.procurement_summary
    base_order_units = (
        sum(s.scenarios.baseline_order_quantity or 0 for s in proc.suggestions)
        if proc is not None
        else 0
    )
    comm_order_units = proc.total_committed_order_units if proc is not None else 0
    cond_order_units = proc.total_conditional_order_units if proc is not None else 0
    emerg_count = proc.emergency_review_count if proc is not None else 0

    affected_facs: set[str] = set()
    affected_meds: set[str] = set()
    for ev in ordered_events:
        if isinstance(ev, DemandShockEvent | InventoryDisruptionEvent):
            affected_facs.add(ev.facility_id)
            affected_meds.add(ev.medicine_id)
        elif isinstance(ev, FacilityDisruptionEvent):
            affected_facs.add(ev.facility_id)
        elif isinstance(ev, TransportDisruptionEvent):
            for rec in kernel_output.route_disruption_history:
                if rec.event_id == ev.event_id:
                    affected_facs.add(rec.from_facility_id)
                    affected_facs.add(rec.to_facility_id)
        else:
            ship = ship_by_id.get(ev.inbound_shipment_id)
            if ship is not None:
                affected_facs.add(ship.facility_id)
                affected_meds.add(ship.medicine_id)
    for sh in kernel_output.shortage_events:
        affected_facs.add(sh.facility_id)
        affected_meds.add(sh.medicine_id)
    for t in executed_transfers:
        affected_facs.add(t.from_facility_id)
        affected_facs.add(t.to_facility_id)
        affected_meds.add(t.medicine_id)
    for p in kernel_output.procurement_activity:
        affected_facs.add(p.facility_id)
        affected_meds.add(p.medicine_id)

    unresolved_units = sum(u.total_unmet_demand_units for u in kernel_output.unresolved_shortages)

    return ScenarioMetrics(
        scenario_id=kernel_output.scenario_id,
        snapshot_fingerprint=kernel_output.snapshot_fingerprint,
        simulation_start_date=kernel_output.simulation_start_date,
        simulation_end_date=kernel_output.simulation_end_date,
        facilities_analysed=kernel_output.facilities_analysed,
        medicines_analysed=kernel_output.medicines_analysed,
        stockout_risk_count=stockout_risk_count,
        critical_stockout_count=critical_count,
        high_stockout_count=high_count,
        total_unmet_demand_units=round(kernel_output.total_unmet_demand_units, 6),
        total_unmet_demand_days=kernel_output.total_unmet_demand_days,
        earliest_projected_stockout_date=kernel_output.earliest_projected_stockout_date,
        projected_expiry_wastage_units=round(kernel_output.projected_expiry_wastage_units, 6),
        at_risk_batch_count=kernel_output.at_risk_batch_count,
        hypothetical_transfer_count=len(executed_transfers),
        hypothetical_transfer_units=sum(t.quantity for t in executed_transfers),
        hypothetical_procurement_units=sum(p.quantity for p in kernel_output.procurement_activity),
        feasible_redistribution_proposal_count=feasible_proposals,
        infeasible_transfer_count=len(infeasible_transfers),
        baseline_procurement_order_units=base_order_units,
        committed_procurement_order_units=comm_order_units,
        conditional_procurement_order_units=cond_order_units,
        emergency_procurement_review_count=emerg_count,
        unresolved_shortage_count=len(kernel_output.unresolved_shortages),
        unresolved_shortage_units=round(unresolved_units, 6),
        blocked_route_count=kernel_output.blocked_route_count,
        delayed_delivery_count=kernel_output.delayed_delivery_count,
        donor_safety_violation_count=kernel_output.donor_safety_violation_count,
        affected_facilities_count=len(affected_facs),
        affected_medicines_count=len(affected_meds),
        disruption_event_count=len(ordered_events),
        data_quality_warning_count=kernel_output.data_quality_warning_count,
    )
