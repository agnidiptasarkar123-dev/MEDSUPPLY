import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.engine.expiry.domain import BatchExpiryResult, FacilityMedicineExpirySummary
from app.engine.forecasting.domain import ConfidenceStatus, ForecastResponse
from app.engine.forecasting.validation import validate_date_value, validate_non_empty_text
from app.engine.procurement.domain import ProcurementNetworkSummary, ProcurementSuggestion
from app.engine.redistribution.domain import (
    RedistributionSummary,
    RejectedCandidate,
    TransferProposal,
)


class ExplanationType(StrEnum):
    """Supported explanation domains mapped 1-to-1 with upstream intelligence layers."""

    STOCKOUT = "STOCKOUT"
    EXPIRY = "EXPIRY"
    REDISTRIBUTION = "REDISTRIBUTION"
    PROCUREMENT = "PROCUREMENT"
    NETWORK = "NETWORK"


class SourceModule(StrEnum):
    """Authoritative upstream engine identifiers."""

    MODULE_01_FORECASTING = "MODULE_01_FORECASTING"
    MODULE_02_EXPIRY = "MODULE_02_EXPIRY"
    MODULE_03_REDISTRIBUTION = "MODULE_03_REDISTRIBUTION"
    MODULE_04_PROCUREMENT = "MODULE_04_PROCUREMENT"


class EpistemicCategory(StrEnum):
    """Epistemic status distinguishing raw facts from projections and unapproved actions."""

    OBSERVED = "OBSERVED"
    CALCULATED = "CALCULATED"
    PROJECTED = "PROJECTED"
    PROPOSED = "PROPOSED"
    CONFIRMED = "CONFIRMED"


class ExplanationStatus(StrEnum):
    """Completeness and internal consistency state of the evidence bundle."""

    COMPLETE = "COMPLETE"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    DATA_CONFLICT = "DATA_CONFLICT"


class ExplanationDepth(StrEnum):
    """Authorized presentation verbosity level without altering facts or numbers."""

    STANDARD = "STANDARD"
    DETAILED = "DETAILED"
    TECHNICAL = "TECHNICAL"


class GenerationMethod(StrEnum):
    """How the final prose wording was produced."""

    DETERMINISTIC = "DETERMINISTIC"
    LLM_REPHRASED = "LLM_REPHRASED"
    DETERMINISTIC_FALLBACK = "DETERMINISTIC_FALLBACK"


class ClaimType(StrEnum):
    """Allowed semantic roles for structured LLM segments."""

    STATUS_STATEMENT = "STATUS_STATEMENT"
    FORECAST_INTERPRETATION = "FORECAST_INTERPRETATION"
    EVIDENCE_SUMMARY = "EVIDENCE_SUMMARY"
    CONSTRAINT_SUMMARY = "CONSTRAINT_SUMMARY"
    UNCERTAINTY_NOTE = "UNCERTAINTY_NOTE"
    REVIEW_GUIDANCE = "REVIEW_GUIDANCE"


class UncertaintyKind(StrEnum):
    """Distinct uncertainty sources that must never be blended into one score."""

    FORECAST_UNCERTAINTY = "FORECAST_UNCERTAINTY"
    HISTORICAL_DATA_INSUFFICIENCY = "HISTORICAL_DATA_INSUFFICIENCY"
    MISSING_INVENTORY_RECORDS = "MISSING_INVENTORY_RECORDS"
    MISSING_EXPIRY_INFORMATION = "MISSING_EXPIRY_INFORMATION"
    UNCONFIRMED_TRANSPORT_DATA = "UNCONFIRMED_TRANSPORT_DATA"
    PENDING_TRANSFER_APPROVALS = "PENDING_TRANSFER_APPROVALS"
    SUPPLIER_DELIVERY_UNCERTAINTY = "SUPPLIER_DELIVERY_UNCERTAINTY"
    CONFLICTING_DATA_SNAPSHOTS = "CONFLICTING_DATA_SNAPSHOTS"


