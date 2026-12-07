from app.engine.network_intelligence.aggregation import build_snapshot_aggregation_index
from app.engine.network_intelligence.comparison import compare_network_reports
from app.engine.network_intelligence.constants import (
    SEVERITY_SORT_ORDER,
    FindingSeverity,
    FindingType,
)
from app.engine.network_intelligence.demand_supply_analysis import analyze_demand_supply_mismatch
from app.engine.network_intelligence.dependency_analysis import analyze_digital_twin_vulnerabilities
from app.engine.network_intelligence.domain import (
    BottleneckFinding,
    DataQualitySummary,
    NetworkAnalysisConfig,
    NetworkAnalysisSnapshot,
    NetworkComparisonResult,
    NetworkDependencySummary,
    NetworkIntelligenceReport,
    NetworkReasoningTrace,
    ProjectedWastageSummary,
    SupplierDependencySummary,
    TransportationVulnerabilitySummary,
    UnresolvedShortageSummary,
)
from app.engine.network_intelligence.expiry_analysis import analyze_expiry_hotspots
from app.engine.network_intelligence.facility_analysis import analyze_facility_bottlenecks
from app.engine.network_intelligence.graph import (
    build_regional_dependency_graph,
    compute_fragmentation_components,
    compute_strongly_connected_components,
)
from app.engine.network_intelligence.observations import attach_canonical_snapshot_fingerprint
from app.engine.network_intelligence.redistribution_analysis import (
    analyze_redistribution_bottlenecks,
)
from app.engine.network_intelligence.route_analysis import analyze_route_vulnerabilities
from app.engine.network_intelligence.supplier_analysis import analyze_supplier_dependencies
from app.engine.network_intelligence.systemic_risk import detect_systemic_risks
from app.engine.network_intelligence.validation import compute_canonical_sha256


def create_network_analysis_snapshot(
    snapshot: NetworkAnalysisSnapshot,
) -> NetworkAnalysisSnapshot:
    """Validate and attach canonical SHA-256 fingerprint to a regional network snapshot."""
    return attach_canonical_snapshot_fingerprint(snapshot)


def _sort_findings(findings: list[BottleneckFinding]) -> tuple[BottleneckFinding, ...]:
    """Deterministically sort findings by severity, priority index descending, and finding_id."""
    return tuple(
        sorted(
            findings,
            key=lambda f: (
                SEVERITY_SORT_ORDER[f.severity],
                -f.score_dimensions.normalized_priority_index,
                f.finding_type.value,
                f.finding_id,
            ),
        )
    )


