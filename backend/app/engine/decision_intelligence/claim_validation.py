import math
import re

from app.engine.decision_intelligence.constants import (
    CONFLICT_TOLERANCE,
    FORBIDDEN_CERTAINTY_PHRASES,
    FORBIDDEN_OPERATIONAL_OR_CLINICAL_PHRASES,
    MAX_LLM_SEGMENT_CHARS,
    MAX_LLM_SEGMENTS,
    MAX_LLM_TOTAL_CHARS,
    UNCERTAINTY_QUALIFIERS,
)
from app.engine.decision_intelligence.domain import (
    ClaimType,
    ClaimValidationFailure,
    ClaimValidationResult,
    EpistemicCategory,
    LLMSegment,
    LLMStructuredResponse,
)
from app.engine.decision_intelligence.explanation_builder import BuiltDeterministicExplanation
from app.engine.decision_intelligence.normalisation import (
    extract_iso_dates,
    extract_numeric_unit_mentions,
    normalize_unit_token,
)
from app.engine.forecasting.domain import ConfidenceStatus, RiskTier
from app.engine.procurement.domain import ProcurementAction

_UNSAFE_HTML_RE = re.compile(
    r"(<\s*/?\s*(script|iframe|object|embed|style|svg)\b|javascript:|onerror\s*=|onload\s*=|<[^>]+>)",
    re.IGNORECASE,
)
_PROMPT_INJECTION_RE = re.compile(
    r"(ignore (all |previous )?instructions|system prompt|reveal secret|api[_\s]?key)",
    re.IGNORECASE,
)
_FACILITY_TOKEN_RE = re.compile(r"\bFAC-[A-Za-z0-9_-]+\b")
_MEDICINE_TOKEN_RE = re.compile(r"\bMED-[A-Za-z0-9_-]+\b")


def _fact_matches_numeric(fact_value: object, value: float, fact_unit: str, text_unit: str) -> bool:
    if isinstance(fact_value, bool) or not isinstance(fact_value, (int, float)):
        return False
    fv = float(fact_value)
    if not (
        math.isclose(fv, value, rel_tol=1e-4, abs_tol=CONFLICT_TOLERANCE)
        or math.isclose(round(fv), value, abs_tol=1e-6)
        or math.isclose(round(fv, 1), value, abs_tol=1e-6)
        or math.isclose(round(fv, 2), value, abs_tol=1e-6)
    ):
        return False
    norm_fact_unit = normalize_unit_token(fact_unit)
    return not text_unit or text_unit == norm_fact_unit or norm_fact_unit == "none"


