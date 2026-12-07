import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from app.core.security.permissions import UserRole, is_pharmacist_role
from app.engine.decision_intelligence.domain import DecisionExplanation
from app.engine.digital_twin.domain import (
    DigitalTwinSimulationResult,
    MultiScenarioComparisonResult,
)
from app.engine.expiry.domain import (
    ExpiryBatch,
    ExpiryMedicineInfo,
    ExpiryRiskTier,
    FacilityMedicineExpirySummary,
    RecommendationType,
)
from app.engine.forecasting.domain import (
    ConfidenceStatus,
    Criticality,
    FacilityInfo,
    ForecastResponse,
    MedicineInfo,
    RiskTier,
)
from app.engine.network_intelligence.constants import (
    EvidenceClassification as NetworkEvidenceClassification,
)
from app.engine.network_intelligence.constants import (
    FindingSeverity,
    FindingType,
)
from app.engine.network_intelligence.domain import (
    ALLOWED_WORKFLOW_STATUSES,
    BottleneckFinding,
    ExpiryObservationRecord,
    HistoricalInventoryObservation,
    NetworkIntelligenceReport,
    RouteDisruptionObservation,
    SupplierDeliveryObservation,
    SupplierSupplyShareRecord,
)
from app.engine.network_intelligence.domain import (
    DataQualitySummary as NetworkDataQualitySummary,
)
from app.engine.procurement.domain import (
    InboundShipment,
    PostArrivalExpiryRisk,
    ProcurementAction,
    ProcurementNetworkSummary,
    SupplierOption,
)
from app.engine.redistribution.domain import (
    HistoricalConsumptionSeries,
    RedistributionFacility,
    RedistributionSummary,
    RejectionReason,
    TransitLink,
)
from app.engine.reporting.constants import (
    DEFAULT_PAGE_SIZE,
    ENGINE_NAME,
    ENGINE_VERSION,
    EXPORT_JSON_SCHEMA_VERSION,
    MAX_FACILITIES,
    MAX_MEDICINES,
    MAX_PAGE_SIZE,
    MODULE_CONTRACT_VERSION,
    SOURCE_MODULE_VERSIONS,
    AuditVerificationState,
    ComparisonPolarity,
    CsvTableType,
    DataQualitySeverity,
    DeltaAssessment,
    EpistemicClassification,
    MonetaryAvailabilityStatus,
    PdfCapabilityStatus,
    ReportCategory,
    ReportSourceModule,
)
from app.engine.reporting.validation import (
    ReportingCompatibilityError,
    ReportingValidationError,
    ensure_unique_ids,
    validate_date_span,
    validate_date_value,
    validate_non_negative_int,
    validate_optional_text_id,
    validate_positive_int,
    validate_text_id,
    verify_no_sensitive_keys,
    verify_no_sensitive_value,
)

MetricScalar = int | float | str | bool | datetime.date | None


class AuthorisedReportScope(BaseModel):
    """Server-side RBAC and facility restriction enforced before reporting aggregation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    role: UserRole
    is_active: bool = True
    assigned_facility_id: str | None = None
    allow_actor_role_details: bool = True
    allow_audit_details: bool = False

    @model_validator(mode="after")
    def _validate_scope(self) -> "AuthorisedReportScope":
        if self.assigned_facility_id is not None:
            cleaned = validate_text_id(self.assigned_facility_id, "assigned_facility_id")
            object.__setattr__(self, "assigned_facility_id", cleaned)
        if is_pharmacist_role(self.role) and self.assigned_facility_id is None:
            raise ReportingValidationError(
                "Facility-scoped PHARMACIST requires an explicit assigned_facility_id."
            )
        return self


class ReportConfig(BaseModel):
    """Centralized, immutable configuration governing Module 09 report generation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    default_page_size: int = DEFAULT_PAGE_SIZE
    max_page_size: int = MAX_PAGE_SIZE
    include_narrative: bool = True
    enable_comparison_index: bool = False
    comparison_index_weights: tuple[float, float, float] = (0.4, 0.3, 0.3)

    @model_validator(mode="after")
    def _validate_config(self) -> "ReportConfig":
        _ = validate_positive_int(self.default_page_size, "default_page_size")
        _ = validate_positive_int(self.max_page_size, "max_page_size", max_value=MAX_PAGE_SIZE)
        if self.default_page_size > self.max_page_size:
            raise ReportingValidationError("default_page_size cannot exceed max_page_size.")
        w_sum = sum(self.comparison_index_weights)
        if abs(w_sum - 1.0) > 1e-6 or any(w < 0.0 for w in self.comparison_index_weights):
            raise ReportingValidationError(
                "comparison_index_weights must be non-negative and sum to 1.0."
            )
        return self


