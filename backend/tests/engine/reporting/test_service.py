from app.engine.reporting import PaginationSpec, ReportConfig, generate_operational_report

from tests.engine.reporting.helpers import make_full_reporting_snapshot


def test_service_reproducibility_and_pagination_configuration() -> None:
    snap = make_full_reporting_snapshot(include_second_medicine=True, multi_unit=True)
    cfg = ReportConfig(default_page_size=1, max_page_size=50, enable_comparison_index=True)
    r1 = generate_operational_report(
        snap, config=cfg, pagination=PaginationSpec(page=1, page_size=1)
    )
    r2 = generate_operational_report(
        snap, config=cfg, pagination=PaginationSpec(page=1, page_size=1)
    )

    assert r1 == r2
    assert r1.facility_report.pagination.total_items == 2
    assert r1.facility_report.pagination.total_pages == 2
    assert len(r1.facility_report.rows) == 1
    assert r1.medicine_report.pagination.total_items == 2
    assert len(r1.medicine_report.rows) == 1
