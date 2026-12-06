import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from app.engine.expiry.domain import ExpiryBatch, ExpiryMedicineInfo
from app.engine.forecasting.domain import (
    ConfidenceStatus,
    DailyConsumptionRecord,
    FacilityInfo,
    ForecastResponse,
)
from app.engine.forecasting.validation import (
    validate_consumption_history,
    validate_date_value,
    validate_non_empty_text,
    validate_non_negative_int,
)
from app.engine.procurement.constants import (
    DEFAULT_MIN_SAFETY_STOCK_OBSERVATIONS,
    DEFAULT_MINIMUM_FORECAST_CONFIDENCE,
    DEFAULT_SAFETY_STOCK_Z_SCORE,
    DEFAULT_TARGET_COVER_DAYS,
    MAX_PROCUREMENT_HORIZON_DAYS,
)
from app.engine.procurement.validation import (
    ProcurementValidationError,
    validate_lead_time_days,
    validate_max_order_quantity,
    validate_moq,
    validate_order_multiple,
    validate_z_score,
)
from app.engine.redistribution.domain import SafetyStockOverride, TransferProposal
from app.engine.redistribution.validation import (
    validate_positive_int,
    validate_unique_identifiers,
)


class InboundStatus(StrEnum):
    """Explicit lifecycle status governing whether inbound stock is committed or conditional."""

    CONFIRMED = "CONFIRMED"
    IN_TRANSIT = "IN_TRANSIT"
    APPROVED = "APPROVED"
    COMPLETED = "COMPLETED"
    PROPOSED = "PROPOSED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    UNCONFIRMED = "UNCONFIRMED"


class InboundSourceType(StrEnum):
    """Origin of an inbound shipment."""

    SUPPLIER_PO = "SUPPLIER_PO"
    INTER_FACILITY_TRANSFER = "INTER_FACILITY_TRANSFER"


class ProcurementAction(StrEnum):
    """Advisory procurement action tier, strictly distinct from Module 01 stockout RiskTier."""

    ORDER_NOW = "ORDER_NOW"
    REVIEW_TRANSFERS_BEFORE_ORDER = "REVIEW_TRANSFERS_BEFORE_ORDER"
    EMERGENCY_REVIEW_REQUIRED = "EMERGENCY_REVIEW_REQUIRED"
    MONITOR = "MONITOR"
    NO_ORDER = "NO_ORDER"
    DATA_REVIEW_REQUIRED = "DATA_REVIEW_REQUIRED"
    PARTIAL_SUPPLY_AVAILABLE = "PARTIAL_SUPPLY_AVAILABLE"


class PostArrivalExpiryRisk(StrEnum):
    """Assessment of whether procured surplus may expire before consumption."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    UNKNOWN = "UNKNOWN"


class SupplierOption(BaseModel):
    """Validated supplier offering and constraint contract for a specific medicine."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    supplier_id: str
    supplier_name: str
    medicine_id: str
    lead_time_days: int
    minimum_order_quantity: int = 0
    order_multiple: int = 1
    maximum_order_quantity: int | None = None
    minimum_shelf_life_on_delivery: int | None = None

    @field_validator("supplier_id", "supplier_name", "medicine_id", mode="before")
    @classmethod
    def _check_text(cls, value: object, info: object) -> str:
        field_name = getattr(info, "field_name", "text")
        return validate_non_empty_text(value, str(field_name))

    @field_validator("lead_time_days", mode="before")
    @classmethod
    def _check_lead_time(cls, value: object) -> int:
        return validate_lead_time_days(value)

    @field_validator("minimum_order_quantity", mode="before")
    @classmethod
    def _check_moq(cls, value: object) -> int:
        return validate_moq(value)

    @field_validator("order_multiple", mode="before")
    @classmethod
    def _check_multiple(cls, value: object) -> int:
        return validate_order_multiple(value)

    @field_validator("minimum_shelf_life_on_delivery", mode="before")
    @classmethod
    def _check_min_shelf_life(cls, value: object) -> int | None:
        if value is None:
            return None
        return validate_non_negative_int(value, "minimum_shelf_life_on_delivery")

    @model_validator(mode="after")
    def _check_max_against_moq(self) -> "SupplierOption":
        _ = validate_max_order_quantity(
            self.maximum_order_quantity,
            minimum_order_quantity=self.minimum_order_quantity,
        )
        return self


