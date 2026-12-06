import json

from app.engine.decision_intelligence import (
    ClaimType,
    EpistemicCategory,
    ExplanationContext,
    ExplanationDepth,
    ExplanationStatus,
    GenerationMethod,
    LLMSegment,
    LLMStructuredResponse,
    LLMTimeoutError,
    ProcurementExplanationInput,
    RedistributionExplanationInput,
    StockoutExplanationInput,
    build_stockout_deterministic,
    explain_procurement_suggestion,
    explain_stockout,
    explain_transfer_proposal,
    extract_numeric_unit_mentions,
    extract_stockout_evidence,
    validate_llm_response,
)
from app.engine.forecasting.domain import ConfidenceStatus, RiskTier
from hypothesis import given
from hypothesis import strategies as st

from tests.engine.decision_intelligence.helpers import (
    StaticMockLLMProvider,
    make_forecast,
    make_procurement_suggestion,
    make_transfer_proposal,
)


@st.composite
def stockout_cases(draw: st.DrawFn) -> tuple[int, float, ConfidenceStatus, RiskTier]:
    stock = draw(st.integers(min_value=0, max_value=500))
    demand = draw(st.floats(min_value=1.0, max_value=50.0, allow_nan=False, allow_infinity=False))
    conf = draw(
        st.sampled_from((ConfidenceStatus.HIGH, ConfidenceStatus.MEDIUM, ConfidenceStatus.LOW))
    )
    cover = stock / demand
    tier = (
        RiskTier.CRITICAL
        if cover <= 3.0
        else RiskTier.HIGH
        if cover <= 7.0
        else RiskTier.MEDIUM
        if cover <= 14.0
        else RiskTier.LOW
    )
    return stock, demand, conf, tier


# Property 1: Identical evidence generates identical deterministic fact registries
@given(case=stockout_cases())
def test_prop_01_identical_evidence_identical_fact_registry(
    case: tuple[int, float, ConfidenceStatus, RiskTier],
) -> None:
    stock, demand, conf, tier = case
    inp = StockoutExplanationInput(
        forecast=make_forecast(
            usable_stock=stock, daily_demand=demand, confidence=conf, risk_tier=tier
        )
    )
    e1 = extract_stockout_evidence(inp)
    e2 = extract_stockout_evidence(inp)
    assert e1.bundle == e2.bundle
    assert e1.registry.facts == e2.registry.facts


# Property 2: Identical inputs generate identical deterministic explanations
@given(case=stockout_cases())
def test_prop_02_determinism_explanations(
    case: tuple[int, float, ConfidenceStatus, RiskTier],
) -> None:
    stock, demand, conf, tier = case
    inp = StockoutExplanationInput(
        forecast=make_forecast(
            usable_stock=stock, daily_demand=demand, confidence=conf, risk_tier=tier
        ),
        context=ExplanationContext(depth=ExplanationDepth.TECHNICAL),
    )
    assert explain_stockout(inp) == explain_stockout(inp)


# Property 3: Every referenced fact ID in calculations/thresholds exists in evidence_facts
@given(case=stockout_cases())
def test_prop_03_all_fact_refs_exist(
    case: tuple[int, float, ConfidenceStatus, RiskTier],
) -> None:
    stock, demand, conf, tier = case
    exp = explain_stockout(
        StockoutExplanationInput(
            forecast=make_forecast(
                usable_stock=stock, daily_demand=demand, confidence=conf, risk_tier=tier
            ),
            context=ExplanationContext(depth=ExplanationDepth.TECHNICAL),
        )
    )
    known = {f.fact_id for f in exp.evidence_facts}
    for calc in exp.calculations:
        assert set(calc.fact_refs).issubset(known)
    for thr in exp.thresholds:
        assert set(thr.fact_refs).issubset(known)


# Property 4: Every evidence fact retains complete valid provenance
@given(case=stockout_cases())
def test_prop_04_every_fact_has_valid_provenance(
    case: tuple[int, float, ConfidenceStatus, RiskTier],
) -> None:
    stock, demand, conf, tier = case
    exp = explain_stockout(
        StockoutExplanationInput(
            forecast=make_forecast(
                usable_stock=stock, daily_demand=demand, confidence=conf, risk_tier=tier
            )
        )
    )
    for fact in exp.evidence_facts:
        assert fact.provenance.source_module == fact.source_module
        assert fact.provenance.facility_id == fact.facility_id
        assert fact.provenance.medicine_id == fact.medicine_id
        assert fact.provenance.as_of_date == fact.as_of_date
        assert fact.provenance.epistemic_category == fact.epistemic_category


