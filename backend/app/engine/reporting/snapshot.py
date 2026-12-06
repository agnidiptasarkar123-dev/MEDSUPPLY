import datetime

from app.engine.decision_intelligence.domain import DecisionExplanation
from app.engine.digital_twin.domain import (
    DigitalTwinSimulationResult,
    MultiScenarioComparisonResult,
)
from app.engine.expiry.domain import (
    ExpiryBatch,
    ExpiryMedicineInfo,
    FacilityMedicineExpirySummary,
)
from app.engine.forecasting.domain import FacilityInfo, ForecastResponse, MedicineInfo
from app.engine.network_intelligence.domain import (
    ExpiryObservationRecord,
    HistoricalInventoryObservation,
    NetworkIntelligenceReport,
    RouteDisruptionObservation,
    SupplierDeliveryObservation,
    SupplierSupplyShareRecord,
)
from app.engine.procurement.domain import (
    InboundShipment,
    ProcurementNetworkSummary,
    SupplierOption,
)
from app.engine.redistribution.domain import (
    HistoricalConsumptionSeries,
    RedistributionFacility,
    RedistributionSummary,
    TransitLink,
)
from app.engine.reporting.constants import (
    MODULE_CONTRACT_VERSION,
    SOURCE_MODULE_VERSIONS,
)
from app.engine.reporting.domain import (
    AuditVerificationSnapshot,
    ReportConfig,
    ReportSnapshot,
    ReportSnapshotMetadata,
    SanitisedAuditSummaryRecord,
    SanitisedDecisionSummaryRecord,
    SanitisedWorkflowSummaryRecord,
)
from app.engine.reporting.provenance import (
    compute_config_fingerprint,
    compute_snapshot_fingerprint,
)
from app.engine.reporting.validation import (
    ReportingCompatibilityError,
    validate_date_span,
)


