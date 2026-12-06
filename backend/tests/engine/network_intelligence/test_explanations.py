import datetime

from app.engine.decision_intelligence.domain import ValueType
from app.engine.network_intelligence import NetworkAnalysisConfig, analyze_network_bottlenecks
from app.engine.network_intelligence.explanations import classify_scalar_type

from tests.engine.network_intelligence.helpers import make_two_facility_network_snapshot


def test_findings_contain_provenance_evidence_facts_and_advisory_actions() -> None:
    snap = make_two_facility_network_snapshot(stockout_offsets=(2, 6, 12), obs_days=90)
    rpt = analyze_network_bottlenecks(snap, NetworkAnalysisConfig())
    assert len(rpt.findings) >= 1
    for f in rpt.findings:
        assert f.finding_id.startswith("BNF-")
        assert len(f.recommended_review_actions) >= 1
        for act in f.recommended_review_actions:
            assert act.advisory_only is True
    assert any(len(f.evidence_facts) > 0 and len(f.source_references) > 0 for f in rpt.findings)
    assert "Historical observations" in rpt.reasoning_trace.epistemic_separation_statement

    assert classify_scalar_type(None) == ValueType.MISSING
    assert classify_scalar_type(True) == ValueType.BOOLEAN
    assert classify_scalar_type(datetime.date(2026, 4, 1)) == ValueType.DATE
    assert classify_scalar_type(3.14) == ValueType.FLOAT
