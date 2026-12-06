import datetime
import math

import pytest
from app.engine.reporting.constants import ComparisonPolarity, DeltaAssessment
from app.engine.reporting.validation import (
    ReportingSecurityError,
    ReportingValidationError,
    compute_canonical_sha256,
    compute_delta_values,
    ensure_unique_ids,
    resolve_medicine_hhi,
    safe_divide,
    validate_date_span,
    validate_date_value,
    validate_finite_float,
    validate_non_negative_int,
    validate_optional_text_id,
    validate_positive_int,
    validate_text_id,
    verify_no_sensitive_keys,
)


class _DummyShare:
    def __init__(self, supply_share: float) -> None:
        self.supply_share = supply_share


def test_scalar_date_id_and_math_validators() -> None:
    assert validate_text_id("  FAC-1 ", "fac") == "FAC-1"
    assert validate_optional_text_id(None, "opt") is None
    assert validate_optional_text_id(" A ", "opt") == "A"
    with pytest.raises(ReportingValidationError):
        validate_text_id("   ", "fac")
    with pytest.raises(ReportingValidationError):
        validate_text_id("A" * 300, "fac")
    with pytest.raises(ReportingValidationError):
        validate_text_id(123, "fac")

    d = datetime.date(2026, 4, 1)
    assert validate_date_value(d, "d") == d
    assert validate_date_value("2026-04-01", "d") == d
    with pytest.raises(ReportingValidationError):
        validate_date_value(datetime.datetime(2026, 4, 1, 12, 0), "d")
    with pytest.raises(ReportingValidationError):
        validate_date_value("not-a-date", "d")
    with pytest.raises(ReportingValidationError):
        validate_date_value(123, "d")

    validate_date_span(d, d)
    with pytest.raises(ReportingValidationError):
        validate_date_span(d, d - datetime.timedelta(days=1))

    assert validate_positive_int(5, "p", max_value=10) == 5
    with pytest.raises(ReportingValidationError):
        validate_positive_int(True, "p")
    with pytest.raises(ReportingValidationError):
        validate_positive_int(0, "p")
    with pytest.raises(ReportingValidationError):
        validate_positive_int(11, "p", max_value=10)

    assert validate_non_negative_int(0, "nn", max_value=5) == 0
    with pytest.raises(ReportingValidationError):
        validate_non_negative_int(-1, "nn")
    with pytest.raises(ReportingValidationError):
        validate_non_negative_int(True, "nn")
    with pytest.raises(ReportingValidationError):
        validate_non_negative_int(6, "nn", max_value=5)

    assert validate_finite_float(3.5, "f", min_value=0.0, max_value=10.0) == 3.5
    with pytest.raises(ReportingValidationError):
        validate_finite_float(False, "f")
    with pytest.raises(ReportingValidationError):
        validate_finite_float(math.nan, "f")
    with pytest.raises(ReportingValidationError):
        validate_finite_float(-1.0, "f", min_value=0.0)
    with pytest.raises(ReportingValidationError):
        validate_finite_float(20.0, "f", max_value=10.0)

    ensure_unique_ids(["A", "B"], "id")
    with pytest.raises(ReportingValidationError):
        ensure_unique_ids(["A", "A"], "id")


def test_secret_rejection_safe_divide_deltas_and_hhi() -> None:
    verify_no_sensitive_keys({"nested": [{"safe": "ok"}]})
    with pytest.raises(ReportingSecurityError):
        verify_no_sensitive_keys({"password_hash": "$argon2id$xyz"})
    with pytest.raises(ReportingSecurityError):
        verify_no_sensitive_keys({"note": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.signature123"})
    with pytest.raises(ReportingSecurityError):
        verify_no_sensitive_keys(["Bearer topsecret"])

    assert safe_divide(10.0, 2.0) == 5.0
    assert safe_divide(10.0, 0.0) is None
    assert safe_divide(math.nan, 2.0) is None

    assert compute_delta_values(None, 5.0, ComparisonPolarity.LOWER_IS_BETTER) == (
        None,
        None,
        DeltaAssessment.UNDEFINED,
    )
    assert compute_delta_values(math.inf, 5.0, ComparisonPolarity.LOWER_IS_BETTER) == (
        None,
        None,
        DeltaAssessment.UNDEFINED,
    )
    assert compute_delta_values(5.0, 5.0, ComparisonPolarity.LOWER_IS_BETTER) == (
        0.0,
        0.0,
        DeltaAssessment.UNCHANGED,
    )
    assert compute_delta_values(3.0, 0.0, ComparisonPolarity.LOWER_IS_BETTER) == (
        3.0,
        None,
        DeltaAssessment.REGRESSED,
    )
    assert compute_delta_values(10.0, 5.0, ComparisonPolarity.HIGHER_IS_BETTER) == (
        5.0,
        100.0,
        DeltaAssessment.IMPROVED,
    )
    assert compute_delta_values(8.0, 4.0, ComparisonPolarity.CONTEXTUAL) == (
        4.0,
        100.0,
        DeltaAssessment.CONTEXTUAL_CHANGE,
    )

    assert resolve_medicine_hhi([], {"MED-1": 0.65}, "MED-1") == 0.65
    assert resolve_medicine_hhi([], {}, "MED-1") is None
    assert resolve_medicine_hhi([_DummyShare(0.4)], {}, "MED-1") is None
    assert resolve_medicine_hhi([_DummyShare(0.6), _DummyShare(0.4)], {}, "MED-1") == 0.52

    h1 = compute_canonical_sha256("ID", {"b": 2, "a": {datetime.date(2026, 4, 1)}})
    h2 = compute_canonical_sha256("ID", {"a": {datetime.date(2026, 4, 1)}, "b": 2})
    assert h1 == h2 and h1.startswith("ID-")
