import datetime
import math
from dataclasses import dataclass

from app.engine.digital_twin.constants import (
    CONSERVATION_TOLERANCE,
    ENGINE_VERSION,
)
from app.engine.digital_twin.demand_overlay import (
    ScenarioDemandPoint,
    build_demand_schedule,
)
from app.engine.digital_twin.disruption import (
    build_facility_disruption_map,
    build_transport_disruption_map,
    resolve_facility_day_status,
    resolve_inbound_shipments_with_delays,
    resolve_route_day_status,
)
from app.engine.digital_twin.domain import (
    ExpiryEventRecord,
    FacilityTimelineEntry,
    MedicineTimelineEntry,
    ProcurementActivityRecord,
    RouteDisruptionEventRecord,
    ShortageEventRecord,
    TransferActivityRecord,
    UnresolvedShortageRecord,
)
from app.engine.digital_twin.event_scheduler import ScheduledScenarioPlan
from app.engine.digital_twin.events import (
    InventoryDisruptionEvent,
    SupplierDelayEvent,
    TransportDisruptionEvent,
)
from app.engine.digital_twin.intervention import (
    HypotheticalProcurementIntervention,
    HypotheticalTransferIntervention,
)
from app.engine.digital_twin.scenario import SimulationConfiguration
from app.engine.digital_twin.snapshot import DigitalTwinSnapshot
from app.engine.digital_twin.validation import DigitalTwinInvariantError
from app.engine.digital_twin.virtual_state import (
    DailyPairLedger,
    PendingVirtualArrival,
    VirtualSupplyState,
)
from app.engine.forecasting.domain import (
    ConfidenceStatus,
    FacilityInfo,
    ForecastResponse,
    RiskTier,
)
from app.engine.forecasting.risk import calculate_days_of_cover, classify_risk
from app.engine.procurement.domain import (
    ProcurementFacilityMedicineInput,
    ProcurementNetworkInput,
    ProcurementNetworkSummary,
    SupplierOption,
)
from app.engine.procurement.service import (
    extract_proposals_for_facility_medicine,
    plan_network_procurement,
)
from app.engine.redistribution.domain import (
    ConfirmedInboundShipment,
    HistoricalConsumptionSeries,
    RedistributionInput,
    RedistributionSummary,
    SafetyStockOverride,
    SafetyStockStatus,
    TransitLink,
)
from app.engine.redistribution.safety_stock import calculate_safety_stock
from app.engine.redistribution.service import plan_redistribution


@dataclass(frozen=True, slots=True)
class KernelExecutionOutput:
    """Raw deterministic execution artifacts produced for baseline or scenario."""

    scenario_id: str
    snapshot_fingerprint: str
    simulation_start_date: datetime.date
    simulation_end_date: datetime.date
    facilities_analysed: int
    medicines_analysed: int
    adjusted_forecasts: dict[tuple[str, str], ForecastResponse]
    redistribution_summary: RedistributionSummary | None
    procurement_summary: ProcurementNetworkSummary | None
    facility_timeline: tuple[FacilityTimelineEntry, ...]
    medicine_timeline: tuple[MedicineTimelineEntry, ...]
    route_disruption_history: tuple[RouteDisruptionEventRecord, ...]
    shortage_events: tuple[ShortageEventRecord, ...]
    expiry_events: tuple[ExpiryEventRecord, ...]
    transfer_activity: tuple[TransferActivityRecord, ...]
    procurement_activity: tuple[ProcurementActivityRecord, ...]
    unresolved_shortages: tuple[UnresolvedShortageRecord, ...]
    event_ledger: tuple[str, ...]
    total_unmet_demand_units: float
    total_unmet_demand_days: int
    earliest_projected_stockout_date: datetime.date | None
    projected_expiry_wastage_units: float
    at_risk_batch_count: int
    blocked_route_count: int
    delayed_delivery_count: int
    donor_safety_violation_count: int
    data_quality_warning_count: int
    demand_change_notes: tuple[str, ...]
    delivery_change_notes: tuple[str, ...]
    route_change_notes: tuple[str, ...]


def _build_scenario_transit_links(
    *,
    snapshot: DigitalTwinSnapshot,
    transport_map: dict[tuple[str, datetime.date], TransportDisruptionEvent],
    sim_start: datetime.date,
    sim_end: datetime.date,
) -> tuple[TransitLink, ...]:
    """Adjust TransitLinks reflectively for Module 03 scenario-level evaluation."""
    if not transport_map:
        return snapshot.transit_links

    adjusted: list[TransitLink] = []
    days = (sim_end - sim_start).days + 1
    for link in sorted(snapshot.transit_links, key=lambda x: x.link_id):
        all_blocked = True
        max_delay = 0
        min_cap = link.max_units
        for off in range(days):
            dt = sim_start + datetime.timedelta(days=off)
            ev = transport_map.get((link.link_id, dt))
            if ev is None:
                all_blocked = False
            else:
                if not ev.route_blocked:
                    all_blocked = False
                max_delay = max(max_delay, ev.additional_transit_days)
                min_cap = min(min_cap, math.floor(link.max_units * ev.capacity_multiplier))
        if all_blocked or min_cap <= 0:
            continue
        adjusted.append(
            TransitLink(
                link_id=link.link_id,
                from_facility_id=link.from_facility_id,
                to_facility_id=link.to_facility_id,
                transit_days=link.transit_days + max_delay,
                max_units=min_cap,
            )
        )
    return tuple(adjusted)