class SanitisedWorkflowSummaryRecord(BaseModel):
    """Privacy-safe read-only representation of a Module 06 workflow record."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    workflow_id: str
    recommendation_type: Literal["TRANSFER", "PROCUREMENT"]
    facility_id: str
    to_facility_id: str | None = None
    medicine_id: str
    batch_id: str | None = None
    original_quantity: int
    current_status: str
    source_recommendation_id: str
    source_snapshot_fingerprint: str
    created_date: datetime.date
    updated_date: datetime.date

    @model_validator(mode="after")
    def _validate_workflow(self) -> "SanitisedWorkflowSummaryRecord":
        for attr in (
            "workflow_id",
            "facility_id",
            "medicine_id",
            "current_status",
            "source_recommendation_id",
            "source_snapshot_fingerprint",
        ):
            cleaned = validate_text_id(getattr(self, attr), attr)
            verify_no_sensitive_value(cleaned, attr)
            object.__setattr__(self, attr, cleaned)
        for attr in ("to_facility_id", "batch_id"):
            opt = validate_optional_text_id(getattr(self, attr), attr)
            if opt is not None:
                verify_no_sensitive_value(opt, attr)
            object.__setattr__(self, attr, opt)
        _ = validate_positive_int(self.original_quantity, "original_quantity")
        if self.current_status not in ALLOWED_WORKFLOW_STATUSES:
            raise ReportingValidationError(
                f"Unknown workflow current_status {self.current_status!r}."
            )
        _ = validate_date_value(self.created_date, "created_date")
        _ = validate_date_value(self.updated_date, "updated_date")
        validate_date_span(self.created_date, self.updated_date)
        return self


class SanitisedDecisionSummaryRecord(BaseModel):
    """Privacy-safe read-only representation of a Module 06 human approval/rejection decision."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    decision_id: str
    workflow_id: str
    recommendation_type: Literal["TRANSFER", "PROCUREMENT"]
    facility_id: str
    medicine_id: str
    actor_role: str
    decision_type: str
    rejection_category: str | None = None
    reviewed_quantity: int
    prior_status: str
    new_status: str
    decided_date: datetime.date

    @model_validator(mode="after")
    def _validate_decision(self) -> "SanitisedDecisionSummaryRecord":
        for attr in (
            "decision_id",
            "workflow_id",
            "facility_id",
            "medicine_id",
            "actor_role",
            "decision_type",
            "prior_status",
            "new_status",
        ):
            cleaned = validate_text_id(getattr(self, attr), attr)
            verify_no_sensitive_value(cleaned, attr)
            object.__setattr__(self, attr, cleaned)
        opt_cat = validate_optional_text_id(self.rejection_category, "rejection_category")
        if opt_cat is not None:
            verify_no_sensitive_value(opt_cat, "rejection_category")
        object.__setattr__(self, "rejection_category", opt_cat)
        _ = validate_positive_int(self.reviewed_quantity, "reviewed_quantity")
        _ = validate_date_value(self.decided_date, "decided_date")
        return self


class SanitisedAuditSummaryRecord(BaseModel):
    """Privacy-safe summary of one hash-chained Module 06 audit entry (zero secrets/PII)."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    sequence_number: int
    event_id: str
    facility_id: str | None = None
    actor_role: str
    action: str
    entity_type: str
    entity_id: str
    previous_status: str | None = None
    new_status: str | None = None
    event_date: datetime.date

    @model_validator(mode="after")
    def _validate_audit(self) -> "SanitisedAuditSummaryRecord":
        _ = validate_positive_int(self.sequence_number, "sequence_number")
        for attr in ("event_id", "actor_role", "action", "entity_type", "entity_id"):
            cleaned = validate_text_id(getattr(self, attr), attr)
            verify_no_sensitive_value(cleaned, attr)
            object.__setattr__(self, attr, cleaned)
        for attr in ("facility_id", "previous_status", "new_status"):
            opt = validate_optional_text_id(getattr(self, attr), attr)
            if opt is not None:
                verify_no_sensitive_value(opt, attr)
            object.__setattr__(self, attr, opt)
        _ = validate_date_value(self.event_date, "event_date")
        return self


class AuditVerificationSnapshot(BaseModel):
    """Explicit verification status never inferring chain validity without actual verification."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    verification_performed: bool = False
    verification_state: AuditVerificationState = AuditVerificationState.NOT_VERIFIED
    verified: bool | None = None
    total_entries_checked: int = 0
    first_invalid_sequence: int | None = None
    verification_failure_type: str | None = None
    chain_head_hash_ref: str | None = None
    last_verified_sequence: int | None = None
    verification_timestamp: str | None = None
    verification_errors: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _validate_state(self) -> "AuditVerificationSnapshot":
        _ = validate_non_negative_int(self.total_entries_checked, "total_entries_checked")
        if not self.verification_performed:
            if (
                self.verification_state != AuditVerificationState.NOT_VERIFIED
                or self.verified is not None
            ):
                raise ReportingValidationError(
                    "Unperformed audit verification must carry NOT_VERIFIED and verified=None."
                )
        else:
            if self.verified is None:
                raise ReportingValidationError(
                    "Performed audit verification must explicitly set verified=True or False."
                )
            expected_state = (
                AuditVerificationState.VERIFIED if self.verified else AuditVerificationState.FAILED
            )
            if self.verification_state != expected_state:
                raise ReportingValidationError(
                    f"verification_state {self.verification_state!r} contradicts "
                    f"verified={self.verified}."
                )
        for err in self.verification_errors:
            verify_no_sensitive_value(err, "verification_errors")
        if self.chain_head_hash_ref is not None:
            verify_no_sensitive_value(self.chain_head_hash_ref, "chain_head_hash_ref")
        return self


