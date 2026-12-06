import datetime
import hashlib
import math

from app.engine.decision_intelligence.constants import CONFLICT_TOLERANCE
from app.engine.decision_intelligence.domain import (
    EvidenceFact,
    FactProvenance,
    FactScalar,
)
from app.engine.decision_intelligence.normalisation import (
    canonical_value_key,
    classify_value_type,
    format_allowed_representations,
    normalize_unit_token,
)
from app.engine.decision_intelligence.validation import ExplanationValidationError


def build_deterministic_fact_id(
    *,
    source_module: str,
    source_entity_type: str,
    source_record_id: str,
    facility_id: str,
    medicine_id: str,
    batch_id: str | None,
    metric_name: str,
    value: FactScalar,
) -> str:
    """Create a reproducible SHA-256 fact identifier without random UUIDs."""
    payload = "|".join(
        [
            source_module,
            source_entity_type,
            source_record_id,
            facility_id,
            medicine_id,
            batch_id or "NONE",
            metric_name,
            canonical_value_key(value),
        ]
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12].upper()
    return f"FACT-{digest}"


class FactRegistry:
    """Deterministic, provenance-preserving catalog of all facts behind an explanation."""

    def __init__(self) -> None:
        self._facts_by_id: dict[str, EvidenceFact] = {}
        self._identity_keys: dict[tuple[str, str, str, str, str | None, str], EvidenceFact] = {}

    def register(
        self,
        *,
        display_label: str,
        typed_value: FactScalar,
        unit: str,
        provenance: FactProvenance,
    ) -> EvidenceFact:
        """Register one verified fact, enforcing unique ID and consistent identity."""
        fact_id = build_deterministic_fact_id(
            source_module=provenance.source_module.value,
            source_entity_type=provenance.source_entity_type,
            source_record_id=provenance.source_record_id,
            facility_id=provenance.facility_id,
            medicine_id=provenance.medicine_id,
            batch_id=provenance.batch_id,
            metric_name=provenance.metric_name,
            value=typed_value,
        )
        identity_key = (
            provenance.source_module.value,
            provenance.source_record_id,
            provenance.facility_id,
            provenance.medicine_id,
            provenance.batch_id,
            provenance.metric_name,
        )

        existing_identity = self._identity_keys.get(identity_key)
        if existing_identity is not None and (
            canonical_value_key(existing_identity.typed_value) != canonical_value_key(typed_value)
        ):
            raise ExplanationValidationError(
                f"Conflicting duplicate fact for {identity_key}: "
                f"{existing_identity.typed_value!r} vs {typed_value!r}."
            )

        if fact_id in self._facts_by_id:
            return self._facts_by_id[fact_id]

        fact = EvidenceFact(
            fact_id=fact_id,
            source_module=provenance.source_module,
            source_record_id=provenance.source_record_id,
            source_entity_type=provenance.source_entity_type,
            facility_id=provenance.facility_id,
            medicine_id=provenance.medicine_id,
            batch_id=provenance.batch_id,
            metric_name=provenance.metric_name,
            display_label=display_label,
            typed_value=typed_value,
            value_type=classify_value_type(typed_value),
            unit=unit,
            as_of_date=provenance.as_of_date,
            confidence_status=provenance.confidence_status,
            source_version=provenance.source_version,
            source_path=provenance.source_path,
            epistemic_category=provenance.epistemic_category,
            allowed_display_representations=format_allowed_representations(typed_value, unit),
            provenance=provenance,
        )
        self._facts_by_id[fact_id] = fact
        self._identity_keys[identity_key] = fact
        return fact

    @property
    def facts(self) -> tuple[EvidenceFact, ...]:
        """Return all registered facts sorted deterministically by ``fact_id``."""
        return tuple(self._facts_by_id[fid] for fid in sorted(self._facts_by_id))

    def get(self, fact_id: str) -> EvidenceFact | None:
        """Retrieve a registered fact by its canonical ID."""
        return self._facts_by_id.get(fact_id)

    def approved_dates(self) -> frozenset[datetime.date]:
        """Return every verified calendar date referenced in facts or provenance."""
        dates: set[datetime.date] = set()
        for fact in self._facts_by_id.values():
            dates.add(fact.as_of_date)
            if isinstance(fact.typed_value, datetime.date):
                dates.add(fact.typed_value)
        return frozenset(dates)

    def approved_facilities(self) -> frozenset[str]:
        """Return all facility IDs verified across registered facts."""
        return frozenset(f.facility_id for f in self._facts_by_id.values())

    def approved_medicines(self) -> frozenset[str]:
        """Return all medicine IDs verified across registered facts."""
        return frozenset(f.medicine_id for f in self._facts_by_id.values())

    def has_numeric_match(self, value: float, unit: str) -> bool:
        """Verify whether ``value`` matches any numeric fact (and unit when specified)."""
        norm_unit = normalize_unit_token(unit)
        for fact in self._facts_by_id.values():
            if isinstance(fact.typed_value, bool) or not isinstance(fact.typed_value, (int, float)):
                continue
            fact_val = float(fact.typed_value)
            # Accept exact equality or standard rounded representations (.0f / .1f / .2f)
            if not (
                math.isclose(fact_val, value, rel_tol=1e-4, abs_tol=CONFLICT_TOLERANCE)
                or math.isclose(round(fact_val), value, abs_tol=1e-6)
                or math.isclose(round(fact_val, 1), value, abs_tol=1e-6)
                or math.isclose(round(fact_val, 2), value, abs_tol=1e-6)
            ):
                continue
            fact_unit = normalize_unit_token(fact.unit)
            if not norm_unit or norm_unit == fact_unit or fact_unit == "none":
                return True
        return False