def _check_donor_safety_for_intervention(
    *,
    state: VirtualSupplyState,
    iv: HypotheticalTransferIntervention,
    dispatch_date: datetime.date,
    snapshot: DigitalTwinSnapshot,
    adjusted_forecasts: dict[tuple[str, str], ForecastResponse],
    demand_schedule: dict[tuple[str, str, datetime.date], ScenarioDemandPoint],
    histories_by_pair: dict[tuple[str, str], HistoricalConsumptionSeries],
    overrides_by_pair: dict[tuple[str, str], SafetyStockOverride],
    config: SimulationConfiguration,
) -> tuple[bool, str]:
    """Enforce Module 03 donor protected reserve & post-transfer safety stock thresholds."""
    pair = (iv.from_facility_id, iv.medicine_id)
    donor_usable = state.usable_stock_for_pair(iv.from_facility_id, iv.medicine_id, dispatch_date)
    if donor_usable + CONSERVATION_TOLERANCE < float(iv.quantity):
        return False, "INSUFFICIENT_DONOR_STOCK"

    fc = adjusted_forecasts.get(pair)
    if fc is None or fc.confidence_status == ConfidenceStatus.INSUFFICIENT_DATA:
        return False, "DONOR_FORECAST_INSUFFICIENT"

    rcfg = config.redistribution_config
    hist = histories_by_pair.get(pair)
    safety = calculate_safety_stock(
        facility_id=iv.from_facility_id,
        medicine_id=iv.medicine_id,
        as_of_date=snapshot.metadata.as_of_date,
        historical_records=hist.records if hist is not None else None,
        z_score=rcfg.safety_stock_z_score,
        protection_horizon_days=rcfg.donor_protection_horizon_days,
        min_observations=rcfg.min_safety_stock_observations,
        override=overrides_by_pair.get(pair),
    )
    if safety.status == SafetyStockStatus.UNKNOWN or safety.safety_stock_units is None:
        return False, "DONOR_SAFETY_STOCK_UNKNOWN"

    prot_demand = 0.0
    for off in range(rcfg.donor_protection_horizon_days):
        dt = dispatch_date + datetime.timedelta(days=off)
        pt = demand_schedule.get((iv.from_facility_id, iv.medicine_id, dt))
        if pt is not None:
            prot_demand += pt.scenario_predicted_units
        elif fc.forecast_daily_demand is not None:
            prot_demand += fc.forecast_daily_demand

    protected_reserve = max(float(safety.safety_stock_units), prot_demand)
    remaining_after = donor_usable - float(iv.quantity)
    if remaining_after + CONSERVATION_TOLERANCE < protected_reserve:
        return False, "DONOR_SAFETY_RESERVE_VIOLATED"

    avg_daily = fc.forecast_daily_demand
    if avg_daily is not None and avg_daily > 0.0:
        post_doc = calculate_days_of_cover(math.floor(remaining_after), avg_daily)
        if classify_risk(post_doc) in (RiskTier.CRITICAL, RiskTier.HIGH):
            return False, "DONOR_POST_TRANSFER_AT_RISK"

    return True, "FEASIBLE_EXECUTED"


