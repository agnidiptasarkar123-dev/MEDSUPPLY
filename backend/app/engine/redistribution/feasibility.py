import datetime
import math
from collections.abc import Sequence

from app.engine.expiry.domain import ExpiryMedicineInfo
from app.engine.expiry.fefo import simulate_fefo
from app.engine.forecasting.domain import ForecastResponse, InventoryBatch
from app.engine.redistribution.constants import MIN_POSITIVE_VALUE
from app.engine.redistribution.domain import (
    CandidateFeasibilityResult,
    ConfirmedInboundShipment,
    DonorBatchCandidate,
    DonorCandidate,
    ReceiverArrivalProjection,
    ReceiverCandidate,
    RedistributionConfig,
    RejectionReason,
    TransitLink,
)
from app.engine.redistribution.recipients import (
    project_receiver_at_arrival,
    simulate_batches_with_confirmed_inbound,
)
from app.engine.redistribution.transport import (
    compute_arrival_date,
    compute_remaining_shelf_life,
)


def evaluate_receiver_absorption_capacity(
    *,
    receiver_forecast: ForecastResponse,
    receiver_existing_batches: Sequence[InventoryBatch],
    receiver_confirmed_inbound: Sequence[ConfirmedInboundShipment],
    arrival_date: datetime.date,
    candidate_batch_expiry: datetime.date,
    candidate_quantity: int,
    config: RedistributionConfig,
) -> int:
    """Evaluate how many units of a virtual inbound batch the receiver can absorb via FEFO.

    Simulates pre-arrival depletion from ``as_of_date`` to ``arrival_date - 1`` first so the
    candidate inbound batch never participates before its arrival date, then simulates FEFO
    from ``arrival_date`` through ``min(candidate_batch_expiry, forecast_last_date)``.

    Args:
        receiver_forecast: Module 01 ``ForecastResponse`` for the receiver.
        receiver_existing_batches: Receiver's current physical batches.
        receiver_confirmed_inbound: Confirmed (and previously allocated virtual) inbound lots.
        arrival_date: Expected arrival date ``as_of_date + transit_days``.
        candidate_batch_expiry: Expiry date of the candidate donor batch.
        candidate_quantity: Candidate integer transfer quantity (> 0).
        config: Centralized redistribution configuration.

    Returns:
        Maximum integer units ``<= candidate_quantity`` absorbable without expiry wastage.
    """
    if candidate_quantity <= 0 or not receiver_forecast.daily_forecasts:
        return 0

    as_of_date = receiver_forecast.as_of_date
    forecast_last_date = receiver_forecast.daily_forecasts[-1].forecast_date
    if candidate_batch_expiry < arrival_date or forecast_last_date < arrival_date:
        return 0

    pre_arrival_end = arrival_date - datetime.timedelta(days=1)
    _, _, surviving_at_arrival, _ = simulate_batches_with_confirmed_inbound(
        existing_batches=receiver_existing_batches,
        confirmed_inbound=receiver_confirmed_inbound,
        forecast=receiver_forecast,
        start_date=as_of_date,
        end_date=pre_arrival_end,
    )

    absorption_end_date = min(candidate_batch_expiry, forecast_last_date)
    virtual_batch_id = "__VIRTUAL_CANDIDATE_INBOUND__"
    virtual_inbound = InventoryBatch(
        batch_id=virtual_batch_id,
        quantity=candidate_quantity,
        expiry_date=candidate_batch_expiry,
    )

    post_arrival_confirmed = [
        ConfirmedInboundShipment(
            shipment_id=s.shipment_id,
            to_facility_id=s.to_facility_id,
            medicine_id=s.medicine_id,
            quantity=s.quantity,
            arrival_date=s.arrival_date,
            expiry_date=s.expiry_date,
        )
        for s in receiver_confirmed_inbound
        if arrival_date <= s.arrival_date <= absorption_end_date and s.expiry_date >= s.arrival_date
    ]

    if not post_arrival_confirmed:
        sliced_forecasts = [
            p
            for p in receiver_forecast.daily_forecasts
            if arrival_date <= p.forecast_date <= absorption_end_date
        ]
        proj = simulate_fefo(
            batches=(*surviving_at_arrival, virtual_inbound),
            daily_forecasts=sliced_forecasts,
            as_of_date=arrival_date,
            simulation_end_date=absorption_end_date,
        )
        virtual_outcome = next(o for o in proj.batch_outcomes if o.batch_id == virtual_batch_id)
        consumed = virtual_outcome.projected_consumed
    else:
        _, _, _, consumed_by_batch = simulate_batches_with_confirmed_inbound(
            existing_batches=(*surviving_at_arrival, virtual_inbound),
            confirmed_inbound=post_arrival_confirmed,
            forecast=receiver_forecast,
            start_date=arrival_date,
            end_date=absorption_end_date,
        )
        consumed = consumed_by_batch.get(virtual_batch_id, 0.0)

    if candidate_batch_expiry <= forecast_last_date:
        return min(candidate_quantity, int(math.floor(consumed + MIN_POSITIVE_VALUE)))

    allowed = consumed + config.recipient_required_buffer_units
    if (
        consumed <= MIN_POSITIVE_VALUE
        and config.recipient_required_buffer_units <= MIN_POSITIVE_VALUE
    ):
        return 0
    return min(candidate_quantity, int(math.floor(allowed + MIN_POSITIVE_VALUE)))


