import datetime

import pytest
from app.engine.decision_intelligence import (
    EpistemicCategory,
    ExplanationContext,
    ExplanationDepth,
    ExplanationValidationError,
    FactRegistry,
    LLMSegment,
    LLMStructuredResponse,
    NetworkExplanationInput,
    SourceModule,
    StockoutExplanationInput,
    ValueType,
    apply_explanation_depth,
    build_deterministic_fact_id,
    build_provenance,
    build_stockout_deterministic,
    canonical_value_key,
    classify_value_type,
    extract_iso_dates,
    extract_numeric_unit_mentions,
    format_allowed_representations,
    normalize_unit_token,
)
from app.engine.forecasting.domain import ConfidenceStatus
from pydantic import ValidationError

from tests.engine.decision_intelligence.helpers import AS_OF, make_forecast


def test_normalisation_and_provenance_preserve_types_and_units() -> None:
    assert classify_value_type(None) == ValueType.MISSING
    assert classify_value_type(True) == ValueType.BOOLEAN
    assert classify_value_type(10) == ValueType.INTEGER
    assert classify_value_type(3.5) == ValueType.FLOAT
    assert classify_value_type(AS_OF) == ValueType.DATE
    assert classify_value_type("HIGH") == ValueType.STRING

    assert format_allowed_representations(None, "units")[0] == "unknown"
    assert format_allowed_representations(True, "none") == ("true", "yes")
    assert format_allowed_representations(False, "none") == ("false", "no")
    assert format_allowed_representations(AS_OF, "none") == ("2026-04-01",)
    assert "1,000 units" in format_allowed_representations(1000, "units")
    assert "3.50 units/day" in format_allowed_representations(3.5, "units/day")
    assert "3.5" in format_allowed_representations(3.5, "none")
    assert format_allowed_representations("HIGH", "none") == ("HIGH",)

    assert canonical_value_key(None) == "NONE"
    assert canonical_value_key(True) == "BOOL:True"
    assert canonical_value_key(AS_OF) == "DATE:2026-04-01"
    assert canonical_value_key(5) == "INT:5"
    assert canonical_value_key(2.5) == "FLOAT:2.500000"
    assert canonical_value_key("ABC") == "STR:ABC"

    assert normalize_unit_token(None) == ""
    assert normalize_unit_token("tablets") == "units"
    assert normalize_unit_token("unit/day") == "units/day"
    assert normalize_unit_token("day") == "days"
    assert normalize_unit_token("%") == "%"

    mentions = extract_numeric_unit_mentions("On 2026-04-01 held 30 tablets over 4 days (1.5)")
    assert mentions == ((30.0, "units"), (4.0, "days"), (1.5, ""))
    assert extract_iso_dates("Window 2026-04-01 to 2026-04-05") == (
        datetime.date(2026, 4, 1),
        datetime.date(2026, 4, 5),
    )