class ReportSnapshotMetadata(BaseModel):
    """Immutable provenance and window metadata binding Modules 01-08 snapshots."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    report_snapshot_id: str
    as_of_date: datetime.date
    reporting_period_start: datetime.date
    reporting_period_end: datetime.date
    source_fingerprints: dict[str, str]
    source_contract_versions: dict[str, str] = {}
    generated_from_module_versions: dict[str, str] = SOURCE_MODULE_VERSIONS
    report_configuration_fingerprint: str = ""
    snapshot_fingerprint: str = ""
    data_quality_summary: NetworkDataQualitySummary | None = None
    contract_version: str = MODULE_CONTRACT_VERSION

    @model_validator(mode="after")
    def _validate_meta(self) -> "ReportSnapshotMetadata":
        object.__setattr__(
            self,
            "report_snapshot_id",
            validate_text_id(self.report_snapshot_id, "report_snapshot_id"),
        )
        _ = validate_date_value(self.as_of_date, "as_of_date")
        _ = validate_date_value(self.reporting_period_start, "reporting_period_start")
        _ = validate_date_value(self.reporting_period_end, "reporting_period_end")
        validate_date_span(self.reporting_period_start, self.reporting_period_end)
        if self.reporting_period_end > self.as_of_date:
            raise ReportingValidationError(
                f"reporting_period_end ({self.reporting_period_end.isoformat()}) cannot exceed "
                f"as_of_date ({self.as_of_date.isoformat()})."
            )
        verify_no_sensitive_keys(self.source_fingerprints, path="source_fingerprints")
        verify_no_sensitive_keys(self.source_contract_versions, path="source_contract_versions")
        verify_no_sensitive_keys(
            self.generated_from_module_versions, path="generated_from_module_versions"
        )
        return self


class ReportSnapshot(BaseModel):
    """Immutable read-only snapshot combining authoritative outputs from Modules 01-08."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    metadata: ReportSnapshotMetadata
    facilities: tuple[RedistributionFacility | FacilityInfo, ...]
    medicines: tuple[ExpiryMedicineInfo | MedicineInfo, ...]
    inventory_observations: tuple[HistoricalInventoryObservation, ...] = ()
    consumption_histories: tuple[HistoricalConsumptionSeries, ...] = ()
    forecasts: tuple[ForecastResponse, ...] = ()
    batches: tuple[ExpiryBatch, ...] = ()
    expiry_summaries: tuple[FacilityMedicineExpirySummary, ...] = ()
    expiry_observations: tuple[ExpiryObservationRecord, ...] = ()
    transit_links: tuple[TransitLink, ...] = ()
    redistribution_summaries: tuple[RedistributionSummary, ...] = ()
    suppliers: tuple[SupplierOption, ...] = ()
    supplier_deliveries: tuple[SupplierDeliveryObservation, ...] = ()
    supplier_shares: tuple[SupplierSupplyShareRecord, ...] = ()
    inbound_shipments: tuple[InboundShipment, ...] = ()
    procurement_summaries: tuple[ProcurementNetworkSummary, ...] = ()
    route_disruption_observations: tuple[RouteDisruptionObservation, ...] = ()
    explanations: tuple[DecisionExplanation, ...] = ()
    workflows: tuple[SanitisedWorkflowSummaryRecord, ...] = ()
    decisions: tuple[SanitisedDecisionSummaryRecord, ...] = ()
    audit_entries: tuple[SanitisedAuditSummaryRecord, ...] = ()
    audit_verification: AuditVerificationSnapshot = AuditVerificationSnapshot()
    digital_twin_results: tuple[DigitalTwinSimulationResult, ...] = ()
    digital_twin_comparisons: tuple[MultiScenarioComparisonResult, ...] = ()
    network_report: NetworkIntelligenceReport | None = None

    @model_validator(mode="after")
    def _validate_snapshot_integrity(self) -> "ReportSnapshot":
        as_of = self.metadata.as_of_date
        if not self.facilities or len(self.facilities) > MAX_FACILITIES:
            raise ReportingValidationError(
                f"facilities count must be in [1, {MAX_FACILITIES}], got {len(self.facilities)}."
            )
        if not self.medicines or len(self.medicines) > MAX_MEDICINES:
            raise ReportingValidationError(
                f"medicines count must be in [1, {MAX_MEDICINES}], got {len(self.medicines)}."
            )

        ensure_unique_ids([f.facility_id for f in self.facilities], "facility_id")
        ensure_unique_ids([m.medicine_id for m in self.medicines], "medicine_id")
        ensure_unique_ids([s.supplier_id for s in self.suppliers], "supplier_id")
        ensure_unique_ids([t.link_id for t in self.transit_links], "link_id")
        ensure_unique_ids([b.batch_id for b in self.batches], "batch_id")
        ensure_unique_ids([w.workflow_id for w in self.workflows], "workflow_id")
        ensure_unique_ids([d.decision_id for d in self.decisions], "decision_id")
        ensure_unique_ids([a.event_id for a in self.audit_entries], "audit_event_id")

        fac_ids = {f.facility_id for f in self.facilities}
        med_ids = {m.medicine_id for m in self.medicines}
        sup_ids = {s.supplier_id for s in self.suppliers}
        link_ids = {t.link_id for t in self.transit_links}

        for fc in self.forecasts:
            if fc.facility_id not in fac_ids or fc.medicine_id not in med_ids:
                raise ReportingCompatibilityError(
                    f"Forecast ({fc.facility_id}, {fc.medicine_id}) references unknown entity."
                )
            if fc.as_of_date != as_of:
                raise ReportingCompatibilityError(
                    f"Conflicting as_of_date in forecast ({fc.facility_id}, {fc.medicine_id}): "
                    f"{fc.as_of_date.isoformat()} != {as_of.isoformat()}."
                )

        for batch in self.batches:
            if batch.facility_id not in fac_ids or batch.medicine_id not in med_ids:
                raise ReportingCompatibilityError(
                    f"Batch {batch.batch_id!r} references unknown facility or medicine."
                )

        for exp in self.expiry_summaries:
            if exp.facility_id not in fac_ids or exp.medicine_id not in med_ids:
                raise ReportingCompatibilityError(
                    f"ExpirySummary ({exp.facility_id}, {exp.medicine_id}) unknown entity."
                )
            if exp.as_of_date != as_of:
                raise ReportingCompatibilityError(
                    f"Conflicting as_of_date in expiry summary "
                    f"({exp.facility_id}, {exp.medicine_id})."
                )

        for link in self.transit_links:
            if link.from_facility_id not in fac_ids or link.to_facility_id not in fac_ids:
                raise ReportingCompatibilityError(
                    f"TransitLink {link.link_id!r} references unknown facility."
                )

        for rs in self.redistribution_summaries:
            if rs.planning_as_of_date != as_of:
                raise ReportingCompatibilityError(
                    "RedistributionSummary planning_as_of_date conflicts with snapshot as_of_date."
                )

        for sup in self.suppliers:
            if sup.medicine_id not in med_ids:
                raise ReportingCompatibilityError(
                    f"Supplier {sup.supplier_id!r} references unknown medicine {sup.medicine_id!r}."
                )

        for ps in self.procurement_summaries:
            if ps.planning_as_of_date != as_of:
                raise ReportingCompatibilityError(
                    "ProcurementNetworkSummary planning_as_of_date conflicts with as_of_date."
                )

        for inv_obs in self.inventory_observations:
            if inv_obs.facility_id not in fac_ids or inv_obs.medicine_id not in med_ids:
                raise ReportingCompatibilityError(
                    f"HistoricalInventoryObservation {inv_obs.observation_id!r} unknown entity."
                )
            if inv_obs.observation_date > as_of:
                raise ReportingCompatibilityError(
                    f"HistoricalInventoryObservation {inv_obs.observation_id!r} exceeds as_of_date."
                )

        for exp_obs in self.expiry_observations:
            if exp_obs.facility_id not in fac_ids or exp_obs.medicine_id not in med_ids:
                raise ReportingCompatibilityError(
                    f"ExpiryObservationRecord {exp_obs.observation_id!r} unknown entity."
                )
            if exp_obs.observation_date > as_of:
                raise ReportingCompatibilityError(
                    f"ExpiryObservationRecord {exp_obs.observation_id!r} exceeds as_of_date."
                )

        for deliv in self.supplier_deliveries:
            if (
                deliv.supplier_id not in sup_ids
                or deliv.medicine_id not in med_ids
                or deliv.facility_id not in fac_ids
            ):
                raise ReportingCompatibilityError(
                    f"SupplierDeliveryObservation {deliv.observation_id!r} unknown entity."
                )
            if deliv.actual_date > as_of:
                raise ReportingCompatibilityError(
                    f"SupplierDeliveryObservation {deliv.observation_id!r} exceeds as_of_date."
                )

        for share in self.supplier_shares:
            if share.supplier_id not in sup_ids or share.medicine_id not in med_ids:
                raise ReportingCompatibilityError(
                    f"SupplierSupplyShareRecord {share.share_id!r} unknown entity."
                )
            if share.observation_end_date > as_of:
                raise ReportingCompatibilityError(
                    f"SupplierSupplyShareRecord {share.share_id!r} exceeds as_of_date."
                )

        for route_obs in self.route_disruption_observations:
            if route_obs.transit_link_id not in link_ids:
                raise ReportingCompatibilityError(
                    f"RouteDisruptionObservation {route_obs.observation_id!r} unknown link."
                )
            if route_obs.disruption_date > as_of:
                raise ReportingCompatibilityError(
                    f"RouteDisruptionObservation {route_obs.observation_id!r} exceeds as_of_date."
                )

        for expl in self.explanations:
            if expl.generated_at_snapshot != as_of:
                raise ReportingCompatibilityError(
                    f"DecisionExplanation {expl.explanation_id!r} conflicts with as_of_date."
                )

        if self.network_report is not None and self.network_report.as_of_date != as_of:
            raise ReportingCompatibilityError(
                f"Module 08 NetworkIntelligenceReport as_of_date "
                f"({self.network_report.as_of_date}) conflicts with ReportSnapshot ({as_of})."
            )

        dt_fps = {r.provenance.snapshot_fingerprint for r in self.digital_twin_results} | {
            c.snapshot_fingerprint for c in self.digital_twin_comparisons
        }
        if len(dt_fps) > 1:
            raise ReportingCompatibilityError(
                "Incompatible Digital Twin snapshot fingerprints cannot be combined in one report."
            )

        return self