# Property 5: Plain language never introduces unsupported numeric values beyond registered facts
@given(case=stockout_cases())
def test_prop_05_no_unsupported_numeric_values(
    case: tuple[int, float, ConfidenceStatus, RiskTier],
) -> None:
    stock, demand, conf, tier = case
    inp = StockoutExplanationInput(
        forecast=make_forecast(
            usable_stock=stock, daily_demand=demand, confidence=conf, risk_tier=tier
        )
    )
    built = build_stockout_deterministic(inp)
    for val, unit in extract_numeric_unit_mentions(built.explanation.plain_language_explanation):
        assert built.registry.has_numeric_match(val, unit)


# Property 6: Plain language never introduces unsupported facility or medicine IDs
@given(case=stockout_cases())
def test_prop_06_no_unsupported_entities(
    case: tuple[int, float, ConfidenceStatus, RiskTier],
) -> None:
    stock, demand, conf, tier = case
    inp = StockoutExplanationInput(
        forecast=make_forecast(
            usable_stock=stock, daily_demand=demand, confidence=conf, risk_tier=tier
        )
    )
    built = build_stockout_deterministic(inp)
    assert "FAC-1" in built.registry.approved_facilities()
    assert "FAC-OTHER" not in built.explanation.plain_language_explanation


# Property 7: Proposed transfer actions cannot become confirmed actions
@given(qty=st.integers(min_value=1, max_value=90))
def test_prop_07_proposed_transfers_remain_proposed(qty: int) -> None:
    prop = make_transfer_proposal(quantity=qty)
    exp = explain_transfer_proposal(RedistributionExplanationInput(proposal=prop))
    status_facts = [f for f in exp.evidence_facts if f.metric_name == "proposal_status"]
    assert status_facts[0].typed_value == "PROPOSED"
    assert status_facts[0].epistemic_category == EpistemicCategory.PROPOSED
    assert "PROPOSED" in exp.plain_language_explanation


# Property 8: Conditional procurement remains conditional and distinct from committed
@given(stock=st.integers(min_value=0, max_value=80))
def test_prop_08_conditional_procurement_remains_conditional(stock: int) -> None:
    sug, fc, props = make_procurement_suggestion(usable_stock=stock, with_proposal=True)
    exp = explain_procurement_suggestion(
        ProcurementExplanationInput(suggestion=sug, forecast=fc, transfer_proposals=props)
    )
    facts_by_m = {f.metric_name: f for f in exp.evidence_facts}
    assert (
        facts_by_m["conditional_order_quantity"].epistemic_category == EpistemicCategory.PROJECTED
    )
    assert "Conditional" in exp.plain_language_explanation


# Property 9: Forecast uncertainty is never increased to certainty
@given(case=stockout_cases())
def test_prop_09_forecast_uncertainty_never_upgraded(
    case: tuple[int, float, ConfidenceStatus, RiskTier],
) -> None:
    stock, demand, conf, tier = case
    exp = explain_stockout(
        StockoutExplanationInput(
            forecast=make_forecast(
                usable_stock=stock, daily_demand=demand, confidence=conf, risk_tier=tier
            )
        )
    )
    assert exp.confidence_status == conf
    assert "will definitely" not in exp.plain_language_explanation.lower()


# Property 10: Missing source data remains explicitly missing (INSUFFICIENT_EVIDENCE)
@given(obs=st.integers(min_value=0, max_value=10))
def test_prop_10_missing_data_remains_missing(obs: int) -> None:
    fc = make_forecast(
        daily_demand=None,
        confidence=ConfidenceStatus.INSUFFICIENT_DATA,
        risk_tier=RiskTier.UNKNOWN,
        observation_count=obs,
    )
    exp = explain_stockout(StockoutExplanationInput(forecast=fc))
    assert exp.explanation_status == ExplanationStatus.INSUFFICIENT_EVIDENCE
    facts_by_m = {f.metric_name: f for f in exp.evidence_facts}
    assert facts_by_m["forecast_daily_demand"].typed_value is None


