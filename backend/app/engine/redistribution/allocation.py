import datetime
from collections.abc import Sequence
from dataclasses import dataclass

from app.engine.expiry.domain import ExpiryMedicineInfo
from app.engine.forecasting.domain import ForecastResponse, InventoryBatch, RiskTier
from app.engine.forecasting.risk import calculate_days_of_cover, classify_risk
from app.engine.redistribution.constants import CONFIDENCE_RANK, CONSERVATION_TOLERANCE
from app.engine.redistribution.domain import (
    CandidateFeasibilityResult,
    ConfirmedInboundShipment,
    DonorBatchCandidate,
    DonorCandidate,
    ProposalStatus,
    ReceiverArrivalProjection,
    ReceiverCandidate,
    RedistributionConfig,
    RejectedCandidate,
    RejectionReason,
    SafetyStockResult,
    TransferProposal,
    TransitLink,
)
from app.engine.redistribution.explanations import (
    build_deterministic_proposal_id,
    build_proposal_reason_trace,
)
from app.engine.redistribution.feasibility import evaluate_candidate_feasibility
from app.engine.redistribution.scoring import (
    donor_candidate_ranking_key,
    receiver_ranking_key,
)
from app.engine.redistribution.validation import RedistributionInvariantError


@dataclass(frozen=True, slots=True)
class AllocationOutput:
    """Complete deterministic output of network-wide greedy allocation."""

    proposals: tuple[TransferProposal, ...]
    rejected_candidates: tuple[RejectedCandidate, ...]
    eligible_route_count: int
    rejected_route_count: int
    unresolved_shortage_count: int
    unresolved_shortage_units: int


def verify_redistribution_invariants(
    *,
    proposals: Sequence[TransferProposal],
    donors_by_key: dict[tuple[str, str], DonorCandidate],
    batches_by_id: dict[str, DonorBatchCandidate],
    links_by_id: dict[str, TransitLink],
    medicines_by_id: dict[str, ExpiryMedicineInfo],
    max_receiver_need_by_key: dict[tuple[str, str], int],
) -> None:
    """Verify post-allocation conservation, budget, safety, and route invariants.

    Raises:
        RedistributionInvariantError: If any network invariant is violated.
    """
    donor_allocated: dict[tuple[str, str], int] = {}
    batch_allocated: dict[str, int] = {}
    batch_wastage_avoided: dict[str, float] = {}
    link_allocated: dict[str, int] = {}
    receiver_allocated: dict[tuple[str, str], int] = {}

    for proposal in proposals:
        if isinstance(proposal.quantity, bool) or proposal.quantity <= 0:
            raise RedistributionInvariantError(
                f"Proposal {proposal.proposal_id} must have positive integer quantity."
            )
        if proposal.from_facility_id == proposal.to_facility_id:
            raise RedistributionInvariantError(
                f"Proposal {proposal.proposal_id} is a self-transfer."
            )
        medicine = medicines_by_id[proposal.medicine_id]
        if (
            proposal.remaining_shelf_life_on_arrival
            < medicine.minimum_remaining_shelf_life_for_transfer
        ):
            raise RedistributionInvariantError(
                f"Proposal {proposal.proposal_id} violates minimum remaining shelf life."
            )
        if proposal.donor_risk_after_proposed_transfer in (RiskTier.CRITICAL, RiskTier.HIGH):
            raise RedistributionInvariantError(
                f"Proposal {proposal.proposal_id} puts donor in "
                f"{proposal.donor_risk_after_proposed_transfer.value} risk."
            )

        d_key = (proposal.from_facility_id, proposal.medicine_id)
        r_key = (proposal.to_facility_id, proposal.medicine_id)
        donor_allocated[d_key] = donor_allocated.get(d_key, 0) + proposal.quantity
        batch_allocated[proposal.batch_id] = (
            batch_allocated.get(proposal.batch_id, 0) + proposal.quantity
        )
        batch_wastage_avoided[proposal.batch_id] = (
            batch_wastage_avoided.get(proposal.batch_id, 0.0) + proposal.projected_wastage_avoided
        )
        link_allocated[proposal.link_id] = (
            link_allocated.get(proposal.link_id, 0) + proposal.quantity
        )
        receiver_allocated[r_key] = receiver_allocated.get(r_key, 0) + proposal.quantity

    for d_key, total_out in donor_allocated.items():
        donor = donors_by_key[d_key]
        if total_out > donor.safe_surplus_units:
            raise RedistributionInvariantError(
                f"Donor {d_key} over-allocated: {total_out} > {donor.safe_surplus_units}."
            )

    for batch_id, total_batch_out in batch_allocated.items():
        batch = batches_by_id[batch_id]
        if total_batch_out > batch.quantity:
            raise RedistributionInvariantError(
                f"Batch {batch_id} over-allocated: {total_batch_out} > {batch.quantity}."
            )
        if batch_wastage_avoided[batch_id] > batch.projected_wastage + CONSERVATION_TOLERANCE:
            raise RedistributionInvariantError(
                f"Batch {batch_id} wastage avoided ({batch_wastage_avoided[batch_id]}) exceeds "
                f"projected wastage ({batch.projected_wastage})."
            )

    for link_id, total_link_units in link_allocated.items():
        link = links_by_id[link_id]
        if total_link_units > link.max_units:
            raise RedistributionInvariantError(
                f"TransitLink {link_id} over-allocated: {total_link_units} > {link.max_units}."
            )

    for r_key, total_in in receiver_allocated.items():
        max_need = max_receiver_need_by_key.get(r_key, 0)
        if total_in > max_need:
            raise RedistributionInvariantError(
                f"Receiver {r_key} over-supplied: {total_in} > {max_need}."
            )


