from app.engine.network_intelligence.constants import SEVERITY_SORT_ORDER
from app.engine.network_intelligence.domain import (
    NetworkComparisonResult,
    NetworkIntelligenceReport,
)
from app.engine.network_intelligence.validation import compute_canonical_sha256


def compare_network_reports(
    baseline_report: NetworkIntelligenceReport,
    target_report: NetworkIntelligenceReport,
) -> NetworkComparisonResult:
    """Compare two immutable network intelligence reports deterministically."""
    base_by_id = {f.finding_id: f for f in baseline_report.findings}
    targ_by_id = {f.finding_id: f for f in target_report.findings}

    new_ids = tuple(sorted(set(targ_by_id) - set(base_by_id)))
    resolved_ids = tuple(sorted(set(base_by_id) - set(targ_by_id)))
    persistent_ids = tuple(sorted(set(base_by_id) & set(targ_by_id)))

    escalations: list[str] = []
    improvements: list[str] = []
    for fid in persistent_ids:
        b_rank = SEVERITY_SORT_ORDER[base_by_id[fid].severity]
        t_rank = SEVERITY_SORT_ORDER[targ_by_id[fid].severity]
        if t_rank < b_rank:
            escalations.append(fid)
        elif t_rank > b_rank:
            improvements.append(fid)

    crit_delta = target_report.critical_findings - baseline_report.critical_findings
    high_delta = target_report.high_findings - baseline_report.high_findings
    comp_id = compute_canonical_sha256(
        {
            "baseline_report_id": baseline_report.report_id,
            "target_report_id": target_report.report_id,
            "new_ids": list(new_ids),
            "resolved_ids": list(resolved_ids),
        },
        prefix="NETCMP",
        length=16,
    )
    summary = (
        f"Compared {target_report.report_id} vs {baseline_report.report_id}: "
        f"{len(new_ids)} new, {len(resolved_ids)} resolved, {len(persistent_ids)} persistent "
        f"({len(escalations)} escalated, {len(improvements)} improved); "
        f"critical_delta={crit_delta:+d}, high_delta={high_delta:+d}."
    )
    return NetworkComparisonResult(
        comparison_id=comp_id,
        baseline_report_id=baseline_report.report_id,
        target_report_id=target_report.report_id,
        baseline_as_of_date=baseline_report.as_of_date,
        target_as_of_date=target_report.as_of_date,
        new_finding_ids=new_ids,
        resolved_finding_ids=resolved_ids,
        persistent_finding_ids=persistent_ids,
        severity_escalations=tuple(escalations),
        severity_improvements=tuple(improvements),
        critical_delta=crit_delta,
        high_delta=high_delta,
        summary=summary,
    )