def test_fact_registry_determinism_and_duplicate_conflict_detection() -> None:
    prov = build_provenance(
        source_module=SourceModule.MODULE_01_FORECASTING,
        source_entity_type="ForecastResponse",
        source_record_id="STK-1",
        facility_id="FAC-1",
        medicine_id="MED-1",
        metric_name="usable_stock",
        source_path="ForecastResponse.usable_stock",
        formula_or_rule="sum",
        epistemic_category=EpistemicCategory.OBSERVED,
        as_of_date=AS_OF,
        confidence_status=ConfidenceStatus.HIGH,
    )
    id1 = build_deterministic_fact_id(
        source_module=prov.source_module.value,
        source_entity_type=prov.source_entity_type,
        source_record_id=prov.source_record_id,
        facility_id=prov.facility_id,
        medicine_id=prov.medicine_id,
        batch_id=None,
        metric_name=prov.metric_name,
        value=30,
    )
    id2 = build_deterministic_fact_id(
        source_module=prov.source_module.value,
        source_entity_type=prov.source_entity_type,
        source_record_id=prov.source_record_id,
        facility_id=prov.facility_id,
        medicine_id=prov.medicine_id,
        batch_id=None,
        metric_name=prov.metric_name,
        value=30,
    )
    assert id1 == id2
    assert id1.startswith("FACT-")

    reg = FactRegistry()
    f1 = reg.register(display_label="Usable", typed_value=30, unit="units", provenance=prov)
    f_dup_same = reg.register(display_label="Usable", typed_value=30, unit="units", provenance=prov)
    assert f1 == f_dup_same
    assert reg.get(f1.fact_id) == f1
    assert reg.get("FACT-UNKNOWN") is None
    assert reg.approved_dates() == frozenset({AS_OF})
    assert reg.approved_facilities() == frozenset({"FAC-1"})
    assert reg.approved_medicines() == frozenset({"MED-1"})
    assert reg.has_numeric_match(30.0, "units") is True
    assert reg.has_numeric_match(30.0, "days") is False
    assert reg.has_numeric_match(999.0, "units") is False

    prov_bool = build_provenance(
        source_module=SourceModule.MODULE_01_FORECASTING,
        source_entity_type="ForecastResponse",
        source_record_id="STK-1",
        facility_id="FAC-1",
        medicine_id="MED-1",
        metric_name="flag",
        source_path="ForecastResponse.flag",
        formula_or_rule="bool",
        epistemic_category=EpistemicCategory.CALCULATED,
        as_of_date=AS_OF,
        confidence_status=ConfidenceStatus.HIGH,
    )
    reg.register(display_label="Flag", typed_value=True, unit="none", provenance=prov_bool)
    assert reg.has_numeric_match(1.0, "none") is False

    prov_date = build_provenance(
        source_module=SourceModule.MODULE_01_FORECASTING,
        source_entity_type="ForecastResponse",
        source_record_id="STK-1",
        facility_id="FAC-1",
        medicine_id="MED-1",
        metric_name="expiry_date",
        source_path="ForecastResponse.expiry_date",
        formula_or_rule="date",
        epistemic_category=EpistemicCategory.OBSERVED,
        as_of_date=AS_OF,
        confidence_status=ConfidenceStatus.HIGH,
    )
    reg.register(
        display_label="Target Date",
        typed_value=AS_OF + datetime.timedelta(days=5),
        unit="none",
        provenance=prov_date,
    )
    assert (AS_OF + datetime.timedelta(days=5)) in reg.approved_dates()

    with pytest.raises(ExplanationValidationError):
        reg.register(display_label="Usable", typed_value=45, unit="units", provenance=prov)


def test_input_schemas_and_contextual_depth_views() -> None:
    with pytest.raises(ValidationError):
        LLMSegment(segment_id="", text="ok", fact_refs=("F1",), claim_type="STATUS_STATEMENT")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        LLMStructuredResponse(explanation_id="", segments=())
    with pytest.raises(ValidationError):
        NetworkExplanationInput(snapshot_date="not-a-date")  # type: ignore[arg-type]

    fc = make_forecast()
    std = build_stockout_deterministic(
        StockoutExplanationInput(
            forecast=fc, context=ExplanationContext(depth=ExplanationDepth.STANDARD)
        )
    ).explanation
    det = build_stockout_deterministic(
        StockoutExplanationInput(
            forecast=fc, context=ExplanationContext(depth=ExplanationDepth.DETAILED)
        )
    ).explanation
    tech = build_stockout_deterministic(
        StockoutExplanationInput(
            forecast=fc, context=ExplanationContext(depth=ExplanationDepth.TECHNICAL)
        )
    ).explanation

    assert std.calculations == ()
    assert len(det.calculations) >= 1
    assert len(tech.calculations) == len(det.calculations)
    assert std.evidence_facts == det.evidence_facts == tech.evidence_facts
    assert (
        apply_explanation_depth(tech, depth=ExplanationDepth.TECHNICAL).depth
        == ExplanationDepth.TECHNICAL
    )
