import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from app.engine.decision_intelligence.domain import (
    EpistemicCategory,
    FactScalar,
    ValueType,
)
from app.engine.digital_twin.domain import (
    DigitalTwinSimulationResult,
    MultiScenarioComparisonResult,
)
from app.engine.digital_twin.snapshot import DigitalTwinSnapshot
from app.engine.expiry.domain import (
    ExpiryBatch,
    ExpiryMedicineInfo,
    FacilityMedicineExpirySummary,
)
from app.engine.forecasting.domain import (
    ConfidenceStatus,
    FacilityInfo,
    ForecastResponse,
    MedicineInfo,
)
from app.engine.network_intelligence.constants import (
    DEFAULT_MAIN_WINDOW_DAYS,
    MAX_ANALYSIS_WINDOW_DAYS,
    MAX_FACILITIES,
    MAX_MEDICINES,
    MAX_OBSERVATION_RECORDS,
    MEDIUM_WINDOW_DAYS,
    MODULE_CONTRACT_VERSION,
    SHARE_SUM_TOLERANCE,
    SHORT_WINDOW_DAYS,
    EdgeType,
    EvidenceClassification,
    FindingSeverity,
    FindingType,
    NodeType,
    ObservationSourceKind,
    ReviewActionCode,
)
from app.engine.network_intelligence.validation import (
    NetworkIntelligenceValidationError,
    ensure_unique_ids,
    validate_date_span,
    validate_date_value,
    validate_finite_float,
    validate_non_negative_int,
    validate_optional_text_id,
    validate_positive_int,
    validate_text_id,
    validate_unit_interval_float,
    verify_no_sensitive_keys,
    verify_no_sensitive_value,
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

ALLOWED_WORKFLOW_STATUSES: frozenset[str] = frozenset(
    {
        "PROPOSED",
        "PENDING",
        "APPROVED",
        "REJECTED",
        "IN_TRANSIT",
        "COMPLETED",
        "REQUIRES_REVIEW",
        "SIMULATED_ORDERED",
        "SIMULATED_RECEIVED",
    }
)


class NetworkSourceModule(StrEnum):
    """Authoritative source module identifiers spanning Modules 01-08."""

    MODULE_01_FORECASTING = "MODULE_01_FORECASTING"
    MODULE_02_EXPIRY = "MODULE_02_EXPIRY"
    MODULE_03_REDISTRIBUTION = "MODULE_03_REDISTRIBUTION"
    MODULE_04_PROCUREMENT = "MODULE_04_PROCUREMENT"
    MODULE_05_DECISION_INTELLIGENCE = "MODULE_05_DECISION_INTELLIGENCE"
    MODULE_06_WORKFLOW = "MODULE_06_WORKFLOW"
    MODULE_07_DIGITAL_TWIN = "MODULE_07_DIGITAL_TWIN"
    MODULE_08_NETWORK_INTELLIGENCE = "MODULE_08_NETWORK_INTELLIGENCE"


class NetworkSnapshotMetadata(BaseModel):
    """Provenance and observation boundary metadata for a regional network snapshot."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    snapshot_id: str
    as_of_date: datetime.date
    observation_start_date: datetime.date
    observation_end_date: datetime.date
    source_fingerprints: dict[str, str]
    source_contract_versions: dict[str, str] = {}
    contract_version: str = MODULE_CONTRACT_VERSION
    snapshot_fingerprint: str = ""

    @field_validator("snapshot_id", "contract_version", mode="before")
    @classmethod
    def _check_texts(cls, value: object, info: object) -> str:
        return validate_text_id(value, str(getattr(info, "field_name", "text")))

    @field_validator("as_of_date", "observation_start_date", "observation_end_date", mode="before")
    @classmethod
    def _check_dates(cls, value: object, info: object) -> datetime.date:
        return validate_date_value(value, str(getattr(info, "field_name", "date")))

    @model_validator(mode="after")
    def _check_metadata(self) -> "NetworkSnapshotMetadata":
        validate_date_span(self.observation_start_date, self.observation_end_date)
        if self.observation_end_date > self.as_of_date:
            raise NetworkIntelligenceValidationError(
                f"observation_end_date ({self.observation_end_date.isoformat()}) cannot exceed "
                f"as_of_date ({self.as_of_date.isoformat()})."
            )
        verify_no_sensitive_keys(self.source_fingerprints)
        verify_no_sensitive_keys(self.source_contract_versions)
        for key, fp in self.source_fingerprints.items():
            cleaned_k = validate_text_id(key, "source_fingerprint_key")
            cleaned_v = validate_text_id(fp, f"source_fingerprint[{cleaned_k}]")
            verify_no_sensitive_value(cleaned_v, cleaned_k)
        return self


class HistoricalInventoryObservation(BaseModel):
    """Single-day historical or simulated stockout/usable-stock observation record."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    observation_id: str
    facility_id: str
    medicine_id: str
    observation_date: datetime.date
    usable_stock: int
    stockout_status: bool
    unmet_demand_units: float = 0.0
    source_record_id: str
    source_kind: ObservationSourceKind = ObservationSourceKind.HISTORICAL_SIMULATED

    @field_validator(
        "observation_id", "facility_id", "medicine_id", "source_record_id", mode="before"
    )
    @classmethod
    def _check_ids(cls, value: object, info: object) -> str:
        return validate_text_id(value, str(getattr(info, "field_name", "identifier")))

    @field_validator("observation_date", mode="before")
    @classmethod
    def _check_obs_date(cls, value: object) -> datetime.date:
        return validate_date_value(value, "observation_date")

    @field_validator("usable_stock", mode="before")
    @classmethod
    def _check_stock(cls, value: object) -> int:
        return validate_non_negative_int(value, "usable_stock")

    @field_validator("unmet_demand_units", mode="before")
    @classmethod
    def _check_unmet(cls, value: object) -> float:
        return validate_finite_float(value, "unmet_demand_units", min_value=0.0)


class SupplierDeliveryObservation(BaseModel):
    """Explicit supplier delivery latency record distinguishing actual vs expected dates."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    observation_id: str
    supplier_id: str
    medicine_id: str
    facility_id: str
    expected_date: datetime.date
    actual_date: datetime.date
    delay_days: int
    quantity_delivered: int
    source_record_id: str
    source_kind: ObservationSourceKind = ObservationSourceKind.HISTORICAL_SIMULATED

    @field_validator(
        "observation_id",
        "supplier_id",
        "medicine_id",
        "facility_id",
        "source_record_id",
        mode="before",
    )
    @classmethod
    def _check_ids(cls, value: object, info: object) -> str:
        return validate_text_id(value, str(getattr(info, "field_name", "identifier")))

    @field_validator("expected_date", "actual_date", mode="before")
    @classmethod
    def _check_dates(cls, value: object, info: object) -> datetime.date:
        return validate_date_value(value, str(getattr(info, "field_name", "date")))

    @field_validator("delay_days", mode="before")
    @classmethod
    def _check_delay(cls, value: object) -> int:
        return validate_non_negative_int(value, "delay_days", max_value=3650)

    @field_validator("quantity_delivered", mode="before")
    @classmethod
    def _check_qty(cls, value: object) -> int:
        return validate_positive_int(value, "quantity_delivered")

    @model_validator(mode="after")
    def _check_delay_consistency(self) -> "SupplierDeliveryObservation":
        computed = max(0, (self.actual_date - self.expected_date).days)
        if self.delay_days != computed:
            raise NetworkIntelligenceValidationError(
                f"SupplierDeliveryObservation {self.observation_id!r} delay_days={self.delay_days} "
                f"does not match date difference {computed}."
            )
        return self


class SupplierSupplyShareRecord(BaseModel):
    """Comparable supplier quantity/share observation enabling valid HHI computation."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    share_id: str
    supplier_id: str
    medicine_id: str
    supply_share: float
    total_units_supplied: int
    observation_start_date: datetime.date
    observation_end_date: datetime.date
    source_record_id: str

    @field_validator("share_id", "supplier_id", "medicine_id", "source_record_id", mode="before")
    @classmethod
    def _check_ids(cls, value: object, info: object) -> str:
        return validate_text_id(value, str(getattr(info, "field_name", "identifier")))

    @field_validator("supply_share", mode="before")
    @classmethod
    def _check_share(cls, value: object) -> float:
        return validate_unit_interval_float(value, "supply_share")

    @field_validator("total_units_supplied", mode="before")
    @classmethod
    def _check_units(cls, value: object) -> int:
        return validate_non_negative_int(value, "total_units_supplied")

    @field_validator("observation_start_date", "observation_end_date", mode="before")
    @classmethod
    def _check_dates(cls, value: object, info: object) -> datetime.date:
        return validate_date_value(value, str(getattr(info, "field_name", "date")))

    @model_validator(mode="after")
    def _check_span(self) -> "SupplierSupplyShareRecord":
        validate_date_span(self.observation_start_date, self.observation_end_date)
        return self


class RouteDisruptionObservation(BaseModel):
    """Historical or simulated-historical observed route disruption event."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    observation_id: str
    transit_link_id: str
    disruption_date: datetime.date
    route_blocked: bool = False
    delay_days: int = 0
    effective_capacity_units: int
    source_record_id: str
    source_kind: ObservationSourceKind = ObservationSourceKind.HISTORICAL_SIMULATED

    @field_validator("observation_id", "transit_link_id", "source_record_id", mode="before")
    @classmethod
    def _check_ids(cls, value: object, info: object) -> str:
        return validate_text_id(value, str(getattr(info, "field_name", "identifier")))

    @field_validator("disruption_date", mode="before")
    @classmethod
    def _check_date(cls, value: object) -> datetime.date:
        return validate_date_value(value, "disruption_date")

    @field_validator("delay_days", "effective_capacity_units", mode="before")
    @classmethod
    def _check_ints(cls, value: object, info: object) -> int:
        return validate_non_negative_int(value, str(getattr(info, "field_name", "value")))


class ExpiryObservationRecord(BaseModel):
    """Observed periodic wastage event distinct from forward Module 02 FEFO projections."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    observation_id: str
    facility_id: str
    medicine_id: str
    batch_id: str
    observation_date: datetime.date
    observed_wastage_units: float
    source_record_id: str
    source_kind: ObservationSourceKind = ObservationSourceKind.HISTORICAL_SIMULATED

    @field_validator(
        "observation_id",
        "facility_id",
        "medicine_id",
        "batch_id",
        "source_record_id",
        mode="before",
    )
    @classmethod
    def _check_ids(cls, value: object, info: object) -> str:
        return validate_text_id(value, str(getattr(info, "field_name", "identifier")))

    @field_validator("observation_date", mode="before")
    @classmethod
    def _check_date(cls, value: object) -> datetime.date:
        return validate_date_value(value, "observation_date")

    @field_validator("observed_wastage_units", mode="before")
    @classmethod
    def _check_wasted(cls, value: object) -> float:
        return validate_finite_float(value, "observed_wastage_units", min_value=0.0)


class SanitisedWorkflowEvent(BaseModel):
    """Privacy-safe read-only Module 06 approval/audit summary free of PII or secrets."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    event_id: str
    workflow_id: str
    recommendation_type: Literal["TRANSFER", "PROCUREMENT"]
    facility_id: str
    to_facility_id: str | None = None
    medicine_id: str
    action: str
    previous_status: str | None = None
    new_status: str
    rejection_category: str | None = None
    event_date: datetime.date

    @field_validator(
        "event_id",
        "workflow_id",
        "facility_id",
        "medicine_id",
        "action",
        "new_status",
        mode="before",
    )
    @classmethod
    def _check_req_ids(cls, value: object, info: object) -> str:
        field_name = str(getattr(info, "field_name", "text"))
        cleaned = validate_text_id(value, field_name)
        verify_no_sensitive_value(cleaned, field_name)
        return cleaned

    @field_validator("to_facility_id", "previous_status", "rejection_category", mode="before")
    @classmethod
    def _check_opt_ids(cls, value: object, info: object) -> str | None:
        field_name = str(getattr(info, "field_name", "text"))
        cleaned = validate_optional_text_id(value, field_name)
        if cleaned is not None:
            verify_no_sensitive_value(cleaned, field_name)
        return cleaned

    @field_validator("event_date", mode="before")
    @classmethod
    def _check_date(cls, value: object) -> datetime.date:
        return validate_date_value(value, "event_date")

    @model_validator(mode="after")
    def _check_statuses(self) -> "SanitisedWorkflowEvent":
        if self.new_status not in ALLOWED_WORKFLOW_STATUSES:
            raise NetworkIntelligenceValidationError(
                f"Unknown workflow new_status {self.new_status!r} in event {self.event_id!r}."
            )
        if (
            self.previous_status is not None
            and self.previous_status not in ALLOWED_WORKFLOW_STATUSES
        ):
            raise NetworkIntelligenceValidationError(
                f"Unknown workflow previous_status {self.previous_status!r} in {self.event_id!r}."
            )
        return self


class NetworkAnalysisSnapshot(BaseModel):
    """Immutable, strictly validated regional snapshot across Modules 01-07."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    metadata: NetworkSnapshotMetadata
    facilities: tuple[RedistributionFacility | FacilityInfo, ...]
    medicines: tuple[ExpiryMedicineInfo | MedicineInfo, ...]
    inventory_observations: tuple[HistoricalInventoryObservation, ...] = ()
    consumption_histories: tuple[HistoricalConsumptionSeries, ...] = ()
    forecasts: tuple[ForecastResponse, ...] = ()
    batches: tuple[ExpiryBatch, ...] = ()
    expiry_summaries: tuple[FacilityMedicineExpirySummary, ...] = ()
    transit_links: tuple[TransitLink, ...] = ()
    redistribution_summaries: tuple[RedistributionSummary, ...] = ()
    suppliers: tuple[SupplierOption, ...] = ()
    supplier_deliveries: tuple[SupplierDeliveryObservation, ...] = ()
    supplier_shares: tuple[SupplierSupplyShareRecord, ...] = ()
    inbound_shipments: tuple[InboundShipment, ...] = ()
    procurement_summaries: tuple[ProcurementNetworkSummary, ...] = ()
    route_disruption_observations: tuple[RouteDisruptionObservation, ...] = ()
    expiry_observations: tuple[ExpiryObservationRecord, ...] = ()
    digital_twin_snapshots: tuple[DigitalTwinSnapshot, ...] = ()
    digital_twin_results: tuple[DigitalTwinSimulationResult, ...] = ()
    digital_twin_comparisons: tuple[MultiScenarioComparisonResult, ...] = ()
    workflow_events: tuple[SanitisedWorkflowEvent, ...] = ()

    @model_validator(mode="after")
    def _validate_cross_references(self) -> "NetworkAnalysisSnapshot":
        as_of = self.metadata.as_of_date
        if not self.facilities or len(self.facilities) > MAX_FACILITIES:
            raise NetworkIntelligenceValidationError(
                f"facilities count must be in [1, {MAX_FACILITIES}], got {len(self.facilities)}."
            )
        if not self.medicines or len(self.medicines) > MAX_MEDICINES:
            raise NetworkIntelligenceValidationError(
                f"medicines count must be in [1, {MAX_MEDICINES}], got {len(self.medicines)}."
            )
        if len(self.inventory_observations) > MAX_OBSERVATION_RECORDS:
            raise NetworkIntelligenceValidationError(
                f"inventory_observations exceeds limit {MAX_OBSERVATION_RECORDS}."
            )

        ensure_unique_ids([f.facility_id for f in self.facilities], "facility_id")
        ensure_unique_ids([m.medicine_id for m in self.medicines], "medicine_id")
        ensure_unique_ids([s.supplier_id for s in self.suppliers], "supplier_id")
        ensure_unique_ids([t.link_id for t in self.transit_links], "link_id")
        ensure_unique_ids([b.batch_id for b in self.batches], "batch_id")
        ensure_unique_ids([s.inbound_id for s in self.inbound_shipments], "inbound_id")
        ensure_unique_ids(
            [o.observation_id for o in self.inventory_observations], "inventory_observation_id"
        )
        ensure_unique_ids(
            [d.observation_id for d in self.supplier_deliveries], "supplier_delivery_id"
        )
        ensure_unique_ids([s.share_id for s in self.supplier_shares], "supplier_share_id")
        ensure_unique_ids(
            [r.observation_id for r in self.route_disruption_observations], "route_observation_id"
        )
        ensure_unique_ids(
            [e.observation_id for e in self.expiry_observations], "expiry_observation_id"
        )
        ensure_unique_ids([w.event_id for w in self.workflow_events], "workflow_event_id")

        fac_ids = {f.facility_id for f in self.facilities}
        med_ids = {m.medicine_id for m in self.medicines}
        sup_ids = {s.supplier_id for s in self.suppliers}
        link_ids = {t.link_id for t in self.transit_links}

        seen_inv_keys: set[tuple[str, str, datetime.date]] = set()
        for inv in self.inventory_observations:
            if inv.facility_id not in fac_ids or inv.medicine_id not in med_ids:
                raise NetworkIntelligenceValidationError(
                    f"Inventory observation {inv.observation_id!r} references unknown entity."
                )
            if inv.observation_date > as_of:
                raise NetworkIntelligenceValidationError(
                    f"Inventory observation {inv.observation_id!r} date "
                    f"{inv.observation_date.isoformat()} exceeds as_of_date {as_of.isoformat()}."
                )
            inv_key = (inv.facility_id, inv.medicine_id, inv.observation_date)
            if inv_key in seen_inv_keys:
                raise NetworkIntelligenceValidationError(
                    f"Duplicate inventory observation for {inv_key}."
                )
            seen_inv_keys.add(inv_key)

        seen_hist_pairs: set[tuple[str, str]] = set()
        for hist in self.consumption_histories:
            if hist.facility_id not in fac_ids or hist.medicine_id not in med_ids:
                raise NetworkIntelligenceValidationError(
                    f"Consumption history ({hist.facility_id}, {hist.medicine_id}) unknown entity."
                )
            pair = (hist.facility_id, hist.medicine_id)
            if pair in seen_hist_pairs:
                raise NetworkIntelligenceValidationError(f"Duplicate consumption history {pair}.")
            seen_hist_pairs.add(pair)
            seen_hist_dates: set[datetime.date] = set()
            for rec in hist.records:
                if rec.date > as_of:
                    raise NetworkIntelligenceValidationError(
                        f"Consumption date {rec.date.isoformat()} exceeds as_of_date."
                    )
                if rec.date in seen_hist_dates:
                    raise NetworkIntelligenceValidationError(
                        f"Duplicate consumption date {rec.date.isoformat()} for {pair}."
                    )
                seen_hist_dates.add(rec.date)

        seen_fc_pairs: set[tuple[str, str]] = set()
        for fc in self.forecasts:
            if fc.facility_id not in fac_ids or fc.medicine_id not in med_ids:
                raise NetworkIntelligenceValidationError(
                    f"Forecast ({fc.facility_id}, {fc.medicine_id}) references unknown entity."
                )
            if fc.as_of_date != as_of:
                raise NetworkIntelligenceValidationError(
                    f"Conflicting snapshot as_of_date in forecast ({fc.facility_id}, "
                    f"{fc.medicine_id}): {fc.as_of_date.isoformat()} vs {as_of.isoformat()}."
                )
            pair = (fc.facility_id, fc.medicine_id)
            if pair in seen_fc_pairs:
                raise NetworkIntelligenceValidationError(f"Duplicate forecast for {pair}.")
            seen_fc_pairs.add(pair)

        for batch in self.batches:
            if batch.facility_id not in fac_ids or batch.medicine_id not in med_ids:
                raise NetworkIntelligenceValidationError(
                    f"Batch {batch.batch_id!r} references unknown facility or medicine."
                )

        seen_exp_pairs: set[tuple[str, str]] = set()
        for exp in self.expiry_summaries:
            if exp.facility_id not in fac_ids or exp.medicine_id not in med_ids:
                raise NetworkIntelligenceValidationError(
                    f"ExpirySummary ({exp.facility_id}, {exp.medicine_id}) unknown entity."
                )
            if exp.as_of_date != as_of:
                raise NetworkIntelligenceValidationError(
                    f"Conflicting as_of_date in expiry summary ({exp.facility_id}, "
                    f"{exp.medicine_id})."
                )
            pair = (exp.facility_id, exp.medicine_id)
            if pair in seen_exp_pairs:
                raise NetworkIntelligenceValidationError(f"Duplicate expiry summary for {pair}.")
            seen_exp_pairs.add(pair)

        for link in self.transit_links:
            if link.from_facility_id not in fac_ids or link.to_facility_id not in fac_ids:
                raise NetworkIntelligenceValidationError(
                    f"TransitLink {link.link_id!r} references unknown facility."
                )

        for sup in self.suppliers:
            if sup.medicine_id not in med_ids:
                raise NetworkIntelligenceValidationError(
                    f"Supplier {sup.supplier_id!r} references unknown medicine {sup.medicine_id!r}."
                )

        for ship in self.inbound_shipments:
            if ship.facility_id not in fac_ids or ship.medicine_id not in med_ids:
                raise NetworkIntelligenceValidationError(
                    f"InboundShipment {ship.inbound_id!r} references unknown entity."
                )

        for deliv in self.supplier_deliveries:
            if (
                deliv.supplier_id not in sup_ids
                or deliv.medicine_id not in med_ids
                or deliv.facility_id not in fac_ids
            ):
                raise NetworkIntelligenceValidationError(
                    f"SupplierDeliveryObservation {deliv.observation_id!r} references unknown ID."
                )
            if deliv.actual_date > as_of:
                raise NetworkIntelligenceValidationError(
                    f"SupplierDeliveryObservation {deliv.observation_id!r} exceeds as_of_date."
                )

        shares_by_med: dict[str, list[SupplierSupplyShareRecord]] = {}
        seen_share_pairs: set[tuple[str, str]] = set()
        for sh in self.supplier_shares:
            if sh.supplier_id not in sup_ids or sh.medicine_id not in med_ids:
                raise NetworkIntelligenceValidationError(
                    f"SupplierSupplyShareRecord {sh.share_id!r} references unknown entity."
                )
            if sh.observation_end_date > as_of:
                raise NetworkIntelligenceValidationError(
                    f"SupplierSupplyShareRecord {sh.share_id!r} end date exceeds as_of_date."
                )
            sp = (sh.supplier_id, sh.medicine_id)
            if sp in seen_share_pairs:
                raise NetworkIntelligenceValidationError(
                    f"Duplicate supplier share entry for {sp}."
                )
            seen_share_pairs.add(sp)
            shares_by_med.setdefault(sh.medicine_id, []).append(sh)

        for med_id, med_shares in shares_by_med.items():
            total_share = sum(s.supply_share for s in med_shares)
            if abs(total_share - 1.0) > SHARE_SUM_TOLERANCE:
                raise NetworkIntelligenceValidationError(
                    f"Supplier supply shares for medicine {med_id!r} sum to {total_share:.6f}, "
                    "expected 1.0."
                )

        for r_obs in self.route_disruption_observations:
            if r_obs.transit_link_id not in link_ids:
                raise NetworkIntelligenceValidationError(
                    f"RouteDisruptionObservation {r_obs.observation_id!r} references unknown link."
                )
            if r_obs.disruption_date > as_of:
                raise NetworkIntelligenceValidationError(
                    f"RouteDisruptionObservation {r_obs.observation_id!r} exceeds as_of_date."
                )

        for e_obs in self.expiry_observations:
            if e_obs.facility_id not in fac_ids or e_obs.medicine_id not in med_ids:
                raise NetworkIntelligenceValidationError(
                    f"ExpiryObservationRecord {e_obs.observation_id!r} references unknown entity."
                )
            if e_obs.observation_date > as_of:
                raise NetworkIntelligenceValidationError(
                    f"ExpiryObservationRecord {e_obs.observation_id!r} exceeds as_of_date."
                )

        for wf in self.workflow_events:
            if wf.facility_id not in fac_ids or wf.medicine_id not in med_ids:
                raise NetworkIntelligenceValidationError(
                    f"SanitisedWorkflowEvent {wf.event_id!r} references unknown entity."
                )
            if wf.to_facility_id is not None and wf.to_facility_id not in fac_ids:
                raise NetworkIntelligenceValidationError(
                    f"SanitisedWorkflowEvent {wf.event_id!r} references unknown to_facility_id."
                )
            if wf.event_date > as_of:
                raise NetworkIntelligenceValidationError(
                    f"SanitisedWorkflowEvent {wf.event_id!r} event_date exceeds as_of_date."
                )

        dt_fp_by_id = {
            dt.metadata.snapshot_id: dt.metadata.snapshot_fingerprint
            for dt in self.digital_twin_snapshots
            if dt.metadata.snapshot_fingerprint
        }
        for dt_snap in self.digital_twin_snapshots:
            if dt_snap.metadata.as_of_date != as_of:
                raise NetworkIntelligenceValidationError(
                    f"DigitalTwinSnapshot {dt_snap.metadata.snapshot_id!r} has conflicting "
                    f"as_of_date {dt_snap.metadata.as_of_date.isoformat()}."
                )
            expected_fp = self.metadata.source_fingerprints.get(
                f"digital_twin:{dt_snap.metadata.snapshot_id}"
            )
            if (
                expected_fp is not None
                and dt_snap.metadata.snapshot_fingerprint
                and expected_fp != dt_snap.metadata.snapshot_fingerprint
            ):
                raise NetworkIntelligenceValidationError(
                    f"Conflicting source fingerprint for DigitalTwinSnapshot "
                    f"{dt_snap.metadata.snapshot_id!r}."
                )
        for dt_res in self.digital_twin_results:
            sid = dt_res.provenance.snapshot_id
            if sid in dt_fp_by_id and dt_fp_by_id[sid] != dt_res.provenance.snapshot_fingerprint:
                raise NetworkIntelligenceValidationError(
                    f"Conflicting DigitalTwinSimulationResult snapshot_fingerprint for {sid!r}."
                )
        for dt_cmp in self.digital_twin_comparisons:
            sid = dt_cmp.snapshot_id
            if sid in dt_fp_by_id and dt_fp_by_id[sid] != dt_cmp.snapshot_fingerprint:
                raise NetworkIntelligenceValidationError(
                    f"Conflicting MultiScenarioComparisonResult fingerprint for {sid!r}."
                )
        return self


class NetworkAnalysisConfig(BaseModel):
    """Centralized, validated thresholds & window parameters for Module 08."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    short_window_days: int = SHORT_WINDOW_DAYS
    medium_window_days: int = MEDIUM_WINDOW_DAYS
    main_window_days: int = DEFAULT_MAIN_WINDOW_DAYS

    min_history_days_for_recurrence: int = 7
    min_coverage_ratio_for_sufficient: float = 0.70
    min_stockout_occurrences_for_recurrence: int = 2
    min_unmet_demand_days_for_recurrence: int = 2
    min_critical_or_high_risk_observations: int = 2
    low_days_of_cover_threshold: float = 5.0

    min_supplier_delivery_observations: int = 3
    min_supplier_delay_occurrences: int = 2
    significant_delay_days_threshold: int = 2
    long_lead_time_days_threshold: int = 14
    high_hhi_threshold: float = 0.50
    critical_hhi_threshold: float = 0.75

    low_link_capacity_ratio_threshold: float = 0.85
    min_route_disruption_occurrences: int = 2
    min_redistribution_rejections_for_pattern: int = 2

    min_expiry_periods_for_hotspot: int = 2
    high_wastage_share_threshold: float = 0.40
    min_demand_trend_observations: int = 14
    sustained_demand_pressure_ratio: float = 1.15
    demand_volatility_cv_threshold: float = 0.35

    @field_validator("short_window_days", "medium_window_days", "main_window_days", mode="before")
    @classmethod
    def _check_windows(cls, value: object, info: object) -> int:
        return validate_positive_int(
            value,
            str(getattr(info, "field_name", "window_days")),
            max_value=MAX_ANALYSIS_WINDOW_DAYS,
        )

    @field_validator(
        "min_history_days_for_recurrence",
        "min_stockout_occurrences_for_recurrence",
        "min_unmet_demand_days_for_recurrence",
        "min_critical_or_high_risk_observations",
        "min_supplier_delivery_observations",
        "min_supplier_delay_occurrences",
        "significant_delay_days_threshold",
        "long_lead_time_days_threshold",
        "min_route_disruption_occurrences",
        "min_redistribution_rejections_for_pattern",
        "min_expiry_periods_for_hotspot",
        "min_demand_trend_observations",
        mode="before",
    )
    @classmethod
    def _check_pos_thresholds(cls, value: object, info: object) -> int:
        return validate_positive_int(value, str(getattr(info, "field_name", "threshold")))

    @field_validator(
        "min_coverage_ratio_for_sufficient",
        "high_hhi_threshold",
        "critical_hhi_threshold",
        "low_link_capacity_ratio_threshold",
        "high_wastage_share_threshold",
        "demand_volatility_cv_threshold",
        mode="before",
    )
    @classmethod
    def _check_unit_thresholds(cls, value: object, info: object) -> float:
        return validate_unit_interval_float(value, str(getattr(info, "field_name", "threshold")))

    @model_validator(mode="after")
    def _check_ordering(self) -> "NetworkAnalysisConfig":
        if not (self.short_window_days <= self.medium_window_days <= self.main_window_days):
            raise NetworkIntelligenceValidationError(
                "Analysis windows must satisfy short_window_days <= medium_window_days "
                "<= main_window_days."
            )
        if self.high_hhi_threshold > self.critical_hhi_threshold:
            raise NetworkIntelligenceValidationError(
                "high_hhi_threshold cannot exceed critical_hhi_threshold."
            )
        return self


class WindowMetrics(BaseModel):
    """Exact calendar-date completeness accounting over an analysis window."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    window_name: str
    window_days: int
    window_start_date: datetime.date
    window_end_date: datetime.date
    expected_observation_count: int
    actual_observation_count: int
    missing_observations: int
    coverage_ratio: float
    earliest_observation_date: datetime.date | None
    latest_observation_date: datetime.date | None


class RecurrenceInfo(BaseModel):
    """Explicit event-count and recurrence verification preventing single-event false claims."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    is_recurring: bool
    recurrence_count: int
    minimum_threshold_required: int
    observation_periods_with_data: int
    recurrence_rate: float | None
    basis: str


class DependencyNodeRef(BaseModel):
    """Typed node inside an explainable regional dependency path or graph."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    node_id: str
    node_type: NodeType
    label: str


class DependencyPathStep(BaseModel):
    """One directed structural or flow step between typed network nodes."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    edge_id: str
    edge_type: EdgeType
    source_node_id: str
    target_node_id: str
    weight: float
    capacity_units: int | None = None
    provenance_ref: str


class NetworkDependencyPath(BaseModel):
    """Explicit evidenced dependency chain supporting systemic or route findings."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    path_id: str
    nodes: tuple[DependencyNodeRef, ...]
    steps: tuple[DependencyPathStep, ...]
    description: str


class ScoreDimensions(BaseModel):
    """Decomposed explainable scoring dimensions without conflating confidence & severity."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    severity: FindingSeverity
    recurrence_score: float
    impact_score: float
    dependency_score: float
    evidence_quality_score: float
    data_completeness_score: float
    normalized_priority_index: float
    severity_cap_applied: bool = False
    scoring_rationale: str


class NetworkEvidenceFact(BaseModel):
    """Module 05-compatible immutable evidence fact anchored to exact source fields."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    fact_id: str
    source_module: NetworkSourceModule
    source_entity_type: str
    source_record_id: str
    facility_id: str
    medicine_id: str
    metric_name: str
    display_label: str
    typed_value: FactScalar
    value_type: ValueType
    unit: str
    as_of_date: datetime.date
    confidence_status: ConfidenceStatus
    source_path: str
    epistemic_category: EpistemicCategory


class NetworkSourceReference(BaseModel):
    """Traceable reference back to an authoritative source entity across Modules 01-08."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_module: NetworkSourceModule
    entity_type: str
    record_id: str
    observation_date: datetime.date | None = None
    source_fingerprint: str | None = None


class ReviewActionItem(BaseModel):
    """Advisory-only coordinator review action; never executes automated operations."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    action_code: ReviewActionCode
    description: str
    requires_data_review: bool = False
    advisory_only: Literal[True] = True


class BottleneckFinding(BaseModel):
    """Complete, deterministic, provenance-backed Module 08 network bottleneck finding."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    finding_id: str
    finding_type: FindingType
    severity: FindingSeverity
    evidence_classification: EvidenceClassification
    title: str
    summary: str
    affected_facility_ids: tuple[str, ...]
    affected_medicine_ids: tuple[str, ...]
    affected_supplier_ids: tuple[str, ...]
    affected_transit_link_ids: tuple[str, ...]
    observation_start_date: datetime.date
    observation_end_date: datetime.date
    raw_metrics: dict[str, float | int | str | bool | None]
    recurrence_information: RecurrenceInfo
    dependency_path: NetworkDependencyPath | None = None
    contributing_factors: tuple[str, ...]
    evidence_facts: tuple[NetworkEvidenceFact, ...]
    source_references: tuple[NetworkSourceReference, ...]
    data_quality_warnings: tuple[str, ...]
    confidence_status: ConfidenceStatus
    recommended_review_actions: tuple[ReviewActionItem, ...]
    score_dimensions: ScoreDimensions


class NetworkDependencySummary(BaseModel):
    """Graph connectivity and dependency concentration metrics across the regional network."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    total_nodes: int
    total_edges: int
    directed_transit_links: int
    connected_facility_pairs: int
    single_route_link_count: int
    critical_connectivity_link_ids: tuple[str, ...]
    isolated_facility_ids: tuple[str, ...]
    network_fragmentation_components: int
    weakly_connected_components: int = 1
    strongly_connected_components: int = 1
    disconnected_components: int = 0
    systemic_risk_finding_count: int


class UnresolvedShortageSummary(BaseModel):
    """Aggregated summary separating historical shortage burden vs current projected risk."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    historical_stockout_events: int
    historical_unmet_demand_units: float
    recurring_shortage_pairs: int
    current_critical_or_high_risk_pairs: int
    redistribution_unresolved_shortage_units: int
    digital_twin_hypothetical_shortage_pairs: int


class ProjectedWastageSummary(BaseModel):
    """Summary separating observed expiry wastage from forward Module 02 FEFO projections."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    observed_expiry_events: int
    observed_wastage_units: float
    projected_network_wastage_units: float
    facility_wastage_shares: dict[str, float | None]
    recurring_expiry_hotspot_pairs: int
    single_period_expiry_exposure_pairs: int


class TransportationVulnerabilitySummary(BaseModel):
    """Summary of directed transit structure, edge-removal impacts, and route delays."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    total_directed_links: int
    links_without_alternatives: int
    critical_bridge_links: int
    low_capacity_links: int
    repeated_historical_disruption_links: int
    digital_twin_hypothetical_disrupted_links: int
    average_shortest_path_days: float | None


class SupplierDependencySummary(BaseModel):
    """Summary of supplier dependencies, HHI availability, and verified delay patterns."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    medicines_with_suppliers: int
    single_supplier_medicines: int
    high_concentration_medicines: int
    unknown_hhi_medicines: int
    hhi_by_medicine: dict[str, float | None]
    repeated_delay_suppliers: int
    long_lead_time_suppliers: int


class DataQualitySummary(BaseModel):
    """Explicit data completeness, missing-evidence, and warning ledger."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    overall_completeness_ratio: float
    expected_pair_days: int
    observed_pair_days: int
    missing_pair_days: int
    facilities_with_insufficient_history: tuple[str, ...]
    medicines_with_unknown_hhi: tuple[str, ...]
    missing_evidence_categories: tuple[str, ...]
    warnings: tuple[str, ...]


class NetworkReasoningTrace(BaseModel):
    """Deterministic explanation ledger detailing report construction and strict separations."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    analysis_rule_summary: str
    window_selection_explanation: str
    epistemic_separation_statement: str
    missing_evidence_impact: str
    graph_methodology: str
    scoring_methodology: str


class NetworkIntelligenceReport(BaseModel):
    """Top-level immutable Module 08 report strictly reconciled against findings."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    report_id: str
    snapshot_id: str
    snapshot_fingerprint: str
    as_of_date: datetime.date
    analysis_window: WindowMetrics
    multi_window_summaries: tuple[WindowMetrics, ...]
    source_fingerprints: dict[str, str]
    facilities_analysed: int
    medicines_analysed: int
    suppliers_analysed: int
    transportation_links_analysed: int
    critical_findings: int
    high_findings: int
    medium_findings: int
    low_findings: int
    structural_only_findings: int
    unknown_findings: int
    affected_facilities: tuple[str, ...]
    affected_medicines: tuple[str, ...]
    network_dependency_summary: NetworkDependencySummary
    unresolved_shortage_summary: UnresolvedShortageSummary
    projected_wastage_summary: ProjectedWastageSummary
    transportation_vulnerability_summary: TransportationVulnerabilitySummary
    supplier_dependency_summary: SupplierDependencySummary
    data_quality_summary: DataQualitySummary
    findings: tuple[BottleneckFinding, ...]
    reasoning_trace: NetworkReasoningTrace
    contract_version: str = MODULE_CONTRACT_VERSION
    simulation_disclaimer: str = (
        "All findings, dependency chains, and review actions are derived deterministically from "
        "simulated synthetic data and require authorised coordinator review. No inventory, "
        "transfer proposals, procurement orders, or audit workflows are modified."
    )

    @model_validator(mode="after")
    def _reconcile_totals(self) -> "NetworkIntelligenceReport":
        counts: dict[FindingSeverity, int] = {sev: 0 for sev in FindingSeverity}
        facs: set[str] = set()
        meds: set[str] = set()
        seen_ids: set[str] = set()
        for f in self.findings:
            if f.finding_id in seen_ids:
                raise NetworkIntelligenceValidationError(
                    f"Duplicate finding_id in report: {f.finding_id!r}."
                )
            seen_ids.add(f.finding_id)
            counts[f.severity] += 1
            facs.update(f.affected_facility_ids)
            meds.update(f.affected_medicine_ids)

        expected = (
            (self.critical_findings, counts[FindingSeverity.CRITICAL], "critical_findings"),
            (self.high_findings, counts[FindingSeverity.HIGH], "high_findings"),
            (self.medium_findings, counts[FindingSeverity.MEDIUM], "medium_findings"),
            (self.low_findings, counts[FindingSeverity.LOW], "low_findings"),
            (
                self.structural_only_findings,
                counts[FindingSeverity.STRUCTURAL_ONLY],
                "structural_only_findings",
            ),
            (self.unknown_findings, counts[FindingSeverity.UNKNOWN], "unknown_findings"),
        )
        for actual_v, calc_v, label in expected:
            if actual_v != calc_v:
                raise NetworkIntelligenceValidationError(
                    f"Report field {label}={actual_v} does not reconcile with findings ({calc_v})."
                )
        if tuple(sorted(facs)) != self.affected_facilities:
            raise NetworkIntelligenceValidationError(
                "Report affected_facilities does not reconcile with findings."
            )
        if tuple(sorted(meds)) != self.affected_medicines:
            raise NetworkIntelligenceValidationError(
                "Report affected_medicines does not reconcile with findings."
            )
        return self


class NetworkComparisonResult(BaseModel):
    """Deterministic side-by-side comparison between baseline/earlier & target network reports."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    comparison_id: str
    baseline_report_id: str
    target_report_id: str
    baseline_as_of_date: datetime.date
    target_as_of_date: datetime.date
    new_finding_ids: tuple[str, ...]
    resolved_finding_ids: tuple[str, ...]
    persistent_finding_ids: tuple[str, ...]
    severity_escalations: tuple[str, ...]
    severity_improvements: tuple[str, ...]
    critical_delta: int
    high_delta: int
    summary: str