# Property 11: Source-module confidence is conservatively preserved
@given(
    donor_conf=st.sampled_from(
        (ConfidenceStatus.HIGH, ConfidenceStatus.MEDIUM, ConfidenceStatus.LOW)
    ),
    prop_conf=st.sampled_from(
        (ConfidenceStatus.HIGH, ConfidenceStatus.MEDIUM, ConfidenceStatus.LOW)
    ),
)
def test_prop_11_source_confidence_preserved(
    donor_conf: ConfidenceStatus, prop_conf: ConfidenceStatus
) -> None:
    rank = {
        ConfidenceStatus.INSUFFICIENT_DATA: 0,
        ConfidenceStatus.LOW: 1,
        ConfidenceStatus.MEDIUM: 2,
        ConfidenceStatus.HIGH: 3,
    }
    prop = make_transfer_proposal(confidence=prop_conf)
    donor_fc = make_forecast(
        facility_id="FAC-DONOR", usable_stock=200, confidence=donor_conf, risk_tier=RiskTier.LOW
    )
    exp = explain_transfer_proposal(
        RedistributionExplanationInput(proposal=prop, donor_forecast=donor_fc)
    )
    expected = min((donor_conf, prop_conf), key=lambda c: rank[c])
    assert exp.confidence_status == expected


