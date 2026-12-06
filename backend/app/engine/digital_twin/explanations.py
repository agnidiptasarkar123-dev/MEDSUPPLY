from app.engine.digital_twin.domain import (
    ScenarioComparison,
    ScenarioConfidenceAndAssumptions,
    ScenarioExplanation,
    ScenarioMetrics,
)
from app.engine.digital_twin.engine import KernelExecutionOutput
from app.engine.digital_twin.events import (
    DemandShockEvent,
    FacilityDisruptionEvent,
    InventoryDisruptionEvent,
    ScenarioEvent,
    SupplierDelayEvent,
    TransportDisruptionEvent,
)
from app.engine.digital_twin.intervention import (
    HypotheticalTransferIntervention,
    ScenarioIntervention,
)
from app.engine.digital_twin.snapshot import DigitalTwinSnapshot


def build_confidence_and_assumptions(
    *,
    snapshot: DigitalTwinSnapshot,
    scenario_kernel: KernelExecutionOutput,
    ordered_events: tuple[ScenarioEvent, ...],
    ordered_interventions: tuple[ScenarioIntervention, ...],
) -> ScenarioConfidenceAndAssumptions:
    """Explicitly separate statistical baseline forecast confidence from what-if assumptions."""
    conf_hist: dict[str, int] = {}
    for fc in scenario_kernel.adjusted_forecasts.values():
        key = fc.confidence_status.value
        conf_hist[key] = conf_hist.get(key, 0) + 1
    sorted_conf_hist = dict(sorted(conf_hist.items()))

    demand_assumps = [
        f"DemandShock {ev.event_id}: ({ev.facility_id}, {ev.medicine_id}) "
        f"x{ev.demand_multiplier:.2f} ({ev.start_date.isoformat()}..{ev.end_date.isoformat()})."
        for ev in ordered_events
        if isinstance(ev, DemandShockEvent)
    ]
    if not demand_assumps:
        demand_assumps.append(
            "No hypothetical demand multipliers applied; baseline Module 01 demand used."
        )

    sup_assumps = [
        f"SupplierDelay {ev.event_id}: shipment {ev.inbound_shipment_id} delayed "
        f"+{ev.additional_delay_days}d (scenario input, not observed supplier confirmation)."
        for ev in ordered_events
        if isinstance(ev, SupplierDelayEvent)
    ]

    trans_fac_assumps: list[str] = []
    for ev in ordered_events:
        if isinstance(ev, FacilityDisruptionEvent):
            trans_fac_assumps.append(
                f"FacilityDisruption {ev.event_id} at {ev.facility_id} "
                f"({ev.start_date.isoformat()}..{ev.end_date.isoformat()}): "
                f"recv={ev.can_receive_shipments}, disp={ev.can_dispatch_shipments}, "
                f"dispense={ev.dispensing_available}, demand={ev.demand_behavior.value}."
            )
        elif isinstance(ev, TransportDisruptionEvent):
            trans_fac_assumps.append(
                f"TransportDisruption {ev.event_id} on {ev.transit_link_id} "
                f"({ev.start_date.isoformat()}..{ev.end_date.isoformat()}): "
                f"blocked={ev.route_blocked}, +{ev.additional_transit_days}d transit, "
                f"cap_mult={ev.capacity_multiplier:.2f}, "
                f"in_transit={ev.affects_in_transit_shipments}."
            )
        elif isinstance(ev, InventoryDisruptionEvent):
            trans_fac_assumps.append(
                f"InventoryDisruption {ev.event_id} [{ev.synthetic_label}]: "
                f"-{ev.quantity_removed} virtual units at ({ev.facility_id}, {ev.medicine_id})."
            )

    iv_assumps: list[str] = []
    for iv in ordered_interventions:
        if isinstance(iv, HypotheticalTransferIntervention):
            iv_assumps.append(
                f"HypotheticalTransfer {iv.intervention_id}: "
                f"{iv.from_facility_id}->{iv.to_facility_id} {iv.medicine_id} qty={iv.quantity} "
                "(simulation assumption only, never Module 06 approved)."
            )
        else:
            iv_assumps.append(
                f"HypotheticalProcurement {iv.intervention_id}: supplier {iv.supplier_id} -> "
                f"{iv.facility_id} {iv.medicine_id} qty={iv.quantity} (virtual PO assumption only)."
            )

    expiry_notes = (
        "FEFO priority (expiry_date ASC, batch_id ASC) enforced identically to Module 02.",
        "Physical stock conserved across daily arrivals, outflows, expiry, and closing balance.",
        f"Total data-quality warnings propagated from Module 01 forecasts: "
        f"{scenario_kernel.data_quality_warning_count}.",
    )
    meta = snapshot.metadata
    cov_stmt = (
        f"Simulation window {scenario_kernel.simulation_start_date.isoformat()}.."
        f"{scenario_kernel.simulation_end_date.isoformat()} bounded inside forecast coverage "
        f"{meta.forecast_start_date.isoformat()}..{meta.forecast_end_date.isoformat()} "
        f"(zero extrapolation)."
    )

    return ScenarioConfidenceAndAssumptions(
        baseline_forecast_confidences=sorted_conf_hist,
        demand_overlay_assumptions=tuple(demand_assumps),
        supplier_delay_assumptions=tuple(sup_assumps)
        if sup_assumps
        else ("No supplier delays modelled.",),
        transport_and_facility_assumptions=tuple(trans_fac_assumps)
        if trans_fac_assumps
        else ("All snapshot facilities and transit links operate at baseline availability.",),
        intervention_assumptions=tuple(iv_assumps)
        if iv_assumps
        else ("No hypothetical transfer or procurement interventions injected.",),
        expiry_and_conservation_notes=expiry_notes,
        data_coverage_statement=cov_stmt,
    )


