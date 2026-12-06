import datetime
from dataclasses import dataclass

from app.engine.digital_twin.constants import (
    EVENT_TYPE_PRIORITY,
    INTERVENTION_TYPE_PRIORITY,
)
from app.engine.digital_twin.events import (
    DemandShockEvent,
    FacilityDemandBehavior,
    FacilityDisruptionEvent,
    InventoryDisruptionEvent,
    ScenarioEvent,
    SupplierDelayEvent,
    TransportDisruptionEvent,
)
from app.engine.digital_twin.fingerprints import compute_snapshot_fingerprint
from app.engine.digital_twin.intervention import (
    HypotheticalTransferIntervention,
    ScenarioIntervention,
)
from app.engine.digital_twin.scenario import (
    DemandOverlayConflictPolicy,
    ScenarioDefinition,
)
from app.engine.digital_twin.snapshot import DigitalTwinSnapshot
from app.engine.digital_twin.validation import DigitalTwinValidationError, ensure_unique_ids
from app.engine.procurement.domain import InboundSourceType, InboundStatus


@dataclass(frozen=True, slots=True)
class ScheduledScenarioPlan:
    """Validated and canonically ordered events and hypothetical interventions."""

    simulation_start_date: datetime.date
    simulation_end_date: datetime.date
    ordered_events: tuple[ScenarioEvent, ...]
    ordered_interventions: tuple[ScenarioIntervention, ...]


def event_ordering_key(event: ScenarioEvent) -> tuple[datetime.date, int, str]:
    """Return canonical sort key ``(effective_date, event_type_priority, event_id)``."""
    if isinstance(event, (SupplierDelayEvent, InventoryDisruptionEvent)):
        dt = event.effective_date
    else:
        dt = event.start_date
    return (dt, EVENT_TYPE_PRIORITY[event.event_kind], event.event_id)


def intervention_ordering_key(item: ScenarioIntervention) -> tuple[datetime.date, int, str]:
    """Return canonical sort key ``(date, intervention_type_priority, intervention_id)``."""
    if isinstance(item, HypotheticalTransferIntervention):
        return (
            item.scheduled_dispatch_date,
            INTERVENTION_TYPE_PRIORITY[item.intervention_kind],
            item.intervention_id,
        )
    return (
        item.assumed_order_date,
        INTERVENTION_TYPE_PRIORITY[item.intervention_kind],
        item.intervention_id,
    )


def _iter_dates(start: datetime.date, end: datetime.date) -> tuple[datetime.date, ...]:
    days = (end - start).days + 1
    return tuple(start + datetime.timedelta(days=offset) for offset in range(days))


