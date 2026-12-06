import datetime
import math
from dataclasses import dataclass

from app.engine.digital_twin.events import (
    FacilityDemandBehavior,
    FacilityDisruptionEvent,
    ScenarioEvent,
    SupplierDelayEvent,
    TransportDisruptionEvent,
)
from app.engine.digital_twin.virtual_state import PendingVirtualArrival
from app.engine.procurement.domain import InboundShipment, InboundSourceType, InboundStatus
from app.engine.redistribution.domain import TransitLink


@dataclass(frozen=True, slots=True)
class FacilityDayStatus:
    """Resolved daily availability and demand behavior for one facility."""

    can_receive_shipments: bool
    can_dispatch_shipments: bool
    dispensing_available: bool
    demand_behavior: FacilityDemandBehavior | None
    demand_multiplier: float | None
    disruption_event_id: str | None


@dataclass(frozen=True, slots=True)
class RouteDayStatus:
    """Resolved daily transit feasibility, duration, and capacity for one TransitLink."""

    link: TransitLink
    route_blocked: bool
    effective_transit_days: int
    effective_max_units: int
    affects_in_transit_shipments: bool
    additional_transit_days: int
    disruption_event_id: str | None


def build_facility_disruption_map(
    ordered_events: tuple[ScenarioEvent, ...],
) -> dict[tuple[str, datetime.date], FacilityDisruptionEvent]:
    """Index active facility disruptions cleanly by ``(facility_id, date)``."""
    mapping: dict[tuple[str, datetime.date], FacilityDisruptionEvent] = {}
    for ev in ordered_events:
        if isinstance(ev, FacilityDisruptionEvent):
            days = (ev.end_date - ev.start_date).days + 1
            for off in range(days):
                dt = ev.start_date + datetime.timedelta(days=off)
                mapping[(ev.facility_id, dt)] = ev
    return mapping


def resolve_facility_day_status(
    *,
    facility_id: str,
    date: datetime.date,
    disruption_map: dict[tuple[str, datetime.date], FacilityDisruptionEvent],
) -> FacilityDayStatus:
    """Return effective daily operational status for ``facility_id`` on ``date``."""
    ev = disruption_map.get((facility_id, date))
    if ev is None:
        return FacilityDayStatus(
            can_receive_shipments=True,
            can_dispatch_shipments=True,
            dispensing_available=True,
            demand_behavior=None,
            demand_multiplier=None,
            disruption_event_id=None,
        )
    return FacilityDayStatus(
        can_receive_shipments=ev.can_receive_shipments,
        can_dispatch_shipments=ev.can_dispatch_shipments,
        dispensing_available=ev.dispensing_available,
        demand_behavior=ev.demand_behavior,
        demand_multiplier=ev.demand_multiplier,
        disruption_event_id=ev.event_id,
    )


def build_transport_disruption_map(
    ordered_events: tuple[ScenarioEvent, ...],
) -> dict[tuple[str, datetime.date], TransportDisruptionEvent]:
    """Index active directed route disruptions by ``(transit_link_id, date)``."""
    mapping: dict[tuple[str, datetime.date], TransportDisruptionEvent] = {}
    for ev in ordered_events:
        if isinstance(ev, TransportDisruptionEvent):
            days = (ev.end_date - ev.start_date).days + 1
            for off in range(days):
                dt = ev.start_date + datetime.timedelta(days=off)
                mapping[(ev.transit_link_id, dt)] = ev
    return mapping


def resolve_route_day_status(
    *,
    link: TransitLink,
    date: datetime.date,
    disruption_map: dict[tuple[str, datetime.date], TransportDisruptionEvent],
) -> RouteDayStatus:
    """Resolve daily route blockage, effective transit days, and scaled capacity."""
    ev = disruption_map.get((link.link_id, date))
    if ev is None:
        return RouteDayStatus(
            link=link,
            route_blocked=False,
            effective_transit_days=link.transit_days,
            effective_max_units=link.max_units,
            affects_in_transit_shipments=False,
            additional_transit_days=0,
            disruption_event_id=None,
        )
    scaled_cap = math.floor(link.max_units * ev.capacity_multiplier)
    return RouteDayStatus(
        link=link,
        route_blocked=ev.route_blocked,
        effective_transit_days=link.transit_days + ev.additional_transit_days,
        effective_max_units=0 if ev.route_blocked else scaled_cap,
        affects_in_transit_shipments=ev.affects_in_transit_shipments,
        additional_transit_days=ev.additional_transit_days,
        disruption_event_id=ev.event_id,
    )