def evaluate_candidate_feasibility(
    *,
    donor: DonorCandidate,
    batch: DonorBatchCandidate,
    receiver: ReceiverCandidate,
    link: TransitLink,
    medicine: ExpiryMedicineInfo,
    receiver_forecast: ForecastResponse,
    receiver_existing_batches: Sequence[InventoryBatch],
    receiver_confirmed_inbound: Sequence[ConfirmedInboundShipment],
    donor_remaining_surplus: int,
    batch_remaining_quantity: int,
    link_remaining_capacity: int,
    receiver_already_allocated_units: int,
    config: RedistributionConfig,
    arrival_cache: dict[tuple[str, str, int], ReceiverArrivalProjection] | None = None,
) -> CandidateFeasibilityResult:
    """Evaluate all 8 hard constraints for one (donor, batch, receiver, link) candidate.

    Args:
        donor: Validated eligible ``DonorCandidate``.
        batch: Eligible ``DonorBatchCandidate``.
        receiver: Validated eligible ``ReceiverCandidate``.
        link: Directed ``TransitLink`` from donor to receiver.
        medicine: Medicine contract with minimum remaining shelf life.
        receiver_forecast: Module 01 ``ForecastResponse`` for receiver.
        receiver_existing_batches: Receiver's physical inventory batches.
        receiver_confirmed_inbound: Receiver's confirmed and previously allocated inbound lots.
        donor_remaining_surplus: Remaining safe donor surplus on the ledger.
        batch_remaining_quantity: Remaining unallocated units on the source batch.
        link_remaining_capacity: Remaining capacity on the directed transit link.
        receiver_already_allocated_units: Inbound units already allocated to receiver on ledger.
        config: Centralized redistribution configuration.
        arrival_cache: Optional single-run cache keyed by
            ``(facility_id, medicine_id, transit_days)``.

    Returns:
        Immutable ``CandidateFeasibilityResult`` with exact feasible quantity or rejection reason.
    """
    as_of_date = receiver_forecast.as_of_date
    arrival_date = compute_arrival_date(as_of_date, link.transit_days)
    remaining_shelf_life = compute_remaining_shelf_life(batch.expiry_date, arrival_date)
    protected_reserve = donor.protected_reserve if donor.protected_reserve is not None else 0.0

    def _reject(
        reason: RejectionReason,
        explanation: str,
        *,
        proj_stock: float = 0.0,
        need: int = 0,
    ) -> CandidateFeasibilityResult:
        return CandidateFeasibilityResult(
            from_facility_id=donor.facility_id,
            to_facility_id=receiver.facility_id,
            medicine_id=medicine.medicine_id,
            batch_id=batch.batch_id,
            link_id=link.link_id,
            transit_days=link.transit_days,
            arrival_date=arrival_date,
            feasible=False,
            max_feasible_quantity=0,
            receiver_absorption_capacity=0,
            remaining_shelf_life_on_arrival=remaining_shelf_life,
            donor_projected_stock_before_transfer=donor.usable_stock,
            donor_protected_reserve=protected_reserve,
            donor_surplus_before_allocation=donor_remaining_surplus,
            receiver_projected_stock_at_arrival=proj_stock,
            receiver_need_at_arrival=need,
            projected_wastage_avoided_cap=batch.projected_wastage,
            rejection_reason=reason,
            explanation=explanation,
        )

    if batch.expiry_date < as_of_date or remaining_shelf_life < 0:
        return _reject(
            RejectionReason.BATCH_EXPIRED,
            f"Batch {batch.batch_id} expires ({batch.expiry_date.isoformat()}) before arrival "
            f"({arrival_date.isoformat()}).",
        )

    if remaining_shelf_life < medicine.minimum_remaining_shelf_life_for_transfer:
        return _reject(
            RejectionReason.INSUFFICIENT_SHELF_LIFE,
            f"Remaining shelf life on arrival ({remaining_shelf_life} days) is below minimum "
            f"({medicine.minimum_remaining_shelf_life_for_transfer} days).",
        )

    if link_remaining_capacity <= 0:
        return _reject(
            RejectionReason.INSUFFICIENT_LINK_CAPACITY,
            f"TransitLink {link.link_id} has 0 remaining capacity.",
        )

    if donor_remaining_surplus <= 0:
        return _reject(
            RejectionReason.INSUFFICIENT_DONOR_SURPLUS,
            f"Donor {donor.facility_id} has 0 remaining safe surplus.",
        )

    if batch_remaining_quantity <= 0:
        return _reject(
            RejectionReason.DUPLICATE_ALLOCATION,
            f"Source batch {batch.batch_id} has 0 remaining unallocated units.",
        )

    cache_key = (receiver.facility_id, receiver.medicine_id, link.transit_days)
    if (
        receiver_already_allocated_units == 0
        and arrival_cache is not None
        and cache_key in arrival_cache
    ):
        arrival_proj = arrival_cache[cache_key]
    else:
        arrival_proj = project_receiver_at_arrival(
            forecast=receiver_forecast,
            existing_batches=receiver_existing_batches,
            confirmed_inbound=receiver_confirmed_inbound,
            transit_days=link.transit_days,
            config=config,
        )
        if receiver_already_allocated_units == 0 and arrival_cache is not None:
            arrival_cache[cache_key] = arrival_proj

    if arrival_proj.rejection_reason is not None:
        return _reject(
            arrival_proj.rejection_reason,
            arrival_proj.explanation,
            proj_stock=arrival_proj.projected_stock_at_arrival,
            need=arrival_proj.required_transfer_quantity,
        )

    outstanding_need = arrival_proj.required_transfer_quantity
    pre_absorption_cap = min(
        outstanding_need,
        donor_remaining_surplus,
        batch_remaining_quantity,
        link_remaining_capacity,
    )

    absorption_cap = evaluate_receiver_absorption_capacity(
        receiver_forecast=receiver_forecast,
        receiver_existing_batches=receiver_existing_batches,
        receiver_confirmed_inbound=receiver_confirmed_inbound,
        arrival_date=arrival_date,
        candidate_batch_expiry=batch.expiry_date,
        candidate_quantity=pre_absorption_cap,
        config=config,
    )
    if absorption_cap <= 0:
        return _reject(
            RejectionReason.RECEIVER_CANNOT_ABSORB_QUANTITY,
            (
                f"Receiver {receiver.facility_id} cannot absorb inbound batch {batch.batch_id} "
                f"(expiry {batch.expiry_date.isoformat()}) under FEFO before expiry."
            ),
            proj_stock=arrival_proj.projected_stock_at_arrival,
            need=outstanding_need,
        )

    final_qty = min(pre_absorption_cap, absorption_cap)
    return CandidateFeasibilityResult(
        from_facility_id=donor.facility_id,
        to_facility_id=receiver.facility_id,
        medicine_id=medicine.medicine_id,
        batch_id=batch.batch_id,
        link_id=link.link_id,
        transit_days=link.transit_days,
        arrival_date=arrival_date,
        feasible=True,
        max_feasible_quantity=final_qty,
        receiver_absorption_capacity=absorption_cap,
        remaining_shelf_life_on_arrival=remaining_shelf_life,
        donor_projected_stock_before_transfer=donor.usable_stock,
        donor_protected_reserve=protected_reserve,
        donor_surplus_before_allocation=donor_remaining_surplus,
        receiver_projected_stock_at_arrival=arrival_proj.projected_stock_at_arrival,
        receiver_need_at_arrival=outstanding_need,
        projected_wastage_avoided_cap=batch.projected_wastage,
        rejection_reason=None,
        explanation=(
            f"Feasible transfer of {final_qty} units via {link.link_id} "
            f"(arrival {arrival_date.isoformat()}, shelf_life={remaining_shelf_life}d, "
            f"absorption_cap={absorption_cap})."
        ),
    )