def run_greedy_allocation(
    *,
    as_of_date: datetime.date,
    receivers: Sequence[ReceiverCandidate],
    donors: Sequence[DonorCandidate],
    links_by_edge: dict[tuple[str, str], tuple[TransitLink, ...]],
    medicines_by_id: dict[str, ExpiryMedicineInfo],
    forecasts_by_pair: dict[tuple[str, str], ForecastResponse],
    batches_by_pair: dict[tuple[str, str], tuple[InventoryBatch, ...]],
    confirmed_inbound_by_pair: dict[tuple[str, str], tuple[ConfirmedInboundShipment, ...]],
    safety_stocks_by_pair: dict[tuple[str, str], SafetyStockResult],
    config: RedistributionConfig,
) -> AllocationOutput:
    """Execute deterministic network-wide greedy redistribution allocation.

    Allocates shared donor surpluses, source batch quantities, and transit link capacities
    across prioritized receivers without mutating inputs.

    Args:
        as_of_date: Planning reference date.
        receivers: Eligible receiver assessments.
        donors: Eligible donor assessments.
        links_by_edge: Directed transit links indexed by ``(from_facility_id, to_facility_id)``.
        medicines_by_id: Medicine metadata lookup.
        forecasts_by_pair: Module 01 forecasts keyed by ``(facility_id, medicine_id)``.
        batches_by_pair: Physical batches keyed by ``(facility_id, medicine_id)``.
        confirmed_inbound_by_pair: Explicit confirmed inbound shipments per pair.
        safety_stocks_by_pair: Calculated/overridden safety stocks per donor pair.
        config: Centralized redistribution configuration.

    Returns:
        Immutable ``AllocationOutput`` with invariant-verified proposals and rejections.
    """
    sorted_receivers = sorted(receivers, key=receiver_ranking_key)
    donors_by_medicine: dict[str, list[DonorCandidate]] = {}
    donors_by_key: dict[tuple[str, str], DonorCandidate] = {}
    batches_by_id: dict[str, DonorBatchCandidate] = {}

    for donor in sorted(donors, key=lambda d: (d.medicine_id, d.facility_id)):
        donors_by_medicine.setdefault(donor.medicine_id, []).append(donor)
        donors_by_key[(donor.facility_id, donor.medicine_id)] = donor
        for batch in donor.eligible_batches:
            batches_by_id[batch.batch_id] = batch

    links_by_id = {
        link.link_id: link for edge_links in links_by_edge.values() for link in edge_links
    }

    donor_surplus_left = {(d.facility_id, d.medicine_id): d.safe_surplus_units for d in donors}
    batch_qty_left = {b_id: b.quantity for b_id, b in batches_by_id.items()}
    batch_wastage_left = {b_id: b.projected_wastage for b_id, b in batches_by_id.items()}
    link_cap_left = {lnk_id: lnk.max_units for lnk_id, lnk in links_by_id.items()}
    receiver_inbound_qty: dict[tuple[str, str], int] = {
        (r.facility_id, r.medicine_id): 0 for r in sorted_receivers
    }
    receiver_virtual_inbound: dict[tuple[str, str], list[ConfirmedInboundShipment]] = {
        (r.facility_id, r.medicine_id): list(
            confirmed_inbound_by_pair.get((r.facility_id, r.medicine_id), ())
        )
        for r in sorted_receivers
    }

    arrival_cache: dict[tuple[str, str, int], ReceiverArrivalProjection] = {}
    used_allocations: set[tuple[str, str, str, str, str]] = set()
    proposal_seq_counter: dict[tuple[str, str, str], int] = {}

    proposals: list[TransferProposal] = []
    all_rejected: list[RejectedCandidate] = []
    eligible_route_keys: set[tuple[str, str, str, str, str]] = set()
    rejected_route_keys: set[tuple[str, str, str, str, str]] = set()
    max_receiver_need_by_key: dict[tuple[str, str], int] = {}

    unresolved_count = 0
    unresolved_units = 0

    for receiver in sorted_receivers:
        r_key = (receiver.facility_id, receiver.medicine_id)
        medicine = medicines_by_id[receiver.medicine_id]
        r_forecast = forecasts_by_pair[r_key]
        r_batches = batches_by_pair.get(r_key, ())
        candidate_donors = donors_by_medicine.get(receiver.medicine_id, [])

        receiver_rejections: list[RejectedCandidate] = []
        recorded_no_link_donors: set[str] = set()
        recorded_static_rejections: set[tuple[str, str, str]] = set()
        allowed_single_donor: str | None = None
        initial_max_need_seen = 0

        while len(proposals) < config.max_proposals:
            feasible_options: list[
                tuple[DonorCandidate, DonorBatchCandidate, TransitLink, CandidateFeasibilityResult]
            ] = []

            for donor in candidate_donors:
                if allowed_single_donor is not None and donor.facility_id != allowed_single_donor:
                    continue

                edge = (donor.facility_id, receiver.facility_id)
                directed_links = links_by_edge.get(edge)
                if not directed_links:
                    if donor.facility_id not in recorded_no_link_donors:
                        recorded_no_link_donors.add(donor.facility_id)
                        rej = RejectedCandidate(
                            from_facility_id=donor.facility_id,
                            to_facility_id=receiver.facility_id,
                            medicine_id=receiver.medicine_id,
                            batch_id=None,
                            link_id=None,
                            rejection_reason=RejectionReason.NO_DIRECT_TRANSIT_LINK,
                            detail=(
                                f"No directed TransitLink from {donor.facility_id} to "
                                f"{receiver.facility_id}."
                            ),
                        )
                        receiver_rejections.append(rej)
                        all_rejected.append(rej)
                        rejected_route_keys.add(
                            (donor.facility_id, receiver.facility_id, receiver.medicine_id, "", "")
                        )
                    continue

                d_key = (donor.facility_id, donor.medicine_id)
                for link in directed_links:
                    for batch in donor.eligible_batches:
                        alloc_key = (
                            donor.facility_id,
                            receiver.facility_id,
                            receiver.medicine_id,
                            batch.batch_id,
                            link.link_id,
                        )
                        if alloc_key in used_allocations:
                            continue

                        feas = evaluate_candidate_feasibility(
                            donor=donor,
                            batch=batch,
                            receiver=receiver,
                            link=link,
                            medicine=medicine,
                            receiver_forecast=r_forecast,
                            receiver_existing_batches=r_batches,
                            receiver_confirmed_inbound=receiver_virtual_inbound[r_key],
                            donor_remaining_surplus=donor_surplus_left[d_key],
                            batch_remaining_quantity=batch_qty_left[batch.batch_id],
                            link_remaining_capacity=link_cap_left[link.link_id],
                            receiver_already_allocated_units=receiver_inbound_qty[r_key],
                            config=config,
                            arrival_cache=arrival_cache,
                        )
                        if feas.feasible:
                            eligible_route_keys.add(alloc_key)
                            initial_max_need_seen = max(
                                initial_max_need_seen,
                                receiver_inbound_qty[r_key] + feas.receiver_need_at_arrival,
                            )
                            feasible_options.append((donor, batch, link, feas))
                        else:
                            assert feas.rejection_reason is not None
                            stat_key = (donor.facility_id, batch.batch_id, link.link_id)
                            if stat_key not in recorded_static_rejections:
                                recorded_static_rejections.add(stat_key)
                                rej = RejectedCandidate(
                                    from_facility_id=donor.facility_id,
                                    to_facility_id=receiver.facility_id,
                                    medicine_id=receiver.medicine_id,
                                    batch_id=batch.batch_id,
                                    link_id=link.link_id,
                                    rejection_reason=feas.rejection_reason,
                                    detail=feas.explanation,
                                )
                                receiver_rejections.append(rej)
                                all_rejected.append(rej)
                                rejected_route_keys.add(alloc_key)

            if not feasible_options:
                break

            # Precompute single-donor consolidation metrics across feasible options
            donor_total_feasible: dict[str, int] = {}
            donor_max_need: dict[str, int] = {}
            for donor, _batch, _link, feas in feasible_options:
                d_id = donor.facility_id
                d_key = (d_id, donor.medicine_id)
                donor_total_feasible[d_id] = min(
                    donor_surplus_left[d_key],
                    donor_total_feasible.get(d_id, 0) + feas.max_feasible_quantity,
                )
                donor_max_need[d_id] = max(
                    donor_max_need.get(d_id, 0),
                    feas.receiver_need_at_arrival,
                )

            ranked = sorted(
                feasible_options,
                key=lambda opt: donor_candidate_ranking_key(
                    can_single_donor_fulfill=(
                        donor_total_feasible[opt[0].facility_id]
                        >= donor_max_need[opt[0].facility_id]
                    ),
                    shortage_reduction_units=opt[3].max_feasible_quantity,
                    wastage_avoided_units=min(
                        float(opt[3].max_feasible_quantity),
                        batch_wastage_left[opt[1].batch_id],
                    ),
                    donor_remaining_surplus=donor_surplus_left[
                        (opt[0].facility_id, opt[0].medicine_id)
                    ],
                    transit_days=opt[2].transit_days,
                    single_donor_total_feasible=donor_total_feasible[opt[0].facility_id],
                    from_facility_id=opt[0].facility_id,
                    batch_id=opt[1].batch_id,
                    link_id=opt[2].link_id,
                ),
            )

            best_donor, best_batch, best_link, best_feas = ranked[0]
            qty = best_feas.max_feasible_quantity
            d_key = (best_donor.facility_id, best_donor.medicine_id)
            alloc_key = (
                best_donor.facility_id,
                receiver.facility_id,
                receiver.medicine_id,
                best_batch.batch_id,
                best_link.link_id,
            )
            used_allocations.add(alloc_key)

            donor_surplus_left[d_key] -= qty
            batch_qty_left[best_batch.batch_id] -= qty
            link_cap_left[best_link.link_id] -= qty
            receiver_inbound_qty[r_key] += qty

            wastage_avoided = min(float(qty), batch_wastage_left[best_batch.batch_id])
            batch_wastage_left[best_batch.batch_id] -= wastage_avoided

            seq_key = (receiver.medicine_id, best_donor.facility_id, receiver.facility_id)
            seq_idx = proposal_seq_counter.get(seq_key, 0) + 1
            proposal_seq_counter[seq_key] = seq_idx
            proposal_id = build_deterministic_proposal_id(
                as_of_date=as_of_date,
                medicine_id=receiver.medicine_id,
                from_facility_id=best_donor.facility_id,
                to_facility_id=receiver.facility_id,
                sequence_index=seq_idx,
            )

            arrival_date = best_feas.arrival_date
            receiver_virtual_inbound[r_key].append(
                ConfirmedInboundShipment(
                    shipment_id=f"VIRTUAL-{proposal_id}",
                    to_facility_id=receiver.facility_id,
                    medicine_id=receiver.medicine_id,
                    quantity=qty,
                    arrival_date=arrival_date,
                    expiry_date=best_batch.expiry_date,
                )
            )

            d_forecast = forecasts_by_pair[d_key]
            donor_total_out = best_donor.safe_surplus_units - donor_surplus_left[d_key]
            donor_risk_after = classify_risk(
                calculate_days_of_cover(
                    best_donor.usable_stock - donor_total_out,
                    d_forecast.forecast_daily_demand,
                )
            )
            receiver_risk_after = classify_risk(
                calculate_days_of_cover(
                    receiver.current_usable_stock + receiver_inbound_qty[r_key],
                    r_forecast.forecast_daily_demand,
                )
            )

            rejected_snapshot = tuple(receiver_rejections)
            trace = build_proposal_reason_trace(
                proposal_id=proposal_id,
                donor=best_donor,
                batch=best_batch,
                receiver=receiver,
                feasibility=best_feas,
                safety_stock=safety_stocks_by_pair[d_key],
                quantity=qty,
                donor_surplus_after=donor_surplus_left[d_key],
                wastage_avoided=wastage_avoided,
                rejected_alternatives=rejected_snapshot,
            )

            proposals.append(
                TransferProposal(
                    proposal_id=proposal_id,
                    as_of_date=as_of_date,
                    from_facility_id=best_donor.facility_id,
                    to_facility_id=receiver.facility_id,
                    medicine_id=receiver.medicine_id,
                    batch_id=best_batch.batch_id,
                    link_id=best_link.link_id,
                    quantity=qty,
                    transit_days=best_link.transit_days,
                    departure_date=as_of_date,
                    expected_arrival_date=arrival_date,
                    donor_projected_stock_before_transfer=best_donor.usable_stock,
                    donor_protected_reserve=best_feas.donor_protected_reserve,
                    donor_remaining_surplus=donor_surplus_left[d_key],
                    receiver_projected_stock_at_arrival=best_feas.receiver_projected_stock_at_arrival,
                    receiver_need=best_feas.receiver_need_at_arrival,
                    receiver_risk_before_transfer=receiver.current_risk_tier,
                    receiver_risk_after_proposed_transfer=receiver_risk_after,
                    donor_risk_after_proposed_transfer=donor_risk_after,
                    donor_batch_expiry_date=best_batch.expiry_date,
                    remaining_shelf_life_on_arrival=best_feas.remaining_shelf_life_on_arrival,
                    projected_wastage_avoided=wastage_avoided,
                    status=ProposalStatus.PROPOSED,
                    confidence_status=min(
                        (best_donor.confidence_status, receiver.confidence_status),
                        key=lambda c: CONFIDENCE_RANK[c],
                    ),
                    reason_trace=trace,
                    rejected_alternatives=rejected_snapshot,
                )
            )

            if not config.allow_multi_donor_splitting:
                allowed_single_donor = best_donor.facility_id

        target_ref = (
            initial_max_need_seen if initial_max_need_seen > 0 else receiver.baseline_need_units
        )
        max_receiver_need_by_key[r_key] = target_ref
        remaining_shortage = max(0, target_ref - receiver_inbound_qty[r_key])
        if remaining_shortage > 0:
            unresolved_count += 1
            unresolved_units += remaining_shortage

    proposals_tuple = tuple(proposals)
    verify_redistribution_invariants(
        proposals=proposals_tuple,
        donors_by_key=donors_by_key,
        batches_by_id=batches_by_id,
        links_by_id=links_by_id,
        medicines_by_id=medicines_by_id,
        max_receiver_need_by_key=max_receiver_need_by_key,
    )

    return AllocationOutput(
        proposals=proposals_tuple,
        rejected_candidates=tuple(all_rejected),
        eligible_route_count=len(eligible_route_keys),
        rejected_route_count=len(rejected_route_keys),
        unresolved_shortage_count=unresolved_count,
        unresolved_shortage_units=unresolved_units,
    )