class ReportFilter(BaseModel):
    """Validated query filter across dimensions, classifications, and reporting windows."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    reporting_period_start: datetime.date | None = None
    reporting_period_end: datetime.date | None = None
    as_of_date: datetime.date | None = None
    facility_ids: tuple[str, ...] = ()
    medicine_ids: tuple[str, ...] = ()
    supplier_ids: tuple[str, ...] = ()
    risk_tiers: tuple[RiskTier, ...] = ()
    workflow_statuses: tuple[str, ...] = ()
    recommendation_types: tuple[str, ...] = ()
    evidence_classifications: tuple[EpistemicClassification, ...] = ()
    severities: tuple[FindingSeverity, ...] = ()
    source_modules: tuple[ReportSourceModule, ...] = ()
    confidence_statuses: tuple[ConfidenceStatus, ...] = ()

    @model_validator(mode="after")
    def _validate_filters(self) -> "ReportFilter":
        if self.reporting_period_start is not None:
            _ = validate_date_value(self.reporting_period_start, "reporting_period_start")
        if self.reporting_period_end is not None:
            _ = validate_date_value(self.reporting_period_end, "reporting_period_end")
        if self.reporting_period_start is not None and self.reporting_period_end is not None:
            validate_date_span(self.reporting_period_start, self.reporting_period_end)
        if self.as_of_date is not None:
            _ = validate_date_value(self.as_of_date, "as_of_date")
        for attr in (
            "facility_ids",
            "medicine_ids",
            "supplier_ids",
            "workflow_statuses",
            "recommendation_types",
        ):
            cleaned = tuple(validate_text_id(v, attr) for v in getattr(self, attr))
            object.__setattr__(self, attr, cleaned)
        return self


class PaginationSpec(BaseModel):
    """Deterministic pagination request specification."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE

    @model_validator(mode="after")
    def _validate_page(self) -> "PaginationSpec":
        _ = validate_positive_int(self.page, "page")
        _ = validate_positive_int(self.page_size, "page_size", max_value=MAX_PAGE_SIZE)
        return self