class InboundShipment(BaseModel):
    """Validated inbound supply record with explicit commitment status and expiry info."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    inbound_id: str
    facility_id: str
    medicine_id: str
    quantity: int
    expected_arrival_date: datetime.date
    status: InboundStatus
    source_type: InboundSourceType
    expected_batch_expiry_date: datetime.date | None = None
    minimum_shelf_life_on_delivery: int | None = None

    @field_validator("inbound_id", "facility_id", "medicine_id", mode="before")
    @classmethod
    def _check_ids(cls, value: object, info: object) -> str:
        field_name = getattr(info, "field_name", "identifier")
        return validate_non_empty_text(value, str(field_name))

    @field_validator("quantity", mode="before")
    @classmethod
    def _check_quantity(cls, value: object) -> int:
        return validate_positive_int(value, "quantity")

    @field_validator("expected_arrival_date", mode="before")
    @classmethod
    def _check_arrival_date(cls, value: object) -> datetime.date:
        return validate_date_value(value, "expected_arrival_date")

    @field_validator("expected_batch_expiry_date", mode="before")
    @classmethod
    def _check_expiry_date(cls, value: object) -> datetime.date | None:
        if value is None:
            return None
        return validate_date_value(value, "expected_batch_expiry_date")

    @field_validator("minimum_shelf_life_on_delivery", mode="before")
    @classmethod
    def _check_min_sl(cls, value: object) -> int | None:
        if value is None:
            return None
        return validate_non_negative_int(value, "minimum_shelf_life_on_delivery")

    @model_validator(mode="after")
    def _check_expiry_consistency(self) -> "InboundShipment":
        if (
            self.expected_batch_expiry_date is not None
            and self.expected_batch_expiry_date < self.expected_arrival_date
        ):
            raise ProcurementValidationError(
                f"InboundShipment {self.inbound_id!r} expires "
                f"({self.expected_batch_expiry_date.isoformat()}) before expected arrival "
                f"({self.expected_arrival_date.isoformat()})."
            )
        return self


class ProcurementConfig(BaseModel):
    """Centralized, immutable configuration for Module 04 procurement planning."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    target_cover_days: int = DEFAULT_TARGET_COVER_DAYS
    default_z_score: float = DEFAULT_SAFETY_STOCK_Z_SCORE
    min_safety_stock_observations: int = DEFAULT_MIN_SAFETY_STOCK_OBSERVATIONS
    minimum_forecast_confidence: ConfidenceStatus = DEFAULT_MINIMUM_FORECAST_CONFIDENCE
    allow_supplier_splitting: bool = False
    allow_duplicate_supplier_assignments: bool = False
    emergency_escalation_enabled: bool = True
    transfer_review_reduction_threshold_units: int = 1

    @field_validator("target_cover_days", mode="before")
    @classmethod
    def _check_cover_days(cls, value: object) -> int:
        days = validate_positive_int(value, "target_cover_days")
        if days > MAX_PROCUREMENT_HORIZON_DAYS:
            raise ProcurementValidationError(
                f"target_cover_days must be <= {MAX_PROCUREMENT_HORIZON_DAYS}, got {days}."
            )
        return days

    @field_validator("default_z_score", mode="before")
    @classmethod
    def _check_z(cls, value: object) -> float:
        return validate_z_score(value)

    @field_validator("min_safety_stock_observations", mode="before")
    @classmethod
    def _check_min_obs(cls, value: object) -> int:
        obs = validate_non_negative_int(value, "min_safety_stock_observations")
        if obs < 2:
            raise ProcurementValidationError(
                f"min_safety_stock_observations must be >= 2, got {obs}."
            )
        return obs

    @field_validator("transfer_review_reduction_threshold_units", mode="before")
    @classmethod
    def _check_threshold_units(cls, value: object) -> int:
        return validate_positive_int(value, "transfer_review_reduction_threshold_units")


