import datetime

from app.engine.decision_intelligence.domain import (
    EpistemicCategory,
    FactScalar,
    ValueType,
)
from app.engine.forecasting.domain import ConfidenceStatus
from app.engine.network_intelligence.constants import (
    EvidenceClassification,
    FindingSeverity,
    FindingType,
    ReviewActionCode,
)
from app.engine.network_intelligence.domain import (
    BottleneckFinding,
    NetworkDependencyPath,
    NetworkEvidenceFact,
    NetworkSourceModule,
    NetworkSourceReference,
    RecurrenceInfo,
    ReviewActionItem,
)
from app.engine.network_intelligence.scoring import build_score_dimensions
from app.engine.network_intelligence.validation import compute_canonical_sha256


def classify_scalar_type(value: FactScalar) -> ValueType:
    """Map scalar values deterministically into Module 05 ValueType."""
    if value is None:
        return ValueType.MISSING
    if isinstance(value, bool):
        return ValueType.BOOLEAN
    if isinstance(value, int):
        return ValueType.INTEGER
    if isinstance(value, float):
        return ValueType.FLOAT
    if isinstance(value, datetime.date):
        return ValueType.DATE
    return ValueType.STRING


def make_evidence_fact(
    *,
    source_module: NetworkSourceModule,
    source_entity_type: str,
    source_record_id: str,
    facility_id: str,
    medicine_id: str,
    metric_name: str,
    display_label: str,
    typed_value: FactScalar,
    unit: str,
    as_of_date: datetime.date,
    confidence_status: ConfidenceStatus,
    source_path: str,
    epistemic_category: EpistemicCategory,
) -> NetworkEvidenceFact:
    """Create one deterministic SHA-256 anchored evidence fact."""
    fact_id = compute_canonical_sha256(
        {
            "source_module": source_module.value,
            "source_entity_type": source_entity_type,
            "source_record_id": source_record_id,
            "facility_id": facility_id,
            "medicine_id": medicine_id,
            "metric_name": metric_name,
            "typed_value": typed_value,
        },
        prefix="FACT",
        length=12,
    )
    return NetworkEvidenceFact(
        fact_id=fact_id,
        source_module=source_module,
        source_entity_type=source_entity_type,
        source_record_id=source_record_id,
        facility_id=facility_id,
        medicine_id=medicine_id,
        metric_name=metric_name,
        display_label=display_label,
        typed_value=typed_value,
        value_type=classify_scalar_type(typed_value),
        unit=unit,
        as_of_date=as_of_date,
        confidence_status=confidence_status,
        source_path=source_path,
        epistemic_category=epistemic_category,
    )


def make_review_action(
    action_code: ReviewActionCode,
    description: str,
    *,
    requires_data_review: bool = False,
) -> ReviewActionItem:
    """Construct an advisory-only review action enforcing DATA_REVIEW_REQUIRED if missing data."""
    effective_code = ReviewActionCode.DATA_REVIEW_REQUIRED if requires_data_review else action_code
    return ReviewActionItem(
        action_code=effective_code,
        description=description,
        requires_data_review=requires_data_review,
        advisory_only=True,
    )


def assemble_bottleneck_finding(
    *,
    finding_type: FindingType,
    proposed_severity: FindingSeverity,
    evidence_classification: EvidenceClassification,
    confidence_status: ConfidenceStatus,
    title: str,
    summary: str,
    affected_facility_ids: tuple[str, ...],
    affected_medicine_ids: tuple[str, ...],
    affected_supplier_ids: tuple[str, ...],
    affected_transit_link_ids: tuple[str, ...],
    observation_start_date: datetime.date,
    observation_end_date: datetime.date,
    raw_metrics: dict[str, float | int | str | bool | None],
    recurrence_information: RecurrenceInfo,
    dependency_path: NetworkDependencyPath | None,
    contributing_factors: tuple[str, ...],
    evidence_facts: tuple[NetworkEvidenceFact, ...],
    source_references: tuple[NetworkSourceReference, ...],
    data_quality_warnings: tuple[str, ...],
    recommended_review_actions: tuple[ReviewActionItem, ...],
    recurrence_score: float,
    impact_score: float,
    dependency_score: float,
    data_completeness_score: float,
    scoring_rationale: str,
    qualifier: str = "",
) -> BottleneckFinding:
    """Assemble one deterministic, provenance-verified BottleneckFinding."""
    sorted_facs = tuple(sorted(set(affected_facility_ids)))
    sorted_meds = tuple(sorted(set(affected_medicine_ids)))
    sorted_sups = tuple(sorted(set(affected_supplier_ids)))
    sorted_links = tuple(sorted(set(affected_transit_link_ids)))
    finding_id = compute_canonical_sha256(
        {
            "finding_type": finding_type.value,
            "evidence_classification": evidence_classification.value,
            "facilities": list(sorted_facs),
            "medicines": list(sorted_meds),
            "suppliers": list(sorted_sups),
            "links": list(sorted_links),
            "qualifier": qualifier,
        },
        prefix="BNF",
        length=16,
    )
    final_sev, dims = build_score_dimensions(
        proposed_severity=proposed_severity,
        evidence_classification=evidence_classification,
        confidence_status=confidence_status,
        recurrence_score=recurrence_score,
        impact_score=impact_score,
        dependency_score=dependency_score,
        data_completeness_score=data_completeness_score,
        rationale_detail=scoring_rationale,
    )
    return BottleneckFinding(
        finding_id=finding_id,
        finding_type=finding_type,
        severity=final_sev,
        evidence_classification=evidence_classification,
        title=title,
        summary=summary,
        affected_facility_ids=sorted_facs,
        affected_medicine_ids=sorted_meds,
        affected_supplier_ids=sorted_sups,
        affected_transit_link_ids=sorted_links,
        observation_start_date=observation_start_date,
        observation_end_date=observation_end_date,
        raw_metrics=dict(sorted(raw_metrics.items())),
        recurrence_information=recurrence_information,
        dependency_path=dependency_path,
        contributing_factors=contributing_factors,
        evidence_facts=tuple(sorted(evidence_facts, key=lambda f: f.fact_id)),
        source_references=tuple(
            sorted(
                source_references,
                key=lambda r: (r.source_module.value, r.entity_type, r.record_id),
            )
        ),
        data_quality_warnings=tuple(sorted(set(data_quality_warnings))),
        confidence_status=confidence_status,
        recommended_review_actions=recommended_review_actions,
        score_dimensions=dims,
    )
