from collections import defaultdict

from app.engine.decision_intelligence.domain import ExplanationStatus
from app.engine.expiry.domain import ExpiryRiskTier
from app.engine.forecasting.domain import ConfidenceStatus
from app.engine.procurement.domain import PostArrivalExpiryRisk, ProcurementAction
from app.engine.redistribution.domain import RejectionReason
from app.engine.reporting.aggregation import ReportAggregationIndex
from app.engine.reporting.constants import (
    AuditVerificationState,
    DataQualitySeverity,
    ReportSourceModule,
)
from app.engine.reporting.domain import (
    DataQualityIssueRow,
    DataQualityReport,
    PaginationSpec,
    ReportFilter,
    ReportSnapshot,
)
from app.engine.reporting.filters import facility_allowed, medicine_allowed, paginate_sequence
from app.engine.reporting.validation import compute_canonical_sha256, resolve_medicine_hhi


def _add_issue(
    issues: list[DataQualityIssueRow],
    *,
    affected_entity: str,
    source_module: ReportSourceModule,
    issue_type: str,
    severity: DataQualitySeverity,
    observation_window: str,
    impact: str,
    action: str,
) -> None:
    issue_id = compute_canonical_sha256(
        "DQ",
        {
            "entity": affected_entity,
            "module": source_module.value,
            "type": issue_type,
            "impact": impact,
        },
        hex_length=12,
    )
    issues.append(
        DataQualityIssueRow(
            issue_id=issue_id,
            affected_entity=affected_entity,
            source_module=source_module,
            issue_type=issue_type,
            severity=severity,
            observation_window=observation_window,
            impact_on_report_interpretation=impact,
            suggested_review_action=action,
        )
    )


