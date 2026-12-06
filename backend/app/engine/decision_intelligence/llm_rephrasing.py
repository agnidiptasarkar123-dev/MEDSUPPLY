from pydantic import ValidationError

from app.engine.decision_intelligence.claim_validation import validate_llm_response
from app.engine.decision_intelligence.domain import (
    DecisionExplanation,
    ExplanationContext,
    GenerationMethod,
    LLMFailureRecord,
    LLMStructuredResponse,
)
from app.engine.decision_intelligence.explanation_builder import BuiltDeterministicExplanation
from app.engine.decision_intelligence.llm_provider import (
    LLMProviderProtocol,
    LLMSanitizedFact,
    LLMSanitizedPayload,
    sanitize_untrusted_text,
)
from app.engine.decision_intelligence.validation import LLMProviderError


def build_sanitized_llm_payload(
    *,
    built: BuiltDeterministicExplanation,
    context: ExplanationContext,
) -> LLMSanitizedPayload:
    """Create minimal allowlisted prompt payload without secrets or raw notes."""
    exp = built.explanation
    sanitized_facts = tuple(
        LLMSanitizedFact(
            fact_id=fact.fact_id,
            label=sanitize_untrusted_text(fact.display_label),
            value_text=fact.allowed_display_representations[0],
            unit=fact.unit,
            epistemic_category=fact.epistemic_category.value,
            entity_scope=f"{fact.facility_id}/{fact.medicine_id}",
        )
        for fact in built.bundle.facts
    )
    return LLMSanitizedPayload(
        explanation_id=exp.explanation_id,
        explanation_type=exp.explanation_type,
        recommendation_id=exp.recommendation_id,
        facility_id=sanitize_untrusted_text(exp.facility_id),
        medicine_id=sanitize_untrusted_text(exp.medicine_id),
        snapshot_date=exp.generated_at_snapshot,
        target_depth=context.depth,
        facts=sanitized_facts,
        canonical_summary=sanitize_untrusted_text(exp.executive_summary),
        canonical_plain_language=sanitize_untrusted_text(exp.plain_language_explanation),
    )


def apply_optional_llm_rephrasing(
    *,
    built: BuiltDeterministicExplanation,
    context: ExplanationContext,
    provider: LLMProviderProtocol | None,
) -> DecisionExplanation:
    """Optionally rephrase deterministic wording, falling back cleanly on any violation."""
    deterministic = built.explanation
    if not context.llm_enabled or provider is None:
        return deterministic

    payload = build_sanitized_llm_payload(built=built, context=context)

    try:
        raw_json = provider.rephrase(payload)
        parsed = LLMStructuredResponse.model_validate_json(raw_json)
    except LLMProviderError as exc:
        return deterministic.model_copy(
            update={
                "generation_method": GenerationMethod.DETERMINISTIC_FALLBACK,
                "llm_failure": LLMFailureRecord(
                    reason_code="LLM_PROVIDER_ERROR",
                    detail=sanitize_untrusted_text(str(exc)),
                ),
            }
        )
    except (ValidationError, ValueError) as exc:
        return deterministic.model_copy(
            update={
                "generation_method": GenerationMethod.DETERMINISTIC_FALLBACK,
                "llm_failure": LLMFailureRecord(
                    reason_code="LLM_SCHEMA_INVALID",
                    detail=sanitize_untrusted_text(str(exc))[:300],
                ),
            }
        )

    validation = validate_llm_response(parsed, built=built)
    if not validation.is_valid:
        rejected_ids = tuple(dict.fromkeys(f.segment_id for f in validation.failures))
        first_reason = validation.failures[0]
        return deterministic.model_copy(
            update={
                "generation_method": GenerationMethod.DETERMINISTIC_FALLBACK,
                "llm_failure": LLMFailureRecord(
                    reason_code=first_reason.rule_code,
                    detail=sanitize_untrusted_text(first_reason.detail)[:300],
                    rejected_segments=rejected_ids,
                ),
            }
        )

    rephrased_plain = " ".join(seg.text.strip() for seg in validation.accepted_segments)
    return deterministic.model_copy(
        update={
            "plain_language_explanation": rephrased_plain,
            "generation_method": GenerationMethod.LLM_REPHRASED,
        }
    )
