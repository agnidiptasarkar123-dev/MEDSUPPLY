from collections.abc import Mapping, Sequence

from app.engine.decision_intelligence.domain import (
    DecisionExplanation,
    ExpiryExplanationInput,
    NetworkExplanationInput,
    ProcurementExplanationInput,
    RedistributionExplanationInput,
    StockoutExplanationInput,
)
from app.engine.decision_intelligence.explanation_builder import (
    build_expiry_deterministic,
    build_network_deterministic,
    build_procurement_deterministic,
    build_redistribution_deterministic,
    build_stockout_deterministic,
)
from app.engine.decision_intelligence.llm_provider import LLMProviderProtocol
from app.engine.decision_intelligence.llm_rephrasing import apply_optional_llm_rephrasing

ExplanationRequest = (
    StockoutExplanationInput
    | ExpiryExplanationInput
    | RedistributionExplanationInput
    | ProcurementExplanationInput
    | NetworkExplanationInput
)


def explain_stockout(
    inp: StockoutExplanationInput,
    *,
    llm_provider: LLMProviderProtocol | None = None,
) -> DecisionExplanation:
    """Explain a Module 01 stockout prediction with full provenance and deterministic fallback."""
    built = build_stockout_deterministic(inp)
    return apply_optional_llm_rephrasing(built=built, context=inp.context, provider=llm_provider)


def explain_batch_expiry(
    inp: ExpiryExplanationInput,
    *,
    llm_provider: LLMProviderProtocol | None = None,
) -> DecisionExplanation:
    """Explain a Module 02 batch FEFO expiry analysis and transfer/action advice."""
    built = build_expiry_deterministic(inp)
    return apply_optional_llm_rephrasing(built=built, context=inp.context, provider=llm_provider)


def explain_transfer_proposal(
    inp: RedistributionExplanationInput,
    *,
    llm_provider: LLMProviderProtocol | None = None,
) -> DecisionExplanation:
    """Explain a Module 03 transfer proposal, safety reserves, and rejected candidates."""
    built = build_redistribution_deterministic(inp)
    return apply_optional_llm_rephrasing(built=built, context=inp.context, provider=llm_provider)


def explain_procurement_suggestion(
    inp: ProcurementExplanationInput,
    *,
    llm_provider: LLMProviderProtocol | None = None,
) -> DecisionExplanation:
    """Explain a Module 04 three-scenario procurement suggestion without mutating quantities."""
    built = build_procurement_deterministic(inp)
    return apply_optional_llm_rephrasing(built=built, context=inp.context, provider=llm_provider)


def explain_network(
    inp: NetworkExplanationInput,
    *,
    llm_provider: LLMProviderProtocol | None = None,
) -> DecisionExplanation:
    """Synthesize a regional network explanation across redistribution, procurement, and risk."""
    built = build_network_deterministic(inp)
    return apply_optional_llm_rephrasing(built=built, context=inp.context, provider=llm_provider)


def generate_decision_explanation(
    request: ExplanationRequest,
    *,
    llm_provider: LLMProviderProtocol | None = None,
) -> DecisionExplanation:
    """Unified typed explanation router for future API integration (Module 06)."""
    if isinstance(request, StockoutExplanationInput):
        return explain_stockout(request, llm_provider=llm_provider)
    if isinstance(request, ExpiryExplanationInput):
        return explain_batch_expiry(request, llm_provider=llm_provider)
    if isinstance(request, RedistributionExplanationInput):
        return explain_transfer_proposal(request, llm_provider=llm_provider)
    if isinstance(request, ProcurementExplanationInput):
        return explain_procurement_suggestion(request, llm_provider=llm_provider)
    return explain_network(request, llm_provider=llm_provider)


def index_explanations_by_recommendation_id(
    explanations: Sequence[DecisionExplanation],
) -> dict[str, DecisionExplanation]:
    """Index generated explanations by ``recommendation_id`` for API lookup services."""
    return {exp.recommendation_id: exp for exp in explanations}


def get_explanation_for_recommendation(
    index: Mapping[str, DecisionExplanation],
    recommendation_id: str,
) -> DecisionExplanation | None:
    """Retrieve one indexed explanation cleanly for ``GET /api/v1/explanations/{id}``."""
    return index.get(recommendation_id)