def build_data_quality_report(
    snapshot: ReportSnapshot,
    index: ReportAggregationIndex,
    report_filter: ReportFilter,
    pagination: PaginationSpec | None = None,
) -> DataQualityReport:
    """Build Category 11 DataQualityReport surfacing all gaps without masking warnings."""
    as_of = snapshot.metadata.as_of_date
    window_str = (
        f"{snapshot.metadata.reporting_period_start.isoformat()}.."
        f"{snapshot.metadata.reporting_period_end.isoformat()}"
    )
    report_id = compute_canonical_sha256(
        "RPT-DQ",
        {
            "snapshot": snapshot.metadata.snapshot_fingerprint,
            "filter": report_filter.model_dump(mode="json"),
        },
    )

    issues: list[DataQualityIssueRow] = []

    # 1. Module 01: Forecast confidence & observation completeness
    for (fid, mid), fc in index.forecasts_by_pair.items():
        if not facility_allowed(fid, report_filter) or not medicine_allowed(mid, report_filter):
            continue
        if fc.confidence_status in (ConfidenceStatus.INSUFFICIENT_DATA, ConfidenceStatus.LOW):
            _add_issue(
                issues,
                affected_entity=f"{fid}:{mid}",
                source_module=ReportSourceModule.MODULE_01_FORECASTING,
                issue_type=(
                    "INSUFFICIENT_FORECAST_CONFIDENCE"
                    if fc.confidence_status == ConfidenceStatus.INSUFFICIENT_DATA
                    else "LOW_FORECAST_CONFIDENCE"
                ),
                severity=(
                    DataQualitySeverity.HIGH
                    if fc.confidence_status == ConfidenceStatus.INSUFFICIENT_DATA
                    else DataQualitySeverity.MEDIUM
                ),
                observation_window=window_str,
                impact="Stockout dates and average days-of-cover must not be extrapolated cleanly.",
                action="Backfill validated daily consumption observations before ordering.",
            )
        for warn in fc.data_quality_warnings:
            _add_issue(
                issues,
                affected_entity=f"{fid}:{mid}",
                source_module=ReportSourceModule.MODULE_01_FORECASTING,
                issue_type="FORECAST_DATA_QUALITY_WARNING",
                severity=DataQualitySeverity.LOW,
                observation_window=window_str,
                impact=warn,
                action="Review consumption history gaps with facility pharmacist.",
            )

    # 2. Module 02: Expiry unknowns & warnings
    for (fid, mid), exp_sum in index.expiry_summaries_by_pair.items():
        if not facility_allowed(fid, report_filter) or not medicine_allowed(mid, report_filter):
            continue
        if exp_sum.overall_expiry_status == ExpiryRiskTier.UNKNOWN:
            _add_issue(
                issues,
                affected_entity=f"{fid}:{mid}",
                source_module=ReportSourceModule.MODULE_02_EXPIRY,
                issue_type="MISSING_OR_UNKNOWN_EXPIRY_PROJECTION",
                severity=DataQualitySeverity.MEDIUM,
                observation_window=window_str,
                impact="Projected wastage cannot be reliably estimated without valid demand.",
                action="Verify batch expiry ledger and underlying consumption records.",
            )
        for warn in exp_sum.data_quality_warnings:
            _add_issue(
                issues,
                affected_entity=f"{fid}:{mid}",
                source_module=ReportSourceModule.MODULE_02_EXPIRY,
                issue_type="EXPIRY_DATA_QUALITY_WARNING",
                severity=DataQualitySeverity.LOW,
                observation_window=window_str,
                impact=warn,
                action="Audit FEFO batch dates and consumption inputs.",
            )

    # 3. Module 03: Data-gap route rejections & missing links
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
        if rc.rejection_reason in (
            RejectionReason.INSUFFICIENT_FORECAST_COVERAGE,
            RejectionReason.FORECAST_CONFIDENCE_INSUFFICIENT,
            RejectionReason.EXPIRY_DATA_UNKNOWN,
            RejectionReason.NO_DIRECT_TRANSIT_LINK,
        ):
            sev = (
                DataQualitySeverity.MEDIUM
                if rc.rejection_reason != RejectionReason.NO_DIRECT_TRANSIT_LINK
                else DataQualitySeverity.LOW
            )
            from_lbl = rc.from_facility_id or "*"
            to_lbl = rc.to_facility_id or "*"
            _add_issue(
                issues,
                affected_entity=f"{from_lbl}->{to_lbl}:{rc.medicine_id}",
                source_module=ReportSourceModule.MODULE_03_REDISTRIBUTION,
                issue_type=f"REDISTRIBUTION_{rc.rejection_reason.value}",
                severity=sev,
                observation_window=window_str,
                impact=rc.detail,
                action="Review underlying facility forecast coverage or configured transit links.",
            )

    # 4. Module 04: Unknown supplier lead times / post-arrival expiry / data review
    for sugg in index.procurement_suggestions:
        if not facility_allowed(sugg.facility_id, report_filter) or not medicine_allowed(
            sugg.medicine_id, report_filter
        ):
            continue
        if sugg.lead_time_days is None:
            _add_issue(
                issues,
                affected_entity=f"{sugg.facility_id}:{sugg.medicine_id}",
                source_module=ReportSourceModule.MODULE_04_PROCUREMENT,
                issue_type="UNKNOWN_SUPPLIER_LEAD_TIME",
                severity=DataQualitySeverity.HIGH,
                observation_window=window_str,
                impact="Reorder timing and arrival projections cannot be established.",
                action="Configure verified supplier lead time and MOQ contracts.",
            )
        elif (
            sugg.procurement_action == ProcurementAction.DATA_REVIEW_REQUIRED
            or sugg.post_arrival_expiry_risk == PostArrivalExpiryRisk.UNKNOWN
        ):
            _add_issue(
                issues,
                affected_entity=f"{sugg.facility_id}:{sugg.medicine_id}",
                source_module=ReportSourceModule.MODULE_04_PROCUREMENT,
                issue_type="PROCUREMENT_DATA_REVIEW_REQUIRED",
                severity=DataQualitySeverity.MEDIUM,
                observation_window=window_str,
                impact="Procurement quantity or post-arrival expiry risk requires manual review.",
                action="Resolve forecast/expiry warnings prior to raising PO workflows.",
            )

    # 5. Module 05: Explanation gaps
    for expl in snapshot.explanations:
        if not facility_allowed(expl.facility_id, report_filter) or not medicine_allowed(
            expl.medicine_id, report_filter
        ):
            continue
        if expl.explanation_status != ExplanationStatus.COMPLETE:
            _add_issue(
                issues,
                affected_entity=f"{expl.facility_id}:{expl.medicine_id}",
                source_module=ReportSourceModule.MODULE_05_DECISION_INTELLIGENCE,
                issue_type=f"EXPLANATION_{expl.explanation_status.value}",
                severity=DataQualitySeverity.MEDIUM,
                observation_window=window_str,
                impact=(
                    f"Explanation {expl.explanation_id!r} flagged incomplete or conflicting facts."
                ),
                action="Inspect explanation uncertainty notes and upstream snapshot alignment.",
            )

    # 6. Module 06: Governance / Audit verification gaps
    if snapshot.audit_verification.verification_state == AuditVerificationState.NOT_VERIFIED:
        _add_issue(
            issues,
            affected_entity="REGIONAL_AUDIT_LEDGER",
            source_module=ReportSourceModule.MODULE_06_WORKFLOW,
            issue_type="AUDIT_CHAIN_NOT_VERIFIED",
            severity=DataQualitySeverity.MEDIUM,
            observation_window=window_str,
            impact="Audit integrity has not been cryptographically verified for this snapshot.",
            action="Execute read-only audit chain verification as ADMIN before external signoff.",
        )
    elif snapshot.audit_verification.verification_state == AuditVerificationState.FAILED:
        _add_issue(
            issues,
            affected_entity="REGIONAL_AUDIT_LEDGER",
            source_module=ReportSourceModule.MODULE_06_WORKFLOW,
            issue_type="AUDIT_CHAIN_VERIFICATION_FAILED",
            severity=DataQualitySeverity.HIGH,
            observation_window=window_str,
            impact="Tamper-evident audit chain check detected broken hash continuity.",
            action="Freeze reporting signoff and escalate security incident to ADMIN.",
        )

    # 7. Module 07 & 08 + Supplier HHI gaps
    net_hhi = (
        snapshot.network_report.supplier_dependency_summary.hhi_by_medicine
        if snapshot.network_report is not None
        else {}
    )
    for med_id in sorted(index.medicine_by_id):
        if not medicine_allowed(med_id, report_filter):
            continue
        hhi_val = resolve_medicine_hhi(index.shares_by_medicine.get(med_id, ()), net_hhi, med_id)
        if index.suppliers_by_medicine.get(med_id) and hhi_val is None:
            _add_issue(
                issues,
                affected_entity=med_id,
                source_module=ReportSourceModule.MODULE_08_NETWORK_INTELLIGENCE,
                issue_type="UNKNOWN_SUPPLIER_CONCENTRATION_HHI",
                severity=DataQualitySeverity.LOW,
                observation_window=window_str,
                impact="Supplier HHI omitted because comparable normalized shares were absent.",
                action="Supply period-aligned SupplierSupplyShareRecord entries summing to 1.0.",
            )

    if snapshot.network_report is not None:
        for warn in snapshot.network_report.data_quality_summary.warnings:
            _add_issue(
                issues,
                affected_entity="REGIONAL_NETWORK",
                source_module=ReportSourceModule.MODULE_08_NETWORK_INTELLIGENCE,
                issue_type="NETWORK_DATA_QUALITY_WARNING",
                severity=DataQualitySeverity.LOW,
                observation_window=window_str,
                impact=warn,
                action="Review Module 08 missing evidence categories and observation coverage.",
            )

    # Apply final DQ-specific filters (source_modules, severities)
    filtered = [
        i
        for i in issues
        if (not report_filter.source_modules or i.source_module in report_filter.source_modules)
    ]
    dedup_by_id = {i.issue_id: i for i in filtered}

    def _dq_sort_key(item: DataQualityIssueRow) -> tuple[int, str, str, str]:
        rank = (
            0
            if item.severity == DataQualitySeverity.HIGH
            else (1 if item.severity == DataQualitySeverity.MEDIUM else 2)
        )
        return (rank, item.source_module.value, item.affected_entity, item.issue_id)

    sorted_issues = tuple(sorted(dedup_by_id.values(), key=_dq_sort_key))

    by_sev: dict[DataQualitySeverity, int] = {s: 0 for s in DataQualitySeverity}
    by_mod: dict[ReportSourceModule, int] = defaultdict(int)
    for row in sorted_issues:
        by_sev[row.severity] += 1
        by_mod[row.source_module] += 1

    paged, meta = paginate_sequence(sorted_issues, pagination)
    return DataQualityReport(
        report_id=report_id,
        as_of_date=as_of,
        total_issues=len(sorted_issues),
        issues_by_severity=by_sev,
        issues_by_module=dict(sorted(by_mod.items(), key=lambda x: x[0].value)),
        issues=paged,
        pagination=meta,
    )