def resolve_inbound_shipments_with_delays(
    *,
    as_of_date: datetime.date,
    inbound_shipments: tuple[InboundShipment, ...],
    ordered_events: tuple[ScenarioEvent, ...],
    default_shelf_life_days: int = 180,
) -> tuple[list[PendingVirtualArrival], int, tuple[InboundShipment, ...], tuple[str, ...]]:
    """Apply SupplierDelayEvents cleanly only to eligible unreceived SUPPLIER_PO shipments."""
    delay_by_shipment: dict[str, SupplierDelayEvent] = {
        ev.inbound_shipment_id: ev for ev in ordered_events if isinstance(ev, SupplierDelayEvent)
    }

    arrivals: list[PendingVirtualArrival] = []
    scenario_inbounds: list[InboundShipment] = []
    delay_notes: list[str] = []
    delayed_count = 0

    for ship in sorted(inbound_shipments, key=lambda s: (s.expected_arrival_date, s.inbound_id)):
        # Completed, cancelled, or rejected deliveries never arrive again in forward simulation
        if ship.status in (
            InboundStatus.COMPLETED,
            InboundStatus.CANCELLED,
            InboundStatus.REJECTED,
        ):
            scenario_inbounds.append(ship)
            continue

        # Only committed/approved/in-transit shipments count as scheduled inbound supply
        if ship.status not in (
            InboundStatus.CONFIRMED,
            InboundStatus.APPROVED,
            InboundStatus.IN_TRANSIT,
        ):
            scenario_inbounds.append(ship)
            continue

        delay_ev = delay_by_shipment.get(ship.inbound_id)
        delay_days = 0
        if (
            delay_ev is not None
            and ship.source_type == InboundSourceType.SUPPLIER_PO
            and ship.expected_arrival_date >= delay_ev.effective_date
        ):
            delay_days = delay_ev.additional_delay_days
            delayed_count += 1
            new_arrival = ship.expected_arrival_date + datetime.timedelta(days=delay_days)
            delay_notes.append(
                f"Shipment {ship.inbound_id} ({ship.medicine_id} -> {ship.facility_id}) delayed "
                f"by {delay_days}d from {ship.expected_arrival_date.isoformat()} to "
                f"{new_arrival.isoformat()} (event {delay_ev.event_id})."
            )
        else:
            new_arrival = ship.expected_arrival_date

        new_expiry = ship.expected_batch_expiry_date
        if new_expiry is None:
            sl_days = ship.minimum_shelf_life_on_delivery or default_shelf_life_days
            new_expiry = ship.expected_arrival_date + datetime.timedelta(days=sl_days)

        scenario_inbounds.append(
            ship.model_copy(
                update={
                    "expected_arrival_date": max(as_of_date, new_arrival),
                    "expected_batch_expiry_date": max(new_expiry, max(as_of_date, new_arrival)),
                }
            )
        )
        arrivals.append(
            PendingVirtualArrival(
                shipment_id=ship.inbound_id,
                from_facility_id=None,
                to_facility_id=ship.facility_id,
                medicine_id=ship.medicine_id,
                batch_id=f"INB-{ship.inbound_id}",
                source_batch_reference=ship.inbound_id,
                quantity=ship.quantity,
                original_arrival_date=ship.expected_arrival_date,
                effective_arrival_date=max(as_of_date, new_arrival),
                expiry_date=new_expiry,
                origin_type="INBOUND_CONFIRMED",
                is_hypothetical=False,
                link_id=None,
                in_transit_at_start=(ship.status == InboundStatus.IN_TRANSIT),
            )
        )

    return arrivals, delayed_count, tuple(scenario_inbounds), tuple(delay_notes)
