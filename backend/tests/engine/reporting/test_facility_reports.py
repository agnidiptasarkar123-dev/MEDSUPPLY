from app.engine.reporting import ReportConfig, ReportFilter, generate_operational_report

from tests.engine.reporting.helpers import make_full_reporting_snapshot


def test_facility_report_filtering_unit_cover_safety_and_optional_index() -> None:
    # Mixed units -> average_days_of_cover_same_unit must be None to avoid unit conflation
    snap_mixed = make_full_reporting_snapshot(include_second_medicine=True, multi_unit=True)
    rep_mixed = generate_operational_report(
        snap_mixed,
        config=ReportConfig(enable_comparison_index=True),
    )
    fac_donor = next(r for r in rep_mixed.facility_report.rows if r.facility_id == "FAC-DONOR")
    assert fac_donor.usable_stock_by_unit == {"tablets": 600, "vials": 50}
    assert fac_donor.average_days_of_cover_same_unit is None
    assert "do not share a single unit basis" in fac_donor.average_days_of_cover_note
    assert fac_donor.comparison_index is not None and fac_donor.comparison_index.comparable is True
    assert set(fac_donor.comparison_index.component_values) == {
        "non_critical_high_ratio",
        "healthy_batch_ratio",
        "mean_observation_coverage",
    }

    # Same unit & facility filter -> computed safely
    snap_single = make_full_reporting_snapshot(include_second_medicine=False)
    rep_filtered = generate_operational_report(
        snap_single,
        report_filter=ReportFilter(facility_ids=("FAC-RECV",)),
    )
    assert rep_filtered.facility_report.total_facilities_matching_filter == 1
    row = rep_filtered.facility_report.rows[0]
    assert row.facility_id == "FAC-RECV"
    assert row.average_days_of_cover_same_unit is not None
