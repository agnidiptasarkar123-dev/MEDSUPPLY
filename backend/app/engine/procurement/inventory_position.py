import datetime
from collections.abc import Sequence
from dataclasses import dataclass

from app.engine.forecasting.domain import ForecastResponse, InventoryBatch
from app.engine.procurement.constants import CONSERVATION_TOLERANCE
from app.engine.procurement.domain import InboundShipment
from app.engine.procurement.inbound import to_confirmed_inbound_shipments
from app.engine.redistribution.recipients import simulate_batches_with_confirmed_inbound


@dataclass(frozen=True, slots=True)
class ArrivalInventoryProjection:
    """FEFO inventory state immediately before supplier receipt on ``expected_arrival_date``."""

    projected_stock_at_receipt: float
    uncovered_demand_before_arrival: float
    stockout_before_arrival: bool
    surviving_batches_at_receipt: tuple[InventoryBatch, ...]


def _deduct_explicitly_reserved_fefo(
    batches: Sequence[InventoryBatch],
    as_of_date: datetime.date,
    reserved_units: int,
) -> tuple[InventoryBatch, ...]:
    """Reserve explicit outbound commitments from earliest-expiring usable batches."""
    usable_sorted = sorted(
        (b for b in batches if b.expiry_date >= as_of_date and b.quantity > 0),
        key=lambda b: (b.expiry_date, b.batch_id),
    )
    if reserved_units <= 0:
        return tuple(usable_sorted)

    left_to_reserve = reserved_units
    adjusted: list[InventoryBatch] = []
    for batch in usable_sorted:
        if left_to_reserve > 0:
            take = min(batch.quantity, left_to_reserve)
            left_to_reserve -= take
            rem = batch.quantity - take
            if rem > 0:
                adjusted.append(
                    InventoryBatch(
                        batch_id=batch.batch_id,
                        quantity=rem,
                        expiry_date=batch.expiry_date,
                    )
                )
        else:
            adjusted.append(batch)
    return tuple(adjusted)


def project_stock_at_supplier_arrival(
    *,
    forecast: ForecastResponse,
    existing_batches: Sequence[InventoryBatch],
    inbound_shipments: Sequence[InboundShipment],
    expected_arrival_date: datetime.date,
    explicitly_reserved_stock: int = 0,
) -> ArrivalInventoryProjection:
    """Project available stock at ``expected_arrival_date`` using Module 02 FEFO semantics.

    Consumes existing usable batches and eligible inbound arriving strictly before
    ``expected_arrival_date`` across ``[as_of_date, expected_arrival_date - 1]``, then adds
    eligible inbound arriving on ``expected_arrival_date`` itself.

    Args:
        forecast: Module 01 ``ForecastResponse`` covering through ``expected_arrival_date - 1``.
        existing_batches: Facility's current physical batches.
        inbound_shipments: Eligible inbound shipments for the scenario being simulated.
        expected_arrival_date: Supplier receipt date ``D + L``.
        explicitly_reserved_stock: Confirmed outbound stock reserved before receipt.

    Returns:
        Immutable ``ArrivalInventoryProjection`` with surviving batches and shortfall flag.
    """
    as_of_date = forecast.as_of_date
    pre_arrival_end = expected_arrival_date - datetime.timedelta(days=1)

    starting_batches = _deduct_explicitly_reserved_fefo(
        existing_batches, as_of_date, explicitly_reserved_stock
    )
    converted_inbound = to_confirmed_inbound_shipments(inbound_shipments)
    pre_arrival_inbound = [
        s for s in converted_inbound if as_of_date <= s.arrival_date < expected_arrival_date
    ]
    arriving_on_receipt = [s for s in converted_inbound if s.arrival_date == expected_arrival_date]

    _, unmet_before, surviving_before, _ = simulate_batches_with_confirmed_inbound(
        existing_batches=starting_batches,
        confirmed_inbound=pre_arrival_inbound,
        forecast=forecast,
        start_date=as_of_date,
        end_date=pre_arrival_end,
    )

    on_receipt_batches = tuple(
        InventoryBatch(
            batch_id=f"INBOUND-{s.shipment_id}",
            quantity=s.quantity,
            expiry_date=s.expiry_date,
        )
        for s in arriving_on_receipt
        if s.expiry_date >= expected_arrival_date
    )
    combined_at_receipt = surviving_before + on_receipt_batches
    projected_stock = float(sum(b.quantity for b in combined_at_receipt))
    stockout_before = unmet_before > CONSERVATION_TOLERANCE

    return ArrivalInventoryProjection(
        projected_stock_at_receipt=projected_stock,
        uncovered_demand_before_arrival=unmet_before,
        stockout_before_arrival=stockout_before,
        surviving_batches_at_receipt=combined_at_receipt,
    )
