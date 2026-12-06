from dataclasses import dataclass

from app.engine.decision_intelligence.contextualisation import apply_explanation_depth
from app.engine.decision_intelligence.domain import (
    DecisionExplanation,
    EvidenceBundle,
    ExpiryExplanationInput,
    ExplanationStatus,
    ExplanationType,
    GenerationMethod,
    NetworkExplanationInput,
    ProcurementExplanationInput,
    RedistributionExplanationInput,
    StockoutExplanationInput,
)
from app.engine.decision_intelligence.evidence import (
    extract_expiry_evidence,
    extract_network_evidence,
    extract_procurement_evidence,
    extract_redistribution_evidence,
    extract_stockout_evidence,
)
from app.engine.decision_intelligence.fact_registry import FactRegistry
from app.engine.decision_intelligence.templates import (
    render_expiry_template,
    render_network_template,
    render_procurement_template,
    render_redistribution_template,
    render_stockout_template,
)
from app.engine.decision_intelligence.uncertainty import (
    build_uncertainty_notes,
    conservative_confidence_status,
)
from app.engine.expiry.domain import RecommendationType
from app.engine.procurement.domain import PostArrivalExpiryRisk, ProcurementAction


@dataclass(frozen=True, slots=True)
class BuiltDeterministicExplanation:
    """Intermediate output carrying both the ``DecisionExplanation`` and ``FactRegistry``."""

    explanation: DecisionExplanation
    bundle: EvidenceBundle
    registry: FactRegistry


def _determine_status(bundle: EvidenceBundle) -> ExplanationStatus:
    if bundle.conflicting_checks:
        return ExplanationStatus.DATA_CONFLICT
    if bundle.missing_evidence_items:
        return ExplanationStatus.INSUFFICIENT_EVIDENCE
    return ExplanationStatus.COMPLETE


def build_stockout_deterministic(inp: StockoutExplanationInput) -> BuiltDeterministicExplanation:
    """Build deterministic Type A (Stockout) explanation and provenance registry."""
    extracted = extract_stockout_evidence(inp)
    status = _determine_status(extracted.bundle)
    rendered = render_stockout_template(inp, extracted.registry, status)
    uncertainties = build_uncertainty_notes(bundle=extracted.bundle)
    confidence = conservative_confidence_status(extracted.bundle.confidence_statuses)
    base = DecisionExplanation(
        explanation_id=extracted.bundle.explanation_id,
        explanation_type=ExplanationType.STOCKOUT,
        recommendation_id=extracted.bundle.recommendation_id,
        facility_id=extracted.primary_facility_id,
        medicine_id=extracted.primary_medicine_id,
        batch_id=None,
        title=rendered.title,
        executive_summary=rendered.executive_summary,
        plain_language_explanation=rendered.plain_language_explanation,
        technical_explanation=rendered.technical_explanation,
        why_it_was_flagged=rendered.why_it_was_flagged,
        evidence_facts=extracted.bundle.facts,
        calculations=rendered.calculations,
        thresholds=rendered.thresholds,
        constraints=rendered.constraints,
        rejected_alternatives=rendered.rejected_alternatives,
        uncertainties=uncertainties,
        assumptions=extracted.bundle.assumptions,
        recommended_review_steps=rendered.recommended_review_steps,
        source_references=extracted.bundle.source_record_references,
        confidence_status=confidence,
        explanation_status=status,
        generation_method=GenerationMethod.DETERMINISTIC,
        generated_at_snapshot=extracted.bundle.snapshot_date,
        depth=inp.context.depth,
    )
    contextualized = apply_explanation_depth(
        base, depth=inp.context.depth, max_alternatives=inp.context.max_alternatives
    )
    return BuiltDeterministicExplanation(
        explanation=contextualized, bundle=extracted.bundle, registry=extracted.registry
    )


