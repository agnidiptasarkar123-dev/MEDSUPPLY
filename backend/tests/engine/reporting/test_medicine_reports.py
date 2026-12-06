from app.engine.reporting import (
    EpistemicClassification,
    ReportFilter,
    generate_operational_report,
)

from tests.engine.reporting.helpers import make_full_reporting_snapshot


def test_medicine_report_preserves_units_risk_distribution_and_hhi() -> None:
    snap = make_full_reporting_snapshot(include_second_medicine=True, multi_unit=True)
    rep = generate_operational_report(snap, report_filter=ReportFilter(medicine_ids=("MED-1",)))
    assert len(rep.medicine_report.rows) == 1
    row = rep.medicine_report.rows[0]
    assert row.medicine_id == "MED-1"
    assert row.unit == "tablets"
    assert row.historical_consumption_epistemic == EpistemicClassification.OBSERVED
    assert row.historical_consumption_total is not None and row.historical_consumption_total > 0.0
    assert row.dependency_hhi == 1.0
    assert sum(row.stockout_risk_distribution.values()) == 2
    assert row.supplier_lead_times_days == {"SUP-1": 5}