def execute_simulation_kernel(
    *,
    snapshot: DigitalTwinSnapshot,
    scenario_id: str,
    plan: ScheduledScenarioPlan,
    configuration: SimulationConfiguration,
) -> KernelExecutionOutput:
    """Execute deterministic 8-step discrete-event simulation on isolated virtual state."""
    sim_start = plan.simulation_start_date
    sim_end = plan.simulation_end_date
    ordered_events = plan.ordered_events
    ordered_interventions = plan.ordered_interventions
    snap_fp = snapshot.metadata.snapshot_fingerprint

    fac_ids = tuple(sorted(f.facility_id for f in snapshot.facilities))
    med_by_id = {m.medicine_id: m for m in snapshot.medicines}
    sup_by_id: dict[str, SupplierOption] = {s.supplier_id: s for s in snapshot.suppliers}
    link_by_id = {t.link_id: t for t in snapshot.transit_links}
    histories_by_pair = {(h.facility_id, h.medicine_id): h for h in snapshot.consumption_histories}
    overrides_by_pair = {(o.facility_id, o.medicine_id): o for o in snapshot.safety_stock_overrides}
    all_pairs = tuple(sorted((fc.facility_id, fc.medicine_id) for fc in snapshot.forecasts))

    # Build isolated state and event maps
    state = VirtualSupplyState.from_snapshot_batches(
        as_of_date=snapshot.metadata.as_of_date,
        batches=snapshot.batches,
        all_pairs=all_pairs,
    )
    fac_dis_map = build_facility_disruption_map(ordered_events)
    trans_dis_map = build_transport_disruption_map(ordered_events)
    demand_schedule, adjusted_forecasts = build_demand_schedule(
        snapshot=snapshot,
        ordered_events=ordered_events,
        sim_start=sim_start,
        sim_end=sim_end,
        conflict_policy=configuration.demand_overlay_conflict_policy,
    )

    inbound_arrivals, delayed_delivery_count, scenario_inbounds, delivery_notes = (
        resolve_inbound_shipments_with_delays(
            as_of_date=snapshot.metadata.as_of_date,
            inbound_shipments=snapshot.inbound_shipments,
            ordered_events=ordered_events,
        )
    )
    state.pending_arrivals.extend(inbound_arrivals)

    supplier_unavail_delays: dict[str, tuple[datetime.date, int]] = {
        ev.supplier_id: (ev.effective_date, ev.additional_delay_days)
        for ev in ordered_events
        if isinstance(ev, SupplierDelayEvent) and ev.supplier_unavailable
    }
    inv_events_by_date: dict[datetime.date, list[InventoryDisruptionEvent]] = {}
    for ev in ordered_events:
        if isinstance(ev, InventoryDisruptionEvent):
            inv_events_by_date.setdefault(ev.effective_date, []).append(ev)

    xfer_iv_by_date: dict[datetime.date, list[HypotheticalTransferIntervention]] = {}
    proc_iv_by_date: dict[datetime.date, list[HypotheticalProcurementIntervention]] = {}
    for iv in ordered_interventions:
        if isinstance(iv, HypotheticalTransferIntervention):
            xfer_iv_by_date.setdefault(iv.scheduled_dispatch_date, []).append(iv)
        else:
            proc_iv_by_date.setdefault(iv.assumed_order_date, []).append(iv)

    facility_timeline: list[FacilityTimelineEntry] = []
    medicine_timeline: list[MedicineTimelineEntry] = []
    route_disruption_history: list[RouteDisruptionEventRecord] = []
    shortage_events: list[ShortageEventRecord] = []
    expiry_events: list[ExpiryEventRecord] = []
    transfer_activity: list[TransferActivityRecord] = []
    procurement_activity: list[ProcurementActivityRecord] = []
    event_ledger: list[str] = []

    applied_route_delay_to_ship: set[tuple[str, str]] = set()
    blocked_link_ids: set[str] = set()
    donor_safety_violations = 0
    first_shortage_by_pair: dict[tuple[str, str], datetime.date] = {}
    unmet_days_by_pair: dict[tuple[str, str], int] = {p: 0 for p in all_pairs}
    unmet_days_global: set[datetime.date] = set()
    demand_change_notes: list[str] = []
    route_change_notes_set: set[str] = set()

    total_days = (sim_end - sim_start).days + 1
    for day_idx in range(total_days):
        curr_date = sim_start + datetime.timedelta(days=day_idx)

        # Snapshot start-of-day usable stock per pair before Step 1 mutations
        pair_openings: dict[tuple[str, str], float] = {
            pair: state.usable_stock_for_pair(pair[0], pair[1], curr_date) for pair in all_pairs
        }
        pair_arrived_today: dict[tuple[str, str], float] = {pair: 0.0 for pair in all_pairs}
        pair_expired_on_arrival: dict[tuple[str, str], float] = {pair: 0.0 for pair in all_pairs}
        pair_outbound_today: dict[tuple[str, str], float] = {pair: 0.0 for pair in all_pairs}
        pair_removed_today: dict[tuple[str, str], float] = {pair: 0.0 for pair in all_pairs}
        pair_wasted_today: dict[tuple[str, str], float] = {pair: 0.0 for pair in all_pairs}
        pair_consumed_today: dict[tuple[str, str], float] = {pair: 0.0 for pair in all_pairs}
        pair_unmet_today: dict[tuple[str, str], float] = {pair: 0.0 for pair in all_pairs}
        pair_expected_today: dict[tuple[str, str], float] = {pair: 0.0 for pair in all_pairs}

        # STEP 1 — DAY START: Facility & route statuses + hypothetical inventory removals
        fac_status_today = {
            fid: resolve_facility_day_status(
                facility_id=fid, date=curr_date, disruption_map=fac_dis_map
            )
            for fid in fac_ids
        }
        route_status_today = {
            lid: resolve_route_day_status(link=link, date=curr_date, disruption_map=trans_dis_map)
            for lid, link in sorted(link_by_id.items())
        }
        for lid, rstat in route_status_today.items():
            if rstat.disruption_event_id is not None:
                route_disruption_history.append(
                    RouteDisruptionEventRecord(
                        date=curr_date,
                        event_id=rstat.disruption_event_id,
                        transit_link_id=lid,
                        from_facility_id=rstat.link.from_facility_id,
                        to_facility_id=rstat.link.to_facility_id,
                        route_blocked=rstat.route_blocked,
                        effective_transit_days=rstat.effective_transit_days,
                        effective_max_units=rstat.effective_max_units,
                    )
                )
                if rstat.route_blocked:
                    blocked_link_ids.add(lid)
                route_change_notes_set.add(
                    f"Route {lid} ({rstat.link.from_facility_id}->{rstat.link.to_facility_id}): "
                    f"blocked={rstat.route_blocked}, transit_days={rstat.effective_transit_days}, "
                    f"max_units={rstat.effective_max_units}."
                )

        for inv_ev in inv_events_by_date.get(curr_date, []):
            removed = state.remove_virtual_inventory(
                facility_id=inv_ev.facility_id,
                medicine_id=inv_ev.medicine_id,
                quantity_removed=inv_ev.quantity_removed,
                date=curr_date,
                batch_id=inv_ev.batch_id,
            )
            pair_removed_today[(inv_ev.facility_id, inv_ev.medicine_id)] += removed
            event_ledger.append(
                f"{curr_date.isoformat()} [{inv_ev.synthetic_label}] Removed "
                f"{inv_ev.quantity_removed} virtual units of {inv_ev.medicine_id} at "
                f"{inv_ev.facility_id} ({inv_ev.reason})."
            )

        # STEP 2 — INBOUND ARRIVALS: Apply in-transit transport disruptions & credit open arrivals
        for arr in state.pending_arrivals:
            if (
                not arr.arrived
                and arr.link_id is not None
                and arr.effective_arrival_date >= curr_date
            ):
                in_transit_rstat = route_status_today.get(arr.link_id)
                if in_transit_rstat is not None and in_transit_rstat.affects_in_transit_shipments:
                    if (
                        in_transit_rstat.disruption_event_id is not None
                        and (arr.shipment_id, in_transit_rstat.disruption_event_id)
                        not in applied_route_delay_to_ship
                        and in_transit_rstat.additional_transit_days > 0
                    ):
                        applied_route_delay_to_ship.add(
                            (arr.shipment_id, in_transit_rstat.disruption_event_id)
                        )
                        arr.effective_arrival_date += datetime.timedelta(
                            days=in_transit_rstat.additional_transit_days
                        )
                        event_ledger.append(
                            f"{curr_date.isoformat()} In-transit shipment {arr.shipment_id} "
                            f"delayed to {arr.effective_arrival_date.isoformat()} by "
                            f"{in_transit_rstat.disruption_event_id}."
                        )
                    if in_transit_rstat.route_blocked and arr.effective_arrival_date <= curr_date:
                        arr.effective_arrival_date = curr_date + datetime.timedelta(days=1)

            if not arr.arrived and arr.effective_arrival_date <= curr_date:
                dest_stat = fac_status_today[arr.to_facility_id]
                if not dest_stat.can_receive_shipments:
                    arr.deferred_due_to_outage = True
                    continue
                arr.arrived = True
                wasted_arr = state.add_arrived_batch(arrival=arr, arrival_date=curr_date)
                pair = (arr.to_facility_id, arr.medicine_id)
                pair_arrived_today[pair] += float(arr.quantity)
                if wasted_arr > CONSERVATION_TOLERANCE:
                    pair_expired_on_arrival[pair] += wasted_arr
                    expiry_events.append(
                        ExpiryEventRecord(
                            date=curr_date,
                            facility_id=arr.to_facility_id,
                            medicine_id=arr.medicine_id,
                            batch_id=f"{arr.batch_id}@{arr.shipment_id}",
                            wasted_units=wasted_arr,
                        )
                    )
                event_ledger.append(
                    f"{curr_date.isoformat()} Arrival {arr.shipment_id} ({arr.origin_type}) "
                    f"+{arr.quantity} {arr.medicine_id} at {arr.to_facility_id}."
                )

        # STEP 3 — VIRTUAL INTERVENTIONS
        for iv in xfer_iv_by_date.get(curr_date, []):
            rstat = route_status_today[iv.link_id]
            orig_stat = fac_status_today[iv.from_facility_id]
            med = med_by_id[iv.medicine_id]
            if not orig_stat.can_dispatch_shipments:
                transfer_activity.append(
                    TransferActivityRecord(
                        intervention_id=iv.intervention_id,
                        source_proposal_id=iv.source_proposal_id,
                        from_facility_id=iv.from_facility_id,
                        to_facility_id=iv.to_facility_id,
                        medicine_id=iv.medicine_id,
                        batch_id=iv.batch_id,
                        link_id=iv.link_id,
                        quantity=iv.quantity,
                        dispatch_date=curr_date,
                        expected_arrival_date=curr_date,
                        batch_expiry_date=snapshot.metadata.as_of_date,
                        executed=False,
                        status_reason="ORIGIN_DISPATCH_UNAVAILABLE",
                    )
                )
                continue
            if rstat.route_blocked:
                transfer_activity.append(
                    TransferActivityRecord(
                        intervention_id=iv.intervention_id,
                        source_proposal_id=iv.source_proposal_id,
                        from_facility_id=iv.from_facility_id,
                        to_facility_id=iv.to_facility_id,
                        medicine_id=iv.medicine_id,
                        batch_id=iv.batch_id,
                        link_id=iv.link_id,
                        quantity=iv.quantity,
                        dispatch_date=curr_date,
                        expected_arrival_date=curr_date,
                        batch_expiry_date=snapshot.metadata.as_of_date,
                        executed=False,
                        status_reason="ROUTE_BLOCKED",
                    )
                )
                continue

            used_cap = state.route_usage_by_date.get((iv.link_id, curr_date), 0)
            if used_cap + iv.quantity > rstat.effective_max_units:
                transfer_activity.append(
                    TransferActivityRecord(
                        intervention_id=iv.intervention_id,
                        source_proposal_id=iv.source_proposal_id,
                        from_facility_id=iv.from_facility_id,
                        to_facility_id=iv.to_facility_id,
                        medicine_id=iv.medicine_id,
                        batch_id=iv.batch_id,
                        link_id=iv.link_id,
                        quantity=iv.quantity,
                        dispatch_date=curr_date,
                        expected_arrival_date=curr_date,
                        batch_expiry_date=snapshot.metadata.as_of_date,
                        executed=False,
                        status_reason="ROUTE_CAPACITY_EXCEEDED",
                    )
                )
                continue

            safe_ok, safety_reason = _check_donor_safety_for_intervention(
                state=state,
                iv=iv,
                dispatch_date=curr_date,
                snapshot=snapshot,
                adjusted_forecasts=adjusted_forecasts,
                demand_schedule=demand_schedule,
                histories_by_pair=histories_by_pair,
                overrides_by_pair=overrides_by_pair,
                config=configuration,
            )
            if not safe_ok:
                if safety_reason in (
                    "DONOR_SAFETY_RESERVE_VIOLATED",
                    "DONOR_POST_TRANSFER_AT_RISK",
                ):
                    donor_safety_violations += 1
                transfer_activity.append(
                    TransferActivityRecord(
                        intervention_id=iv.intervention_id,
                        source_proposal_id=iv.source_proposal_id,
                        from_facility_id=iv.from_facility_id,
                        to_facility_id=iv.to_facility_id,
                        medicine_id=iv.medicine_id,
                        batch_id=iv.batch_id,
                        link_id=iv.link_id,
                        quantity=iv.quantity,
                        dispatch_date=curr_date,
                        expected_arrival_date=curr_date,
                        batch_expiry_date=snapshot.metadata.as_of_date,
                        executed=False,
                        status_reason=safety_reason,
                    )
                )
                continue

            target_batch = next(
                (
                    b
                    for b in state.batches_by_pair.get((iv.from_facility_id, iv.medicine_id), [])
                    if (b.batch_id == iv.batch_id or b.source_batch_reference == iv.batch_id)
                    and b.expiry_date >= curr_date
                    and b.remaining_quantity + CONSERVATION_TOLERANCE >= float(iv.quantity)
                ),
                None,
            )
            arrival_dt = curr_date + datetime.timedelta(days=rstat.effective_transit_days)
            if target_batch is None:
                transfer_activity.append(
                    TransferActivityRecord(
                        intervention_id=iv.intervention_id,
                        source_proposal_id=iv.source_proposal_id,
                        from_facility_id=iv.from_facility_id,
                        to_facility_id=iv.to_facility_id,
                        medicine_id=iv.medicine_id,
                        batch_id=iv.batch_id,
                        link_id=iv.link_id,
                        quantity=iv.quantity,
                        dispatch_date=curr_date,
                        expected_arrival_date=arrival_dt,
                        batch_expiry_date=snapshot.metadata.as_of_date,
                        executed=False,
                        status_reason="DONOR_BATCH_UNAVAILABLE",
                    )
                )
                continue

            rem_shelf = (target_batch.expiry_date - arrival_dt).days
            if rem_shelf < med.minimum_remaining_shelf_life_for_transfer:
                transfer_activity.append(
                    TransferActivityRecord(
                        intervention_id=iv.intervention_id,
                        source_proposal_id=iv.source_proposal_id,
                        from_facility_id=iv.from_facility_id,
                        to_facility_id=iv.to_facility_id,
                        medicine_id=iv.medicine_id,
                        batch_id=iv.batch_id,
                        link_id=iv.link_id,
                        quantity=iv.quantity,
                        dispatch_date=curr_date,
                        expected_arrival_date=arrival_dt,
                        batch_expiry_date=target_batch.expiry_date,
                        executed=False,
                        status_reason="INSUFFICIENT_SHELF_LIFE_ON_ARRIVAL",
                    )
                )
                continue

            batch_exp = state.dispatch_from_batch(
                facility_id=iv.from_facility_id,
                medicine_id=iv.medicine_id,
                batch_id=iv.batch_id,
                quantity=iv.quantity,
                date=curr_date,
            )
            state.route_usage_by_date[(iv.link_id, curr_date)] = used_cap + iv.quantity
            pair_outbound_today[(iv.from_facility_id, iv.medicine_id)] += float(iv.quantity)
            state.pending_arrivals.append(
                PendingVirtualArrival(
                    shipment_id=f"VTRF-{iv.intervention_id}",
                    from_facility_id=iv.from_facility_id,
                    to_facility_id=iv.to_facility_id,
                    medicine_id=iv.medicine_id,
                    batch_id=iv.batch_id,
                    source_batch_reference=iv.batch_id,
                    quantity=iv.quantity,
                    original_arrival_date=curr_date
                    + datetime.timedelta(days=rstat.link.transit_days),
                    effective_arrival_date=arrival_dt,
                    expiry_date=batch_exp,
                    origin_type="HYPOTHETICAL_TRANSFER",
                    is_hypothetical=True,
                    link_id=iv.link_id,
                )
            )
            transfer_activity.append(
                TransferActivityRecord(
                    intervention_id=iv.intervention_id,
                    source_proposal_id=iv.source_proposal_id,
                    from_facility_id=iv.from_facility_id,
                    to_facility_id=iv.to_facility_id,
                    medicine_id=iv.medicine_id,
                    batch_id=iv.batch_id,
                    link_id=iv.link_id,
                    quantity=iv.quantity,
                    dispatch_date=curr_date,
                    expected_arrival_date=arrival_dt,
                    batch_expiry_date=batch_exp,
                    executed=True,
                    status_reason="EXECUTED_HYPOTHETICAL_TRANSFER",
                )
            )
            event_ledger.append(
                f"{curr_date.isoformat()} [HYPOTHETICAL TRANSFER] {iv.from_facility_id} -> "
                f"{iv.to_facility_id} qty={iv.quantity} {iv.medicine_id} "
                f"arriving {arrival_dt.isoformat()}."
            )

        for piv in proc_iv_by_date.get(curr_date, []):
            sup = sup_by_id[piv.supplier_id]
            extra_sup_delay = 0
            unavail = supplier_unavail_delays.get(piv.supplier_id)
            if unavail is not None and curr_date >= unavail[0]:
                extra_sup_delay = unavail[1]
            base_arr = piv.assumed_delivery_date or (
                curr_date + datetime.timedelta(days=sup.lead_time_days)
            )
            eff_arr = base_arr + datetime.timedelta(days=extra_sup_delay)
            sl_days = (
                piv.guaranteed_min_shelf_life_days or sup.minimum_shelf_life_on_delivery or 180
            )
            exp_dt = piv.expected_batch_expiry_date or (eff_arr + datetime.timedelta(days=sl_days))
            state.pending_arrivals.append(
                PendingVirtualArrival(
                    shipment_id=f"VPRC-{piv.intervention_id}",
                    from_facility_id=None,
                    to_facility_id=piv.facility_id,
                    medicine_id=piv.medicine_id,
                    batch_id=f"HYP-PO-{piv.intervention_id}",
                    source_batch_reference=piv.intervention_id,
                    quantity=piv.quantity,
                    original_arrival_date=base_arr,
                    effective_arrival_date=eff_arr,
                    expiry_date=exp_dt,
                    origin_type="HYPOTHETICAL_PROCUREMENT",
                    is_hypothetical=True,
                    link_id=None,
                )
            )
            procurement_activity.append(
                ProcurementActivityRecord(
                    intervention_id=piv.intervention_id,
                    source_suggestion_id=piv.source_suggestion_id,
                    facility_id=piv.facility_id,
                    medicine_id=piv.medicine_id,
                    supplier_id=piv.supplier_id,
                    quantity=piv.quantity,
                    assumed_order_date=curr_date,
                    effective_arrival_date=eff_arr,
                    expected_expiry_date=exp_dt,
                )
            )
            event_ledger.append(
                f"{curr_date.isoformat()} [HYPOTHETICAL PROCUREMENT] {piv.supplier_id} -> "
                f"{piv.facility_id} qty={piv.quantity} {piv.medicine_id} "
                f"arriving {eff_arr.isoformat()}."
            )

        # STEP 4, 5, 6 — DEMAND, FEFO CONSUMPTION & UNMET DEMAND
        for pair in all_pairs:
            fac_id, med_id = pair
            dpt = demand_schedule[(fac_id, med_id, curr_date)]
            expected = dpt.scenario_predicted_units
            pair_expected_today[pair] = expected
            if abs(dpt.multiplier_applied - 1.0) > 1e-6:
                demand_change_notes.append(
                    f"{curr_date.isoformat()} ({fac_id}, {med_id}) "
                    f"mult={dpt.multiplier_applied:.2f}"
                )

            fstat = fac_status_today[fac_id]
            if fstat.dispensing_available:
                consumed, unmet = state.consume_fefo(
                    facility_id=fac_id,
                    medicine_id=med_id,
                    demand_units=expected,
                    date=curr_date,
                )
            else:
                consumed = 0.0
                unmet = expected
                state.cumulative_unmet_by_pair[pair] = (
                    state.cumulative_unmet_by_pair.get(pair, 0.0) + unmet
                )

            pair_consumed_today[pair] = consumed
            pair_unmet_today[pair] = unmet
            if unmet > CONSERVATION_TOLERANCE:
                first_shortage_by_pair.setdefault(pair, curr_date)
                unmet_days_by_pair[pair] = unmet_days_by_pair.get(pair, 0) + 1
                unmet_days_global.add(curr_date)
                closing_now = state.usable_stock_for_pair(fac_id, med_id, curr_date)
                shortage_events.append(
                    ShortageEventRecord(
                        date=curr_date,
                        facility_id=fac_id,
                        medicine_id=med_id,
                        expected_demand=expected,
                        consumed_units=consumed,
                        unmet_demand_units=unmet,
                        closing_usable_stock=closing_now,
                    )
                )

        # STEP 7 — END-OF-DAY EXPIRY
        for pair in all_pairs:
            fac_id, med_id = pair
            expired_list = state.expire_end_of_day(
                facility_id=fac_id, medicine_id=med_id, date=curr_date
            )
            wasted_today = sum(item[1] for item in expired_list)
            pair_wasted_today[pair] = wasted_today
            for batch_id_exp, qty_exp, _exp_dt in expired_list:
                expiry_events.append(
                    ExpiryEventRecord(
                        date=curr_date,
                        facility_id=fac_id,
                        medicine_id=med_id,
                        batch_id=batch_id_exp,
                        wasted_units=qty_exp,
                    )
                )

        # STEP 8 — DAILY CONSERVATION & TIMELINES
        today_by_fac: dict[str, list[DailyPairLedger]] = {fid: [] for fid in fac_ids}
        today_by_med: dict[str, list[DailyPairLedger]] = {mid: [] for mid in med_by_id}
        for pair in all_pairs:
            fac_id, med_id = pair
            closing = state.usable_stock_for_pair(fac_id, med_id, curr_date)
            expected_closing = (
                pair_openings[pair]
                + pair_arrived_today[pair]
                - pair_expired_on_arrival[pair]
                - pair_consumed_today[pair]
                - pair_wasted_today[pair]
                - pair_outbound_today[pair]
                - pair_removed_today[pair]
            )
            if abs(closing - expected_closing) > 1e-4:
                raise DigitalTwinInvariantError(
                    f"Pair conservation failed on {curr_date.isoformat()} for {pair}: "
                    f"closing={closing:.6f}, expected={expected_closing:.6f}."
                )
            ledger_row = DailyPairLedger(
                date=curr_date,
                facility_id=fac_id,
                medicine_id=med_id,
                opening_usable=pair_openings[pair],
                arrivals_received=pair_arrived_today[pair],
                expected_demand=pair_expected_today[pair],
                consumed_units=pair_consumed_today[pair],
                unmet_demand=pair_unmet_today[pair],
                expired_wastage=pair_wasted_today[pair] + pair_expired_on_arrival[pair],
                outbound_transferred=pair_outbound_today[pair],
                disruption_removed=pair_removed_today[pair],
                closing_usable=closing,
            )
            state.daily_ledgers.append(ledger_row)
            today_by_fac[fac_id].append(ledger_row)
            today_by_med[med_id].append(ledger_row)

        state.verify_global_conservation(curr_date)

        # Aggregate daily facility & medicine timelines for Module 08
        for fid in fac_ids:
            fstat = fac_status_today[fid]
            f_ledgers = today_by_fac[fid]
            facility_timeline.append(
                FacilityTimelineEntry(
                    date=curr_date,
                    facility_id=fid,
                    total_usable_stock_closing=sum(row.closing_usable for row in f_ledgers),
                    total_expected_demand=sum(row.expected_demand for row in f_ledgers),
                    total_consumed_units=sum(row.consumed_units for row in f_ledgers),
                    total_unmet_demand=sum(row.unmet_demand for row in f_ledgers),
                    total_expired_wastage=sum(row.expired_wastage for row in f_ledgers),
                    outbound_transfer_units=sum(row.outbound_transferred for row in f_ledgers),
                    inbound_arrived_units=sum(row.arrivals_received for row in f_ledgers),
                    receiving_available=fstat.can_receive_shipments,
                    dispatch_available=fstat.can_dispatch_shipments,
                    dispensing_available=fstat.dispensing_available,
                )
            )
        for mid in sorted(med_by_id):
            m_ledgers = today_by_med[mid]
            medicine_timeline.append(
                MedicineTimelineEntry(
                    date=curr_date,
                    medicine_id=mid,
                    total_usable_stock_closing=sum(row.closing_usable for row in m_ledgers),
                    total_expected_demand=sum(row.expected_demand for row in m_ledgers),
                    total_consumed_units=sum(row.consumed_units for row in m_ledgers),
                    total_unmet_demand=sum(row.unmet_demand for row in m_ledgers),
                    total_expired_wastage=sum(row.expired_wastage for row in m_ledgers),
                )
            )

    # Module 03 & 04 downstream network recalculation using scenario-adjusted facts
    redistribution_summary: RedistributionSummary | None = None
    procurement_summary: ProcurementNetworkSummary | None = None
    if configuration.recalculate_network_intelligence:
        scenario_links = _build_scenario_transit_links(
            snapshot=snapshot,
            transport_map=dict(trans_dis_map),
            sim_start=sim_start,
            sim_end=sim_end,
        )
        confirmed_for_m03 = tuple(
            ConfirmedInboundShipment(
                shipment_id=s.inbound_id,
                to_facility_id=s.facility_id,
                medicine_id=s.medicine_id,
                quantity=s.quantity,
                arrival_date=max(snapshot.metadata.as_of_date, s.expected_arrival_date),
                expiry_date=max(
                    s.expected_batch_expiry_date or s.expected_arrival_date,
                    max(snapshot.metadata.as_of_date, s.expected_arrival_date),
                ),
            )
            for s in scenario_inbounds
            if s.status.value in ("CONFIRMED", "APPROVED", "IN_TRANSIT")
            and s.expected_arrival_date >= snapshot.metadata.as_of_date
        )
        # Recompute scenario redistribution when forecast horizons cover protection/target windows
        try:
            redistribution_summary = plan_redistribution(
                RedistributionInput(
                    as_of_date=snapshot.metadata.as_of_date,
                    facilities=snapshot.facilities,
                    medicines=snapshot.medicines,
                    batches=snapshot.batches,
                    forecasts=tuple(adjusted_forecasts[p] for p in all_pairs),
                    expiry_summaries=(),
                    transit_links=scenario_links,
                    consumption_histories=snapshot.consumption_histories,
                    safety_stock_overrides=snapshot.safety_stock_overrides,
                    confirmed_inbound_shipments=confirmed_for_m03,
                    config=configuration.redistribution_config,
                )
            )
        except ValueError:
            redistribution_summary = None

        proc_items: list[ProcurementFacilityMedicineInput] = []
        fac_info_map = {
            f.facility_id: FacilityInfo(facility_id=f.facility_id, facility_name=f.facility_name)
            for f in snapshot.facilities
        }
        for pair in all_pairs:
            fac_id, med_id = pair
            pair_batches = tuple(
                b for b in snapshot.batches if b.facility_id == fac_id and b.medicine_id == med_id
            )
            pair_sups = tuple(s for s in snapshot.suppliers if s.medicine_id == med_id)
            pair_inbounds = tuple(
                s for s in scenario_inbounds if s.facility_id == fac_id and s.medicine_id == med_id
            )
            pair_props = (
                extract_proposals_for_facility_medicine(
                    redistribution_summary=redistribution_summary,
                    facility_id=fac_id,
                    medicine_id=med_id,
                )
                if redistribution_summary is not None
                else ()
            )
            hist_series = histories_by_pair.get(pair)
            proc_items.append(
                ProcurementFacilityMedicineInput(
                    facility=fac_info_map[fac_id],
                    medicine=med_by_id[med_id],
                    forecast=adjusted_forecasts[pair],
                    batches=pair_batches,
                    suppliers=pair_sups,
                    inbound_shipments=pair_inbounds,
                    transfer_proposals=pair_props,
                    historical_records=hist_series.records if hist_series is not None else (),
                    safety_stock_override=overrides_by_pair.get(pair),
                    config=configuration.procurement_config,
                )
            )
        if proc_items:
            try:
                procurement_summary = plan_network_procurement(
                    ProcurementNetworkInput(
                        as_of_date=snapshot.metadata.as_of_date,
                        items=tuple(proc_items),
                    )
                )
            except ValueError:
                procurement_summary = None

    unresolved_shortages: list[UnresolvedShortageRecord] = []
    for pair in all_pairs:
        unmet_pair = state.cumulative_unmet_by_pair.get(pair, 0.0)
        if unmet_pair > CONSERVATION_TOLERANCE:
            fc = adjusted_forecasts[pair]
            unresolved_shortages.append(
                UnresolvedShortageRecord(
                    facility_id=pair[0],
                    medicine_id=pair[1],
                    first_shortage_date=first_shortage_by_pair.get(pair),
                    total_unmet_demand_units=unmet_pair,
                    unmet_demand_days=unmet_days_by_pair.get(pair, 0),
                    closing_usable_stock=state.usable_stock_for_pair(pair[0], pair[1], sim_end),
                    scenario_risk_tier=fc.risk_tier,
                    confidence_status=fc.confidence_status,
                )
            )

    at_risk_batch_count = sum(
        1 for v in state.cumulative_wastage_by_batch.values() if v > CONSERVATION_TOLERANCE
    )
    earliest_stockout: datetime.date | None = (
        min(first_shortage_by_pair.values()) if first_shortage_by_pair else None
    )
    warn_count = sum(len(adjusted_forecasts[p].data_quality_warnings) for p in all_pairs)

    _ = ENGINE_VERSION
    return KernelExecutionOutput(
        scenario_id=scenario_id,
        snapshot_fingerprint=snap_fp,
        simulation_start_date=sim_start,
        simulation_end_date=sim_end,
        facilities_analysed=len(snapshot.facilities),
        medicines_analysed=len(snapshot.medicines),
        adjusted_forecasts=adjusted_forecasts,
        redistribution_summary=redistribution_summary,
        procurement_summary=procurement_summary,
        facility_timeline=tuple(facility_timeline),
        medicine_timeline=tuple(medicine_timeline),
        route_disruption_history=tuple(route_disruption_history),
        shortage_events=tuple(shortage_events),
        expiry_events=tuple(expiry_events),
        transfer_activity=tuple(transfer_activity),
        procurement_activity=tuple(procurement_activity),
        unresolved_shortages=tuple(unresolved_shortages),
        event_ledger=tuple(event_ledger),
        total_unmet_demand_units=sum(state.cumulative_unmet_by_pair.values()),
        total_unmet_demand_days=len(unmet_days_global),
        earliest_projected_stockout_date=earliest_stockout,
        projected_expiry_wastage_units=state.total_wasted,
        at_risk_batch_count=at_risk_batch_count,
        blocked_route_count=len(blocked_link_ids),
        delayed_delivery_count=delayed_delivery_count,
        donor_safety_violation_count=donor_safety_violations,
        data_quality_warning_count=warn_count,
        demand_change_notes=tuple(demand_change_notes),
        delivery_change_notes=delivery_notes,
        route_change_notes=tuple(sorted(route_change_notes_set)),
    )
