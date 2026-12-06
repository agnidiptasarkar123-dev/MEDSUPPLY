from app.engine.forecasting.domain import ConfidenceStatus
from app.engine.network_intelligence import (
    EvidenceClassification,
    FindingSeverity,
    build_score_dimensions,
)


def test_low_confidence_data_cannot_produce_critical_finding_and_dimensions_stay_distinct() -> None:
    sev_low, dims_low = build_score_dimensions(
        proposed_severity=FindingSeverity.CRITICAL,
        evidence_classification=EvidenceClassification.RECURRING_OBSERVED_PATTERN,
        confidence_status=ConfidenceStatus.LOW,
        recurrence_score=0.9,
        impact_score=0.9,
        dependency_score=0.8,
        data_completeness_score=0.4,
        rationale_detail="Low confidence stockout observation",
    )
    assert sev_low == FindingSeverity.MEDIUM
    assert dims_low.severity_cap_applied is True

    sev_insuf, dims_insuf = build_score_dimensions(
        proposed_severity=FindingSeverity.HIGH,
        evidence_classification=EvidenceClassification.RECURRING_OBSERVED_PATTERN,
        confidence_status=ConfidenceStatus.INSUFFICIENT_DATA,
        recurrence_score=0.5,
        impact_score=0.7,
        dependency_score=0.5,
        data_completeness_score=0.1,
        rationale_detail="Insufficient observation count",
    )
    assert sev_insuf == FindingSeverity.UNKNOWN
    assert dims_insuf.severity_cap_applied is True
    assert dims_insuf.evidence_quality_score == 0.15
