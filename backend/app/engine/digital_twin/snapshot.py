import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from app.engine.digital_twin.constants import MAX_FACILITIES, MAX_MEDICINES
from app.engine.digital_twin.validation import (
    DigitalTwinIsolationError,
    DigitalTwinValidationError,
    ensure_unique_ids,
    validate_bounded_positive_int,
    validate_text_id,
)
from app.engine.expiry.domain import (
    ExpiryBatch,
    ExpiryMedicineInfo,
    FacilityMedicineExpirySummary,
)
from app.engine.forecasting.domain import ForecastResponse
from app.engine.forecasting.validation import validate_date_value, validate_non_negative_int
from app.engine.procurement.domain import InboundShipment, SupplierOption
from app.engine.redistribution.domain import (
    HistoricalConsumptionSeries,
    RedistributionFacility,
    SafetyStockOverride,
    SafetyStockResult,
    TransferProposal,
    TransitLink,
)


class WorkflowStateSnapshot(BaseModel):
    """Privacy-safe, read-only operational workflow status snapshot from Module 06."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    workflow_id: str
    recommendation_type: Literal["TRANSFER", "PROCUREMENT"]
    facility_id: str
    to_facility_id: str | None = None
    medicine_id: str
    batch_id: str | None = None
    quantity: int
    status: Literal["PROPOSED", "PENDING", "APPROVED", "IN_TRANSIT", "SIMULATED_ORDERED"]

    @field_validator("workflow_id", "facility_id", "medicine_id", mode="before")
    @classmethod
    def _check_ids(cls, value: object, info: object) -> str:
        return validate_text_id(value, str(getattr(info, "field_name", "identifier")))

    @field_validator("to_facility_id", "batch_id", mode="before")
    @classmethod
    def _check_opt_ids(cls, value: object, info: object) -> str | None:
        if value is None:
            return None
        return validate_text_id(value, str(getattr(info, "field_name", "identifier")))

    @field_validator("quantity", mode="before")
    @classmethod
    def _check_qty(cls, value: object) -> int:
        return validate_bounded_positive_int(value, "quantity")


class SnapshotMetadata(BaseModel):
    """Provenance and forecast coverage metadata describing a Digital Twin snapshot."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    snapshot_id: str
    as_of_date: datetime.date
    source_version: str
    simulator_seed: int
    forecast_coverage_days: int
    forecast_start_date: datetime.date
    forecast_end_date: datetime.date
    snapshot_fingerprint: str = ""

    @field_validator("snapshot_id", "source_version", mode="before")
    @classmethod
    def _check_texts(cls, value: object, info: object) -> str:
        return validate_text_id(value, str(getattr(info, "field_name", "text")))

    @field_validator("as_of_date", "forecast_start_date", "forecast_end_date", mode="before")
    @classmethod
    def _check_dates(cls, value: object, info: object) -> datetime.date:
        return validate_date_value(value, str(getattr(info, "field_name", "date")))

    @field_validator("simulator_seed", "forecast_coverage_days", mode="before")
    @classmethod
    def _check_ints(cls, value: object, info: object) -> int:
        return validate_non_negative_int(value, str(getattr(info, "field_name", "value")))

    @model_validator(mode="after")
    def _check_coverage_window(self) -> "SnapshotMetadata":
        if self.forecast_start_date != self.as_of_date:
            raise DigitalTwinValidationError(
                f"forecast_start_date ({self.forecast_start_date.isoformat()}) must equal "
                f"as_of_date ({self.as_of_date.isoformat()})."
            )
        if self.forecast_end_date < self.forecast_start_date:
            raise DigitalTwinValidationError(
                "forecast_end_date cannot precede forecast_start_date."
            )
        expected_days = (self.forecast_end_date - self.forecast_start_date).days + 1
        if self.forecast_coverage_days != expected_days:
            raise DigitalTwinValidationError(
                f"forecast_coverage_days ({self.forecast_coverage_days}) must match inclusive "
                f"window length ({expected_days})."
            )
        return self


