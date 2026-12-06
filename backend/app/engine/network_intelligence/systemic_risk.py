from app.engine.decision_intelligence.domain import EpistemicCategory
from app.engine.forecasting.domain import ConfidenceStatus, RiskTier
from app.engine.network_intelligence.aggregation import SnapshotAggregationIndex
from app.engine.network_intelligence.constants import (
    EdgeType,
    EvidenceClassification,
    FindingSeverity,
    FindingType,
    NodeType,
    ReviewActionCode,
)
from app.engine.network_intelligence.dependency_analysis import DigitalTwinDependencyOutput
from app.engine.network_intelligence.domain import (
    BottleneckFinding,
    DependencyNodeRef,
    DependencyPathStep,
    NetworkAnalysisConfig,
    NetworkAnalysisSnapshot,
    NetworkDependencyPath,
    NetworkSourceModule,
    NetworkSourceReference,
    RecurrenceInfo,
)
from app.engine.network_intelligence.explanations import (
    assemble_bottleneck_finding,
    make_evidence_fact,
    make_review_action,
)
from app.engine.network_intelligence.facility_analysis import FacilityAnalysisOutput
from app.engine.network_intelligence.graph import (
    RegionalDependencyGraph,
    find_alternative_directed_paths,
)
from app.engine.network_intelligence.route_analysis import RouteAnalysisOutput
from app.engine.network_intelligence.supplier_analysis import SupplierAnalysisOutput
from app.engine.network_intelligence.validation import compute_canonical_sha256