class PaginationMeta(BaseModel):
    """Deterministic pagination metadata aligned with future API serializers."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    page: int
    page_size: int
    total_items: int
    total_pages: int
    has_next: bool
    has_previous: bool


class ReportSourceReference(BaseModel):
    """Traceable reference pointing back to an upstream Module 01-08 source record."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_module: ReportSourceModule
    entity_type: str
    record_id: str
    facility_id: str | None = None
    medicine_id: str | None = None
    batch_id: str | None = None
    source_fingerprint: str | None = None
    as_of_date: datetime.date | None = None


class ReportMetric(BaseModel):
    """Complete provenance-backed KPI metric with mandatory epistemic classification."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    metric_id: str
    metric_name: str
    value: MetricScalar
    unit: str
    evidence_classification: EpistemicClassification
    source_module: ReportSourceModule
    source_record_references: tuple[ReportSourceReference, ...]
    source_fingerprint: str
    as_of_date: datetime.date
    observation_period: str
    confidence_status: ConfidenceStatus | None = None
    data_quality_warnings: tuple[str, ...] = ()
    formula_or_aggregation_rule: str


class FacilityComparisonIndex(BaseModel):
    """Optional explicitly documented facility index; never conflates unlike medicine units."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    comparable: bool
    index_value: float | None
    formula: str
    component_values: dict[str, float | None]
    weights_used: tuple[float, float, float]
    evidence_limitation_note: str


class ExecutiveOverviewReport(BaseModel):
    """Report Category 01: Regional Executive Overview (Sections A-H) with unit safety."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    report_id: str
    as_of_date: datetime.date
    reporting_period: str

    # A. Network Health
    facilities_analysed: int
    medicines_tracked: int
    suppliers_represented: int
    directed_transport_links: int

    # B. Inventory (unit-preserving dictionaries prevent summing tablets + vials)
    usable_stock_by_unit: dict[str, int]
    expired_stock_by_unit: dict[str, int]
    facilities_with_inventory_data_gaps: int

    # C. Stockout Intelligence
    critical_risk_combinations: int
    high_risk_combinations: int
    medium_risk_combinations: int
    unknown_confidence_cases: int
    earliest_predicted_stockout_date: datetime.date | None
    projected_shortage_exposure_by_unit: dict[str, float]

    # D. Expiry (observed vs projected strictly separated)
    batches_approaching_expiry: int
    positive_projected_wastage_batches: int
    projected_wastage_by_unit: dict[str, float]
    observed_expiry_event_count: int
    observed_wastage_by_unit: dict[str, float]

    # E. Redistribution (proposed vs approved vs completed strictly separated)
    proposals_generated: int
    proposals_awaiting_review: int
    approved_transfers_count: int
    in_transit_transfers_count: int
    completed_simulated_transfers_count: int
    rejected_proposals_count: int
    unresolved_receiver_needs_units_by_unit: dict[str, int]
    proposed_transfer_units_by_unit: dict[str, int]
    completed_simulated_transfer_units_by_unit: dict[str, int]

    # F. Procurement (committed vs conditional separated)
    committed_procurement_units_by_unit: dict[str, int]
    conditional_procurement_units_by_unit: dict[str, int]
    emergency_procurement_review_count: int
    supplier_coverage_ratio: float | None
    committed_inbound_supply_units_by_unit: dict[str, int]

    # G. Network Vulnerability (Module 08)
    critical_bottleneck_findings: int
    high_bottleneck_findings: int
    single_supplier_dependencies: int
    single_route_dependencies: int
    structural_only_vulnerabilities: int
    unknown_evidence_categories_count: int

    # H. Governance (Module 06)
    pending_approvals: int
    rejected_decisions: int
    completed_simulated_workflows: int
    audit_verification_state: AuditVerificationState

    kpis: tuple[ReportMetric, ...]


class FacilityPerformanceRow(BaseModel):
    """Per-facility operational summary across Modules 01-08 without mixing units."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    facility_id: str
    facility_name: str
    facility_type: str
    medicines_tracked: int
    usable_stock_by_unit: dict[str, int]
    expired_stock_by_unit: dict[str, int]
    stockout_risk_distribution: dict[RiskTier, int]
    average_days_of_cover_same_unit: float | None
    average_days_of_cover_note: str
    critical_or_high_risk_medicine_count: int
    at_risk_expiry_batch_count: int
    projected_wastage_by_unit: dict[str, float]
    redistribution_proposals_outbound: int
    redistribution_proposals_inbound: int
    approved_inbound_transfers: int
    approved_outbound_transfers: int
    completed_simulated_transfers: int
    unresolved_recipient_needs_by_unit: dict[str, int]
    procurement_suggestion_count: int
    committed_procurement_by_unit: dict[str, int]
    data_quality_warnings: tuple[str, ...]
    insufficient_record_label: bool
    network_dependency_finding_count: int
    comparison_index: FacilityComparisonIndex | None = None