class DigitalTwinSnapshot(BaseModel):
    """Validated, immutable synthetic regional planning snapshot reusing Modules 01-06."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    metadata: SnapshotMetadata
    facilities: tuple[RedistributionFacility, ...]
    medicines: tuple[ExpiryMedicineInfo, ...]
    batches: tuple[ExpiryBatch, ...] = ()
    consumption_histories: tuple[HistoricalConsumptionSeries, ...] = ()
    forecasts: tuple[ForecastResponse, ...]
    expiry_summaries: tuple[FacilityMedicineExpirySummary, ...] = ()
    transit_links: tuple[TransitLink, ...] = ()
    suppliers: tuple[SupplierOption, ...] = ()
    inbound_shipments: tuple[InboundShipment, ...] = ()
    transfer_proposals: tuple[TransferProposal, ...] = ()
    workflow_states: tuple[WorkflowStateSnapshot, ...] = ()
    safety_stock_overrides: tuple[SafetyStockOverride, ...] = ()
    safety_stock_results: tuple[SafetyStockResult, ...] = ()

    @model_validator(mode="after")
    def _validate_snapshot(self) -> "DigitalTwinSnapshot":
        as_of = self.metadata.as_of_date
        if not self.facilities or len(self.facilities) > MAX_FACILITIES:
            raise DigitalTwinValidationError(
                f"facilities count must be in [1, {MAX_FACILITIES}], got {len(self.facilities)}."
            )
        if not self.medicines or len(self.medicines) > MAX_MEDICINES:
            raise DigitalTwinValidationError(
                f"medicines count must be in [1, {MAX_MEDICINES}], got {len(self.medicines)}."
            )

        ensure_unique_ids([f.facility_id for f in self.facilities], "facility_id")
        ensure_unique_ids([m.medicine_id for m in self.medicines], "medicine_id")
        ensure_unique_ids([b.batch_id for b in self.batches], "batch_id")
        ensure_unique_ids([t.link_id for t in self.transit_links], "link_id")
        ensure_unique_ids([s.supplier_id for s in self.suppliers], "supplier_id")
        ensure_unique_ids([s.inbound_id for s in self.inbound_shipments], "inbound_id")
        ensure_unique_ids([p.proposal_id for p in self.transfer_proposals], "proposal_id")
        ensure_unique_ids([w.workflow_id for w in self.workflow_states], "workflow_id")

        fac_ids = {f.facility_id for f in self.facilities}
        med_ids = {m.medicine_id for m in self.medicines}
        sup_ids = {s.supplier_id for s in self.suppliers}
        batch_ids = {b.batch_id for b in self.batches}

        for batch in self.batches:
            if batch.facility_id not in fac_ids or batch.medicine_id not in med_ids:
                raise DigitalTwinValidationError(
                    f"Batch {batch.batch_id!r} references unknown facility or medicine."
                )

        if not self.forecasts:
            raise DigitalTwinValidationError("DigitalTwinSnapshot requires at least one forecast.")

        seen_fc: set[tuple[str, str]] = set()
        for fc in self.forecasts:
            if fc.facility_id not in fac_ids or fc.medicine_id not in med_ids:
                raise DigitalTwinValidationError(
                    f"Forecast ({fc.facility_id}, {fc.medicine_id}) references unknown entity."
                )
            if fc.as_of_date != as_of:
                raise DigitalTwinValidationError(
                    f"Mixed snapshot as_of_date: forecast for ({fc.facility_id}, {fc.medicine_id}) "
                    f"has {fc.as_of_date.isoformat()}, expected {as_of.isoformat()}."
                )
            pair = (fc.facility_id, fc.medicine_id)
            if pair in seen_fc:
                raise DigitalTwinValidationError(f"Duplicate forecast for pair {pair}.")
            seen_fc.add(pair)
            cov_end = self.metadata.forecast_end_date
            covered_dates = {p.forecast_date for p in fc.daily_forecasts}
            if (
                self.metadata.forecast_start_date not in covered_dates
                or cov_end not in covered_dates
            ):
                raise DigitalTwinValidationError(
                    f"Forecast for {pair} lacks full snapshot coverage window "
                    f"{as_of.isoformat()}..{cov_end.isoformat()}."
                )

        for exp in self.expiry_summaries:
            if exp.facility_id not in fac_ids or exp.medicine_id not in med_ids:
                raise DigitalTwinValidationError(
                    f"Expiry summary ({exp.facility_id}, {exp.medicine_id}) unknown."
                )
            if exp.as_of_date != as_of:
                raise DigitalTwinValidationError(
                    f"Mixed expiry as_of_date for ({exp.facility_id}, {exp.medicine_id})."
                )

        for link in self.transit_links:
            if link.from_facility_id not in fac_ids or link.to_facility_id not in fac_ids:
                raise DigitalTwinValidationError(
                    f"TransitLink {link.link_id!r} references unknown facility."
                )

        for sup in self.suppliers:
            if sup.medicine_id not in med_ids:
                raise DigitalTwinValidationError(
                    f"Supplier {sup.supplier_id!r} references unknown medicine {sup.medicine_id!r}."
                )

        for ship in self.inbound_shipments:
            if ship.facility_id not in fac_ids or ship.medicine_id not in med_ids:
                raise DigitalTwinValidationError(
                    f"InboundShipment {ship.inbound_id!r} references unknown facility or medicine."
                )

        for prop in self.transfer_proposals:
            if prop.as_of_date != as_of:
                raise DigitalTwinValidationError(
                    f"TransferProposal {prop.proposal_id!r} has mismatched as_of_date."
                )
            if (
                prop.from_facility_id not in fac_ids
                or prop.to_facility_id not in fac_ids
                or prop.medicine_id not in med_ids
            ):
                raise DigitalTwinValidationError(
                    f"TransferProposal {prop.proposal_id!r} references unknown facility/medicine."
                )

        for wf in self.workflow_states:
            if wf.facility_id not in fac_ids or wf.medicine_id not in med_ids:
                raise DigitalTwinValidationError(
                    f"WorkflowStateSnapshot {wf.workflow_id!r} references unknown entity."
                )
            if wf.to_facility_id is not None and wf.to_facility_id not in fac_ids:
                raise DigitalTwinValidationError(
                    f"WorkflowStateSnapshot {wf.workflow_id!r} references unknown to_facility_id."
                )
            if wf.batch_id is not None and wf.batch_id not in batch_ids:
                raise DigitalTwinValidationError(
                    f"WorkflowStateSnapshot {wf.workflow_id!r} references unknown batch "
                    f"{wf.batch_id!r}."
                )

        _ = sup_ids
        return self


def verify_no_sensitive_fields_in_payload(payload: dict[str, object]) -> None:
    """Reject accidental credential or session keys in Digital Twin snapshot metadata."""
    forbidden = {"password", "password_hash", "jwt", "session", "session_id", "token", "secret"}
    lower_keys = {key.lower() for key in payload}
    matched = lower_keys & forbidden
    if matched:
        raise DigitalTwinIsolationError(
            f"DigitalTwinSnapshot cannot store authentication fields: {sorted(matched)}."
        )
