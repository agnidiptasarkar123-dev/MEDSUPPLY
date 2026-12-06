import datetime

from app.engine.redistribution.domain import (
    CandidateFeasibilityResult,
    ConstraintStatus,
    DonorBatchCandidate,
    DonorCandidate,
    ProposalConstraintChecks,
    ProposalReasonTrace,
    ProposalStatus,
    ProposalTraceCalculations,
    ProposalTraceInputs,
    ReceiverCandidate,
    RejectedCandidate,
    SafetyStockResult,
)


def build_deterministic_proposal_id(
    *,
    as_of_date: datetime.date,
    medicine_id: str,
    from_facility_id: str,
    to_facility_id: str,
    sequence_index: int,
) -> str:
    """Construct a deterministic proposal identifier without randomness or UUIDs."""
    return (
        f"TRF-{as_of_date.strftime('%Y%m%d')}-{medicine_id}-"
        f"{from_facility_id}-{to_facility_id}-{sequence_index:03d}"
    )


def build_proposal_reason_trace(
    *,
    proposal_id: str,
    donor: DonorCandidate,
    batch: DonorBatchCandidate,
    receiver: ReceiverCandidate,
    feasibility: CandidateFeasibilityResult,
    safety_stock: SafetyStockResult,
    quantity: int,
    donor_surplus_after: int,
    wastage_avoided: float,
    rejected_alternatives: tuple[RejectedCandidate, ...],
) -> ProposalReasonTrace:
    """Build a structured, calculation-backed reasoning trace for a transfer proposal."""
    safety_units = donor.safety_stock_units if donor.safety_stock_units is not None else 0
    prot_demand = (
        donor.protection_horizon_demand if donor.protection_horizon_demand is not None else 0.0
    )
    inputs = ProposalTraceInputs(
        donor_usable_stock=donor.usable_stock,
        donor_safety_stock=safety_units,
        donor_protection_demand=prot_demand,
        recipient_projected_stock_at_arrival=feasibility.receiver_projected_stock_at_arrival,
        transit_days=feasibility.transit_days,
        batch_expiry=batch.expiry_date,
    )
    calculations = ProposalTraceCalculations(
        donor_protected_reserve=feasibility.donor_protected_reserve,
        donor_surplus_before_transfer=feasibility.donor_surplus_before_allocation,
        donor_surplus_after_transfer=donor_surplus_after,
        receiver_need_at_arrival=feasibility.receiver_need_at_arrival,
        receiver_absorption_capacity=feasibility.receiver_absorption_capacity,
        projected_wastage_avoided=wastage_avoided,
    )
    constraints = ProposalConstraintChecks(
        donor_safety=ConstraintStatus.PASS,
        transit_timing=ConstraintStatus.PASS,
        minimum_shelf_life=ConstraintStatus.PASS,
        link_capacity=ConstraintStatus.PASS,
        receiver_absorption=ConstraintStatus.PASS,
    )
    rejected_summary = tuple(
        f"{alt.from_facility_id or 'N/A'}->{alt.to_facility_id or 'N/A'} "
        f"[{alt.batch_id or 'N/A'}]: {alt.rejection_reason.value}"
        for alt in rejected_alternatives[:10]
    )

    return ProposalReasonTrace(
        proposal_id=proposal_id,
        medicine_id=receiver.medicine_id,
        source_facility=donor.facility_id,
        destination_facility=receiver.facility_id,
        inputs=inputs,
        calculations=calculations,
        constraints=constraints,
        decision=ProposalStatus.PROPOSED,
        receiver_selection_reason=receiver.explanation,
        donor_selection_reason=donor.explanation,
        safety_stock_explanation=safety_stock.explanation,
        surplus_explanation=(
            f"Protected reserve = max({safety_units}, {prot_demand:.2f}) = "
            f"{feasibility.donor_protected_reserve:.2f}; "
            f"surplus before={feasibility.donor_surplus_before_allocation}, "
            f"after={donor_surplus_after}."
        ),
        quantity_derivation=(
            f"min(receiver_need={feasibility.receiver_need_at_arrival}, "
            f"donor_surplus={feasibility.donor_surplus_before_allocation}, "
            f"absorption_cap={feasibility.receiver_absorption_capacity}) = {quantity} units."
        ),
        transport_feasibility_explanation=feasibility.explanation,
        batch_suitability_explanation=(
            f"Batch {batch.batch_id} expires {batch.expiry_date.isoformat()} "
            f"({feasibility.remaining_shelf_life_on_arrival}d remaining on arrival; "
            f"priority={batch.recommendation_type.value})."
        ),
        wastage_avoidance_explanation=(
            f"Estimated expiry wastage avoided = {wastage_avoided:.2f} units "
            f"(capped by Module 02 projected wastage {batch.projected_wastage:.2f})."
        ),
        rejected_alternatives_summary=rejected_summary,
    )