class FacilityPerformanceReport(BaseModel):
    """Report Category 02: Paginated facility-level performance & comparisons."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    report_id: str
    as_of_date: datetime.date
    total_facilities_matching_filter: int
    facilities_with_insufficient_records: int
    rows: tuple[FacilityPerformanceRow, ...]
    pagination: PaginationMeta


class MedicinePerformanceRow(BaseModel):
    """Per-medicine network report strictly preserving unit and risk tier distribution."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    medicine_id: str
    medicine_name: str
    unit: str
    criticality: Criticality
    facilities_storing_count: int
    facilities_with_demand_count: int
    historical_consumption_total: float | None
    historical_consumption_epistemic: EpistemicClassification
    forecast_daily_demand_total: float | None
    forecast_confidence_distribution: dict[ConfidenceStatus, int]
    days_of_cover_by_facility: dict[str, float | None]
    stockout_risk_distribution: dict[RiskTier, int]
    total_usable_batch_inventory: int
    total_expired_batch_inventory: int
    at_risk_expiry_batch_count: int
    projected_wastage_units: float | None
    redistribution_proposal_count: int
    proposed_transfer_units: int
    procurement_suggestion_count: int
    committed_procurement_units: int
    conditional_procurement_units: int
    supplier_count: int
    supplier_lead_times_days: dict[str, int]
    dependency_hhi: float | None
    unresolved_facility_needs_units: int


class MedicinePerformanceReport(BaseModel):
    """Report Category 03: Unit-preserving medicine intelligence across network."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    report_id: str
    as_of_date: datetime.date
    rows: tuple[MedicinePerformanceRow, ...]
    pagination: PaginationMeta


class StockoutRow(BaseModel):
    """Facility-medicine forward stockout record sourced from Module 01."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    facility_id: str
    facility_name: str
    medicine_id: str
    medicine_name: str
    unit: str
    usable_stock: int
    daily_forecast: float | None
    days_of_cover: float | None
    predicted_stockout_date: datetime.date | None
    risk_tier: RiskTier
    confidence_status: ConfidenceStatus
    observation_coverage: float
    data_quality_warnings: tuple[str, ...]
    evidence_classification: EpistemicClassification = EpistemicClassification.PROJECTED


class ExpiryBatchRow(BaseModel):
    """Batch-level expiry projection & wastage record sourced from Module 02."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    facility_id: str
    facility_name: str
    medicine_id: str
    medicine_name: str
    unit: str
    batch_id: str
    expiry_date: datetime.date
    remaining_shelf_life_days: int
    original_quantity: int
    is_already_expired: bool
    within_expiry_window: bool
    projected_consumption: float | None
    projected_wastage: float | None
    expiry_risk: ExpiryRiskTier
    recommendation: RecommendationType
    evidence_classification: EpistemicClassification = EpistemicClassification.PROJECTED


class ObservedExpiryRow(BaseModel):
    """Recorded observed wastage row strictly separate from forward FEFO projections."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    observation_id: str
    facility_id: str
    medicine_id: str
    batch_id: str
    observation_date: datetime.date
    observed_wastage_units: float
    unit: str
    evidence_classification: EpistemicClassification = EpistemicClassification.OBSERVED


class StockoutExpiryReport(BaseModel):
    """Report Category 04: Stockout and expiry reporting separating observed vs projected."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    report_id: str
    as_of_date: datetime.date
    already_expired_stock_by_unit: dict[str, int]
    approaching_expiry_stock_by_unit: dict[str, int]
    projected_wastage_by_unit: dict[str, float]
    observed_wastage_by_unit: dict[str, float]
    stockout_rows: tuple[StockoutRow, ...]
    stockout_pagination: PaginationMeta
    expiry_batch_rows: tuple[ExpiryBatchRow, ...]
    expiry_pagination: PaginationMeta
    observed_expiry_rows: tuple[ObservedExpiryRow, ...]


class RedistributionPerformanceRow(BaseModel):
    """Deduplicated transfer proposal row joining Module 03 proposal & Module 06 workflow."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    proposal_id: str
    from_facility_id: str
    to_facility_id: str
    medicine_id: str
    unit: str
    batch_id: str
    link_id: str
    proposed_quantity: int
    workflow_status: str
    approved_quantity: int
    in_transit_quantity: int
    completed_simulated_quantity: int
    rejected_quantity: int
    pending_review_quantity: int
    donor_protected_reserve: float
    donor_remaining_surplus: int
    transit_days: int
    remaining_shelf_life_on_arrival: int
    hypothetical_wastage_avoided: float
    quantity_epistemic: EpistemicClassification
    wastage_avoidance_epistemic: EpistemicClassification = EpistemicClassification.HYPOTHETICAL


class RedistributionPerformanceReport(BaseModel):
    """Report Category 05: Network redistribution performance and workflow realization."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    report_id: str
    as_of_date: datetime.date
    total_generated_proposals: int
    proposed_quantities_by_unit: dict[str, int]
    approved_quantities_by_unit: dict[str, int]
    rejected_quantities_by_unit: dict[str, int]
    in_transit_quantities_by_unit: dict[str, int]
    completed_simulated_quantities_by_unit: dict[str, int]
    pending_review_quantities_by_unit: dict[str, int]
    unresolved_receiver_demand_by_unit: dict[str, int]
    rejection_reason_distribution: dict[RejectionReason, int]
    donor_utilisation_ratio: float | None
    donor_reserve_protected_units_by_unit: dict[str, float]
    eligible_routes_count: int
    rejected_routes_count: int
    shelf_life_failure_count: int
    capacity_constraint_failure_count: int
    hypothetical_wastage_avoided_by_unit: dict[str, float]
    realised_simulated_completed_units_by_unit: dict[str, int]
    rows: tuple[RedistributionPerformanceRow, ...]
    pagination: PaginationMeta


class ProcurementPerformanceRow(BaseModel):
    """Detailed Module 04 procurement row separating Baseline, Committed, and Conditional."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    suggestion_id: str
    facility_id: str
    medicine_id: str
    unit: str
    supplier_id: str | None
    supplier_lead_time_days: int | None
    daily_demand: float | None
    lead_time_demand: float | None
    safety_stock: int | None
    reorder_point: float | None
    inventory_position: int
    confirmed_inbound: int
    approved_transfer_inbound: int
    proposed_transfer_inbound: int
    baseline_order_quantity: int | None
    committed_order_quantity: int | None
    conditional_order_quantity: int | None
    supplier_moq: int | None
    order_multiple: int | None
    maximum_order_quantity: int | None
    procurement_action: ProcurementAction
    emergency_review_status: bool
    expected_delivery_date: datetime.date | None
    post_arrival_expiry_risk: PostArrivalExpiryRisk
    procurement_approval_status: str
    monetary_valuation_status: MonetaryAvailabilityStatus = (
        MonetaryAvailabilityStatus.UNAVAILABLE_NO_COST_DATA
    )