def validate_llm_response(
    response: LLMStructuredResponse,
    *,
    built: BuiltDeterministicExplanation,
) -> ClaimValidationResult:
    """Validate structured LLM segments strictly against registered facts and safety policies."""
    failures: list[ClaimValidationFailure] = []
    accepted: list[LLMSegment] = []
    registry = built.registry
    explanation = built.explanation

    if response.explanation_id != explanation.explanation_id:
        failures.append(
            ClaimValidationFailure(
                segment_id="RESPONSE",
                rule_code="EXPLANATION_ID_MISMATCH",
                detail=(
                    f"LLM returned explanation_id={response.explanation_id!r}, expected "
                    f"{explanation.explanation_id!r}."
                ),
            )
        )
        return ClaimValidationResult(is_valid=False, accepted_segments=(), failures=tuple(failures))

    if not response.segments or len(response.segments) > MAX_LLM_SEGMENTS:
        failures.append(
            ClaimValidationFailure(
                segment_id="RESPONSE",
                rule_code="INVALID_SEGMENT_COUNT",
                detail=f"Segment count {len(response.segments)} must be in 1..{MAX_LLM_SEGMENTS}.",
            )
        )
        return ClaimValidationResult(is_valid=False, accepted_segments=(), failures=tuple(failures))

    total_chars = sum(len(seg.text) for seg in response.segments)
    if total_chars > MAX_LLM_TOTAL_CHARS:
        failures.append(
            ClaimValidationFailure(
                segment_id="RESPONSE",
                rule_code="TOTAL_LENGTH_EXCEEDED",
                detail=f"Total output length {total_chars} exceeds cap {MAX_LLM_TOTAL_CHARS}.",
            )
        )
        return ClaimValidationResult(is_valid=False, accepted_segments=(), failures=tuple(failures))

    approved_facilities = registry.approved_facilities()
    approved_medicines = registry.approved_medicines()
    string_fact_values = {
        str(f.typed_value) for f in registry.facts if isinstance(f.typed_value, str)
    }

    for seg in response.segments:
        seg_failures: list[ClaimValidationFailure] = []
        text_lower = seg.text.lower()

        if len(seg.text) > MAX_LLM_SEGMENT_CHARS:
            seg_failures.append(
                ClaimValidationFailure(
                    segment_id=seg.segment_id,
                    rule_code="SEGMENT_LENGTH_EXCEEDED",
                    detail=f"Segment exceeds {MAX_LLM_SEGMENT_CHARS} characters.",
                )
            )

        if _UNSAFE_HTML_RE.search(seg.text) or _PROMPT_INJECTION_RE.search(seg.text):
            seg_failures.append(
                ClaimValidationFailure(
                    segment_id=seg.segment_id,
                    rule_code="UNSAFE_CONTENT",
                    detail="Segment contains prohibited markup or prompt-injection text.",
                )
            )

        for phrase in FORBIDDEN_CERTAINTY_PHRASES + FORBIDDEN_OPERATIONAL_OR_CLINICAL_PHRASES:
            if phrase in text_lower:
                seg_failures.append(
                    ClaimValidationFailure(
                        segment_id=seg.segment_id,
                        rule_code="POLICY_VIOLATION",
                        detail=f"Segment contains prohibited phrase {phrase!r}.",
                    )
                )

        if not seg.fact_refs:
            seg_failures.append(
                ClaimValidationFailure(
                    segment_id=seg.segment_id,
                    rule_code="MISSING_FACT_REFS",
                    detail="Every factual segment must cite at least one verified fact_id.",
                )
            )

        referenced_facts = []
        for fid in seg.fact_refs:
            fact = registry.get(fid)
            if fact is None:
                seg_failures.append(
                    ClaimValidationFailure(
                        segment_id=seg.segment_id,
                        rule_code="UNKNOWN_FACT_REF",
                        detail=f"Unknown fact reference {fid!r}.",
                    )
                )
            else:
                referenced_facts.append(fact)

        mentioned_facs = set(_FACILITY_TOKEN_RE.findall(seg.text))
        mentioned_meds = set(_MEDICINE_TOKEN_RE.findall(seg.text))
        for m_fac in mentioned_facs:
            if m_fac not in approved_facilities:
                seg_failures.append(
                    ClaimValidationFailure(
                        segment_id=seg.segment_id,
                        rule_code="UNSUPPORTED_FACILITY",
                        detail=f"Facility ID {m_fac!r} is absent from approved evidence.",
                    )
                )
        for m_med in mentioned_meds:
            if m_med not in approved_medicines:
                seg_failures.append(
                    ClaimValidationFailure(
                        segment_id=seg.segment_id,
                        rule_code="UNSUPPORTED_MEDICINE",
                        detail=f"Medicine ID {m_med!r} is absent from approved evidence.",
                    )
                )

        numeric_mentions = extract_numeric_unit_mentions(seg.text)
        for num_val, unit_tok in numeric_mentions:
            matching_facts = [
                fact
                for fact in referenced_facts
                if _fact_matches_numeric(fact.typed_value, num_val, fact.unit, unit_tok)
            ]
            if not matching_facts:
                seg_failures.append(
                    ClaimValidationFailure(
                        segment_id=seg.segment_id,
                        rule_code="UNSUPPORTED_NUMERIC_CLAIM",
                        detail=(
                            f"Number {num_val} (unit={unit_tok or 'unspecified'}) is not supported "
                            "by cited fact_refs."
                        ),
                    )
                )
            elif len(mentioned_facs) == 1:
                only_fac = next(iter(mentioned_facs))
                if all(f.facility_id != only_fac for f in matching_facts):
                    seg_failures.append(
                        ClaimValidationFailure(
                            segment_id=seg.segment_id,
                            rule_code="WRONG_FACILITY_ASSOCIATION",
                            detail=(
                                f"Number {num_val} belongs to another facility rather than "
                                f"{only_fac!r}."
                            ),
                        )
                    )

        ref_dates = {f.as_of_date for f in referenced_facts} | {
            f.typed_value for f in referenced_facts if hasattr(f.typed_value, "year")
        }
        for dt in extract_iso_dates(seg.text):
            if dt not in ref_dates:
                seg_failures.append(
                    ClaimValidationFailure(
                        segment_id=seg.segment_id,
                        rule_code="UNSUPPORTED_DATE",
                        detail=f"Date {dt.isoformat()} is not supported by cited fact_refs.",
                    )
                )

        for action in ProcurementAction:
            if action.value in seg.text and action.value not in string_fact_values:
                seg_failures.append(
                    ClaimValidationFailure(
                        segment_id=seg.segment_id,
                        rule_code="ALTERED_RECOMMENDATION",
                        detail=f"Action {action.value!r} conflicts with authoritative evidence.",
                    )
                )

        for tier in RiskTier:
            if re.search(rf"\b{tier.value}\b", seg.text) and tier.value not in string_fact_values:
                seg_failures.append(
                    ClaimValidationFailure(
                        segment_id=seg.segment_id,
                        rule_code="ALTERED_RISK_TIER",
                        detail=(
                            f"Risk tier {tier.value!r} is unsupported by authoritative evidence."
                        ),
                    )
                )

        if (
            "PROPOSED" in string_fact_values
            and ("approved transfer" in text_lower or "confirmed transfer" in text_lower)
            and "not approved" not in text_lower
            and "if approved" not in text_lower
        ):
            seg_failures.append(
                ClaimValidationFailure(
                    segment_id=seg.segment_id,
                    rule_code="PROPOSED_ESCALATED_TO_CONFIRMED",
                    detail=(
                        "Unapproved PROPOSED transfer cannot be described as confirmed/approved."
                    ),
                )
            )

        has_conditional_context = "PROPOSED" in string_fact_values or any(
            f.metric_name in ("conditional_order_quantity", "pending_proposed_transfer_inbound")
            for f in registry.facts
        )
        if (
            has_conditional_context
            and "confirmed procurement" in text_lower
            and "conditional procurement" not in text_lower
        ):
            seg_failures.append(
                ClaimValidationFailure(
                    segment_id=seg.segment_id,
                    rule_code="CONDITIONAL_ESCALATED_TO_CONFIRMED",
                    detail="Conditional procurement cannot be described as confirmed procurement.",
                )
            )

        needs_qualifier = seg.claim_type == ClaimType.FORECAST_INTERPRETATION or any(
            f.epistemic_category in (EpistemicCategory.PROJECTED, EpistemicCategory.PROPOSED)
            or f.confidence_status in (ConfidenceStatus.LOW, ConfidenceStatus.INSUFFICIENT_DATA)
            for f in referenced_facts
        )
        if needs_qualifier and not any(q in text_lower for q in UNCERTAINTY_QUALIFIERS):
            seg_failures.append(
                ClaimValidationFailure(
                    segment_id=seg.segment_id,
                    rule_code="MISSING_UNCERTAINTY_QUALIFIER",
                    detail="Projected/proposed claim must preserve explicit uncertainty language.",
                )
            )

        if "no stockout" in text_lower and "CRITICAL" in string_fact_values:
            seg_failures.append(
                ClaimValidationFailure(
                    segment_id=seg.segment_id,
                    rule_code="NEGATION_REVERSAL",
                    detail="Claim negates critical stockout state established in evidence.",
                )
            )

        if seg_failures:
            failures.extend(seg_failures)
        else:
            accepted.append(seg)

    return ClaimValidationResult(
        is_valid=(len(failures) == 0),
        accepted_segments=tuple(accepted),
        failures=tuple(failures),
    )
