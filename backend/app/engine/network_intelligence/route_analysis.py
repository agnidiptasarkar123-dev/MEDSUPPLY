from dataclasses import dataclass

from app.engine.decision_intelligence.domain import EpistemicCategory
from app.engine.forecasting.domain import ConfidenceStatus, RiskTier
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
from app.engine.network_intelligence.graph import (
    RegionalDependencyGraph,
    analyze_link_removal_impact,
    compute_all_reachable_pairs,
    shortest_transit_path_dijkstra,
)


@dataclass(frozen=True, slots=True)
class RouteAnalysisOutput:
    """Outputs of directed link vulnerability, bridge-removal, and disruption checks."""

    findings: tuple[BottleneckFinding, ...]
    single_route_link_ids: tuple[str, ...]
    critical_bridge_link_ids: tuple[str, ...]
    low_capacity_link_ids: tuple[str, ...]
    repeated_historical_disruption_link_ids: tuple[str, ...]
    digital_twin_disrupted_link_ids: tuple[str, ...]
    connected_pairs_count: int
    isolated_facility_ids: tuple[str, ...]
    average_shortest_path_days: float | None


def analyze_route_vulnerabilities(
    *,
    snapshot: NetworkAnalysisSnapshot,
    index: SnapshotAggregationIndex,
    graph: RegionalDependencyGraph,
    config: NetworkAnalysisConfig,
) -> RouteAnalysisOutput:
    """Detect single-route dependencies, bridges, capacity exposure, and historical disruptions."""
    findings: list[BottleneckFinding] = []
    as_of = snapshot.metadata.as_of_date
    win = index.main_window

    base_pairs = compute_all_reachable_pairs(graph)
    base_pair_set = frozenset(base_pairs)

    # Shortest path average over directed reachable facility pairs
    sp_days: list[int] = []
    for src, dst in base_pairs:
        sp = shortest_transit_path_dijkstra(graph, src, dst)
        assert sp is not None
        sp_days.append(sp.total_transit_days)
    avg_sp = round(sum(sp_days) / len(sp_days), 6) if sp_days else None

    # Facilities with zero incoming or outgoing transit links
    inbound_facs = {link.to_facility_id for link in graph.links_by_id.values()}
    outbound_facs = {link.from_facility_id for link in graph.links_by_id.values()}
    isolated_facs = tuple(
        sorted(
            fid
            for fid in graph.facility_ids
            if fid not in inbound_facs and fid not in outbound_facs
        )
    )

    # Digital Twin hypothetical disrupted links are tracked separately for metrics—NEVER historical
    dt_disrupted_links: set[str] = set()
    for res in snapshot.digital_twin_results:
        for rec in res.route_disruption_history:
            dt_disrupted_links.add(rec.transit_link_id)

    # Destination demand & at-risk check (never brand small links bottlenecks without demand data)
    demand_at_facility: dict[str, float] = {fid: 0.0 for fid in graph.facility_ids}
    at_risk_facility: set[str] = set()
    for (fid, _med_id), fc in index.forecasts_by_pair.items():
        if fc.forecast_daily_demand is not None:
            demand_at_facility[fid] = demand_at_facility.get(fid, 0.0) + fc.forecast_daily_demand
        if fc.risk_tier in (RiskTier.CRITICAL, RiskTier.HIGH):
            at_risk_facility.add(fid)

    single_route_links: list[str] = []
    critical_bridges: list[str] = []
    low_cap_links: list[str] = []
    repeated_disrupted_links: list[str] = []

    for link_id in sorted(graph.links_by_id):
        link = graph.links_by_id[link_id]
        impact = analyze_link_removal_impact(graph, link_id, baseline_pairs=base_pair_set)
        hist_disruptions = index.route_disruptions_by_link.get(link_id, ())

        target_at_risk = link.to_facility_id in at_risk_facility
        no_alts = impact.direct_pair_alternatives_remaining == 0

        if no_alts:
            single_route_links.append(link_id)
            prop_sev = (
                FindingSeverity.HIGH
                if (impact.isolates_target_completely and target_at_risk)
                else FindingSeverity.STRUCTURAL_ONLY
            )
            findings.append(
                assemble_bottleneck_finding(
                    finding_type=FindingType.SINGLE_ROUTE_DEPENDENCY,
                    proposed_severity=prop_sev,
                    evidence_classification=EvidenceClassification.STRUCTURAL_VULNERABILITY,
                    confidence_status=ConfidenceStatus.HIGH,
                    title=(
                        f"Single-route directed dependency on {link_id} "
                        f"({link.from_facility_id} -> {link.to_facility_id})"
                    ),
                    summary=(
                        f"No alternative directed transit path exists from {link.from_facility_id} "
                        f"to {link.to_facility_id} without link {link_id} "
                        f"(lost_pairs={len(impact.lost_facility_pairs)}, "
                        f"isolates_target={impact.isolates_target_completely}). This is a "
                        "structural topology dependency, not an observed historical outage."
                    ),
                    affected_facility_ids=(link.from_facility_id, link.to_facility_id),
                    affected_medicine_ids=(),
                    affected_supplier_ids=(),
                    affected_transit_link_ids=(link_id,),
                    observation_start_date=win.start_date,
                    observation_end_date=win.end_date,
                    raw_metrics={
                        "baseline_reachable_pairs": impact.baseline_reachable_pairs,
                        "remaining_reachable_pairs": impact.remaining_reachable_pairs,
                        "lost_pair_count": len(impact.lost_facility_pairs),
                        "direct_alternatives_remaining": 0,
                        "isolates_target_completely": impact.isolates_target_completely,
                        "transit_days": link.transit_days,
                        "max_units": link.max_units,
                    },
                    recurrence_information=RecurrenceInfo(
                        is_recurring=False,
                        recurrence_count=0,
                        minimum_threshold_required=config.min_route_disruption_occurrences,
                        observation_periods_with_data=len(hist_disruptions),
                        recurrence_rate=None,
                        basis="Structural graph reachability property after directed edge removal.",
                    ),
                    dependency_path=None,
                    contributing_factors=(
                        f"0 directed alternatives from {link.from_facility_id} to "
                        f"{link.to_facility_id}",
                        *(
                            ("Target facility is currently CRITICAL/HIGH risk",)
                            if target_at_risk
                            else ()
                        ),
                    ),
                    evidence_facts=(
                        make_evidence_fact(
                            source_module=NetworkSourceModule.MODULE_03_REDISTRIBUTION,
                            source_entity_type="TransitLink",
                            source_record_id=link_id,
                            facility_id=link.to_facility_id,
                            medicine_id="NETWORK",
                            metric_name="direct_alternatives_remaining",
                            display_label="Alternative directed routes remaining",
                            typed_value=0,
                            unit="paths",
                            as_of_date=as_of,
                            confidence_status=ConfidenceStatus.HIGH,
                            source_path="transit_links",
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
                            ReviewActionCode.REVIEW_ALTERNATIVE_ROUTE,
                            "Review contingency or secondary directed route to "
                            f"{link.to_facility_id}.",
                        ),
                    ),
                    recurrence_score=0.0,
                    impact_score=min(
                        1.0,
                        len(impact.lost_facility_pairs) / max(1, impact.baseline_reachable_pairs),
                    ),
                    dependency_score=1.0,
                    data_completeness_score=1.0,
                    scoring_rationale="Zero directed alternatives remain upon link removal.",
                )
            )

        if len(impact.lost_facility_pairs) >= 2:
            critical_bridges.append(link_id)
            findings.append(
                assemble_bottleneck_finding(
                    finding_type=FindingType.CRITICAL_CONNECTIVITY_LINK,
                    proposed_severity=(
                        FindingSeverity.HIGH
                        if len(impact.lost_facility_pairs) >= 3 or impact.isolates_target_completely
                        else FindingSeverity.STRUCTURAL_ONLY
                    ),
                    evidence_classification=EvidenceClassification.STRUCTURAL_VULNERABILITY,
                    confidence_status=ConfidenceStatus.HIGH,
                    title=f"Critical connectivity bridge {link_id}",
                    summary=(
                        f"Removing directed link {link_id} disconnects "
                        f"{len(impact.lost_facility_pairs)} directed donor-recipient facility "
                        "pairs across the network."
                    ),
                    affected_facility_ids=tuple(
                        sorted(
                            {f for pair in impact.lost_facility_pairs for f in pair}
                            | {link.from_facility_id, link.to_facility_id}
                        )
                    ),
                    affected_medicine_ids=(),
                    affected_supplier_ids=(),
                    affected_transit_link_ids=(link_id,),
                    observation_start_date=win.start_date,
                    observation_end_date=win.end_date,
                    raw_metrics={
                        "lost_pair_count": len(impact.lost_facility_pairs),
                        "baseline_reachable_pairs": impact.baseline_reachable_pairs,
                        "isolates_target_completely": impact.isolates_target_completely,
                    },
                    recurrence_information=RecurrenceInfo(
                        is_recurring=False,
                        recurrence_count=0,
                        minimum_threshold_required=1,
                        observation_periods_with_data=1,
                        recurrence_rate=None,
                        basis="Directed bridge impact calculated via copied-graph BFS removal.",
                    ),
                    dependency_path=None,
                    contributing_factors=(
                        f"Removal disconnects {len(impact.lost_facility_pairs)} directed pairs",
                    ),
                    evidence_facts=(
                        make_evidence_fact(
                            source_module=NetworkSourceModule.MODULE_03_REDISTRIBUTION,
                            source_entity_type="TransitLink",
                            source_record_id=link_id,
                            facility_id=link.to_facility_id,
                            medicine_id="NETWORK",
                            metric_name="lost_facility_pairs_on_removal",
                            display_label="Disconnected pairs on link removal",
                            typed_value=len(impact.lost_facility_pairs),
                            unit="pairs",
                            as_of_date=as_of,
                            confidence_status=ConfidenceStatus.HIGH,
                            source_path="transit_links",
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
                            ReviewActionCode.REVIEW_ALTERNATIVE_ROUTE,
                            f"Evaluate network redundancy around bridge link {link_id}.",
                        ),
                    ),
                    recurrence_score=0.0,
                    impact_score=min(
                        1.0,
                        len(impact.lost_facility_pairs) / max(1, impact.baseline_reachable_pairs),
                    ),
                    dependency_score=0.9,
                    data_completeness_score=1.0,
                    scoring_rationale=f"Disconnecting {len(impact.lost_facility_pairs)} pairs.",
                )
            )

        # Low capacity check strictly gated by destination horizon demand vs link max_units
        dest_daily_demand = demand_at_facility.get(link.to_facility_id, 0.0)
        horizon_need = dest_daily_demand * max(link.transit_days, 7)
        if horizon_need > 0.0 and link.max_units < horizon_need * 0.5 and target_at_risk:
            low_cap_links.append(link_id)
            findings.append(
                assemble_bottleneck_finding(
                    finding_type=FindingType.LOW_TRANSPORT_CAPACITY,
                    proposed_severity=FindingSeverity.MEDIUM,
                    evidence_classification=EvidenceClassification.STRUCTURAL_VULNERABILITY,
                    confidence_status=ConfidenceStatus.MEDIUM,
                    title=f"Low link capacity vs downstream demand on {link_id}",
                    summary=(
                        f"Link {link_id} cap ({link.max_units} units) covers < 50% of estimated "
                        f"at-risk downstream replenishment window need ({horizon_need:.1f} units)."
                    ),
                    affected_facility_ids=(link.from_facility_id, link.to_facility_id),
                    affected_medicine_ids=(),
                    affected_supplier_ids=(),
                    affected_transit_link_ids=(link_id,),
                    observation_start_date=win.start_date,
                    observation_end_date=win.end_date,
                    raw_metrics={
                        "max_units": link.max_units,
                        "destination_window_demand_units": round(horizon_need, 4),
                    },
                    recurrence_information=RecurrenceInfo(
                        is_recurring=False,
                        recurrence_count=0,
                        minimum_threshold_required=1,
                        observation_periods_with_data=1,
                        recurrence_rate=None,
                        basis="Capacity checked directly against Module 01 destination demand.",
                    ),
                    dependency_path=None,
                    contributing_factors=(
                        f"max_units={link.max_units} vs demand_window={horizon_need:.1f}u",
                    ),
                    evidence_facts=(),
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
                            f"Evaluate capacity expansion on {link_id} relative to demand.",
                        ),
                    ),
                    recurrence_score=0.0,
                    impact_score=0.55,
                    dependency_score=0.6,
                    data_completeness_score=0.9,
                    scoring_rationale="Capacity falls well below downstream at-risk demand.",
                )
            )

        # Historical observed route disruptions (STRICTLY excluding Digital Twin simulations!)
        if len(hist_disruptions) >= config.min_route_disruption_occurrences:
            repeated_disrupted_links.append(link_id)
            blocked_cnt = sum(1 for r in hist_disruptions if r.route_blocked)
            findings.append(
                assemble_bottleneck_finding(
                    finding_type=FindingType.REPEATED_ROUTE_DISRUPTION,
                    proposed_severity=(
                        FindingSeverity.CRITICAL
                        if (blocked_cnt >= 2 and no_alts)
                        else FindingSeverity.HIGH
                    ),
                    evidence_classification=EvidenceClassification.RECURRING_OBSERVED_PATTERN,
                    confidence_status=ConfidenceStatus.HIGH,
                    title=f"Repeated observed route disruptions on {link_id}",
                    summary=(
                        f"Recorded {len(hist_disruptions)} observed disruption(s) ({blocked_cnt} "
                        f"full blockages) on {link_id} inside [{win.start_date.isoformat()}, "
                        f"{win.end_date.isoformat()}]."
                    ),
                    affected_facility_ids=(link.from_facility_id, link.to_facility_id),
                    affected_medicine_ids=(),
                    affected_supplier_ids=(),
                    affected_transit_link_ids=(link_id,),
                    observation_start_date=win.start_date,
                    observation_end_date=win.end_date,
                    raw_metrics={
                        "disruption_count": len(hist_disruptions),
                        "blocked_count": blocked_cnt,
                        "no_alternatives": no_alts,
                    },
                    recurrence_information=RecurrenceInfo(
                        is_recurring=True,
                        recurrence_count=len(hist_disruptions),
                        minimum_threshold_required=config.min_route_disruption_occurrences,
                        observation_periods_with_data=len(hist_disruptions),
                        recurrence_rate=None,
                        basis="Multiple observed RouteDisruptionObservation events on link.",
                    ),
                    dependency_path=None,
                    contributing_factors=(
                        f"{len(hist_disruptions)} historical disruption observations",
                    ),
                    evidence_facts=(
                        make_evidence_fact(
                            source_module=NetworkSourceModule.MODULE_03_REDISTRIBUTION,
                            source_entity_type="RouteDisruptionObservation",
                            source_record_id=link_id,
                            facility_id=link.to_facility_id,
                            medicine_id="NETWORK",
                            metric_name="observed_route_disruptions",
                            display_label="Observed route disruption events",
                            typed_value=len(hist_disruptions),
                            unit="events",
                            as_of_date=as_of,
                            confidence_status=ConfidenceStatus.HIGH,
                            source_path="route_disruption_observations",
                            epistemic_category=EpistemicCategory.OBSERVED,
                        ),
                    ),
                    source_references=tuple(
                        NetworkSourceReference(
                            source_module=NetworkSourceModule.MODULE_03_REDISTRIBUTION,
                            entity_type="RouteDisruptionObservation",
                            record_id=r.source_record_id,
                            observation_date=r.disruption_date,
                        )
                        for r in hist_disruptions
                    ),
                    data_quality_warnings=(),
                    recommended_review_actions=(
                        make_review_action(
                            ReviewActionCode.REVIEW_ALTERNATIVE_ROUTE,
                            f"Establish contingency routing bypassing disruption-prone {link_id}.",
                        ),
                    ),
                    recurrence_score=min(1.0, len(hist_disruptions) / 4.0),
                    impact_score=0.85 if no_alts else 0.55,
                    dependency_score=0.9 if no_alts else 0.5,
                    data_completeness_score=1.0,
                    scoring_rationale=(
                        f"Observed disruptions={len(hist_disruptions)}, no_alts={no_alts}."
                    ),
                )
            )

    return RouteAnalysisOutput(
        findings=tuple(findings),
        single_route_link_ids=tuple(sorted(single_route_links)),
        critical_bridge_link_ids=tuple(sorted(critical_bridges)),
        low_capacity_link_ids=tuple(sorted(low_cap_links)),
        repeated_historical_disruption_link_ids=tuple(sorted(repeated_disrupted_links)),
        digital_twin_disrupted_link_ids=tuple(sorted(dt_disrupted_links)),
        connected_pairs_count=len(base_pairs),
        isolated_facility_ids=isolated_facs,
        average_shortest_path_days=avg_sp,
    )
