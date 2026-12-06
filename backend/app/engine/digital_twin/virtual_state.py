import datetime
from dataclasses import dataclass, field

from app.engine.digital_twin.constants import CONSERVATION_TOLERANCE
from app.engine.digital_twin.validation import (
    DigitalTwinInvariantError,
    DigitalTwinValidationError,
)
from app.engine.expiry.domain import ExpiryBatch


@dataclass(slots=True)
class VirtualBatch:
    """Isolated internal mutable batch entry inside one Digital Twin simulation."""

    batch_id: str
    facility_id: str
    medicine_id: str
    opening_quantity: float
    remaining_quantity: float
    expiry_date: datetime.date
    is_quarantined: bool
    source_batch_reference: str
    origin_type: str
    is_hypothetical: bool
    available_from_date: datetime.date
    consumed_units: float = 0.0
    wasted_units: float = 0.0
    transferred_out_units: float = 0.0
    removed_units: float = 0.0


@dataclass(slots=True)
class PendingVirtualArrival:
    """In-transit shipment (confirmed inbound or virtual intervention) awaiting arrival day."""

    shipment_id: str
    from_facility_id: str | None
    to_facility_id: str
    medicine_id: str
    batch_id: str
    source_batch_reference: str
    quantity: int
    original_arrival_date: datetime.date
    effective_arrival_date: datetime.date
    expiry_date: datetime.date
    origin_type: str
    is_hypothetical: bool
    link_id: str | None = None
    in_transit_at_start: bool = False
    arrived: bool = False
    deferred_due_to_outage: bool = False


@dataclass(frozen=True, slots=True)
class DailyPairLedger:
    """Reconciled daily inventory flow snapshot for one facility-medicine-date."""

    date: datetime.date
    facility_id: str
    medicine_id: str
    opening_usable: float
    arrivals_received: float
    expected_demand: float
    consumed_units: float
    unmet_demand: float
    expired_wastage: float
    outbound_transferred: float
    disruption_removed: float
    closing_usable: float