def validate_and_schedule_scenario(
    snapshot: DigitalTwinSnapshot,
    scenario: ScenarioDefinition,
) -> ScheduledScenarioPlan:
    """Validate scenario against snapshot boundaries, entity references, and contradictions."""
    meta = snapshot.metadata
    computed_fp = compute_snapshot_fingerprint(snapshot)
    expected_fp = meta.snapshot_fingerprint or computed_fp
    if scenario.base_snapshot_id != meta.snapshot_id:
        raise DigitalTwinValidationError(
            f"Scenario base_snapshot_id {scenario.base_snapshot_id!r} does not match "
            f"snapshot {meta.snapshot_id!r}."
        )
    if scenario.base_snapshot_fingerprint != expected_fp:
        raise DigitalTwinValidationError(
            f"Scenario base_snapshot_fingerprint {scenario.base_snapshot_fingerprint!r} "
            f"does not match snapshot fingerprint {expected_fp!r}."
        )

    sim_start = scenario.simulation_start_date
    if sim_start != meta.as_of_date:
        raise DigitalTwinValidationError(
            f"Scenario simulation_start_date ({sim_start.isoformat()}) must equal snapshot "
            f"as_of_date ({meta.as_of_date.isoformat()})."
        )

    sim_end = sim_start + datetime.timedelta(days=scenario.simulation_horizon_days - 1)
    if sim_end > meta.forecast_end_date:
        raise DigitalTwinValidationError(
            f"Simulation end date ({sim_end.isoformat()}) exceeds supported snapshot forecast "
            f"coverage ({meta.forecast_end_date.isoformat()}); extrapolation is forbidden."
        )

    cfg = scenario.configuration
    if len(scenario.events) > cfg.max_events:
        raise DigitalTwinValidationError(
            f"Scenario event count ({len(scenario.events)}) exceeds bound ({cfg.max_events})."
        )
    if len(scenario.interventions) > cfg.max_interventions:
        raise DigitalTwinValidationError(
            f"Scenario intervention count ({len(scenario.interventions)}) exceeds bound "
            f"({cfg.max_interventions})."
        )

    ensure_unique_ids([ev.event_id for ev in scenario.events], "event_id")
    ensure_unique_ids([iv.intervention_id for iv in scenario.interventions], "intervention_id")

    fac_ids = {f.facility_id for f in snapshot.facilities}
    med_ids = {m.medicine_id for m in snapshot.medicines}
    sup_by_id = {s.supplier_id: s for s in snapshot.suppliers}
    link_by_id = {t.link_id: t for t in snapshot.transit_links}
    ship_by_id = {s.inbound_id: s for s in snapshot.inbound_shipments}
    batch_by_id = {b.batch_id: b for b in snapshot.batches}
    forecast_pairs = {(fc.facility_id, fc.medicine_id) for fc in snapshot.forecasts}

    demand_seen: set[tuple[str, str, datetime.date]] = set()
    facility_disruptions: dict[tuple[str, datetime.date], FacilityDisruptionEvent] = {}
    transport_disruptions: dict[tuple[str, datetime.date], TransportDisruptionEvent] = {}
    delayed_shipments: dict[str, int] = {}
    removal_totals: dict[tuple[str, str, str | None], int] = {}

    for ev in scenario.events:
        if isinstance(ev, DemandShockEvent):
            if ev.facility_id not in fac_ids or ev.medicine_id not in med_ids:
                raise DigitalTwinValidationError(
                    f"DemandShockEvent {ev.event_id!r} references unknown facility or medicine."
                )
            if (ev.facility_id, ev.medicine_id) not in forecast_pairs:
                raise DigitalTwinValidationError(
                    f"DemandShockEvent {ev.event_id!r} has no baseline forecast for "
                    f"({ev.facility_id}, {ev.medicine_id})."
                )
            if ev.demand_multiplier > cfg.max_demand_multiplier:
                raise DigitalTwinValidationError(
                    f"DemandShockEvent {ev.event_id!r} multiplier {ev.demand_multiplier} "
                    f"exceeds max_demand_multiplier={cfg.max_demand_multiplier}."
                )
            if ev.start_date < sim_start or ev.end_date > sim_end:
                raise DigitalTwinValidationError(
                    f"DemandShockEvent {ev.event_id!r} falls outside planning window "
                    f"[{sim_start.isoformat()}, {sim_end.isoformat()}]."
                )
            if cfg.demand_overlay_conflict_policy == DemandOverlayConflictPolicy.REJECT_CONFLICTS:
                for dt in _iter_dates(ev.start_date, ev.end_date):
                    key = (ev.facility_id, ev.medicine_id, dt)
                    if key in demand_seen:
                        raise DigitalTwinValidationError(
                            f"Conflicting DemandShockEvent overlays on {key} "
                            "under REJECT_CONFLICTS."
                        )
                    demand_seen.add(key)

        elif isinstance(ev, FacilityDisruptionEvent):
            if ev.facility_id not in fac_ids:
                raise DigitalTwinValidationError(
                    f"FacilityDisruptionEvent {ev.event_id!r} references unknown facility "
                    f"{ev.facility_id!r}."
                )
            if ev.start_date < sim_start or ev.end_date > sim_end:
                raise DigitalTwinValidationError(
                    f"FacilityDisruptionEvent {ev.event_id!r} falls outside planning window."
                )
            if (
                ev.demand_multiplier is not None
                and ev.demand_multiplier > cfg.max_demand_multiplier
            ):
                raise DigitalTwinValidationError(
                    f"FacilityDisruptionEvent {ev.event_id!r} multiplier exceeds maximum."
                )
            for dt in _iter_dates(ev.start_date, ev.end_date):
                fkey = (ev.facility_id, dt)
                if fkey in facility_disruptions:
                    raise DigitalTwinValidationError(
                        f"Overlapping FacilityDisruptionEvent on {ev.facility_id!r} for "
                        f"{dt.isoformat()}."
                    )
                facility_disruptions[fkey] = ev

        elif isinstance(ev, TransportDisruptionEvent):
            if ev.transit_link_id not in link_by_id:
                raise DigitalTwinValidationError(
                    f"TransportDisruptionEvent {ev.event_id!r} references unknown TransitLink "
                    f"{ev.transit_link_id!r}."
                )
            if ev.start_date < sim_start or ev.end_date > sim_end:
                raise DigitalTwinValidationError(
                    f"TransportDisruptionEvent {ev.event_id!r} falls outside planning window."
                )
            for dt in _iter_dates(ev.start_date, ev.end_date):
                tkey = (ev.transit_link_id, dt)
                if tkey in transport_disruptions:
                    raise DigitalTwinValidationError(
                        f"Overlapping TransportDisruptionEvent on {ev.transit_link_id!r} for "
                        f"{dt.isoformat()}."
                    )
                transport_disruptions[tkey] = ev

        elif isinstance(ev, SupplierDelayEvent):
            if ev.supplier_id not in sup_by_id:
                raise DigitalTwinValidationError(
                    f"SupplierDelayEvent {ev.event_id!r} references unknown supplier "
                    f"{ev.supplier_id!r}."
                )
            ship = ship_by_id.get(ev.inbound_shipment_id)
            if ship is None:
                raise DigitalTwinValidationError(
                    f"SupplierDelayEvent {ev.event_id!r} references unknown inbound_shipment_id "
                    f"{ev.inbound_shipment_id!r}."
                )
            if sup_by_id[ev.supplier_id].medicine_id != ship.medicine_id:
                raise DigitalTwinValidationError(
                    f"SupplierDelayEvent {ev.event_id!r} supplier {ev.supplier_id!r} does not "
                    f"supply shipment medicine {ship.medicine_id!r}."
                )
            if ship.source_type != InboundSourceType.SUPPLIER_PO:
                raise DigitalTwinValidationError(
                    f"SupplierDelayEvent {ev.event_id!r} can only delay SUPPLIER_PO shipments."
                )
            if ev.effective_date < sim_start or ev.effective_date > sim_end:
                raise DigitalTwinValidationError(
                    f"SupplierDelayEvent {ev.event_id!r} effective_date outside planning window."
                )
            if ev.inbound_shipment_id in delayed_shipments:
                raise DigitalTwinValidationError(
                    f"Duplicate SupplierDelayEvent for shipment {ev.inbound_shipment_id!r}."
                )
            delayed_shipments[ev.inbound_shipment_id] = ev.additional_delay_days

        else:  # InventoryDisruptionEvent
            if ev.facility_id not in fac_ids or ev.medicine_id not in med_ids:
                raise DigitalTwinValidationError(
                    f"InventoryDisruptionEvent {ev.event_id!r} references unknown entity."
                )
            if ev.effective_date < sim_start or ev.effective_date > sim_end:
                raise DigitalTwinValidationError(
                    f"InventoryDisruptionEvent {ev.event_id!r} date outside planning window."
                )
            if ev.batch_id is not None:
                batch = batch_by_id.get(ev.batch_id)
                if (
                    batch is None
                    or batch.facility_id != ev.facility_id
                    or batch.medicine_id != ev.medicine_id
                ):
                    raise DigitalTwinValidationError(
                        f"InventoryDisruptionEvent {ev.event_id!r} batch {ev.batch_id!r} does "
                        f"not exist for ({ev.facility_id}, {ev.medicine_id})."
                    )
            rkey = (ev.facility_id, ev.medicine_id, ev.batch_id)
            removal_totals[rkey] = removal_totals.get(rkey, 0) + ev.quantity_removed

    # Cross-check contradictory DemandShock vs suppressed FacilityDisruption
    for fac_id, _med_id, dt in demand_seen:
        f_dis = facility_disruptions.get((fac_id, dt))
        if f_dis is not None and f_dis.demand_behavior == FacilityDemandBehavior.SUPPRESS:
            raise DigitalTwinValidationError(
                f"Contradictory DemandShockEvent on ({fac_id}, {dt.isoformat()}) while facility "
                "demand_behavior is SUPPRESS."
            )

    # Validate cumulative removals against available baseline and scheduled inbound pool;
    # runtime Step 1 also validates per-date physical availability.
    for (fac_id, med_id, b_id), qty in removal_totals.items():
        if b_id is not None:
            avail = batch_by_id[b_id].quantity if batch_by_id[b_id].expiry_date >= sim_start else 0
            if qty > avail:
                raise DigitalTwinValidationError(
                    f"InventoryDisruptionEvent total removal ({qty}) exceeds batch {b_id!r} "
                    f"usable stock ({avail})."
                )
        else:
            pair_avail = sum(
                b.quantity
                for b in snapshot.batches
                if b.facility_id == fac_id
                and b.medicine_id == med_id
                and b.expiry_date >= sim_start
            )
            inbound_avail = sum(
                s.quantity
                for s in snapshot.inbound_shipments
                if s.facility_id == fac_id
                and s.medicine_id == med_id
                and s.status
                in (InboundStatus.CONFIRMED, InboundStatus.IN_TRANSIT, InboundStatus.APPROVED)
                and s.expected_arrival_date <= sim_end
            )
            if qty > pair_avail + inbound_avail:
                raise DigitalTwinValidationError(
                    f"InventoryDisruptionEvent total removal ({qty}) for ({fac_id}, {med_id}) "
                    f"exceeds total available stock ({pair_avail + inbound_avail})."
                )

    # Validate interventions against known entities, dates, facility availability, and routes
    for iv in scenario.interventions:
        if isinstance(iv, HypotheticalTransferIntervention):
            if iv.from_facility_id not in fac_ids or iv.to_facility_id not in fac_ids:
                raise DigitalTwinValidationError(
                    f"Intervention {iv.intervention_id!r} references unknown facility."
                )
            if iv.medicine_id not in med_ids:
                raise DigitalTwinValidationError(
                    f"Intervention {iv.intervention_id!r} references unknown medicine."
                )
            link = link_by_id.get(iv.link_id)
            if (
                link is None
                or link.from_facility_id != iv.from_facility_id
                or link.to_facility_id != iv.to_facility_id
            ):
                raise DigitalTwinValidationError(
                    f"Intervention {iv.intervention_id!r} link {iv.link_id!r} does not match "
                    f"{iv.from_facility_id} -> {iv.to_facility_id}."
                )
            batch = batch_by_id.get(iv.batch_id)
            if (
                batch is None
                or batch.facility_id != iv.from_facility_id
                or batch.medicine_id != iv.medicine_id
            ):
                raise DigitalTwinValidationError(
                    f"Intervention {iv.intervention_id!r} batch {iv.batch_id!r} not owned by "
                    f"({iv.from_facility_id}, {iv.medicine_id})."
                )
            if iv.scheduled_dispatch_date < sim_start or iv.scheduled_dispatch_date > sim_end:
                raise DigitalTwinValidationError(
                    f"Intervention {iv.intervention_id!r} scheduled_dispatch_date outside window."
                )
            f_origin = facility_disruptions.get((iv.from_facility_id, iv.scheduled_dispatch_date))
            if f_origin is not None and not f_origin.can_dispatch_shipments:
                raise DigitalTwinValidationError(
                    f"Intervention {iv.intervention_id!r} schedules dispatch during facility "
                    f"outbound outage at {iv.from_facility_id!r}."
                )
            t_dis = transport_disruptions.get((iv.link_id, iv.scheduled_dispatch_date))
            if t_dis is not None and t_dis.route_blocked:
                raise DigitalTwinValidationError(
                    f"Intervention {iv.intervention_id!r} uses route {iv.link_id!r} while blocked "
                    f"on {iv.scheduled_dispatch_date.isoformat()}."
                )
            extra_days = t_dis.additional_transit_days if t_dis is not None else 0
            arrival_dt = iv.scheduled_dispatch_date + datetime.timedelta(
                days=link.transit_days + extra_days
            )
            f_dest = facility_disruptions.get((iv.to_facility_id, arrival_dt))
            if f_dest is not None and not f_dest.can_receive_shipments:
                raise DigitalTwinValidationError(
                    f"Intervention {iv.intervention_id!r} arrives {arrival_dt.isoformat()} "
                    f"while destination {iv.to_facility_id!r} cannot receive shipments."
                )
        else:  # HypotheticalProcurementIntervention
            if iv.facility_id not in fac_ids or iv.medicine_id not in med_ids:
                raise DigitalTwinValidationError(
                    f"Procurement intervention {iv.intervention_id!r} references unknown entity."
                )
            sup = sup_by_id.get(iv.supplier_id)
            if sup is None or sup.medicine_id != iv.medicine_id:
                raise DigitalTwinValidationError(
                    f"Procurement intervention {iv.intervention_id!r} supplier invalid "
                    "for medicine."
                )
            if iv.assumed_order_date < sim_start or iv.assumed_order_date > sim_end:
                raise DigitalTwinValidationError(
                    f"Procurement intervention {iv.intervention_id!r} order date outside window."
                )
            if iv.quantity < sup.minimum_order_quantity:
                raise DigitalTwinValidationError(
                    f"Procurement intervention {iv.intervention_id!r} quantity {iv.quantity} "
                    f"is below supplier MOQ ({sup.minimum_order_quantity})."
                )
            if sup.maximum_order_quantity is not None and iv.quantity > sup.maximum_order_quantity:
                raise DigitalTwinValidationError(
                    f"Procurement intervention {iv.intervention_id!r} quantity {iv.quantity} "
                    f"exceeds supplier max ({sup.maximum_order_quantity})."
                )
            if iv.quantity % sup.order_multiple != 0:
                raise DigitalTwinValidationError(
                    f"Procurement intervention {iv.intervention_id!r} quantity {iv.quantity} "
                    f"violates supplier order_multiple ({sup.order_multiple})."
                )
            delivery_dt = iv.assumed_delivery_date or (
                iv.assumed_order_date + datetime.timedelta(days=sup.lead_time_days)
            )
            f_dest = facility_disruptions.get((iv.facility_id, delivery_dt))
            if f_dest is not None and not f_dest.can_receive_shipments:
                raise DigitalTwinValidationError(
                    f"Procurement intervention {iv.intervention_id!r} scheduled delivery "
                    f"{delivery_dt.isoformat()} hits receiving outage at {iv.facility_id!r}."
                )

    ordered_events = tuple(sorted(scenario.events, key=event_ordering_key))
    ordered_interventions = tuple(sorted(scenario.interventions, key=intervention_ordering_key))
    return ScheduledScenarioPlan(
        simulation_start_date=sim_start,
        simulation_end_date=sim_end,
        ordered_events=ordered_events,
        ordered_interventions=ordered_interventions,
    )