def analyze_network_bottlenecks(
    snapshot: NetworkAnalysisSnapshot,
    config: NetworkAnalysisConfig | None = None,
) -> NetworkIntelligenceReport:
    """Execute deterministic Module 08 Network Bottleneck Intelligence analysis."""
    resolved_config = config if config is not None else NetworkAnalysisConfig()
    fingerprinted_snap = attach_canonical_snapshot_fingerprint(snapshot)
    index = build_snapshot_aggregation_index(snapshot=fingerprinted_snap, config=resolved_config)
    graph = build_regional_dependency_graph(snapshot=fingerprinted_snap)

    fac_out = analyze_facility_bottlenecks(
        snapshot=fingerprinted_snap, index=index, config=resolved_config
    )
    sup_out = analyze_supplier_dependencies(
        snapshot=fingerprinted_snap, index=index, config=resolved_config
    )
    route_out = analyze_route_vulnerabilities(
        snapshot=fingerprinted_snap, index=index, graph=graph, config=resolved_config
    )
    redist_out = analyze_redistribution_bottlenecks(
        snapshot=fingerprinted_snap, index=index, config=resolved_config
    )
    exp_out = analyze_expiry_hotspots(
        snapshot=fingerprinted_snap, index=index, config=resolved_config
    )
    ds_findings = analyze_demand_supply_mismatch(
        snapshot=fingerprinted_snap,
        index=index,
        config=resolved_config,
        facility_output=fac_out,
    )
    dt_out = analyze_digital_twin_vulnerabilities(
        snapshot=fingerprinted_snap, graph=graph, config=resolved_config
    )
    sys_findings = detect_systemic_risks(
        snapshot=fingerprinted_snap,
        index=index,
        graph=graph,
        config=resolved_config,
        facility_out=fac_out,
        supplier_out=sup_out,
        route_out=route_out,
        dt_out=dt_out,
    )

    combined = _sort_findings(
        [
            *fac_out.findings,
            *sup_out.findings,
            *route_out.findings,
            *redist_out.findings,
            *exp_out.findings,
            *ds_findings,
            *dt_out.findings,
            *sys_findings,
        ]
    )

    sev_counts = {sev: 0 for sev in FindingSeverity}
    aff_facs: set[str] = set()
    aff_meds: set[str] = set()
    for f in combined:
        sev_counts[f.severity] += 1
        aff_facs.update(f.affected_facility_ids)
        aff_meds.update(f.affected_medicine_ids)

    sys_count = sum(
        1
        for f in combined
        if f.finding_type
        in (
            FindingType.CASCADING_SUPPLY_RISK,
            FindingType.SINGLE_POINT_OF_FAILURE,
            FindingType.NETWORK_DEPENDENCY_CONCENTRATION,
            FindingType.LIMITED_REDISTRIBUTION_RESILIENCE,
        )
    )
    comp_count = compute_fragmentation_components(graph)
    scc_count = compute_strongly_connected_components(graph)
    disconn_count = max(0, comp_count - 1) if graph.facility_ids else 0

    missing_cats: list[str] = []
    if fac_out.facilities_with_insufficient_history:
        missing_cats.append("HISTORICAL_INVENTORY_OBSERVATIONS")
    if sup_out.unknown_hhi_medicines:
        missing_cats.append("SUPPLIER_SUPPLY_SHARES")
    if not fingerprinted_snap.route_disruption_observations:
        missing_cats.append("HISTORICAL_ROUTE_DISRUPTION_OBSERVATIONS")
    if not fingerprinted_snap.expiry_observations:
        missing_cats.append("HISTORICAL_EXPIRY_OBSERVATIONS")

    all_warnings = sorted({*fac_out.warnings, *sup_out.warnings})
    expected_pd = fac_out.expected_pair_days
    observed_pd = fac_out.observed_pair_days
    missing_pd = max(0, expected_pd - observed_pd)
    comp_ratio = round(observed_pd / expected_pd, 6) if expected_pd > 0 else 0.0

    main_metrics = index.multi_window_metrics[-1]
    report_id = compute_canonical_sha256(
        {
            "snapshot_fingerprint": fingerprinted_snap.metadata.snapshot_fingerprint,
            "finding_ids": [f.finding_id for f in combined],
            "window_days": main_metrics.window_days,
        },
        prefix="NETRPT",
        length=16,
    )

    return NetworkIntelligenceReport(
        report_id=report_id,
        snapshot_id=fingerprinted_snap.metadata.snapshot_id,
        snapshot_fingerprint=fingerprinted_snap.metadata.snapshot_fingerprint,
        as_of_date=fingerprinted_snap.metadata.as_of_date,
        analysis_window=main_metrics,
        multi_window_summaries=index.multi_window_metrics,
        source_fingerprints=dict(fingerprinted_snap.metadata.source_fingerprints),
        facilities_analysed=len(fingerprinted_snap.facilities),
        medicines_analysed=len(fingerprinted_snap.medicines),
        suppliers_analysed=len(fingerprinted_snap.suppliers),
        transportation_links_analysed=len(fingerprinted_snap.transit_links),
        critical_findings=sev_counts[FindingSeverity.CRITICAL],
        high_findings=sev_counts[FindingSeverity.HIGH],
        medium_findings=sev_counts[FindingSeverity.MEDIUM],
        low_findings=sev_counts[FindingSeverity.LOW],
        structural_only_findings=sev_counts[FindingSeverity.STRUCTURAL_ONLY],
        unknown_findings=sev_counts[FindingSeverity.UNKNOWN],
        affected_facilities=tuple(sorted(aff_facs)),
        affected_medicines=tuple(sorted(aff_meds)),
        network_dependency_summary=NetworkDependencySummary(
            total_nodes=len(graph.nodes),
            total_edges=len(graph.edges),
            directed_transit_links=len(fingerprinted_snap.transit_links),
            connected_facility_pairs=route_out.connected_pairs_count,
            single_route_link_count=len(route_out.single_route_link_ids),
            critical_connectivity_link_ids=route_out.critical_bridge_link_ids,
            isolated_facility_ids=route_out.isolated_facility_ids,
            network_fragmentation_components=comp_count,
            weakly_connected_components=comp_count,
            strongly_connected_components=scc_count,
            disconnected_components=disconn_count,
            systemic_risk_finding_count=sys_count,
        ),
        unresolved_shortage_summary=UnresolvedShortageSummary(
            historical_stockout_events=fac_out.historical_stockout_events,
            historical_unmet_demand_units=fac_out.historical_unmet_demand_units,
            recurring_shortage_pairs=fac_out.recurring_shortage_pairs,
            current_critical_or_high_risk_pairs=fac_out.current_critical_or_high_risk_pairs,
            redistribution_unresolved_shortage_units=redist_out.unresolved_shortage_units,
            digital_twin_hypothetical_shortage_pairs=dt_out.hypothetical_shortage_pairs,
        ),
        projected_wastage_summary=ProjectedWastageSummary(
            observed_expiry_events=exp_out.observed_expiry_events,
            observed_wastage_units=exp_out.observed_wastage_units,
            projected_network_wastage_units=exp_out.projected_network_wastage_units,
            facility_wastage_shares=exp_out.facility_wastage_shares,
            recurring_expiry_hotspot_pairs=exp_out.recurring_expiry_hotspot_pairs,
            single_period_expiry_exposure_pairs=exp_out.single_period_expiry_exposure_pairs,
        ),
        transportation_vulnerability_summary=TransportationVulnerabilitySummary(
            total_directed_links=len(fingerprinted_snap.transit_links),
            links_without_alternatives=len(route_out.single_route_link_ids),
            critical_bridge_links=len(route_out.critical_bridge_link_ids),
            low_capacity_links=len(route_out.low_capacity_link_ids),
            repeated_historical_disruption_links=len(
                route_out.repeated_historical_disruption_link_ids
            ),
            digital_twin_hypothetical_disrupted_links=len(
                route_out.digital_twin_disrupted_link_ids
            ),
            average_shortest_path_days=route_out.average_shortest_path_days,
        ),
        supplier_dependency_summary=SupplierDependencySummary(
            medicines_with_suppliers=sup_out.medicines_with_suppliers,
            single_supplier_medicines=len(sup_out.single_supplier_medicines),
            high_concentration_medicines=len(sup_out.high_concentration_medicines),
            unknown_hhi_medicines=len(sup_out.unknown_hhi_medicines),
            hhi_by_medicine=sup_out.hhi_by_medicine,
            repeated_delay_suppliers=len(sup_out.repeated_delay_supplier_ids),
            long_lead_time_suppliers=len(sup_out.long_lead_time_supplier_ids),
        ),
        data_quality_summary=DataQualitySummary(
            overall_completeness_ratio=comp_ratio,
            expected_pair_days=expected_pd,
            observed_pair_days=observed_pd,
            missing_pair_days=missing_pd,
            facilities_with_insufficient_history=fac_out.facilities_with_insufficient_history,
            medicines_with_unknown_hhi=sup_out.unknown_hhi_medicines,
            missing_evidence_categories=tuple(sorted(missing_cats)),
            warnings=tuple(all_warnings),
        ),
        findings=combined,
        reasoning_trace=NetworkReasoningTrace(
            analysis_rule_summary=(
                f"Evaluated {len(combined)} findings across facility, supplier, directed route, "
                "redistribution, expiry, demand-supply, Digital Twin, and systemic chain detectors."
            ),
            window_selection_explanation=(
                f"Primary observation window {main_metrics.window_start_date.isoformat()}.."
                f"{main_metrics.window_end_date.isoformat()} ({main_metrics.window_days}d); "
                f"short={resolved_config.short_window_days}d, "
                f"medium={resolved_config.medium_window_days}d tracked alongside."
            ),
            epistemic_separation_statement=(
                "Historical observations, forward Module 01/02 projections, structural graph "
                "dependencies, and hypothetical Module 07 simulations remain strictly segregated."
            ),
            missing_evidence_impact=(
                f"Data completeness={comp_ratio:.2%}; "
                f"{len(fac_out.facilities_with_insufficient_history)} facility/ies lacked "
                "complete inventory history and are flagged rather than zero-filled."
            ),
            graph_methodology=(
                "Strictly directed adjacency graph over TransitLinks using BFS reachability, "
                "deterministic Dijkstra shortest transit_days paths, and copied-graph removal."
            ),
            scoring_methodology=(
                "Multi-dimensional scoring separates severity from confidence and caps "
                "low-confidence observations so insufficient data avoids false CRITICAL flags."
            ),
        ),
    )


__all__ = [
    "NetworkComparisonResult",
    "NetworkIntelligenceReport",
    "analyze_network_bottlenecks",
    "compare_network_reports",
    "create_network_analysis_snapshot",
]
