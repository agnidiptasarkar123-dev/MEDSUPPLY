from dataclasses import dataclass

from app.engine.decision_intelligence.domain import EpistemicCategory
from app.engine.forecasting.domain import ConfidenceStatus
from app.engine.network_intelligence.aggregation import SnapshotAggregationIndex
from app.engine.network_intelligence.constants import (
    EvidenceClassification,
    FindingSeverity,
    FindingType,
    ReviewActionCode,
)
from app.engine.network_intelligence.domain import (
    BottleneckFinding,
    NetworkAnalysisConfig,
    NetworkAnalysisSnapshot,
    NetworkSourceModule,
    NetworkSourceReference,
    RecurrenceInfo,
)
from app.engine.network_intelligence.explanations import (
    assemble_bottleneck_finding,
    make_evidence_fact,
    make_review_action,
)
from app.engine.redistribution.domain import RejectionReason


@dataclass(frozen=True, slots=True)
class RedistributionAnalysisOutput:
    """Consolidated Module 03 + sanitised Module 06 redistribution failure diagnostics."""

    findings: tuple[BottleneckFinding, ...]
    unresolved_shortage_units: int
    rejection_counts_by_reason: dict[str, int]
    saturated_link_ids: tuple[str, ...]
    donor_concentration_pairs: dict[tuple[str, str], float]


