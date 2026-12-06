from app.engine.decision_intelligence.domain import (
    CalculationStep,
    ConstraintEvaluation,
    DecisionExplanation,
    ExplanationDepth,
)


def apply_explanation_depth(
    explanation: DecisionExplanation,
    *,
    depth: ExplanationDepth,
    max_alternatives: int = 10,
) -> DecisionExplanation:
    """Adapt presentation detail level without changing numbers, decisions, or facts."""
    capped_alternatives = explanation.rejected_alternatives[:max_alternatives]
    if depth == ExplanationDepth.STANDARD:
        return explanation.model_copy(
            update={
                "depth": ExplanationDepth.STANDARD,
                "calculations": (),
                "constraints": (),
                "rejected_alternatives": capped_alternatives,
            }
        )
    if depth == ExplanationDepth.DETAILED:
        calcs: tuple[CalculationStep, ...] = explanation.calculations
        cons: tuple[ConstraintEvaluation, ...] = explanation.constraints
        return explanation.model_copy(
            update={
                "depth": ExplanationDepth.DETAILED,
                "calculations": calcs,
                "constraints": cons,
                "rejected_alternatives": capped_alternatives,
            }
        )
    return explanation.model_copy(
        update={
            "depth": ExplanationDepth.TECHNICAL,
            "rejected_alternatives": capped_alternatives,
        }
    )