class ValueType(StrEnum):
    """Strict primitive representation type of a registered evidence value."""

    INTEGER = "INTEGER"
    FLOAT = "FLOAT"
    STRING = "STRING"
    BOOLEAN = "BOOLEAN"
    DATE = "DATE"
    MISSING = "MISSING"


FactScalar = int | float | str | bool | datetime.date | None


class FactProvenance(BaseModel):
    """Complete lineage linking an evidence fact back to an authoritative source field."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    source_module: SourceModule
    source_entity_type: str
    source_record_id: str
    facility_id: str
    medicine_id: str
    batch_id: str | None = None
    metric_name: str
    source_path: str
    formula_or_rule: str
    epistemic_category: EpistemicCategory
    as_of_date: datetime.date
    source_version: str
    confidence_status: ConfidenceStatus


class EvidenceFact(BaseModel):
    """Canonical immutable evidence item registered with a deterministic fact ID."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    fact_id: str
    source_module: SourceModule
    source_record_id: str
    source_entity_type: str
    facility_id: str
    medicine_id: str
    batch_id: str | None = None
    metric_name: str
    display_label: str
    typed_value: FactScalar
    value_type: ValueType
    unit: str
    as_of_date: datetime.date
    confidence_status: ConfidenceStatus
    source_version: str
    source_path: str
    epistemic_category: EpistemicCategory
    allowed_display_representations: tuple[str, ...]
    provenance: FactProvenance


class SourceReference(BaseModel):
    """Pointer to an upstream authoritative calculation object."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    source_module: SourceModule
    entity_type: str
    record_id: str
    facility_id: str
    medicine_id: str
    batch_id: str | None = None
    as_of_date: datetime.date
    confidence_status: ConfidenceStatus


class EvidenceBundle(BaseModel):
    """Validated collection of facts, provenance, conflicts, and assumptions."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    explanation_id: str
    recommendation_id: str
    explanation_type: ExplanationType
    source_modules: tuple[SourceModule, ...]
    source_record_references: tuple[SourceReference, ...]
    facts: tuple[EvidenceFact, ...]
    assumptions: tuple[str, ...]
    data_quality_warnings: tuple[str, ...]
    confidence_statuses: dict[str, ConfidenceStatus]
    conflicting_checks: tuple[str, ...]
    missing_evidence_items: tuple[str, ...]
    snapshot_date: datetime.date


class CalculationStep(BaseModel):
    """Structured explanation of a single authoritative formula step."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    name: str
    formula: str
    inputs: str
    output: str
    fact_refs: tuple[str, ...]
    epistemic_category: EpistemicCategory


class ThresholdCheck(BaseModel):
    """Threshold evaluated by an upstream engine and its factual outcome."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    threshold_name: str
    threshold_rule: str
    observed_or_projected_value: str
    outcome: str
    fact_refs: tuple[str, ...]


class ConstraintEvaluation(BaseModel):
    """Safety or operational constraint verified upstream."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    constraint_name: str
    status: str
    detail: str
    fact_refs: tuple[str, ...]


class AlternativeExplanation(BaseModel):
    """Actual alternative option or candidate rejected upstream."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    candidate_id: str
    candidate_type: str
    rejection_reason: str
    detail: str


class UncertaintyNote(BaseModel):
    """Separated uncertainty or missing-data notice with source module attribution."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    kind: UncertaintyKind
    source_module: SourceModule
    confidence_status: ConfidenceStatus | None = None
    summary: str


class ExplanationContext(BaseModel):
    """Pre-authorized request options controlling presentation depth and optional LLM."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    depth: ExplanationDepth = ExplanationDepth.STANDARD
    llm_enabled: bool = False
    max_alternatives: int = Field(default=10, ge=1, le=50)