def analyze_redistribution_bottlenecks(
    *,
    snapshot: NetworkAnalysisSnapshot,
    index: SnapshotAggregationIndex,
    config: NetworkAnalysisConfig,
) -> RedistributionAnalysisOutput:
    """Detect recurring transfer failure patterns and shared-link saturation."""
    findings: list[BottleneckFinding] = []
    as_of = snapshot.metadata.as_of_date
    win = index.main_window

    # Unresolved shortages from latest summary snapshot(s) without conflating candidate rejections
    unresolved_total = sum(s.unresolved_shortage_units for s in snapshot.redistribution_summaries)

    rej_counts: dict[str, int] = {}
    rej_by_pair: dict[tuple[str, str], list[tuple[str, RejectionReason]]] = {}
    rej_by_link: dict[str, list[RejectionReason]] = {}

    for rc in index.unique_rejected_candidates:
        rname = rc.rejection_reason.value
        rej_counts[rname] = rej_counts.get(rname, 0) + 1
        target_fac = rc.to_facility_id or rc.from_facility_id or "NETWORK"
        rej_by_pair.setdefault((target_fac, rc.medicine_id), []).append(
            (rc.from_facility_id or "NONE", rc.rejection_reason)
        )
        if rc.link_id is not None:
            rej_by_link.setdefault(rc.link_id, []).append(rc.rejection_reason)

    # Examine proposed transfers & donor concentration per receiver-medicine
    proposed_by_link: dict[str, int] = {}
    qty_by_recv_med: dict[tuple[str, str], dict[str, int]] = {}
    for prop in index.unique_transfer_proposals:
        proposed_by_link[prop.link_id] = proposed_by_link.get(prop.link_id, 0) + prop.quantity
        donor_map = qty_by_recv_med.setdefault((prop.to_facility_id, prop.medicine_id), {})
        donor_map[prop.from_facility_id] = donor_map.get(prop.from_facility_id, 0) + prop.quantity

    donor_conc_pairs: dict[tuple[str, str], float] = {}
    for rm_pair, donor_qtys in qty_by_recv_med.items():
        tot = sum(donor_qtys.values())
        donor_conc_pairs[rm_pair] = round(max(donor_qtys.values()) / tot, 6)

    # Distinct workflow transfer events separated strictly from candidate rejections
    wf_transfer_rejections = [
        wf
        for wf in index.workflow_events_in_window
        if wf.recommendation_type == "TRANSFER"
        and (wf.new_status == "REJECTED" or wf.rejection_category is not None)
    ]

    for pair, items in sorted(rej_by_pair.items()):
        fac_id, med_id = pair
        wf_pair_rejs = [
            wf
            for wf in wf_transfer_rejections
            if wf.facility_id == fac_id or wf.to_facility_id == fac_id
            if wf.medicine_id == med_id
        ]
        distinct_reasons = sorted({r.value for _, r in items})
        total_events = len(items) + len(wf_pair_rejs)
        is_recurring = total_events >= config.min_redistribution_rejections_for_pattern
        if not is_recurring:
            continue

        reason_summary = ", ".join(distinct_reasons)
        has_link_or_transit_block = any(
            r
            in (
                RejectionReason.NO_DIRECT_TRANSIT_LINK,
                RejectionReason.TRANSIT_TOO_SLOW,
                RejectionReason.INSUFFICIENT_LINK_CAPACITY,
            )
            for _, r in items
        )
        has_donor_constraint = any(
            r
            in (
                RejectionReason.INSUFFICIENT_DONOR_SURPLUS,
                RejectionReason.BELOW_SAFETY_STOCK,
                RejectionReason.DONOR_AT_RISK,
            )
            for _, r in items
        )
        sev = (
            FindingSeverity.HIGH
            if (unresolved_total > 0 and (len(items) >= 3 or has_link_or_transit_block))
            else FindingSeverity.MEDIUM
        )
        action = (
            make_review_action(
                ReviewActionCode.EXAMINE_DONOR_CONSTRAINTS,
                f"Examine donor reserve limits & rejected paths for ({fac_id}, {med_id}).",
            )
            if has_donor_constraint
            else make_review_action(
                ReviewActionCode.REVIEW_ALTERNATIVE_ROUTE,
                f"Review transit feasibility & link constraints for ({fac_id}, {med_id}).",
            )
        )
        facts = (
            make_evidence_fact(
                source_module=NetworkSourceModule.MODULE_03_REDISTRIBUTION,
                source_entity_type="RejectedCandidate",
                source_record_id=f"{fac_id}:{med_id}",
                facility_id=fac_id,
                medicine_id=med_id,
                metric_name="unique_rejected_candidates",
                display_label="Unique redistribution candidate rejections",
                typed_value=len(items),
                unit="candidates",
                as_of_date=as_of,
                confidence_status=ConfidenceStatus.HIGH,
                source_path="redistribution_summaries.rejected_candidates",
                epistemic_category=EpistemicCategory.CALCULATED,
            ),
        )
        refs = (
            NetworkSourceReference(
                source_module=NetworkSourceModule.MODULE_03_REDISTRIBUTION,
                entity_type="RejectedCandidateGroup",
                record_id=f"{fac_id}:{med_id}",
                observation_date=as_of,
            ),
        )
        findings.append(
            assemble_bottleneck_finding(
                finding_type=FindingType.REDISTRIBUTION_FAILURE_PATTERN,
                proposed_severity=sev,
                evidence_classification=EvidenceClassification.RECURRING_OBSERVED_PATTERN,
                confidence_status=ConfidenceStatus.HIGH,
                title=f"Repeated redistribution candidate rejections for ({fac_id}, {med_id})",
                summary=(
                    f"{len(items)} deduplicated redistribution candidate rejection(s) and "
                    f"{len(wf_pair_rejs)} workflow rejection(s) occurred for ({fac_id}, {med_id}) "
                    f"across reason(s): {reason_summary}. Candidate rejections are tracked "
                    "separately from actual physical stockouts."
                ),
                affected_facility_ids=() if fac_id == "NETWORK" else (fac_id,),
                affected_medicine_ids=(med_id,),
                affected_supplier_ids=(),
                affected_transit_link_ids=(),
                observation_start_date=win.start_date,
                observation_end_date=win.end_date,
                raw_metrics={
                    "unique_candidate_rejections": len(items),
                    "workflow_rejections": len(wf_pair_rejs),
                    "distinct_rejection_reasons": reason_summary,
                    "donor_concentration_top_share": donor_conc_pairs.get((fac_id, med_id)),
                },
                recurrence_information=RecurrenceInfo(
                    is_recurring=True,
                    recurrence_count=total_events,
                    minimum_threshold_required=config.min_redistribution_rejections_for_pattern,
                    observation_periods_with_data=len(snapshot.redistribution_summaries)
                    + (1 if wf_pair_rejs else 0),
                    recurrence_rate=None,
                    basis="Multiple deduplicated Module 03 / Module 06 redistribution rejections.",
                ),
                dependency_path=None,
                contributing_factors=tuple(f"Rejection reason: {r}" for r in distinct_reasons),
                evidence_facts=facts,
                source_references=refs,
                data_quality_warnings=(),
                recommended_review_actions=(action,),
                recurrence_score=min(1.0, total_events / 5.0),
                impact_score=0.7 if unresolved_total > 0 else 0.4,
                dependency_score=0.5 if has_link_or_transit_block else 0.3,
                data_completeness_score=1.0,
                scoring_rationale=f"Total deduplicated rejections={total_events}.",
            )
        )

    saturated_links: list[str] = []
    for link_id in sorted(index.links_by_id):
        link = index.links_by_id[link_id]
        used = proposed_by_link.get(link_id, 0)
        cap_rejs = sum(
            1
            for r in rej_by_link.get(link_id, [])
            if r == RejectionReason.INSUFFICIENT_LINK_CAPACITY
        )
        utilization = used / link.max_units if link.max_units > 0 else 0.0
        if cap_rejs > 0 or (
            utilization >= config.low_link_capacity_ratio_threshold and unresolved_total > 0
        ):
            saturated_links.append(link_id)
            findings.append(
                assemble_bottleneck_finding(
                    finding_type=FindingType.LINK_CAPACITY_BOTTLENECK,
                    proposed_severity=(
                        FindingSeverity.HIGH if cap_rejs >= 2 else FindingSeverity.MEDIUM
                    ),
                    evidence_classification=EvidenceClassification.CURRENT_PROBLEM,
                    confidence_status=ConfidenceStatus.HIGH,
                    title=f"Transit link capacity constraint on {link_id}",
                    summary=(
                        f"Directed link {link_id} ({link.from_facility_id}->{link.to_facility_id}, "
                        f"max_units={link.max_units}) has allocated={used} units "
                        f"({utilization:.1%} utilization) and {cap_rejs} "
                        "capacity-rejection trace(s)."
                    ),
                    affected_facility_ids=(link.from_facility_id, link.to_facility_id),
                    affected_medicine_ids=(),
                    affected_supplier_ids=(),
                    affected_transit_link_ids=(link_id,),
                    observation_start_date=win.start_date,
                    observation_end_date=win.end_date,
                    raw_metrics={
                        "link_max_units": link.max_units,
                        "proposed_units_on_link": used,
                        "capacity_utilization": round(utilization, 6),
                        "capacity_rejection_count": cap_rejs,
                    },
                    recurrence_information=RecurrenceInfo(
                        is_recurring=cap_rejs >= config.min_redistribution_rejections_for_pattern,
                        recurrence_count=max(cap_rejs, 1 if used > 0 else 0),
                        minimum_threshold_required=config.min_redistribution_rejections_for_pattern,
                        observation_periods_with_data=max(
                            1, len(snapshot.redistribution_summaries)
                        ),
                        recurrence_rate=None,
                        basis="Derived from actual transfer allocations/rejections vs max_units.",
                    ),
                    dependency_path=None,
                    contributing_factors=(
                        f"Link utilization={utilization:.2f}, capacity_rejections={cap_rejs}",
                    ),
                    evidence_facts=(
                        make_evidence_fact(
                            source_module=NetworkSourceModule.MODULE_03_REDISTRIBUTION,
                            source_entity_type="TransitLink",
                            source_record_id=link_id,
                            facility_id=link.to_facility_id,
                            medicine_id="NETWORK",
                            metric_name="link_max_units",
                            display_label="Transit link capacity cap",
                            typed_value=link.max_units,
                            unit="units",
                            as_of_date=as_of,
                            confidence_status=ConfidenceStatus.HIGH,
                            source_path="transit_links.max_units",
                            epistemic_category=EpistemicCategory.CALCULATED,
                        ),
                    ),
                    source_references=(
                        NetworkSourceReference(
                            source_module=NetworkSourceModule.MODULE_03_REDISTRIBUTION,
                            entity_type="TransitLink",
                            record_id=link_id,
                        ),
                    ),
                    data_quality_warnings=(),
                    recommended_review_actions=(
                        make_review_action(
                            ReviewActionCode.EVALUATE_TRANSPORT_CAPACITY,
                            f"Evaluate dispatch frequency or transport capacity along {link_id}.",
                        ),
                    ),
                    recurrence_score=min(1.0, cap_rejs / 4.0),
                    impact_score=min(1.0, max(utilization, 0.5)),
                    dependency_score=0.6,
                    data_completeness_score=1.0,
                    scoring_rationale=f"Link utilization={utilization:.2f}, rejections={cap_rejs}.",
                )
            )

    return RedistributionAnalysisOutput(
        findings=tuple(findings),
        unresolved_shortage_units=unresolved_total,
        rejection_counts_by_reason=dict(sorted(rej_counts.items())),
        saturated_link_ids=tuple(sorted(saturated_links)),
        donor_concentration_pairs=donor_conc_pairs,
    )