def detect_systemic_risks(
    *,
    snapshot: NetworkAnalysisSnapshot,
    index: SnapshotAggregationIndex,
    graph: RegionalDependencyGraph,
    config: NetworkAnalysisConfig,
    facility_out: FacilityAnalysisOutput,
    supplier_out: SupplierAnalysisOutput,
    route_out: RouteAnalysisOutput,
    dt_out: DigitalTwinDependencyOutput,
) -> tuple[BottleneckFinding, ...]:
    """Identify explicitly evidenced end-to-end cascading network risk chains."""
    _ = config
    findings: list[BottleneckFinding] = []
    as_of = snapshot.metadata.as_of_date
    win = index.main_window

    single_sup_set = set(supplier_out.single_supplier_medicines)
    high_conc_set = set(supplier_out.high_concentration_medicines)
    delayed_sup_set = set(supplier_out.repeated_delay_supplier_ids)
    single_route_set = set(route_out.single_route_link_ids)
    critical_bridge_set = set(route_out.critical_bridge_link_ids)
    low_cap_set = set(route_out.low_capacity_link_ids)
    hist_disrupted_set = set(route_out.repeated_historical_disruption_link_ids)

    # Evidenced chains: Supplier -> Medicine -> Donor -> Transit Link -> Recipient
    for med_id in index.sorted_medicine_ids:
        sup_opts = index.suppliers_by_medicine.get(med_id, ())
        if not sup_opts:
            continue
        fragile_sups = [
            s
            for s in sup_opts
            if (
                med_id in single_sup_set
                or med_id in high_conc_set
                or s.supplier_id in delayed_sup_set
            )
        ]
        if not fragile_sups:
            continue

        # Recipients with verified risk/shortage/hypothetical exposure for med_id
        candidate_receivers = sorted(
            {
                fid
                for (fid, mid), fc in index.forecasts_by_pair.items()
                if mid == med_id
                and (
                    fc.risk_tier in (RiskTier.CRITICAL, RiskTier.HIGH)
                    or (fid, med_id) in facility_out.recurring_pairs
                    or (fid, med_id) in dt_out.exposed_facility_pairs
                )
            }
        )
        if not candidate_receivers:
            continue

        for recv_id in candidate_receivers:
            recv_fc = index.forecasts_by_pair.get((recv_id, med_id))
            recv_has_observed_risk = (recv_id, med_id) in facility_out.recurring_pairs or (
                recv_fc is not None and recv_fc.risk_tier in (RiskTier.CRITICAL, RiskTier.HIGH)
            )
            recv_dt_only = not recv_has_observed_risk and (
                (recv_id, med_id) in dt_out.exposed_facility_pairs
            )

            # Collect inbound links feeding recv_id from donors storing med_id
            inbound_links = sorted(
                (link for link in graph.links_by_id.values() if link.to_facility_id == recv_id),
                key=lambda x: x.link_id,
            )
            evidenced_donor_links = [
                link
                for link in inbound_links
                if (link.from_facility_id, med_id) in index.forecasts_by_pair
                or (link.from_facility_id, med_id) in index.batches_by_pair
            ]
            if not evidenced_donor_links:
                continue

            for link in evidenced_donor_links:
                donor_id = link.from_facility_id
                donor_fc = index.forecasts_by_pair.get((donor_id, med_id))
                donor_stock = donor_fc.usable_stock if donor_fc else 0
                alt_paths = find_alternative_directed_paths(
                    graph,
                    donor_id,
                    recv_id,
                    excluded_link_ids=frozenset({link.link_id}),
                )
                route_fragile = (
                    link.link_id in single_route_set
                    or link.link_id in critical_bridge_set
                    or link.link_id in low_cap_set
                    or link.link_id in hist_disrupted_set
                    or link.link_id in dt_out.exposed_link_ids
                    or len(alt_paths) == 0
                )
                if not route_fragile:
                    continue

                sup = fragile_sups[0]
                sup_fragile_reasons: list[str] = []
                if med_id in single_sup_set:
                    sup_fragile_reasons.append(f"single supplier ({sup.supplier_id})")
                if med_id in high_conc_set:
                    sup_fragile_reasons.append("high supplier HHI concentration")
                if sup.supplier_id in delayed_sup_set:
                    sup_fragile_reasons.append(f"repeated delivery delays ({sup.supplier_id})")

                route_fragile_reasons: list[str] = []
                if len(alt_paths) == 0:
                    route_fragile_reasons.append(f"no alternative path bypassing {link.link_id}")
                if link.link_id in low_cap_set:
                    route_fragile_reasons.append(f"constrained link capacity ({link.max_units})")
                if link.link_id in hist_disrupted_set:
                    route_fragile_reasons.append("historical route disruption pattern")
                if link.link_id in dt_out.exposed_link_ids:
                    route_fragile_reasons.append("Digital Twin scenario route disruption")

                is_scenario_chain = recv_dt_only or (
                    link.link_id in dt_out.exposed_link_ids
                    and link.link_id not in hist_disrupted_set
                    and len(alt_paths) > 0
                )
                ev_class = (
                    EvidenceClassification.HYPOTHETICAL_SCENARIO_RISK
                    if is_scenario_chain
                    else EvidenceClassification.RECURRING_OBSERVED_PATTERN
                    if (
                        sup.supplier_id in delayed_sup_set
                        or (recv_id, med_id) in facility_out.recurring_pairs
                        or link.link_id in hist_disrupted_set
                    )
                    else EvidenceClassification.STRUCTURAL_VULNERABILITY
                )
                finding_type = (
                    FindingType.SINGLE_POINT_OF_FAILURE
                    if (len(sup_opts) == 1 and len(alt_paths) == 0)
                    else FindingType.CASCADING_SUPPLY_RISK
                )
                sev = (
                    FindingSeverity.CRITICAL
                    if (
                        not is_scenario_chain
                        and len(sup_opts) == 1
                        and len(alt_paths) == 0
                        and (recv_id, med_id) in facility_out.recurring_pairs
                    )
                    else FindingSeverity.HIGH
                    if (
                        len(alt_paths) == 0
                        and (len(sup_opts) == 1 or sup.supplier_id in delayed_sup_set)
                    )
                    else FindingSeverity.MEDIUM
                )

                path_nodes = (
                    DependencyNodeRef(
                        node_id=f"SUP:{sup.supplier_id}",
                        node_type=NodeType.SUPPLIER,
                        label=sup.supplier_name,
                    ),
                    DependencyNodeRef(
                        node_id=f"MED:{med_id}",
                        node_type=NodeType.MEDICINE,
                        label=index.medicines_by_id[med_id].medicine_name,
                    ),
                    DependencyNodeRef(
                        node_id=f"FAC:{donor_id}",
                        node_type=NodeType.FACILITY,
                        label=index.facilities_by_id[donor_id].facility_name,
                    ),
                    DependencyNodeRef(
                        node_id=f"FAC:{recv_id}",
                        node_type=NodeType.FACILITY,
                        label=index.facilities_by_id[recv_id].facility_name,
                    ),
                )
                path_steps = (
                    DependencyPathStep(
                        edge_id=f"SM:{sup.supplier_id}:{med_id}",
                        edge_type=EdgeType.SUPPLIES_MEDICINE,
                        source_node_id=f"SUP:{sup.supplier_id}",
                        target_node_id=f"MED:{med_id}",
                        weight=float(sup.lead_time_days),
                        capacity_units=sup.maximum_order_quantity,
                        provenance_ref=f"supplier:{sup.supplier_id}",
                    ),
                    DependencyPathStep(
                        edge_id=f"FM:{donor_id}:{med_id}",
                        edge_type=EdgeType.FACILITY_HANDLES_MEDICINE,
                        source_node_id=f"FAC:{donor_id}",
                        target_node_id=f"MED:{med_id}",
                        weight=float(donor_stock),
                        capacity_units=None,
                        provenance_ref=f"forecast:{donor_id}:{med_id}",
                    ),
                    DependencyPathStep(
                        edge_id=f"TR:{link.link_id}",
                        edge_type=EdgeType.DIRECTED_TRANSIT,
                        source_node_id=f"FAC:{donor_id}",
                        target_node_id=f"FAC:{recv_id}",
                        weight=float(link.transit_days),
                        capacity_units=link.max_units,
                        provenance_ref=f"transit_link:{link.link_id}",
                    ),
                )
                path_obj = NetworkDependencyPath(
                    path_id=compute_canonical_sha256(
                        {
                            "sup": sup.supplier_id,
                            "med": med_id,
                            "donor": donor_id,
                            "link": link.link_id,
                            "recv": recv_id,
                        },
                        prefix="PATH",
                        length=12,
                    ),
                    nodes=path_nodes,
                    steps=path_steps,
                    description=(
                        f"{sup.supplier_id} -> {med_id} -> {donor_id} -[{link.link_id}]-> {recv_id}"
                    ),
                )

                conf = (
                    recv_fc.confidence_status
                    if recv_fc is not None
                    and recv_fc.confidence_status
                    in (ConfidenceStatus.LOW, ConfidenceStatus.INSUFFICIENT_DATA)
                    else ConfidenceStatus.HIGH
                )
                findings.append(
                    assemble_bottleneck_finding(
                        finding_type=finding_type,
                        proposed_severity=sev,
                        evidence_classification=ev_class,
                        confidence_status=conf,
                        title=(
                            f"Systemic dependency chain {sup.supplier_id} -> {med_id} -> "
                            f"{donor_id} -> {recv_id}"
                        ),
                        summary=(
                            f"Evidenced chain ({path_obj.description}) combines upstream supplier "
                            f"exposure ({'; '.join(sup_fragile_reasons)}) with downstream route "
                            f"vulnerability ({'; '.join(route_fragile_reasons)}) serving at-risk "
                            f"facility {recv_id} "
                            f"(alternative_suppliers={max(0, len(sup_opts) - 1)}, "
                            f"alternative_routes={len(alt_paths)})."
                        ),
                        affected_facility_ids=(donor_id, recv_id),
                        affected_medicine_ids=(med_id,),
                        affected_supplier_ids=(sup.supplier_id,),
                        affected_transit_link_ids=(link.link_id,),
                        observation_start_date=win.start_date,
                        observation_end_date=win.end_date,
                        raw_metrics={
                            "alternative_suppliers_count": max(0, len(sup_opts) - 1),
                            "alternative_routes_count": len(alt_paths),
                            "donor_usable_stock": donor_stock,
                            "link_max_units": link.max_units,
                            "is_hypothetical_chain": is_scenario_chain,
                        },
                        recurrence_information=RecurrenceInfo(
                            is_recurring=ev_class
                            == EvidenceClassification.RECURRING_OBSERVED_PATTERN,
                            recurrence_count=1,
                            minimum_threshold_required=1,
                            observation_periods_with_data=1,
                            recurrence_rate=None,
                            basis="Verified multi-hop dependency graph + upstream evidence.",
                        ),
                        dependency_path=path_obj,
                        contributing_factors=tuple(sup_fragile_reasons + route_fragile_reasons),
                        evidence_facts=(
                            make_evidence_fact(
                                source_module=NetworkSourceModule.MODULE_08_NETWORK_INTELLIGENCE,
                                source_entity_type="NetworkDependencyPath",
                                source_record_id=path_obj.path_id,
                                facility_id=recv_id,
                                medicine_id=med_id,
                                metric_name="alternative_routes_count",
                                display_label="Alternative directed routes bypassing link",
                                typed_value=len(alt_paths),
                                unit="paths",
                                as_of_date=as_of,
                                confidence_status=conf,
                                source_path="dependency_graph",
                                epistemic_category=EpistemicCategory.CALCULATED,
                            ),
                        ),
                        source_references=(
                            NetworkSourceReference(
                                source_module=NetworkSourceModule.MODULE_04_PROCUREMENT,
                                entity_type="SupplierOption",
                                record_id=sup.supplier_id,
                            ),
                            NetworkSourceReference(
                                source_module=NetworkSourceModule.MODULE_03_REDISTRIBUTION,
                                entity_type="TransitLink",
                                record_id=link.link_id,
                            ),
                        ),
                        data_quality_warnings=(
                            ("Scenario-derived chain component present.",)
                            if is_scenario_chain
                            else ()
                        ),
                        recommended_review_actions=(
                            make_review_action(
                                ReviewActionCode.REVIEW_CASCADING_VULNERABILITY,
                                f"Review coupled supplier & route contingencies for {recv_id} "
                                f"({med_id}).",
                            ),
                        ),
                        recurrence_score=0.7
                        if ev_class == EvidenceClassification.RECURRING_OBSERVED_PATTERN
                        else 0.2,
                        impact_score=0.9 if sev == FindingSeverity.CRITICAL else 0.75,
                        dependency_score=1.0 if len(alt_paths) == 0 else 0.7,
                        data_completeness_score=1.0,
                        scoring_rationale=(
                            f"Multi-hop chain across {sup.supplier_id} & {link.link_id}."
                        ),
                        qualifier=path_obj.path_id,
                    )
                )

    return tuple(findings)
