from dataclasses import dataclass

from app.engine.decision_intelligence.domain import EpistemicCategory
from app.engine.forecasting.domain import ConfidenceStatus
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
from app.engine.network_intelligence.graph import RegionalDependencyGraph


@dataclass(frozen=True, slots=True)
class DigitalTwinDependencyOutput:
    """Hypothetical vulnerabilities surfaced strictly from Module 07 simulations."""

    findings: tuple[BottleneckFinding, ...]
    hypothetical_shortage_pairs: int
    exposed_facility_pairs: frozenset[tuple[str, str]]
    exposed_link_ids: frozenset[str]


def analyze_digital_twin_vulnerabilities(
    *,
    snapshot: NetworkAnalysisSnapshot,
    graph: RegionalDependencyGraph,
    config: NetworkAnalysisConfig,
) -> DigitalTwinDependencyOutput:
    """Extract scenario-exposed vulnerabilities without relabelling them historical failures."""
    _ = config
    findings: list[BottleneckFinding] = []
    hypothetical_shortages: set[tuple[str, str]] = set()
    exposed_links: set[str] = set()
    as_of = snapshot.metadata.as_of_date

    # Track Digital Twin results in deterministic order by (scenario_id, run_id)
    for res in sorted(
        snapshot.digital_twin_results,
        key=lambda r: (r.provenance.scenario_id, r.provenance.run_id),
    ):
        for sh in res.unresolved_shortages:
            hypothetical_shortages.add((sh.facility_id, sh.medicine_id))
        for rec in res.route_disruption_history:
            exposed_links.add(rec.transit_link_id)

        unmet_delta = (
            res.scenario_metrics.total_unmet_demand_units
            - res.baseline_metrics.total_unmet_demand_units
        )
        blocked_routes = tuple(
            sorted({r.transit_link_id for r in res.route_disruption_history if r.route_blocked})
        )
        infeasible_transfers = [t for t in res.transfer_activity if not t.executed]

        exposes_vulnerability = res.provenance.scenario_id != "BASELINE" and (
            unmet_delta > 1e-6
            or len(blocked_routes) > 0
            or res.scenario_metrics.delayed_delivery_count > 0
            or len(infeasible_transfers) > 0
        )
        if not exposes_vulnerability:
            continue

        aff_facs = sorted(
            {s.facility_id for s in res.unresolved_shortages if s.facility_id in graph.facility_ids}
            | {
                r.from_facility_id
                for r in res.route_disruption_history
                if r.from_facility_id in graph.facility_ids
            }
            | {
                r.to_facility_id
                for r in res.route_disruption_history
                if r.to_facility_id in graph.facility_ids
            }
        )
        aff_meds = sorted(
            {s.medicine_id for s in res.unresolved_shortages if s.medicine_id in graph.medicine_ids}
        )
        aff_links = sorted(
            {
                r.transit_link_id
                for r in res.route_disruption_history
                if r.transit_link_id in graph.links_by_id
            }
        )
        event_refs = sorted({r.event_id for r in res.route_disruption_history})

        sev = (
            FindingSeverity.HIGH
            if (
                unmet_delta >= 50.0
                or (len(blocked_routes) > 0 and len(res.unresolved_shortages) > 0)
            )
            else FindingSeverity.MEDIUM
        )
        findings.append(
            assemble_bottleneck_finding(
                finding_type=FindingType.DIGITAL_TWIN_EXPOSED_VULNERABILITY,
                proposed_severity=sev,
                evidence_classification=EvidenceClassification.HYPOTHETICAL_SCENARIO_RISK,
                confidence_status=ConfidenceStatus.HIGH,
                title=f"Hypothetical Digital Twin vulnerability in {res.provenance.scenario_id}",
                summary=(
                    f"Simulated what-if scenario {res.provenance.scenario_id!r} (run "
                    f"{res.provenance.run_id}) projected +{max(0.0, unmet_delta):.2f} unmet "
                    f"demand units, {len(blocked_routes)} blocked route(s), and "
                    f"{res.scenario_metrics.delayed_delivery_count} delayed shipment(s). Strictly "
                    "hypothetical scenario output—not an observed operational failure."
                ),
                affected_facility_ids=tuple(aff_facs),
                affected_medicine_ids=tuple(aff_meds),
                affected_supplier_ids=(),
                affected_transit_link_ids=tuple(aff_links),
                observation_start_date=res.scenario_metrics.simulation_start_date,
                observation_end_date=res.scenario_metrics.simulation_end_date,
                raw_metrics={
                    "scenario_id": res.provenance.scenario_id,
                    "scenario_run_id": res.provenance.run_id,
                    "snapshot_fingerprint": res.provenance.snapshot_fingerprint,
                    "scenario_fingerprint": res.provenance.scenario_fingerprint,
                    "baseline_unmet_demand_units": round(
                        res.baseline_metrics.total_unmet_demand_units, 4
                    ),
                    "scenario_unmet_demand_units": round(
                        res.scenario_metrics.total_unmet_demand_units, 4
                    ),
                    "unmet_demand_delta_units": round(unmet_delta, 4),
                    "blocked_route_count": len(blocked_routes),
                    "delayed_delivery_count": res.scenario_metrics.delayed_delivery_count,
                    "hypothetical": True,
                },
                recurrence_information=RecurrenceInfo(
                    is_recurring=False,
                    recurrence_count=0,
                    minimum_threshold_required=1,
                    observation_periods_with_data=1,
                    recurrence_rate=None,
                    basis=(
                        "Hypothetical counterfactual Digital Twin run; never counted as observed "
                        "historical recurrence."
                    ),
                ),
                dependency_path=None,
                contributing_factors=tuple(
                    [
                        res.comparison.summary_headline,
                        *(f"Scenario route event: {eid}" for eid in event_refs),
                    ]
                ),
                evidence_facts=(
                    make_evidence_fact(
                        source_module=NetworkSourceModule.MODULE_07_DIGITAL_TWIN,
                        source_entity_type="DigitalTwinSimulationResult",
                        source_record_id=res.provenance.run_id,
                        facility_id=aff_facs[0] if aff_facs else "NETWORK",
                        medicine_id=aff_meds[0] if aff_meds else "NETWORK",
                        metric_name="unmet_demand_delta_units",
                        display_label="Digital Twin hypothetical unmet demand delta",
                        typed_value=round(unmet_delta, 4),
                        unit="units",
                        as_of_date=as_of,
                        confidence_status=ConfidenceStatus.HIGH,
                        source_path="digital_twin_results.comparison",
                        epistemic_category=EpistemicCategory.PROJECTED,
                    ),
                ),
                source_references=(
                    NetworkSourceReference(
                        source_module=NetworkSourceModule.MODULE_07_DIGITAL_TWIN,
                        entity_type="DigitalTwinSimulationResult",
                        record_id=res.provenance.run_id,
                        observation_date=res.scenario_metrics.simulation_start_date,
                        source_fingerprint=res.provenance.scenario_fingerprint,
                    ),
                ),
                data_quality_warnings=(
                    "Assumptions are bounded by Digital Twin hypothetical scenario inputs.",
                ),
                recommended_review_actions=(
                    make_review_action(
                        ReviewActionCode.REVIEW_SCENARIO_MITIGATION,
                        "Evaluate mitigation contingencies for Digital Twin scenario "
                        f"{res.provenance.scenario_id}.",
                    ),
                ),
                recurrence_score=0.0,
                impact_score=min(1.0, max(0.2, unmet_delta / 100.0)),
                dependency_score=0.7 if blocked_routes else 0.4,
                data_completeness_score=1.0,
                scoring_rationale="Simulated counterfactual exposure vs Digital Twin baseline.",
                qualifier=f"dt:{res.provenance.scenario_id}:{res.provenance.run_id}",
            )
        )

    return DigitalTwinDependencyOutput(
        findings=tuple(findings),
        hypothetical_shortage_pairs=len(hypothetical_shortages),
        exposed_facility_pairs=frozenset(hypothetical_shortages),
        exposed_link_ids=frozenset(exposed_links),
    )