class ProcurementPerformanceReport(BaseModel):
    """Report Category 06: Procurement scenario separation without fabricated costs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    report_id: str
    as_of_date: datetime.date
    baseline_order_total_by_unit: dict[str, int]
    committed_order_total_by_unit: dict[str, int]
    conditional_order_total_by_unit: dict[str, int]
    emergency_review_count: int
    monetary_valuation_status: MonetaryAvailabilityStatus = (
        MonetaryAvailabilityStatus.UNAVAILABLE_NO_COST_DATA
    )
    monetary_disclosure: str = (
        "No verified supplier pricing or financial cost data exists in upstream snapshots; "
        "monetary spend, financial savings, and ROI are marked UNAVAILABLE_NO_COST_DATA."
    )
    rows: tuple[ProcurementPerformanceRow, ...]
    pagination: PaginationMeta


class SupplierPerformanceRow(BaseModel):
    """Supplier capability, historical deliveries, concentration, and epistemic lead times."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    supplier_id: str
    supplier_name: str
    medicines_supplied: tuple[str, ...]
    contractual_lead_time_by_medicine: dict[str, int]
    recorded_delivery_count: int
    recorded_delay_count: int
    average_recorded_actual_lead_time_note: str
    recorded_average_delay_days: float | None
    delivery_status_distribution: dict[str, int]
    projected_lead_time_by_medicine: dict[str, int]
    hypothetical_digital_twin_delay_days: int
    hhi_by_medicine: dict[str, float | None]
    single_supplier_dependency_medicines: tuple[str, ...]
    missing_delivery_history: bool
    reliability_assessment: str
    supplier_data_quality_warnings: tuple[str, ...]


class SupplierPerformanceReport(BaseModel):
    """Report Category 07: Supplier performance & concentration analysis."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    report_id: str
    as_of_date: datetime.date
    suppliers_represented: int
    single_supplier_medicines_count: int
    suppliers_missing_delivery_history_count: int
    rows: tuple[SupplierPerformanceRow, ...]
    pagination: PaginationMeta


class ScenarioOperationalRow(BaseModel):
    """Digital Twin counterfactual comparison row strictly marked HYPOTHETICAL SIMULATION."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    scenario_id: str
    scenario_name: str
    run_id: str
    snapshot_fingerprint: str
    scenario_fingerprint: str
    hypothetical_label: Literal["HYPOTHETICAL SIMULATION"] = "HYPOTHETICAL SIMULATION"
    evidence_classification: EpistemicClassification = EpistemicClassification.HYPOTHETICAL
    applied_events: tuple[str, ...]
    hypothetical_interventions: tuple[str, ...]
    baseline_unmet_demand_units: float
    scenario_unmet_demand_units: float
    change_in_unmet_demand_units: float
    baseline_projected_wastage_units: float
    scenario_projected_wastage_units: float
    change_in_projected_wastage_units: float
    baseline_blocked_routes: int
    scenario_blocked_routes: int
    baseline_committed_procurement_units: int
    scenario_committed_procurement_units: int
    unresolved_shortage_count: int
    unresolved_shortage_units: float
    affected_facilities: tuple[str, ...]
    assumptions: tuple[str, ...]


class ScenarioOperationalReport(BaseModel):
    """Report Category 08: Digital Twin what-if scenario operational comparison."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    report_id: str
    as_of_date: datetime.date
    source_snapshot_fingerprint: str | None
    hypothetical_banner: str = (
        "HYPOTHETICAL SIMULATION: Scenario figures represent isolated Digital Twin counterfactuals "
        "and are never combined into observed or baseline operational KPIs."
    )
    rows: tuple[ScenarioOperationalRow, ...]
    pagination: PaginationMeta


class NetworkVulnerabilityReport(BaseModel):
    """Report Category 09: Direct Module 08 network bottleneck & score propagation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    report_id: str
    as_of_date: datetime.date
    module08_report_id: str | None
    findings_by_severity: dict[FindingSeverity, int]
    findings_by_type: dict[FindingType, int]
    findings_by_evidence_classification: dict[NetworkEvidenceClassification, int]
    affected_facilities: tuple[str, ...]
    affected_medicines: tuple[str, ...]
    supplier_concentration_hhi: dict[str, float | None]
    critical_connectivity_links: tuple[str, ...]
    single_route_link_count: int
    systemic_dependency_chains_count: int
    structural_only_count: int
    hypothetical_risk_count: int
    insufficient_evidence_count: int
    findings: tuple[BottleneckFinding, ...]
    pagination: PaginationMeta