class LLMFailureRecord(BaseModel):
    """Sanitized fallback telemetry when optional LLM rephrasing cannot be accepted."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    reason_code: str
    detail: str
    rejected_segments: tuple[str, ...] = ()


class DecisionExplanation(BaseModel):
    """Unified, strongly typed Module 05 explanation output for coordinators and APIs."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    explanation_id: str
    explanation_type: ExplanationType
    recommendation_id: str
    facility_id: str
    medicine_id: str
    batch_id: str | None = None
    title: str
    executive_summary: str
    plain_language_explanation: str
    technical_explanation: str
    why_it_was_flagged: str
    evidence_facts: tuple[EvidenceFact, ...]
    calculations: tuple[CalculationStep, ...]
    thresholds: tuple[ThresholdCheck, ...]
    constraints: tuple[ConstraintEvaluation, ...]
    rejected_alternatives: tuple[AlternativeExplanation, ...]
    uncertainties: tuple[UncertaintyNote, ...]
    assumptions: tuple[str, ...]
    recommended_review_steps: tuple[str, ...]
    source_references: tuple[SourceReference, ...]
    confidence_status: ConfidenceStatus
    explanation_status: ExplanationStatus
    generation_method: GenerationMethod
    generated_at_snapshot: datetime.date
    depth: ExplanationDepth = ExplanationDepth.STANDARD
    llm_failure: LLMFailureRecord | None = None


class LLMSegment(BaseModel):
    """Single validated segment emitted by an optional LLM rephrasing adapter."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    segment_id: str
    text: str
    fact_refs: tuple[str, ...]
    claim_type: ClaimType

    @field_validator("segment_id", "text", mode="before")
    @classmethod
    def _check_non_empty(cls, value: object, info: object) -> str:
        field_name = getattr(info, "field_name", "text")
        return validate_non_empty_text(value, str(field_name))


class LLMStructuredResponse(BaseModel):
    """Strict schema required from any optional LLM rephraser."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    explanation_id: str
    segments: tuple[LLMSegment, ...]

    @field_validator("explanation_id", mode="before")
    @classmethod
    def _check_exp_id(cls, value: object) -> str:
        return validate_non_empty_text(value, "explanation_id")


class ClaimValidationFailure(BaseModel):
    """Specific safety/grounding violation detected for a candidate LLM segment."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    segment_id: str
    rule_code: str
    detail: str


class ClaimValidationResult(BaseModel):
    """Result of verifying LLM segments against registered facts and policy rules."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    is_valid: bool
    accepted_segments: tuple[LLMSegment, ...]
    failures: tuple[ClaimValidationFailure, ...]


class StockoutExplanationInput(BaseModel):
    """Typed input bundle for Type A (Stockout) explanations."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    forecast: ForecastResponse
    recommendation_id: str | None = None
    context: ExplanationContext = ExplanationContext()


class ExpiryExplanationInput(BaseModel):
    """Typed input bundle for Type B (Batch Expiry) explanations."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    batch_result: BatchExpiryResult
    expiry_summary: FacilityMedicineExpirySummary | None = None
    forecast: ForecastResponse | None = None
    recommendation_id: str | None = None
    context: ExplanationContext = ExplanationContext()


class RedistributionExplanationInput(BaseModel):
    """Typed input bundle for Type C (Redistribution Transfer) explanations."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    proposal: TransferProposal
    rejected_candidates: tuple[RejectedCandidate, ...] = ()
    donor_forecast: ForecastResponse | None = None
    receiver_forecast: ForecastResponse | None = None
    context: ExplanationContext = ExplanationContext()


class ProcurementExplanationInput(BaseModel):
    """Typed input bundle for Type D (Procurement Suggestion) explanations."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    suggestion: ProcurementSuggestion
    forecast: ForecastResponse | None = None
    transfer_proposals: tuple[TransferProposal, ...] = ()
    context: ExplanationContext = ExplanationContext()


class NetworkExplanationInput(BaseModel):
    """Typed input bundle for Type E (Regional Network Summary) explanations."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    snapshot_date: datetime.date
    redistribution_summary: RedistributionSummary | None = None
    procurement_summary: ProcurementNetworkSummary | None = None
    forecasts: tuple[ForecastResponse, ...] = ()
    expiry_summaries: tuple[FacilityMedicineExpirySummary, ...] = ()
    recommendation_id: str | None = None
    context: ExplanationContext = ExplanationContext()

    @field_validator("snapshot_date", mode="before")
    @classmethod
    def _check_snapshot(cls, value: object) -> datetime.date:
        return validate_date_value(value, "snapshot_date")
