from app.engine.forecasting.domain import ConfidenceStatus
from app.engine.network_intelligence.constants import FindingSeverity
from app.engine.reporting import (
    EpistemicClassification,
    ReportFilter,
    generate_operational_report,
)

from tests.engine.reporting.helpers import make_full_reporting_snapshot


def test_network_report_preserves_module_08_scores_and_classifications() -> None:
    snap = make_full_reporting_snapshot(with_network_report=True)
    assert snap.network_report is not None
    rep = generate_operational_report(snap)
    nr = rep.network_report
    assert nr.module08_report_id == snap.network_report.report_id
    src_by_id = {f.finding_id: f for f in snap.network_report.findings}
    for finding in nr.findings:
        src = src_by_id[finding.finding_id]
        assert finding.score_dimensions == src.score_dimensions
        assert finding.evidence_classification == src.evidence_classification

    # Exercise supplier, severity, confidence, and evidence filters
    sup_flt = generate_operational_report(snap, report_filter=ReportFilter(supplier_ids=("SUP-1",)))
    assert all("SUP-1" in f.affected_supplier_ids for f in sup_flt.network_report.findings)

    sev_flt = generate_operational_report(
        snap,
        report_filter=ReportFilter(
            severities=(FindingSeverity.HIGH,),
            confidence_statuses=(ConfidenceStatus.HIGH,),
            evidence_classifications=(EpistemicClassification.OBSERVED,),
        ),
    )
    assert all(f.severity == FindingSeverity.HIGH for f in sev_flt.network_report.findings)