def create_report_snapshot(
    *,
    snapshot_id: str,
    as_of_date: datetime.date,
    reporting_period_start: datetime.date,
    reporting_period_end: datetime.date,
    facilities: tuple[RedistributionFacility | FacilityInfo, ...],
    medicines: tuple[ExpiryMedicineInfo | MedicineInfo, ...],
    forecasts: tuple[ForecastResponse, ...] = (),
    batches: tuple[ExpiryBatch, ...] = (),
    expiry_summaries: tuple[FacilityMedicineExpirySummary, ...] = (),
    expiry_observations: tuple[ExpiryObservationRecord, ...] = (),
    inventory_observations: tuple[HistoricalInventoryObservation, ...] = (),
    consumption_histories: tuple[HistoricalConsumptionSeries, ...] = (),
    transit_links: tuple[TransitLink, ...] = (),
    redistribution_summaries: tuple[RedistributionSummary, ...] = (),
    suppliers: tuple[SupplierOption, ...] = (),
    supplier_deliveries: tuple[SupplierDeliveryObservation, ...] = (),
    supplier_shares: tuple[SupplierSupplyShareRecord, ...] = (),
    inbound_shipments: tuple[InboundShipment, ...] = (),
    procurement_summaries: tuple[ProcurementNetworkSummary, ...] = (),
    route_disruption_observations: tuple[RouteDisruptionObservation, ...] = (),
    explanations: tuple[DecisionExplanation, ...] = (),
    workflows: tuple[SanitisedWorkflowSummaryRecord, ...] = (),
    decisions: tuple[SanitisedDecisionSummaryRecord, ...] = (),
    audit_entries: tuple[SanitisedAuditSummaryRecord, ...] = (),
    audit_verification: AuditVerificationSnapshot | None = None,
    digital_twin_results: tuple[DigitalTwinSimulationResult, ...] = (),
    digital_twin_comparisons: tuple[MultiScenarioComparisonResult, ...] = (),
    network_report: NetworkIntelligenceReport | None = None,
    source_fingerprints: dict[str, str] | None = None,
    source_contract_versions: dict[str, str] | None = None,
    config: ReportConfig | None = None,
) -> ReportSnapshot:
    """Create a validated, immutable, deterministically fingerprinted ReportSnapshot."""
    cfg = config or ReportConfig()
    merged_fps = dict(source_fingerprints or {})
    if network_report is not None:
        merged_fps.setdefault("module_08_network_intelligence", network_report.snapshot_fingerprint)
    for idx, dt_res in enumerate(digital_twin_results):
        merged_fps.setdefault(f"module_07_dt_{idx}", dt_res.provenance.snapshot_fingerprint)

    merged_versions = dict(SOURCE_MODULE_VERSIONS)
    if source_contract_versions:
        merged_versions.update(source_contract_versions)

    metadata = ReportSnapshotMetadata(
        report_snapshot_id=snapshot_id,
        as_of_date=as_of_date,
        reporting_period_start=reporting_period_start,
        reporting_period_end=reporting_period_end,
        source_fingerprints=merged_fps,
        source_contract_versions=merged_versions,
        generated_from_module_versions=SOURCE_MODULE_VERSIONS,
        report_configuration_fingerprint=compute_config_fingerprint(cfg),
        data_quality_summary=(
            network_report.data_quality_summary if network_report is not None else None
        ),
        contract_version=MODULE_CONTRACT_VERSION,
    )
    preliminary = ReportSnapshot(
        metadata=metadata,
        facilities=facilities,
        medicines=medicines,
        inventory_observations=inventory_observations,
        consumption_histories=consumption_histories,
        forecasts=forecasts,
        batches=batches,
        expiry_summaries=expiry_summaries,
        expiry_observations=expiry_observations,
        transit_links=transit_links,
        redistribution_summaries=redistribution_summaries,
        suppliers=suppliers,
        supplier_deliveries=supplier_deliveries,
        supplier_shares=supplier_shares,
        inbound_shipments=inbound_shipments,
        procurement_summaries=procurement_summaries,
        route_disruption_observations=route_disruption_observations,
        explanations=explanations,
        workflows=workflows,
        decisions=decisions,
        audit_entries=audit_entries,
        audit_verification=audit_verification or AuditVerificationSnapshot(),
        digital_twin_results=digital_twin_results,
        digital_twin_comparisons=digital_twin_comparisons,
        network_report=network_report,
    )
    fp = compute_snapshot_fingerprint(preliminary)
    final_meta = metadata.model_copy(update={"snapshot_fingerprint": fp})
    return preliminary.model_copy(update={"metadata": final_meta})


def validate_snapshot_compatibility(
    previous: ReportSnapshot,
    current: ReportSnapshot,
) -> None:
    """Verify two historical snapshots are strictly compatible before comparison."""
    prev_meta = previous.metadata
    curr_meta = current.metadata

    if prev_meta.contract_version != curr_meta.contract_version:
        raise ReportingCompatibilityError(
            f"Incompatible contract versions: {prev_meta.contract_version!r} vs "
            f"{curr_meta.contract_version!r}."
        )
    if prev_meta.report_configuration_fingerprint != curr_meta.report_configuration_fingerprint:
        raise ReportingCompatibilityError(
            "Incompatible report configuration fingerprints between compared snapshots."
        )
    validate_date_span(prev_meta.as_of_date, curr_meta.as_of_date)

    prev_span = (prev_meta.reporting_period_end - prev_meta.reporting_period_start).days
    curr_span = (curr_meta.reporting_period_end - curr_meta.reporting_period_start).days
    if prev_span != curr_span:
        raise ReportingCompatibilityError(
            f"Incompatible reporting period lengths: {prev_span + 1} days vs {curr_span + 1} days."
        )

    prev_units = {m.medicine_id: m.unit for m in previous.medicines}
    for med in current.medicines:
        if med.medicine_id in prev_units and prev_units[med.medicine_id] != med.unit:
            raise ReportingCompatibilityError(
                f"Incompatible unit for medicine {med.medicine_id!r}: "
                f"{prev_units[med.medicine_id]!r} vs {med.unit!r}."
            )