class GovernanceAuditReport(BaseModel):
    """Report Category 10: Sanitised Module 06 governance workflow & audit chain verification."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    report_id: str
    as_of_date: datetime.date
    workflow_counts_by_status: dict[str, int]
    approval_count: int
    rejection_count: int
    pending_decisions_count: int
    transfer_decisions_count: int
    procurement_decisions_count: int
    actor_role_distribution: dict[str, int]
    decision_dates: tuple[datetime.date, ...]
    rejection_category_distribution: dict[str, int]
    audit_verification_state: AuditVerificationState
    audit_verified: bool | None
    audit_chain_head_reference: str | None
    audit_last_verified_sequence: int | None
    audit_entries_checked: int
    audit_verification_errors: tuple[str, ...]
    audit_history_available: bool
    governance_disclosure: str


class DataQualityIssueRow(BaseModel):
    """Explicit data-quality or missing-evidence issue row with interpretation impact."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    issue_id: str
    affected_entity: str
    source_module: ReportSourceModule
    issue_type: str
    severity: DataQualitySeverity
    observation_window: str
    impact_on_report_interpretation: str
    suggested_review_action: str


class DataQualityReport(BaseModel):
    """Report Category 11: Comprehensive cross-module data completeness & warnings."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    report_id: str
    as_of_date: datetime.date
    total_issues: int
    issues_by_severity: dict[DataQualitySeverity, int]
    issues_by_module: dict[ReportSourceModule, int]
    issues: tuple[DataQualityIssueRow, ...]
    pagination: PaginationMeta


class NarrativeSection(BaseModel):
    """Single evidence-grounded question/answer block inside ExecutiveNarrative."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    question_number: int
    question: str
    answer: str
    evidence_classification: EpistemicClassification
    metric_ids: tuple[str, ...]
    source_references: tuple[ReportSourceReference, ...]
    insufficient_evidence: bool
    generation_method: str


class ExecutiveNarrative(BaseModel):
    """Deterministic coordinator narrative answering all 9 mandatory operational questions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    narrative_id: str
    as_of_date: datetime.date
    generation_method: str
    sections: tuple[NarrativeSection, ...]


class PrintReadySection(BaseModel):
    """Accessible, structured table/prose block for print/PDF adapters."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    heading: str
    headers: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    notes: tuple[str, ...] = ()


class PrintReadyReportDocument(BaseModel):
    """Vendor-neutral print-ready document derived strictly from report contracts."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str
    reporting_period: str
    snapshot_date: datetime.date
    report_id: str
    executive_summary: tuple[str, ...]
    sections: tuple[PrintReadySection, ...]
    data_quality_disclosures: tuple[str, ...]
    methodology_notes: tuple[str, ...]
    logical_page_count: int


class RegionalOperationalReport(BaseModel):
    """Unified, immutable Module 09 report bundle reconciling all 11 report categories."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    report_id: str
    report_fingerprint: str
    schema_version: str = EXPORT_JSON_SCHEMA_VERSION
    contract_version: str = MODULE_CONTRACT_VERSION
    engine_name: str = ENGINE_NAME
    engine_version: str = ENGINE_VERSION
    generation_method: str = "DETERMINISTIC"
    snapshot_metadata: ReportSnapshotMetadata
    applied_filter: ReportFilter
    authorised_scope: AuthorisedReportScope | None = None
    active_categories: tuple[ReportCategory, ...]
    executive_overview: ExecutiveOverviewReport
    executive_narrative: ExecutiveNarrative
    facility_report: FacilityPerformanceReport
    medicine_report: MedicinePerformanceReport
    stockout_expiry_report: StockoutExpiryReport
    redistribution_report: RedistributionPerformanceReport
    procurement_report: ProcurementPerformanceReport
    supplier_report: SupplierPerformanceReport
    scenario_report: ScenarioOperationalReport
    network_report: NetworkVulnerabilityReport
    governance_report: GovernanceAuditReport
    data_quality_report: DataQualityReport
    report_metrics: tuple[ReportMetric, ...]
    print_ready_document: PrintReadyReportDocument
    synthetic_disclaimer: str = (
        "All operational KPIs, forecasts, redistribution proposals, procurement requirements, "
        "and Digital Twin counterfactuals derive strictly from synthetic/simulated data. "
        "Report execution performs zero state mutations."
    )


class MetricDeltaRow(BaseModel):
    """Period-over-period comparison row with zero-denominator safety & explicit polarity."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    domain: str
    metric_name: str
    unit: str
    previous_value: float | None
    current_value: float | None
    absolute_delta: float | None
    percentage_delta: float | None
    polarity: ComparisonPolarity
    assessment: DeltaAssessment
    interpretation_note: str


class HistoricalComparisonReport(BaseModel):
    """Side-by-side comparison across two compatible historical ReportSnapshots."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    comparison_id: str
    previous_report_id: str
    current_report_id: str
    previous_as_of_date: datetime.date
    current_as_of_date: datetime.date
    previous_period: str
    current_period: str
    compatibility_verified: bool
    metric_deltas: tuple[MetricDeltaRow, ...]
    summary: str


class PdfExportResult(BaseModel):
    """Isolated optional PDF adapter response keeping JSON/CSV unaffected when unavailable."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    capability_status: PdfCapabilityStatus
    available: bool
    pdf_bytes: bytes | None
    failure_reason: str | None
    print_ready_document: PrintReadyReportDocument


class CsvExportArtifact(BaseModel):
    """Validated UTF-8 CSV export table protected against spreadsheet formula injection."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    table_type: CsvTableType
    filename: str
    headers: tuple[str, ...]
    row_count: int
    content_utf8: str
