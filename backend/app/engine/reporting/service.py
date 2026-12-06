from app.engine.reporting.aggregation import build_report_aggregation_index
from app.engine.reporting.constants import ReportCategory
from app.engine.reporting.data_quality import build_data_quality_report
from app.engine.reporting.domain import (
    AuthorisedReportScope,
    PaginationSpec,
    RegionalOperationalReport,
    ReportConfig,
    ReportFilter,
    ReportMetric,
    ReportSnapshot,
)
from app.engine.reporting.executive import (
    build_executive_narrative,
    build_executive_overview_report,
)
from app.engine.reporting.expiry_reports import build_stockout_expiry_report
from app.engine.reporting.export.pdf_export import build_print_ready_document
from app.engine.reporting.facility_reports import build_facility_performance_report
from app.engine.reporting.filters import (
    scope_report_snapshot,
    validate_filter_against_scope,
)
from app.engine.reporting.governance_reports import build_governance_audit_report
from app.engine.reporting.medicine_reports import build_medicine_performance_report
from app.engine.reporting.network_reports import build_network_vulnerability_report
from app.engine.reporting.procurement_reports import build_procurement_performance_report
from app.engine.reporting.provenance import (
    compute_config_fingerprint,
    compute_report_fingerprint,
)
from app.engine.reporting.redistribution_reports import build_redistribution_performance_report
from app.engine.reporting.scenario_reports import build_scenario_operational_report
from app.engine.reporting.supplier_reports import build_supplier_performance_report


def generate_operational_report(
    snapshot: ReportSnapshot,
    *,
    report_filter: ReportFilter | None = None,
    scope: AuthorisedReportScope | None = None,
    config: ReportConfig | None = None,
    pagination: PaginationSpec | None = None,
    categories: tuple[ReportCategory, ...] | None = None,
) -> RegionalOperationalReport:
    """Generate a unified, deterministic, read-only regional report across Modules 01-08."""
    cfg = config or ReportConfig()
    rf = report_filter or ReportFilter()
    page_spec = pagination or PaginationSpec(page=1, page_size=cfg.default_page_size)
    active_cats = categories or tuple(ReportCategory)

    validate_filter_against_scope(rf, scope)
    scoped_snapshot = scope_report_snapshot(snapshot, scope)
    index = build_report_aggregation_index(scoped_snapshot)

    facility_rep = build_facility_performance_report(scoped_snapshot, index, rf, cfg, page_spec)
    medicine_rep = build_medicine_performance_report(scoped_snapshot, index, rf, page_spec)
    stockout_exp_rep = build_stockout_expiry_report(scoped_snapshot, index, rf, page_spec)
    redist_rep = build_redistribution_performance_report(scoped_snapshot, index, rf, page_spec)
    proc_rep = build_procurement_performance_report(scoped_snapshot, index, rf, page_spec)
    sup_rep = build_supplier_performance_report(scoped_snapshot, index, rf, page_spec)
    scn_rep = build_scenario_operational_report(scoped_snapshot, rf, page_spec)
    net_rep = build_network_vulnerability_report(scoped_snapshot, rf, page_spec)
    gov_rep = build_governance_audit_report(scoped_snapshot, rf, scope)
    dq_rep = build_data_quality_report(scoped_snapshot, index, rf, page_spec)

    exec_rep = build_executive_overview_report(
        scoped_snapshot,
        index,
        rf,
        stockout_expiry=stockout_exp_rep,
        redistribution=redist_rep,
        procurement=proc_rep,
        supplier_rep=sup_rep,
        network_rep=net_rep,
        governance_rep=gov_rep,
    )
    narrative = build_executive_narrative(
        snapshot=scoped_snapshot,
        executive=exec_rep,
        facility_report=facility_rep,
        medicine_report=medicine_rep,
        stockout_expiry=stockout_exp_rep,
        redistribution=redist_rep,
        procurement=proc_rep,
        network_report=net_rep,
        data_quality=dq_rep,
    )

    cfg_fp = compute_config_fingerprint(cfg)
    scope_key = (
        f"{scope.role.value}:{scope.assigned_facility_id or 'ALL'}:{scope.allow_audit_details}"
        if scope is not None
        else "UNSCOPED"
    )
    report_id = compute_report_fingerprint(
        snapshot_fingerprint=scoped_snapshot.metadata.snapshot_fingerprint,
        config_fingerprint=cfg_fp,
        report_filter=rf,
        scope_key=scope_key,
    )

    print_doc = build_print_ready_document(
        report_id=report_id,
        snapshot=scoped_snapshot,
        executive=exec_rep,
        narrative=narrative,
        data_quality=dq_rep,
    )

    all_metrics: tuple[ReportMetric, ...] = exec_rep.kpis

    return RegionalOperationalReport(
        report_id=report_id,
        report_fingerprint=report_id,
        snapshot_metadata=scoped_snapshot.metadata,
        applied_filter=rf,
        authorised_scope=scope,
        active_categories=active_cats,
        executive_overview=exec_rep,
        executive_narrative=narrative,
        facility_report=facility_rep,
        medicine_report=medicine_rep,
        stockout_expiry_report=stockout_exp_rep,
        redistribution_report=redist_rep,
        procurement_report=proc_rep,
        supplier_report=sup_rep,
        scenario_report=scn_rep,
        network_report=net_rep,
        governance_report=gov_rep,
        data_quality_report=dq_rep,
        report_metrics=all_metrics,
        print_ready_document=print_doc,
    )
