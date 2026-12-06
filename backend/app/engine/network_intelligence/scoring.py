from app.engine.forecasting.domain import ConfidenceStatus
from app.engine.network_intelligence.constants import (
    EvidenceClassification,
    FindingSeverity,
)
from app.engine.network_intelligence.domain import ScoreDimensions

CONFIDENCE_QUALITY_MAP: dict[ConfidenceStatus, float] = {
    ConfidenceStatus.HIGH: 1.0,
    ConfidenceStatus.MEDIUM: 0.75,
    ConfidenceStatus.LOW: 0.45,
    ConfidenceStatus.INSUFFICIENT_DATA: 0.15,
}

# Explicit documented weights over comparable normalized [0.0, 1.0] dimensions:
WEIGHT_IMPACT: float = 0.35
WEIGHT_RECURRENCE: float = 0.30
WEIGHT_DEPENDENCY: float = 0.20
WEIGHT_EVIDENCE_QUALITY: float = 0.15


def _clamp_unit(value: float) -> float:
    return round(min(1.0, max(0.0, value)), 6)


def build_score_dimensions(
    *,
    proposed_severity: FindingSeverity,
    evidence_classification: EvidenceClassification,
    confidence_status: ConfidenceStatus,
    recurrence_score: float,
    impact_score: float,
    dependency_score: float,
    data_completeness_score: float,
    rationale_detail: str,
) -> tuple[FindingSeverity, ScoreDimensions]:
    """Compute decomposed severity & priority dimensions without conflating confidence."""
    rec = _clamp_unit(recurrence_score)
    imp = _clamp_unit(impact_score)
    dep = _clamp_unit(dependency_score)
    comp = _clamp_unit(data_completeness_score)
    ev_qual = CONFIDENCE_QUALITY_MAP[confidence_status]

    final_severity = proposed_severity
    cap_applied = False
    cap_note = ""

    # Safety rule: never allow low-confidence or insufficient-data sources to produce CRITICAL
    if (
        proposed_severity == FindingSeverity.CRITICAL
        and evidence_classification != EvidenceClassification.STRUCTURAL_VULNERABILITY
        and confidence_status in (ConfidenceStatus.LOW, ConfidenceStatus.INSUFFICIENT_DATA)
    ):
        final_severity = (
            FindingSeverity.UNKNOWN
            if confidence_status == ConfidenceStatus.INSUFFICIENT_DATA
            else FindingSeverity.MEDIUM
        )
        cap_applied = True
        cap_note = (
            f" Severity capped from CRITICAL to {final_severity.value} due to "
            f"confidence={confidence_status.value}."
        )
    elif (
        proposed_severity == FindingSeverity.HIGH
        and confidence_status == ConfidenceStatus.INSUFFICIENT_DATA
        and evidence_classification != EvidenceClassification.STRUCTURAL_VULNERABILITY
    ):
        final_severity = FindingSeverity.UNKNOWN
        cap_applied = True
        cap_note = " Severity set to UNKNOWN due to insufficient evidence."

    priority_index = round(
        WEIGHT_IMPACT * imp
        + WEIGHT_RECURRENCE * rec
        + WEIGHT_DEPENDENCY * dep
        + WEIGHT_EVIDENCE_QUALITY * ev_qual,
        6,
    )
    rationale = (
        f"{rationale_detail} [impact={imp:.2f}, recurrence={rec:.2f}, dependency={dep:.2f}, "
        f"evidence_quality={ev_qual:.2f}, completeness={comp:.2f}].{cap_note}"
    )
    return final_severity, ScoreDimensions(
        severity=final_severity,
        recurrence_score=rec,
        impact_score=imp,
        dependency_score=dep,
        evidence_quality_score=ev_qual,
        data_completeness_score=comp,
        normalized_priority_index=priority_index,
        severity_cap_applied=cap_applied,
        scoring_rationale=rationale.strip(),
    )
