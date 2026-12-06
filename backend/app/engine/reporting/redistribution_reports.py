from collections import defaultdict

from app.engine.redistribution.domain import RejectionReason
from app.engine.reporting.aggregation import ReportAggregationIndex
from app.engine.reporting.constants import EpistemicClassification
from app.engine.reporting.domain import (
    PaginationSpec,
    RedistributionPerformanceReport,
    RedistributionPerformanceRow,
    ReportFilter,
    ReportSnapshot,
)
from app.engine.reporting.filters import facility_allowed, medicine_allowed, paginate_sequence
from app.engine.reporting.validation import compute_canonical_sha256, safe_divide


def build_redistribution_performance_report(
    snapshot: ReportSnapshot,
    index: ReportAggregationIndex,
    report_filter: ReportFilter,
    pagination: PaginationSpec | None = None,
) -> RedistributionPerformanceReport:
    """Build Category 05 RedistributionPerformanceReport without double-counting proposals."""
    as_of = snapshot.metadata.as_of_date
    report_id = compute_canonical_sha256(
        "RPT-REDIST",
        {
            "snapshot": snapshot.metadata.snapshot_fingerprint,
            "filter": report_filter.model_dump(mode="json"),
        },
    )

    proposed_by_unit: dict[str, int] = defaultdict(int)
    approved_by_unit: dict[str, int] = defaultdict(int)
    rejected_by_unit: dict[str, int] = defaultdict(int)
    in_transit_by_unit: dict[str, int] = defaultdict(int)
    completed_by_unit: dict[str, int] = defaultdict(int)
    pending_by_unit: dict[str, int] = defaultdict(int)
    hyp_wastage_avoided_by_unit: dict[str, float] = defaultdict(float)
    reserve_protected_by_unit: dict[str, float] = defaultdict(float)

    donor_pair_surplus_seen: set[tuple[str, str]] = set()
    total_donor_surplus_units = 0
    total_allocated_donor_units = 0

    rows: list[RedistributionPerformanceRow] = []
    for prop in index.dedup_proposals:
        if not (
            facility_allowed(prop.from_facility_id, report_filter)
            or facility_allowed(prop.to_facility_id, report_filter)
        ):
            continue
        if not medicine_allowed(prop.medicine_id, report_filter):
            continue
        if (
            report_filter.confidence_statuses
            and prop.confidence_status not in report_filter.confidence_statuses
        ):
            continue

        wf = index.workflows_by_source_rec.get(prop.proposal_id)
        wf_status = wf.current_status if wf is not None else "PROPOSED"
        if report_filter.workflow_statuses and wf_status not in report_filter.workflow_statuses:
            continue

        unit = index.unit_by_medicine[prop.medicine_id]
        proposed_by_unit[unit] += prop.quantity
        hyp_wastage_avoided_by_unit[unit] = round(
            hyp_wastage_avoided_by_unit[unit] + prop.projected_wastage_avoided,
            4,
        )

        approved_qty = 0
        in_transit_qty = 0
        completed_qty = 0
        rejected_qty = 0
        pending_qty = 0

        if wf_status == "APPROVED":
            approved_qty = prop.quantity
            approved_by_unit[unit] += prop.quantity
            epistemic_qty = EpistemicClassification.CONFIRMED
        elif wf_status == "IN_TRANSIT":
            in_transit_qty = prop.quantity
            in_transit_by_unit[unit] += prop.quantity
            epistemic_qty = EpistemicClassification.CONFIRMED
        elif wf_status == "COMPLETED":
            completed_qty = prop.quantity
            completed_by_unit[unit] += prop.quantity
            epistemic_qty = EpistemicClassification.CONFIRMED
        elif wf_status == "REJECTED":
            rejected_qty = prop.quantity
            rejected_by_unit[unit] += prop.quantity
            epistemic_qty = EpistemicClassification.OBSERVED
        else:
            pending_qty = prop.quantity
            pending_by_unit[unit] += prop.quantity
            epistemic_qty = EpistemicClassification.PROPOSED

        total_allocated_donor_units += prop.quantity
        pair = (prop.from_facility_id, prop.medicine_id)
        if pair not in donor_pair_surplus_seen:
            donor_pair_surplus_seen.add(pair)
            reserve_protected_by_unit[unit] = round(
                reserve_protected_by_unit[unit] + prop.donor_protected_reserve,
                4,
            )

        rows.append(
            RedistributionPerformanceRow(
                proposal_id=prop.proposal_id,
                from_facility_id=prop.from_facility_id,
                to_facility_id=prop.to_facility_id,
                medicine_id=prop.medicine_id,
                unit=unit,
                batch_id=prop.batch_id,
                link_id=prop.link_id,
                proposed_quantity=prop.quantity,
                workflow_status=wf_status,
                approved_quantity=approved_qty,
                in_transit_quantity=in_transit_qty,
                completed_simulated_quantity=completed_qty,
                rejected_quantity=rejected_qty,
                pending_review_quantity=pending_qty,
                donor_protected_reserve=prop.donor_protected_reserve,
                donor_remaining_surplus=prop.donor_remaining_surplus,
                transit_days=prop.transit_days,
                remaining_shelf_life_on_arrival=prop.remaining_shelf_life_on_arrival,
                hypothetical_wastage_avoided=prop.projected_wastage_avoided,
                quantity_epistemic=epistemic_qty,
                wastage_avoidance_epistemic=EpistemicClassification.HYPOTHETICAL,
            )
        )

    unresolved_by_unit: dict[str, int] = defaultdict(int)
    eligible_routes = 0
    rejected_routes = 0
    for rs in snapshot.redistribution_summaries:
        eligible_routes += rs.eligible_routes
        rejected_routes += rs.rejected_routes
        for d in rs.donor_assessments:
            if (
                d.eligible
                and facility_allowed(d.facility_id, report_filter)
                and medicine_allowed(d.medicine_id, report_filter)
            ):
                total_donor_surplus_units += d.safe_surplus_units
        for recv in rs.receiver_assessments:
            if (
                recv.eligible
                and facility_allowed(recv.facility_id, report_filter)
                and medicine_allowed(recv.medicine_id, report_filter)
            ):
                allocated = sum(
                    p.quantity
                    for p in index.dedup_proposals
                    if p.to_facility_id == recv.facility_id and p.medicine_id == recv.medicine_id
                )
                rem = max(0, recv.baseline_need_units - allocated)
                if rem > 0:
                    unresolved_by_unit[index.unit_by_medicine[recv.medicine_id]] += rem

    rejection_dist: dict[RejectionReason, int] = defaultdict(int)
    shelf_life_failures = 0
    capacity_failures = 0
    for rc in index.dedup_rejected_candidates:
        matches_fac = (
            not report_filter.facility_ids
            or (
                rc.from_facility_id is not None
                and rc.from_facility_id in report_filter.facility_ids
            )
            or (rc.to_facility_id is not None and rc.to_facility_id in report_filter.facility_ids)
        )
        if not matches_fac or not medicine_allowed(rc.medicine_id, report_filter):
            continue
        rejection_dist[rc.rejection_reason] += 1
        if rc.rejection_reason == RejectionReason.INSUFFICIENT_SHELF_LIFE:
            shelf_life_failures += 1
        if rc.rejection_reason == RejectionReason.INSUFFICIENT_LINK_CAPACITY:
            capacity_failures += 1

    donor_utilisation = (
        round(u, 6)
        if (u := safe_divide(float(total_allocated_donor_units), float(total_donor_surplus_units)))
        is not None
        else None
    )

    sorted_rows = tuple(sorted(rows, key=lambda r: r.proposal_id))
    paged_rows, page_meta = paginate_sequence(sorted_rows, pagination)
    return RedistributionPerformanceReport(
        report_id=report_id,
        as_of_date=as_of,
        total_generated_proposals=len(sorted_rows),
        proposed_quantities_by_unit=dict(sorted(proposed_by_unit.items())),
        approved_quantities_by_unit=dict(sorted(approved_by_unit.items())),
        rejected_quantities_by_unit=dict(sorted(rejected_by_unit.items())),
        in_transit_quantities_by_unit=dict(sorted(in_transit_by_unit.items())),
        completed_simulated_quantities_by_unit=dict(sorted(completed_by_unit.items())),
        pending_review_quantities_by_unit=dict(sorted(pending_by_unit.items())),
        unresolved_receiver_demand_by_unit=dict(sorted(unresolved_by_unit.items())),
        rejection_reason_distribution=dict(
            sorted(rejection_dist.items(), key=lambda x: x[0].value)
        ),
        donor_utilisation_ratio=donor_utilisation,
        donor_reserve_protected_units_by_unit=dict(sorted(reserve_protected_by_unit.items())),
        eligible_routes_count=eligible_routes,
        rejected_routes_count=rejected_routes,
        shelf_life_failure_count=shelf_life_failures,
        capacity_constraint_failure_count=capacity_failures,
        hypothetical_wastage_avoided_by_unit=dict(sorted(hyp_wastage_avoided_by_unit.items())),
        realised_simulated_completed_units_by_unit=dict(sorted(completed_by_unit.items())),
        rows=paged_rows,
        pagination=page_meta,
    )