class ProcurementFacilityMedicineInput(BaseModel):
    """Validated snapshot for procuring one medicine at one facility."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    facility: FacilityInfo
    medicine: ExpiryMedicineInfo
    forecast: ForecastResponse
    batches: tuple[ExpiryBatch, ...] = ()
    suppliers: tuple[SupplierOption, ...] = ()
    inbound_shipments: tuple[InboundShipment, ...] = ()
    transfer_proposals: tuple[TransferProposal, ...] = ()
    historical_records: tuple[DailyConsumptionRecord, ...] = ()
    safety_stock_override: SafetyStockOverride | None = None
    explicitly_reserved_stock: int = 0
    config: ProcurementConfig = ProcurementConfig()

    @field_validator("explicitly_reserved_stock", mode="before")
    @classmethod
    def _check_reserved(cls, value: object) -> int:
        return validate_non_negative_int(value, "explicitly_reserved_stock")

    @model_validator(mode="after")
    def _validate_consistency(self) -> "ProcurementFacilityMedicineInput":
        fac_id = self.facility.facility_id
        med_id = self.medicine.medicine_id
        as_of = self.forecast.as_of_date

        if self.forecast.facility_id != fac_id or self.forecast.medicine_id != med_id:
            raise ProcurementValidationError(
                f"Forecast ({self.forecast.facility_id}, {self.forecast.medicine_id}) does not "
                f"match ({fac_id}, {med_id})."
            )

        validate_unique_identifiers([b.batch_id for b in self.batches], "batch_id")
        for batch in self.batches:
            if batch.facility_id != fac_id or batch.medicine_id != med_id:
                raise ProcurementValidationError(
                    f"Batch {batch.batch_id!r} ownership ({batch.facility_id}, "
                    f"{batch.medicine_id}) does not match ({fac_id}, {med_id})."
                )

        if not self.config.allow_duplicate_supplier_assignments:
            validate_unique_identifiers([s.supplier_id for s in self.suppliers], "supplier_id")
        for supplier in self.suppliers:
            if supplier.medicine_id != med_id:
                raise ProcurementValidationError(
                    f"Supplier {supplier.supplier_id!r} medicine {supplier.medicine_id!r} "
                    f"does not match {med_id!r}."
                )

        validate_unique_identifiers([s.inbound_id for s in self.inbound_shipments], "inbound_id")
        for shipment in self.inbound_shipments:
            if shipment.facility_id != fac_id or shipment.medicine_id != med_id:
                raise ProcurementValidationError(
                    f"InboundShipment {shipment.inbound_id!r} ({shipment.facility_id}, "
                    f"{shipment.medicine_id}) does not match ({fac_id}, {med_id})."
                )
            if (
                shipment.status
                in (
                    InboundStatus.CONFIRMED,
                    InboundStatus.IN_TRANSIT,
                    InboundStatus.APPROVED,
                    InboundStatus.PROPOSED,
                )
                and shipment.expected_arrival_date < as_of
            ):
                raise ProcurementValidationError(
                    f"InboundShipment {shipment.inbound_id!r} arrival_date "
                    f"{shipment.expected_arrival_date.isoformat()} precedes as_of_date "
                    f"{as_of.isoformat()}."
                )

        validate_unique_identifiers([p.proposal_id for p in self.transfer_proposals], "proposal_id")
        for prop in self.transfer_proposals:
            if prop.to_facility_id != fac_id or prop.medicine_id != med_id:
                raise ProcurementValidationError(
                    f"TransferProposal {prop.proposal_id!r} target "
                    f"({prop.to_facility_id}, {prop.medicine_id}) does not match "
                    f"({fac_id}, {med_id})."
                )

        if self.historical_records:
            _ = validate_consumption_history(self.historical_records, as_of)

        if self.safety_stock_override is not None and (
            self.safety_stock_override.facility_id != fac_id
            or self.safety_stock_override.medicine_id != med_id
        ):
            raise ProcurementValidationError(
                f"SafetyStockOverride ({self.safety_stock_override.facility_id}, "
                f"{self.safety_stock_override.medicine_id}) does not match ({fac_id}, {med_id})."
            )

        return self


class ProcurementNetworkInput(BaseModel):
    """Validated regional multi-facility, multi-medicine procurement input."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    as_of_date: datetime.date
    items: tuple[ProcurementFacilityMedicineInput, ...]

    @field_validator("as_of_date", mode="before")
    @classmethod
    def _check_date(cls, value: object) -> datetime.date:
        return validate_date_value(value, "as_of_date")

    @model_validator(mode="after")
    def _check_network_consistency(self) -> "ProcurementNetworkInput":
        seen_pairs: set[tuple[str, str]] = set()
        for item in self.items:
            if item.forecast.as_of_date != self.as_of_date:
                raise ProcurementValidationError(
                    f"Item ({item.facility.facility_id}, {item.medicine.medicine_id}) has "
                    f"as_of_date={item.forecast.as_of_date.isoformat()}, expected "
                    f"{self.as_of_date.isoformat()}."
                )
            pair = (item.facility.facility_id, item.medicine.medicine_id)
            if pair in seen_pairs:
                raise ProcurementValidationError(
                    f"Duplicate procurement snapshot for facility-medicine pair {pair}."
                )
            seen_pairs.add(pair)
        return self


