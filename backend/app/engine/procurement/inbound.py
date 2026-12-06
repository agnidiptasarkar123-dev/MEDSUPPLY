import datetime
from collections.abc import Sequence

from app.engine.procurement.domain import (
    InboundClassificationResult,
    InboundShipment,
    InboundSourceType,
    InboundStatus,
)
from app.engine.redistribution.domain import (
    ConfirmedInboundShipment,
    TransferProposal,
)

COMMITTED_SUPPLIER_STATUSES: frozenset[InboundStatus] = frozenset(
    {InboundStatus.CONFIRMED, InboundStatus.IN_TRANSIT}
)
COMMITTED_TRANSFER_STATUSES: frozenset[InboundStatus] = frozenset(
    {InboundStatus.APPROVED, InboundStatus.IN_TRANSIT}
)


def classify_inbound_supply(
    *,
    as_of_date: datetime.date,
    expected_arrival_cutoff: datetime.date,
    inbound_shipments: Sequence[InboundShipment],
    transfer_proposals: Sequence[TransferProposal],
    default_shelf_life_days: int = 365,
) -> InboundClassificationResult:
    """Classify inbound shipments and Module 03 proposals by commitment status and timing.

    Rules:
    - ``COMPLETED`` receipts are excluded (already reflected in inventory snapshot).
    - ``REJECTED``, ``CANCELLED``, and ``UNCONFIRMED`` records are ignored across all scenarios.
    - ``CONFIRMED``/``IN_TRANSIT`` supplier POs and ``APPROVED``/``IN_TRANSIT`` transfers
      count as committed supply ONLY when ``as_of_date <= expected_arrival_date <= cutoff``.
    - Module 03 ``TransferProposal``s (``status=PROPOSED``) and ``PROPOSED`` inbound records
      are placed strictly in ``proposed_transfer_shipments`` for Scenario C only.

    Args:
        as_of_date: Planning reference date ``D``.
        expected_arrival_cutoff: Inclusive arrival deadline ``D + L`` for eligibility.
        inbound_shipments: Raw validated ``InboundShipment`` records.
        transfer_proposals: Module 03 ``TransferProposal`` records targeting this pair.
        default_shelf_life_days: Fallback horizon when inbound expiry date is unspecified.

    Returns:
        Immutable ``InboundClassificationResult`` with segregated shipments and unit totals.
    """
    confirmed_supplier: list[InboundShipment] = []
    approved_transfers: list[InboundShipment] = []
    proposed_transfers: list[InboundShipment] = []
    ignored_ids: list[str] = []
    warnings: list[str] = []

    confirmed_units = 0
    approved_units = 0
    proposed_units = 0
    late_committed_units = 0

    for shipment in inbound_shipments:
        if shipment.status in (
            InboundStatus.COMPLETED,
            InboundStatus.REJECTED,
            InboundStatus.CANCELLED,
            InboundStatus.UNCONFIRMED,
        ):
            ignored_ids.append(shipment.inbound_id)
            continue

        is_in_window = as_of_date <= shipment.expected_arrival_date <= expected_arrival_cutoff

        if shipment.status == InboundStatus.PROPOSED:
            proposed_transfers.append(shipment)
            if is_in_window:
                proposed_units += shipment.quantity
            continue

        if shipment.source_type == InboundSourceType.SUPPLIER_PO and (
            shipment.status in COMMITTED_SUPPLIER_STATUSES
            or shipment.status == InboundStatus.APPROVED
        ):
            if is_in_window:
                confirmed_supplier.append(shipment)
                confirmed_units += shipment.quantity
            else:
                late_committed_units += shipment.quantity
                warnings.append(
                    f"Confirmed supplier inbound {shipment.inbound_id} arrives on "
                    f"{shipment.expected_arrival_date.isoformat()} after cutoff "
                    f"{expected_arrival_cutoff.isoformat()} and cannot protect earlier lead time."
                )
            continue

        # INTER_FACILITY_TRANSFER with APPROVED / IN_TRANSIT / CONFIRMED
        if is_in_window:
            approved_transfers.append(shipment)
            approved_units += shipment.quantity
        else:
            late_committed_units += shipment.quantity
            warnings.append(
                f"Approved transfer {shipment.inbound_id} arrives on "
                f"{shipment.expected_arrival_date.isoformat()} after cutoff "
                f"{expected_arrival_cutoff.isoformat()} and cannot protect earlier lead time."
            )

    for prop in transfer_proposals:
        is_in_window = as_of_date <= prop.expected_arrival_date <= expected_arrival_cutoff
        virtual_shipment = InboundShipment(
            inbound_id=f"PROP-{prop.proposal_id}",
            facility_id=prop.to_facility_id,
            medicine_id=prop.medicine_id,
            quantity=prop.quantity,
            expected_arrival_date=prop.expected_arrival_date,
            status=InboundStatus.PROPOSED,
            source_type=InboundSourceType.INTER_FACILITY_TRANSFER,
            expected_batch_expiry_date=prop.donor_batch_expiry_date,
        )
        proposed_transfers.append(virtual_shipment)
        if is_in_window:
            proposed_units += prop.quantity

    _ = default_shelf_life_days
    return InboundClassificationResult(
        confirmed_supplier_shipments=tuple(
            sorted(confirmed_supplier, key=lambda s: (s.expected_arrival_date, s.inbound_id))
        ),
        approved_transfer_shipments=tuple(
            sorted(approved_transfers, key=lambda s: (s.expected_arrival_date, s.inbound_id))
        ),
        proposed_transfer_shipments=tuple(
            sorted(proposed_transfers, key=lambda s: (s.expected_arrival_date, s.inbound_id))
        ),
        ignored_inbound_ids=tuple(sorted(ignored_ids)),
        confirmed_supplier_units_by_arrival=confirmed_units,
        approved_transfer_units_by_arrival=approved_units,
        pending_proposed_units_by_arrival=proposed_units,
        late_committed_units=late_committed_units,
        warnings=tuple(warnings),
    )


def to_confirmed_inbound_shipments(
    shipments: Sequence[InboundShipment],
    *,
    fallback_expiry_horizon_days: int = 365,
) -> tuple[ConfirmedInboundShipment, ...]:
    """Convert ``InboundShipment`` records to Module 03 ``ConfirmedInboundShipment``s for FEFO."""
    converted: list[ConfirmedInboundShipment] = []
    for shipment in shipments:
        if shipment.expected_batch_expiry_date is not None:
            expiry = shipment.expected_batch_expiry_date
        elif shipment.minimum_shelf_life_on_delivery is not None:
            expiry = shipment.expected_arrival_date + datetime.timedelta(
                days=shipment.minimum_shelf_life_on_delivery
            )
        else:
            expiry = shipment.expected_arrival_date + datetime.timedelta(
                days=fallback_expiry_horizon_days
            )
        converted.append(
            ConfirmedInboundShipment(
                shipment_id=shipment.inbound_id,
                to_facility_id=shipment.facility_id,
                medicine_id=shipment.medicine_id,
                quantity=shipment.quantity,
                arrival_date=shipment.expected_arrival_date,
                expiry_date=expiry,
            )
        )
    return tuple(converted)
