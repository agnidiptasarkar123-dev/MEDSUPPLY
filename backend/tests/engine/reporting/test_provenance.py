from app.engine.reporting import generate_operational_report

from tests.engine.reporting.helpers import make_full_reporting_snapshot


def test_provenance_and_determinism_on_report_metrics() -> None:
    snap = make_full_reporting_snapshot()
    r1 = generate_operational_report(snap)
    r2 = generate_operational_report(snap)

    assert r1.report_id == r2.report_id
    assert r1.report_fingerprint == r2.report_fingerprint
    assert len(r1.report_metrics) >= 9
    for metric in r1.report_metrics:
        assert metric.metric_id.startswith("MET-")
        assert metric.source_fingerprint == snap.metadata.snapshot_fingerprint
        assert len(metric.source_record_references) >= 1
        assert metric.formula_or_aggregation_rule