class InboundClassificationResult(BaseModel):
    """Categorized inbound supply separating committed receipts from conditional proposals."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    confirmed_supplier_shipments: tuple[InboundShipment, ...]
    approved_transfer_shipments: tuple[InboundShipment, ...]
    proposed_transfer_shipments: tuple[InboundShipment, ...]
    ignored_inbound_ids: tuple[str, ...]
    confirmed_supplier_units_by_arrival: int
    approved_transfer_units_by_arrival: int
    pending_proposed_units_by_arrival: int
    late_committed_units: int
    warnings: tuple[str, ...]


class OrderQuantityCalculation(BaseModel):
    """Output of applying supplier MOQ, order multiples, and maximum caps."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    raw_order_quantity: float
    rounded_after_multiple: int
    final_order_quantity: int
    uncovered_quantity: float
    partial_fulfilment: bool
    moq_enforced: bool
    surplus_over_raw: float
    post_arrival_expiry_risk: PostArrivalExpiryRisk
    warnings: tuple[str, ...]


class ScenarioComparison(BaseModel):
    """Three mandatory procurement scenarios: Baseline, Committed, and Conditional."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    baseline_order_quantity: int | None
    committed_order_quantity: int | None
    conditional_order_quantity: int | None
    approved_transfer_inbound: int
    confirmed_supplier_inbound: int
    pending_proposed_transfer_inbound: int


class RejectedSupplierAlternative(BaseModel):
    """Deterministic record of an alternative supplier not chosen or constrained."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    supplier_id: str
    lead_time_days: int
    reason: str


class ProcurementTraceInputs(BaseModel):
    """Actual numerical inputs in the procurement reasoning trace."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    usable_stock: int
    supplier_lead_time_days: int | None
    target_cover_days: int


class ProcurementTraceCalculations(BaseModel):
    """Actual calculated reorder, projection, and order values in the trace."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    lead_time_demand: float | None
    safety_stock: int | None
    reorder_point: float | None
    target_cover_demand: float | None
    projected_stock_at_arrival: float | None
    raw_order_quantity: float | None
    final_order_quantity: int | None


class ProcurementTraceInbound(BaseModel):
    """Inbound quantities broken down by commitment status."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    confirmed_inbound: int
    approved_transfer_inbound: int
    proposed_transfer_inbound: int


class ProcurementReasoningTrace(BaseModel):
    """Structured, deterministic procurement explanation derived from calculations."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    facility_id: str
    medicine_id: str
    supplier_id: str | None
    inputs: ProcurementTraceInputs
    calculations: ProcurementTraceCalculations
    inbound: ProcurementTraceInbound
    scenarios: ScenarioComparison
    decision: ProcurementAction
    demand_window_explanation: str
    safety_stock_explanation: str
    reorder_and_position_explanation: str
    fefo_projection_explanation: str
    order_rounding_explanation: str
    supplier_constraints_explanation: str
    data_quality_warnings: tuple[str, ...]


class ProcurementSuggestion(BaseModel):
    """Advisory-only procurement suggestion for one facility-medicine snapshot."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    suggestion_id: str
    facility_id: str
    medicine_id: str
    supplier_id: str | None
    as_of_date: datetime.date
    lead_time_days: int | None
    expected_arrival_date: datetime.date | None
    suggested_order_date: datetime.date | None
    latest_feasible_order_date: datetime.date | None
    usable_stock: int
    lead_time_demand: float | None
    safety_stock: int | None
    reorder_point: float | None
    inventory_position: int
    target_cover_demand: float | None
    projected_stock_at_receipt: float | None
    raw_order_quantity: float | None
    final_order_quantity: int | None
    minimum_order_quantity: int | None
    order_multiple: int | None
    maximum_order_quantity: int | None
    uncovered_quantity: float | None
    stockout_before_arrival: bool
    uncovered_demand_before_arrival: float
    post_arrival_expiry_risk: PostArrivalExpiryRisk
    scenarios: ScenarioComparison
    procurement_action: ProcurementAction
    confidence_status: ConfidenceStatus
    reasoning_trace: ProcurementReasoningTrace
    rejected_alternatives: tuple[RejectedSupplierAlternative, ...]


class ProcurementNetworkSummary(BaseModel):
    """Network-wide procurement plan aggregated strictly from individual suggestions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    planning_as_of_date: datetime.date
    facilities_analysed: int
    medicines_analysed: int
    reorder_alert_count: int
    emergency_review_count: int
    total_committed_order_units: int
    total_conditional_order_units: int
    unresolved_shortage_count: int
    data_review_required_count: int
    suggestions: tuple[ProcurementSuggestion, ...]