def build_scenario_explanation(
    *,
    baseline_kernel: KernelExecutionOutput,
    scenario_kernel: KernelExecutionOutput,
    baseline_metrics: ScenarioMetrics,
    scenario_metrics: ScenarioMetrics,
    comparison: ScenarioComparison,
    ordered_events: tuple[ScenarioEvent, ...],
    ordered_interventions: tuple[ScenarioIntervention, ...],
    assumptions: ScenarioConfidenceAndAssumptions,
) -> ScenarioExplanation:
    """Produce structured deterministic answers to all 15 Section 26 explanation items."""
    affected_facs: set[str] = set()
    affected_meds: set[str] = set()
    for ev in ordered_events:
        if isinstance(ev, DemandShockEvent | InventoryDisruptionEvent):
            affected_facs.add(ev.facility_id)
            affected_meds.add(ev.medicine_id)
        elif isinstance(ev, FacilityDisruptionEvent):
            affected_facs.add(ev.facility_id)
    for rec in scenario_kernel.route_disruption_history:
        affected_facs.add(rec.from_facility_id)
        affected_facs.add(rec.to_facility_id)
    for t in scenario_kernel.transfer_activity:
        affected_facs.add(t.from_facility_id)
        affected_facs.add(t.to_facility_id)
        affected_meds.add(t.medicine_id)
    for p in scenario_kernel.procurement_activity:
        affected_facs.add(p.facility_id)
        affected_meds.add(p.medicine_id)
    for sh in scenario_kernel.shortage_events:
        affected_facs.add(sh.facility_id)
        affected_meds.add(sh.medicine_id)

    applied_events_summary = tuple(
        f"{ev.event_kind.value} [{ev.event_id}]" for ev in ordered_events
    ) or ("None (baseline equivalent)",)

    if scenario_kernel.demand_change_notes:
        demand_summary = (
            f"Adjusted forecast overlays applied on {len(scenario_kernel.demand_change_notes)} "
            "facility-medicine-day steps; unaffected pairs retained baseline Module 01 demand."
        )
    else:
        demand_summary = "All facilities and medicines retained baseline Module 01 daily demand."

    doc_shifts: list[str] = []
    stockout_shifts: list[str] = []
    for pair in sorted(scenario_kernel.adjusted_forecasts):
        bfc = baseline_kernel.adjusted_forecasts[pair]
        sfc = scenario_kernel.adjusted_forecasts[pair]
        if bfc.days_of_cover != sfc.days_of_cover:
            b_str = f"{bfc.days_of_cover:.1f}d" if bfc.days_of_cover is not None else "UNKNOWN"
            s_str = f"{sfc.days_of_cover:.1f}d" if sfc.days_of_cover is not None else "UNKNOWN"
            doc_shifts.append(f"{pair[0]}/{pair[1]}: {b_str} -> {s_str}")
        if bfc.predicted_stockout_date != sfc.predicted_stockout_date:
            bs = bfc.predicted_stockout_date.isoformat() if bfc.predicted_stockout_date else "None"
            ss = sfc.predicted_stockout_date.isoformat() if sfc.predicted_stockout_date else "None"
            stockout_shifts.append(f"{pair[0]}/{pair[1]}: {bs} -> {ss}")

    days_of_cover_summary = (
        f"Days of cover shifted for {len(doc_shifts)} pair(s): {', '.join(doc_shifts[:5])}."
        if doc_shifts
        else "Initial Days of Cover across facility-medicine pairs unchanged."
    )

    wastage_summary = (
        f"Baseline wastage={baseline_metrics.projected_expiry_wastage_units:.2f} units vs "
        f"Scenario wastage={scenario_metrics.projected_expiry_wastage_units:.2f} units "
        f"(wastage avoided={comparison.wastage_avoided_units:+.2f})."
    )

    iv_summary = tuple(
        f"{t.intervention_id} ({t.from_facility_id}->{t.to_facility_id} {t.medicine_id} "
        f"qty={t.quantity}): {'EXECUTED' if t.executed else f'REJECTED ({t.status_reason})'}"
        for t in scenario_kernel.transfer_activity
    ) + tuple(
        f"{p.intervention_id} ({p.supplier_id}->{p.facility_id} {p.medicine_id} "
        f"qty={p.quantity}): ARRIVAL={p.effective_arrival_date.isoformat()}"
        for p in scenario_kernel.procurement_activity
    )

    infeasible_summary: list[str] = [
        f"Intervention {t.intervention_id} ({t.from_facility_id}->{t.to_facility_id} "
        f"{t.medicine_id}): {t.status_reason}"
        for t in scenario_kernel.transfer_activity
        if not t.executed
    ]
    if scenario_kernel.redistribution_summary is not None:
        for rej in scenario_kernel.redistribution_summary.rejected_candidates[:10]:
            infeasible_summary.append(
                f"Module 03 rejected {rej.from_facility_id or '?'}->{rej.to_facility_id or '?'} "
                f"{rej.medicine_id}: {rej.rejection_reason.value}"
            )

    proc_summary = (
        "Committed procurement orders: "
        f"baseline={baseline_metrics.committed_procurement_order_units} "
        f"vs scenario={scenario_metrics.committed_procurement_order_units}; "
        f"emergency reviews={scenario_metrics.emergency_procurement_review_count}."
    )

    unresolved_summary = tuple(
        f"({u.facility_id}, {u.medicine_id}): {u.total_unmet_demand_units:.2f} unmet units across "
        f"{u.unmet_demand_days} day(s) [risk={u.scenario_risk_tier.value}]"
        for u in scenario_kernel.unresolved_shortages
    ) or ("No unresolved shortages across the simulated horizon.",)

    limiting = (
        assumptions.synthetic_disclaimer,
        assumptions.data_coverage_statement,
        "Clinical substitution and automatic patient redirection are not modelled.",
        "Hypothetical interventions never trigger Module 06 human approvals or audit entries.",
    )

    _ = ordered_interventions
    return ScenarioExplanation(
        what_changed_from_baseline=comparison.summary_headline,
        applied_events_summary=applied_events_summary,
        affected_facilities=tuple(sorted(affected_facs)),
        affected_medicines=tuple(sorted(affected_meds)),
        demand_change_summary=demand_summary,
        delivery_schedule_changes=scenario_kernel.delivery_change_notes
        or ("No confirmed delivery schedules modified.",),
        route_changes_summary=scenario_kernel.route_change_notes
        or ("All TransitLinks maintained baseline transit days and capacities.",),
        days_of_cover_summary=days_of_cover_summary,
        stockout_date_shifts=tuple(stockout_shifts)
        or ("Initial predicted stockout dates unchanged.",),
        expiry_wastage_summary=wastage_summary,
        interventions_summary=iv_summary or ("No hypothetical interventions scheduled.",),
        infeasible_proposals_summary=tuple(infeasible_summary)
        or ("No infeasible interventions or rejected redistribution routes.",),
        procurement_needs_summary=proc_summary,
        unresolved_shortages_summary=unresolved_summary,
        limiting_assumptions=limiting,
    )
