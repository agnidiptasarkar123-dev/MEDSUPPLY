import datetime

from app.engine.reporting import (
    CsvTableType,
    compare_historical_snapshots,
    export_report_csv,
    export_report_json,
    export_report_pdf,
    generate_operational_report,
    validate_and_import_report_json,
)

from tests.engine.digital_twin.helpers import AS_OF
from tests.engine.reporting.helpers import make_full_reporting_snapshot


def test_end_to_end_modules_01_to_09_pipeline_export_and_compare() -> None:
    snap_t0 = make_full_reporting_snapshot(
        as_of=AS_OF, include_second_medicine=True, multi_unit=True, audit_verified=True
    )
    snap_t1 = make_full_reporting_snapshot(
        as_of=AS_OF + datetime.timedelta(days=14),
        include_second_medicine=True,
        multi_unit=True,
        audit_verified=True,
    )

    rep_t0 = generate_operational_report(snap_t0)
    rep_t1 = generate_operational_report(snap_t1)

    # Executive reconciles with detail reports
    assert (
        rep_t0.executive_overview.facilities_analysed
        == rep_t0.facility_report.pagination.total_items
    )
    assert (
        rep_t0.executive_overview.medicines_tracked == rep_t0.medicine_report.pagination.total_items
    )

    # Exports work cohesively without blocking each other
    raw_json = export_report_json(rep_t0)
    roundtrip = validate_and_import_report_json(raw_json)
    assert roundtrip.report_id == rep_t0.report_id
    kpi_csv = export_report_csv(rep_t0, CsvTableType.EXECUTIVE_KPI)
    assert kpi_csv.row_count == len(rep_t0.executive_overview.kpis)
    pdf_res = export_report_pdf(rep_t0)
    assert len(pdf_res.print_ready_document.executive_summary) == 9

    # Period-over-period comparison
    cmp = compare_historical_snapshots(snap_t0, snap_t1)
    assert cmp.compatibility_verified is True
    assert len(cmp.metric_deltas) >= 10
    assert rep_t1.report_id != rep_t0.report_id