@dataclass(slots=True)
class VirtualSupplyState:
    """Completely isolated virtual state cloned per Digital Twin simulation run."""

    as_of_date: datetime.date
    batches_by_pair: dict[tuple[str, str], list[VirtualBatch]] = field(default_factory=dict)
    already_expired_initial: dict[tuple[str, str], int] = field(default_factory=dict)
    pending_arrivals: list[PendingVirtualArrival] = field(default_factory=list)
    route_usage_by_date: dict[tuple[str, datetime.date], int] = field(default_factory=dict)
    daily_ledgers: list[DailyPairLedger] = field(default_factory=list)
    cumulative_wastage_by_batch: dict[str, float] = field(default_factory=dict)
    cumulative_consumed_by_pair: dict[tuple[str, str], float] = field(default_factory=dict)
    cumulative_unmet_by_pair: dict[tuple[str, str], float] = field(default_factory=dict)
    total_opening_usable: int = 0
    total_arrivals_received: float = 0.0
    total_consumed: float = 0.0
    total_wasted: float = 0.0
    total_transferred_out: float = 0.0
    total_removed: float = 0.0

    @classmethod
    def from_snapshot_batches(
        cls,
        *,
        as_of_date: datetime.date,
        batches: tuple[ExpiryBatch, ...],
        all_pairs: tuple[tuple[str, str], ...],
    ) -> "VirtualSupplyState":
        """Build isolated virtual batch registry without touching source Pydantic objects."""
        state = cls(as_of_date=as_of_date)
        for pair in all_pairs:
            state.batches_by_pair[pair] = []
            state.already_expired_initial[pair] = 0
            state.cumulative_consumed_by_pair[pair] = 0.0
            state.cumulative_unmet_by_pair[pair] = 0.0

        for batch in sorted(
            batches, key=lambda b: (b.facility_id, b.medicine_id, b.expiry_date, b.batch_id)
        ):
            pair = (batch.facility_id, batch.medicine_id)
            if pair not in state.batches_by_pair:
                state.batches_by_pair[pair] = []
                state.already_expired_initial[pair] = 0
                state.cumulative_consumed_by_pair[pair] = 0.0
                state.cumulative_unmet_by_pair[pair] = 0.0
            if batch.expiry_date < as_of_date:
                state.already_expired_initial[pair] += batch.quantity
                continue
            state.total_opening_usable += batch.quantity
            state.batches_by_pair[pair].append(
                VirtualBatch(
                    batch_id=batch.batch_id,
                    facility_id=batch.facility_id,
                    medicine_id=batch.medicine_id,
                    opening_quantity=float(batch.quantity),
                    remaining_quantity=float(batch.quantity),
                    expiry_date=batch.expiry_date,
                    is_quarantined=False,
                    source_batch_reference=batch.batch_id,
                    origin_type="BASELINE",
                    is_hypothetical=False,
                    available_from_date=as_of_date,
                )
            )
        return state

    def usable_stock_for_pair(
        self, facility_id: str, medicine_id: str, date: datetime.date
    ) -> float:
        """Sum non-expired, non-quarantined usable virtual stock on ``date``."""
        batches = self.batches_by_pair.get((facility_id, medicine_id), [])
        return sum(
            b.remaining_quantity
            for b in batches
            if not b.is_quarantined
            and b.available_from_date <= date
            and b.expiry_date >= date
            and b.remaining_quantity > CONSERVATION_TOLERANCE
        )

    def add_arrived_batch(
        self,
        *,
        arrival: PendingVirtualArrival,
        arrival_date: datetime.date,
    ) -> float:
        """Credit arrived stock on arrival date; immediately waste if already expired."""
        pair = (arrival.to_facility_id, arrival.medicine_id)
        if pair not in self.batches_by_pair:
            self.batches_by_pair[pair] = []
            self.already_expired_initial[pair] = 0
            self.cumulative_consumed_by_pair[pair] = 0.0
            self.cumulative_unmet_by_pair[pair] = 0.0

        self.total_arrivals_received += float(arrival.quantity)
        if arrival.expiry_date < arrival_date:
            wasted = float(arrival.quantity)
            self.total_wasted += wasted
            batch_key = f"{arrival.batch_id}@{arrival.shipment_id}"
            self.cumulative_wastage_by_batch[batch_key] = (
                self.cumulative_wastage_by_batch.get(batch_key, 0.0) + wasted
            )
            return wasted

        vb = VirtualBatch(
            batch_id=f"{arrival.batch_id}@{arrival.shipment_id}",
            facility_id=arrival.to_facility_id,
            medicine_id=arrival.medicine_id,
            opening_quantity=float(arrival.quantity),
            remaining_quantity=float(arrival.quantity),
            expiry_date=arrival.expiry_date,
            is_quarantined=False,
            source_batch_reference=arrival.source_batch_reference,
            origin_type=arrival.origin_type,
            is_hypothetical=arrival.is_hypothetical,
            available_from_date=arrival_date,
        )
        self.batches_by_pair[pair].append(vb)
        self.batches_by_pair[pair].sort(key=lambda b: (b.expiry_date, b.batch_id))
        return 0.0

    def remove_virtual_inventory(
        self,
        *,
        facility_id: str,
        medicine_id: str,
        quantity_removed: int,
        date: datetime.date,
        batch_id: str | None = None,
    ) -> float:
        """Apply hypothetical inventory removal strictly respecting available stock."""
        batches = self.batches_by_pair.get((facility_id, medicine_id), [])
        eligible = sorted(
            [
                b
                for b in batches
                if not b.is_quarantined
                and b.available_from_date <= date
                and b.expiry_date >= date
                and b.remaining_quantity > CONSERVATION_TOLERANCE
                and (
                    batch_id is None
                    or b.batch_id == batch_id
                    or b.source_batch_reference == batch_id
                )
            ],
            key=lambda b: (b.expiry_date, b.batch_id),
        )
        avail = sum(b.remaining_quantity for b in eligible)
        if avail + CONSERVATION_TOLERANCE < float(quantity_removed):
            raise DigitalTwinValidationError(
                f"InventoryDisruptionEvent on ({facility_id}, {medicine_id}) wants "
                f"{quantity_removed}, only {avail:.4f} available on {date.isoformat()}."
            )
        to_remove = float(quantity_removed)
        removed_total = 0.0
        for b in eligible:
            if to_remove <= CONSERVATION_TOLERANCE:
                break
            take = min(b.remaining_quantity, to_remove)
            b.remaining_quantity -= take
            b.removed_units += take
            to_remove -= take
            removed_total += take
        self.total_removed += removed_total
        return removed_total

    def dispatch_from_batch(
        self,
        *,
        facility_id: str,
        medicine_id: str,
        batch_id: str,
        quantity: int,
        date: datetime.date,
    ) -> datetime.date:
        """Reserve and remove ``quantity`` from virtual donor batch, returning its expiry date."""
        batches = self.batches_by_pair.get((facility_id, medicine_id), [])
        target = next(
            (
                b
                for b in batches
                if (b.batch_id == batch_id or b.source_batch_reference == batch_id)
                and not b.is_quarantined
                and b.available_from_date <= date
                and b.expiry_date >= date
            ),
            None,
        )
        if target is None or target.remaining_quantity + CONSERVATION_TOLERANCE < float(quantity):
            raise DigitalTwinValidationError(
                f"Virtual donor batch {batch_id!r} at {facility_id!r} lacks {quantity} usable "
                f"units on {date.isoformat()}."
            )
        target.remaining_quantity = max(0.0, target.remaining_quantity - float(quantity))
        target.transferred_out_units += float(quantity)
        self.total_transferred_out += float(quantity)
        return target.expiry_date

    def consume_fefo(
        self,
        *,
        facility_id: str,
        medicine_id: str,
        demand_units: float,
        date: datetime.date,
    ) -> tuple[float, float]:
        """Consume non-expired usable stock in strict FEFO order ``(expiry_date, batch_id)``."""
        if demand_units <= 0.0:
            return 0.0, 0.0
        batches = self.batches_by_pair.get((facility_id, medicine_id), [])
        batches.sort(key=lambda b: (b.expiry_date, b.batch_id))
        need = demand_units
        consumed = 0.0
        for b in batches:
            if need <= CONSERVATION_TOLERANCE:
                break
            if (
                b.is_quarantined
                or b.available_from_date > date
                or b.expiry_date < date
                or b.remaining_quantity <= CONSERVATION_TOLERANCE
            ):
                continue
            take = min(b.remaining_quantity, need)
            b.remaining_quantity = max(0.0, b.remaining_quantity - take)
            b.consumed_units += take
            consumed += take
            need -= take

        unmet = max(0.0, demand_units - consumed)
        if unmet < CONSERVATION_TOLERANCE:
            unmet = 0.0
        pair = (facility_id, medicine_id)
        self.cumulative_consumed_by_pair[pair] = (
            self.cumulative_consumed_by_pair.get(pair, 0.0) + consumed
        )
        self.cumulative_unmet_by_pair[pair] = self.cumulative_unmet_by_pair.get(pair, 0.0) + unmet
        self.total_consumed += consumed
        return consumed, unmet

    def expire_end_of_day(
        self,
        *,
        facility_id: str,
        medicine_id: str,
        date: datetime.date,
    ) -> list[tuple[str, float, datetime.date]]:
        """Expire batches whose expiry_date == ``date`` at end of day into wastage."""
        expired_events: list[tuple[str, float, datetime.date]] = []
        batches = self.batches_by_pair.get((facility_id, medicine_id), [])
        for b in batches:
            if b.expiry_date == date and b.remaining_quantity > CONSERVATION_TOLERANCE:
                wasted = b.remaining_quantity
                b.remaining_quantity = 0.0
                b.wasted_units += wasted
                self.total_wasted += wasted
                self.cumulative_wastage_by_batch[b.batch_id] = (
                    self.cumulative_wastage_by_batch.get(b.batch_id, 0.0) + wasted
                )
                expired_events.append((b.batch_id, wasted, b.expiry_date))
        return expired_events

    def verify_global_conservation(self, current_date: datetime.date) -> None:
        """Enforce global inventory conservation across opening, arrivals, outflows, and closing."""
        closing_total = 0.0
        for batches in self.batches_by_pair.values():
            for b in batches:
                if b.remaining_quantity < -CONSERVATION_TOLERANCE:
                    raise DigitalTwinInvariantError(
                        f"Negative batch remaining_quantity in {b.batch_id!r}."
                    )
                if b.expiry_date >= current_date or b.remaining_quantity > CONSERVATION_TOLERANCE:
                    closing_total += b.remaining_quantity
        accounted = (
            self.total_consumed
            + self.total_wasted
            + self.total_transferred_out
            + self.total_removed
            + closing_total
        )
        expected = float(self.total_opening_usable) + self.total_arrivals_received
        if abs(expected - accounted) > 1e-4:
            raise DigitalTwinInvariantError(
                f"Global inventory conservation violated on {current_date.isoformat()}: "
                f"expected={expected:.6f}, accounted={accounted:.6f}."
            )