def build_expiry_deterministic(inp: ExpiryExplanationInput) -> BuiltDeterministicExplanation:
    """Build deterministic Type B (Expiry) explanation and provenance registry."""
    extracted = extract_expiry_evidence(inp)
    status = _determine_status(extracted.bundle)
    rendered = render_expiry_template(inp, extracted.registry, status)
    uncertainties = build_uncertainty_notes(
        bundle=extracted.bundle,
        has_pending_transfers=(
            inp.batch_result.recommendation.recommendation_type
            == RecommendationType.REVIEW_TRANSFER_OUT
        ),
    )
    confidence = conservative_confidence_status(extracted.bundle.confidence_statuses)
    base = DecisionExplanation(
        explanation_id=extracted.bundle.explanation_id,
        explanation_type=ExplanationType.EXPIRY,
        recommendation_id=extracted.bundle.recommendation_id,
        facility_id=extracted.primary_facility_id,
        medicine_id=extracted.primary_medicine_id,
        batch_id=extracted.primary_batch_id,
        title=rendered.title,
        executive_summary=rendered.executive_summary,
        plain_language_explanation=rendered.plain_language_explanation,
        technical_explanation=rendered.technical_explanation,
        why_it_was_flagged=rendered.why_it_was_flagged,
        evidence_facts=extracted.bundle.facts,
        calculations=rendered.calculations,
        thresholds=rendered.thresholds,
        constraints=rendered.constraints,
        rejected_alternatives=rendered.rejected_alternatives,
        uncertainties=uncertainties,
        assumptions=extracted.bundle.assumptions,
        recommended_review_steps=rendered.recommended_review_steps,
        source_references=extracted.bundle.source_record_references,
        confidence_status=confidence,
        explanation_status=status,
        generation_method=GenerationMethod.DETERMINISTIC,
        generated_at_snapshot=extracted.bundle.snapshot_date,
        depth=inp.context.depth,
    )
    contextualized = apply_explanation_depth(
        base, depth=inp.context.depth, max_alternatives=inp.context.max_alternatives
    )
    return BuiltDeterministicExplanation(
        explanation=contextualized, bundle=extracted.bundle, registry=extracted.registry
    )


def build_redistribution_deterministic(
    inp: RedistributionExplanationInput,
) -> BuiltDeterministicExplanation:
    """Build deterministic Type C (Redistribution) explanation and provenance registry."""
    extracted = extract_redistribution_evidence(inp)
    status = _determine_status(extracted.bundle)
    rendered = render_redistribution_template(inp, extracted.registry, status)
    uncertainties = build_uncertainty_notes(bundle=extracted.bundle, has_pending_transfers=True)
    confidence = conservative_confidence_status(extracted.bundle.confidence_statuses)
    base = DecisionExplanation(
        explanation_id=extracted.bundle.explanation_id,
        explanation_type=ExplanationType.REDISTRIBUTION,
        recommendation_id=extracted.bundle.recommendation_id,
        facility_id=extracted.primary_facility_id,
        medicine_id=extracted.primary_medicine_id,
        batch_id=extracted.primary_batch_id,
        title=rendered.title,
        executive_summary=rendered.executive_summary,
        plain_language_explanation=rendered.plain_language_explanation,
        technical_explanation=rendered.technical_explanation,
        why_it_was_flagged=rendered.why_it_was_flagged,
        evidence_facts=extracted.bundle.facts,
        calculations=rendered.calculations,
        thresholds=rendered.thresholds,
        constraints=rendered.constraints,
        rejected_alternatives=rendered.rejected_alternatives,
        uncertainties=uncertainties,
        assumptions=extracted.bundle.assumptions,
        recommended_review_steps=rendered.recommended_review_steps,
        source_references=extracted.bundle.source_record_references,
        confidence_status=confidence,
        explanation_status=status,
        generation_method=GenerationMethod.DETERMINISTIC,
        generated_at_snapshot=extracted.bundle.snapshot_date,
        depth=inp.context.depth,
    )
    contextualized = apply_explanation_depth(
        base, depth=inp.context.depth, max_alternatives=inp.context.max_alternatives
    )
    return BuiltDeterministicExplanation(
        explanation=contextualized, bundle=extracted.bundle, registry=extracted.registry
    )


