from collections import defaultdict

from app.engine.network_intelligence.constants import (
    EvidenceClassification as NetworkEvidenceClassification,
)
from app.engine.network_intelligence.constants import (
    FindingSeverity,
    FindingType,
)
from app.engine.network_intelligence.domain import BottleneckFinding
from app.engine.reporting.constants import EpistemicClassification
from app.engine.reporting.domain import (
    NetworkVulnerabilityReport,
    PaginationSpec,
    ReportFilter,
    ReportSnapshot,
)
from app.engine.reporting.filters import paginate_sequence
from app.engine.reporting.validation import compute_canonical_sha256

_M08_TO_M09_EPISTEMIC: dict[NetworkEvidenceClassification, EpistemicClassification] = {
    NetworkEvidenceClassification.CURRENT_PROBLEM: EpistemicClassification.OBSERVED,
    NetworkEvidenceClassification.RECURRING_OBSERVED_PATTERN: EpistemicClassification.OBSERVED,
    NetworkEvidenceClassification.STRUCTURAL_VULNERABILITY: EpistemicClassification.CALCULATED,
    NetworkEvidenceClassification.HYPOTHETICAL_SCENARIO_RISK: EpistemicClassification.HYPOTHETICAL,
    NetworkEvidenceClassification.INSUFFICIENT_EVIDENCE: EpistemicClassification.UNKNOWN,
}


def build_network_vulnerability_report(
    snapshot: ReportSnapshot,
    report_filter: ReportFilter,
    pagination: PaginationSpec | None = None,
) -> NetworkVulnerabilityReport:
    """Build Category 09 NetworkVulnerabilityReport reusing Module 08 findings directly."""
    as_of = snapshot.metadata.as_of_date
    report_id = compute_canonical_sha256(
        "RPT-NET",
        {
            "snapshot": snapshot.metadata.snapshot_fingerprint,
            "filter": report_filter.model_dump(mode="json"),
        },
    )

    nr = snapshot.network_report
    if nr is None:
        empty_rows: tuple[BottleneckFinding, ...] = ()
        _, empty_meta = paginate_sequence(empty_rows, pagination)
        return NetworkVulnerabilityReport(
            report_id=report_id,
            as_of_date=as_of,
            module08_report_id=None,
            findings_by_severity={sev: 0 for sev in FindingSeverity},
            findings_by_type={},
            findings_by_evidence_classification={ev: 0 for ev in NetworkEvidenceClassification},
            affected_facilities=(),
            affected_medicines=(),
            supplier_concentration_hhi={},
            critical_connectivity_links=(),
            single_route_link_count=0,
            systemic_dependency_chains_count=0,
            structural_only_count=0,
            hypothetical_risk_count=0,
            insufficient_evidence_count=0,
            findings=empty_rows,
            pagination=empty_meta,
        )

    matched: list[BottleneckFinding] = []
    for f in nr.findings:
        if report_filter.facility_ids and not any(
            fid in report_filter.facility_ids for fid in f.affected_facility_ids
        ):
            continue
        if report_filter.medicine_ids and not any(
            mid in report_filter.medicine_ids for mid in f.affected_medicine_ids
        ):
            continue
        if report_filter.supplier_ids and not any(
            sid in report_filter.supplier_ids for sid in f.affected_supplier_ids
        ):
            continue
        if report_filter.severities and f.severity not in report_filter.severities:
            continue
        if (
            report_filter.confidence_statuses
            and f.confidence_status not in report_filter.confidence_statuses
        ):
            continue
        if (
            report_filter.evidence_classifications
            and _M08_TO_M09_EPISTEMIC[f.evidence_classification]
            not in report_filter.evidence_classifications
        ):
            continue
        matched.append(f)

    sev_counts: dict[FindingSeverity, int] = {sev: 0 for sev in FindingSeverity}
    type_counts: dict[FindingType, int] = defaultdict(int)
    ev_counts: dict[NetworkEvidenceClassification, int] = {
        ev: 0 for ev in NetworkEvidenceClassification
    }
    aff_facs: set[str] = set()
    aff_meds: set[str] = set()
    systemic_count = 0

    for f in matched:
        sev_counts[f.severity] += 1
        type_counts[f.finding_type] += 1
        ev_counts[f.evidence_classification] += 1
        aff_facs.update(f.affected_facility_ids)
        aff_meds.update(f.affected_medicine_ids)
        if f.dependency_path is not None:
            systemic_count += 1

    sorted_findings = tuple(
        sorted(
            matched,
            key=lambda x: (-x.score_dimensions.normalized_priority_index, x.finding_id),
        )
    )
    paged_findings, page_meta = paginate_sequence(sorted_findings, pagination)

    hhi_filtered = {
        mid: val
        for mid, val in nr.supplier_dependency_summary.hhi_by_medicine.items()
        if not report_filter.medicine_ids or mid in report_filter.medicine_ids
    }

    return NetworkVulnerabilityReport(
        report_id=report_id,
        as_of_date=as_of,
        module08_report_id=nr.report_id,
        findings_by_severity=sev_counts,
        findings_by_type=dict(sorted(type_counts.items(), key=lambda x: x[0].value)),
        findings_by_evidence_classification=ev_counts,
        affected_facilities=tuple(sorted(aff_facs)),
        affected_medicines=tuple(sorted(aff_meds)),
        supplier_concentration_hhi=dict(sorted(hhi_filtered.items())),
        critical_connectivity_links=nr.network_dependency_summary.critical_connectivity_link_ids,
        single_route_link_count=nr.network_dependency_summary.single_route_link_count,
        systemic_dependency_chains_count=systemic_count,
        structural_only_count=ev_counts[NetworkEvidenceClassification.STRUCTURAL_VULNERABILITY],
        hypothetical_risk_count=ev_counts[NetworkEvidenceClassification.HYPOTHETICAL_SCENARIO_RISK],
        insufficient_evidence_count=ev_counts[NetworkEvidenceClassification.INSUFFICIENT_EVIDENCE],
        findings=paged_findings,
        pagination=page_meta,
    )
