import datetime

from app.engine.decision_intelligence.constants import SOURCE_CONTRACT_VERSION
from app.engine.decision_intelligence.domain import (
    EpistemicCategory,
    FactProvenance,
    SourceModule,
)
from app.engine.forecasting.domain import ConfidenceStatus


def build_provenance(
    *,
    source_module: SourceModule,
    source_entity_type: str,
    source_record_id: str,
    facility_id: str,
    medicine_id: str,
    metric_name: str,
    source_path: str,
    formula_or_rule: str,
    epistemic_category: EpistemicCategory,
    as_of_date: datetime.date,
    confidence_status: ConfidenceStatus,
    batch_id: str | None = None,
    source_version: str = SOURCE_CONTRACT_VERSION,
) -> FactProvenance:
    """Create immutable provenance metadata preserving exact epistemic category."""
    return FactProvenance(
        source_module=source_module,
        source_entity_type=source_entity_type,
        source_record_id=source_record_id,
        facility_id=facility_id,
        medicine_id=medicine_id,
        batch_id=batch_id,
        metric_name=metric_name,
        source_path=source_path,
        formula_or_rule=formula_or_rule,
        epistemic_category=epistemic_category,
        as_of_date=as_of_date,
        source_version=source_version,
        confidence_status=confidence_status,
    )