def build_procurement_deterministic(
    inp: ProcurementExplanationInput,
) -> BuiltDeterministicExplanation:
    """Build deterministic Type D (Procurement) explanation and provenance registry."""
    s = inp.suggestion
    extracted = extract_procurement_evidence(inp)
    status = _determine_status(extracted.bundle)
    rendered = render_procurement_template(inp, extracted.registry, status)
    uncertainties = build_uncertainty_notes(
        bundle=extracted.bundle,
        has_pending_transfers=s.scenarios.pending_proposed_transfer_inbound > 0,
        has_missing_supplier_shelf_life=(
            s.post_arrival_expiry_risk == PostArrivalExpiryRisk.UNKNOWN
            and s.final_order_quantity is not None
            and s.final_order_quantity > 0
        ),
        has_missing_safety_stock=(s.safety_stock is None),
        has_partial_supply=(s.procurement_action == ProcurementAction.PARTIAL_SUPPLY_AVAILABLE),
    )
    confidence = conservative_confidence_status(extracted.bundle.confidence_statuses)
    base = DecisionExplanation(
        explanation_id=extracted.bundle.explanation_id,
        explanation_type=ExplanationType.PROCUREMENT,
        recommendation_id=extracted.bundle.recommendation_id,
        facility_id=extracted.primary_facility_id,
        medicine_id=extracted.primary_medicine_id,
        batch_id=None,
        title=rendered.title,
        executive_summary=rendered.executive_summary,
        plain_language_explanation=rendered.plain_language_explanation,
        technical_explanation=rendered.technical_explanation,
        why_it_was_flagged=rendered.why_it_was_flagged,
        evidence_facts=extracted.bundle.facts,
        calculations=rendered.calculations,
        thresholds=rendered.thresholds,
        constraints=rendered.constraints,
        rejected_alternatives=rendered.rejected_alternatives,
        uncertainties=uncertainties,
        assumptions=extracted.bundle.assumptions,
        recommended_review_steps=rendered.recommended_review_steps,
        source_references=extracted.bundle.source_record_references,
        confidence_status=confidence,
        explanation_status=status,
        generation_method=GenerationMethod.DETERMINISTIC,
        generated_at_snapshot=extracted.bundle.snapshot_date,
        depth=inp.context.depth,
    )
    contextualized = apply_explanation_depth(
        base, depth=inp.context.depth, max_alternatives=inp.context.max_alternatives
    )
    return BuiltDeterministicExplanation(
        explanation=contextualized, bundle=extracted.bundle, registry=extracted.registry
    )


def build_network_deterministic(inp: NetworkExplanationInput) -> BuiltDeterministicExplanation:
    """Build deterministic Type E (Network) explanation and provenance registry."""
    extracted = extract_network_evidence(inp)
    status = _determine_status(extracted.bundle)
    rendered = render_network_template(inp, extracted.registry, status)
    has_pending = (
        inp.redistribution_summary is not None
        and inp.redistribution_summary.proposed_transfer_units > 0
    )
    uncertainties = build_uncertainty_notes(
        bundle=extracted.bundle,
        has_pending_transfers=has_pending,
    )
    confidence = conservative_confidence_status(extracted.bundle.confidence_statuses)
    base = DecisionExplanation(
        explanation_id=extracted.bundle.explanation_id,
        explanation_type=ExplanationType.NETWORK,
        recommendation_id=extracted.bundle.recommendation_id,
        facility_id=extracted.primary_facility_id,
        medicine_id=extracted.primary_medicine_id,
        batch_id=None,
        title=rendered.title,
        executive_summary=rendered.executive_summary,
        plain_language_explanation=rendered.plain_language_explanation,
        technical_explanation=rendered.technical_explanation,
        why_it_was_flagged=rendered.why_it_was_flagged,
        evidence_facts=extracted.bundle.facts,
        calculations=rendered.calculations,
        thresholds=rendered.thresholds,
        constraints=rendered.constraints,
        rejected_alternatives=rendered.rejected_alternatives,
        uncertainties=uncertainties,
        assumptions=extracted.bundle.assumptions,
        recommended_review_steps=rendered.recommended_review_steps,
        source_references=extracted.bundle.source_record_references,
        confidence_status=confidence,
        explanation_status=status,
        generation_method=GenerationMethod.DETERMINISTIC,
        generated_at_snapshot=extracted.bundle.snapshot_date,
        depth=inp.context.depth,
    )
    contextualized = apply_explanation_depth(
        base, depth=inp.context.depth, max_alternatives=inp.context.max_alternatives
    )
    return BuiltDeterministicExplanation(
        explanation=contextualized, bundle=extracted.bundle, registry=extracted.registry
    )