# Property 12: Changing forecast facility_id invalidates consistency -> DATA_CONFLICT
@given(other_fac=st.text(alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-", min_size=5, max_size=12))
def test_prop_12_mismatched_facility_flags_conflict(other_fac: str) -> None:
    if other_fac == "FAC-RECV":
        return
    sug, fc, _ = make_procurement_suggestion(facility_id="FAC-RECV")
    res = explain_procurement_suggestion(
        ProcurementExplanationInput(
            suggestion=sug, forecast=fc.model_copy(update={"facility_id": other_fac})
        )
    )
    assert res.explanation_status == ExplanationStatus.DATA_CONFLICT


# Property 13: Changing forecast medicine_id invalidates consistency -> DATA_CONFLICT
@given(other_med=st.text(alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-", min_size=5, max_size=12))
def test_prop_13_mismatched_medicine_flags_conflict(other_med: str) -> None:
    if other_med == "MED-1":
        return
    sug, fc, _ = make_procurement_suggestion(medicine_id="MED-1")
    res = explain_procurement_suggestion(
        ProcurementExplanationInput(
            suggestion=sug, forecast=fc.model_copy(update={"medicine_id": other_med})
        )
    )
    assert res.explanation_status == ExplanationStatus.DATA_CONFLICT


# Property 14: LLM failure never removes a valid deterministic explanation
@given(case=stockout_cases())
def test_prop_14_llm_failure_preserves_deterministic_output(
    case: tuple[int, float, ConfidenceStatus, RiskTier],
) -> None:
    stock, demand, conf, tier = case
    inp = StockoutExplanationInput(
        forecast=make_forecast(
            usable_stock=stock, daily_demand=demand, confidence=conf, risk_tier=tier
        ),
        context=ExplanationContext(llm_enabled=True),
    )
    det = explain_stockout(
        StockoutExplanationInput(
            forecast=inp.forecast, context=ExplanationContext(llm_enabled=False)
        )
    )
    fb = explain_stockout(inp, llm_provider=StaticMockLLMProvider(LLMTimeoutError("down")))
    assert fb.generation_method == GenerationMethod.DETERMINISTIC_FALLBACK
    assert fb.plain_language_explanation == det.plain_language_explanation
    assert fb.evidence_facts == det.evidence_facts


# Property 15: LLM-disabled always uses deterministic engine without calling provider
@given(case=stockout_cases())
def test_prop_15_llm_disabled_ignores_provider(
    case: tuple[int, float, ConfidenceStatus, RiskTier],
) -> None:
    stock, demand, conf, tier = case
    provider = StaticMockLLMProvider("{}")
    res = explain_stockout(
        StockoutExplanationInput(
            forecast=make_forecast(
                usable_stock=stock, daily_demand=demand, confidence=conf, risk_tier=tier
            ),
            context=ExplanationContext(llm_enabled=False),
        ),
        llm_provider=provider,
    )
    assert provider.last_payload is None
    assert res.generation_method == GenerationMethod.DETERMINISTIC


# Property 16: Hallucinated numeric claims in LLM segments are always rejected
@given(bogus_num=st.integers(min_value=10000, max_value=99999))
def test_prop_16_hallucinated_numeric_claims_rejected(bogus_num: int) -> None:
    fc = make_forecast(usable_stock=30, daily_demand=10.0)
    built = build_stockout_deterministic(StockoutExplanationInput(forecast=fc))
    fid = built.bundle.facts[0].fact_id
    resp = LLMStructuredResponse(
        explanation_id=built.explanation.explanation_id,
        segments=(
            LLMSegment(
                segment_id="S1",
                text=f"Estimated supply may cover {bogus_num} tablets at FAC-1.",
                fact_refs=(fid,),
                claim_type=ClaimType.FORECAST_INTERPRETATION,
            ),
        ),
    )
    val = validate_llm_response(resp, built=built)
    assert val.is_valid is False
    assert any(f.rule_code == "UNSUPPORTED_NUMERIC_CLAIM" for f in val.failures)


# Property 17: Invalid quantity-unit associations are rejected
@given(stock=st.integers(min_value=15, max_value=400))
def test_prop_17_invalid_quantity_unit_rejected(stock: int) -> None:
    fc = make_forecast(usable_stock=stock, daily_demand=10.0)
    built = build_stockout_deterministic(StockoutExplanationInput(forecast=fc))
    usable_fact = next(f for f in built.bundle.facts if f.metric_name == "usable_stock")
    resp = LLMStructuredResponse(
        explanation_id=built.explanation.explanation_id,
        segments=(
            LLMSegment(
                segment_id="S1",
                text=f"FAC-1 has an estimated {stock} days remaining.",
                fact_refs=(usable_fact.fact_id,),
                claim_type=ClaimType.FORECAST_INTERPRETATION,
            ),
        ),
    )
    val = validate_llm_response(resp, built=built)
    assert val.is_valid is False


# Property 18: Unknown fact references in LLM output are rejected
@given(suffix=st.text(alphabet="0123456789ABCDEF", min_size=6, max_size=12))
def test_prop_18_unknown_fact_ref_rejected(suffix: str) -> None:
    fc = make_forecast()
    built = build_stockout_deterministic(StockoutExplanationInput(forecast=fc))
    fake_id = f"FACT-UNKNOWN-{suffix}"
    resp = LLMStructuredResponse(
        explanation_id=built.explanation.explanation_id,
        segments=(
            LLMSegment(
                segment_id="S1",
                text="FAC-1 may face supply depletion.",
                fact_refs=(fake_id,),
                claim_type=ClaimType.FORECAST_INTERPRETATION,
            ),
        ),
    )
    val = validate_llm_response(resp, built=built)
    assert val.is_valid is False
    assert any(f.rule_code == "UNKNOWN_FACT_REF" for f in val.failures)


# Property 19: Module 05 never mutates original module outputs
@given(stock=st.integers(min_value=0, max_value=200))
def test_prop_19_original_outputs_unmodified(stock: int) -> None:
    sug, fc, props = make_procurement_suggestion(usable_stock=stock)
    sug_before = sug.model_copy(deep=True)
    fc_before = fc.model_copy(deep=True)
    _ = explain_procurement_suggestion(
        ProcurementExplanationInput(suggestion=sug, forecast=fc, transfer_proposals=props)
    )
    assert sug == sug_before
    assert fc == fc_before


# Property 20: Optional LLM rephrasing never alters numeric facts, calculations, or decisions
@given(stock=st.integers(min_value=10, max_value=200))
def test_prop_20_llm_rephrasing_preserves_authoritative_facts(stock: int) -> None:
    fc = make_forecast(usable_stock=stock, daily_demand=10.0)
    built = build_stockout_deterministic(StockoutExplanationInput(forecast=fc))
    usable_fact = next(f for f in built.bundle.facts if f.metric_name == "usable_stock")
    valid_json = json.dumps(
        {
            "explanation_id": built.explanation.explanation_id,
            "segments": [
                {
                    "segment_id": "S1",
                    "text": f"FAC-1 may hold an estimated {stock} tablets of MED-1.",
                    "fact_refs": [usable_fact.fact_id],
                    "claim_type": ClaimType.FORECAST_INTERPRETATION.value,
                }
            ],
        }
    )
    llm_exp = explain_stockout(
        StockoutExplanationInput(forecast=fc, context=ExplanationContext(llm_enabled=True)),
        llm_provider=StaticMockLLMProvider(valid_json),
    )
    assert llm_exp.generation_method == GenerationMethod.LLM_REPHRASED
    assert llm_exp.evidence_facts == built.explanation.evidence_facts
    assert llm_exp.calculations == built.explanation.calculations
    assert llm_exp.thresholds == built.explanation.thresholds
    assert llm_exp.confidence_status == built.explanation.confidence_status
