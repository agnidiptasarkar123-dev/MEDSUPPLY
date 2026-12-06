import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from app.engine.expiry.constants import (
    DEFAULT_CRITICAL_EXPIRY_DAYS,
    DEFAULT_EXPIRY_WINDOW_DAYS,
    DEFAULT_HIGH_EXPIRY_DAYS,
    DEFAULT_MEDIUM_EXPIRY_DAYS,
    DEFAULT_MIN_TRANSFER_SHELF_LIFE_DAYS,
)
from app.engine.expiry.validation import (
    ExpiryValidationError,
    validate_daily_forecasts,
    validate_expiry_thresholds,
    validate_owned_batches,
)
from app.engine.forecasting.domain import (
    ConfidenceStatus,
    FacilityInfo,
    ForecastResponse,
    InventoryBatch,
    MedicineInfo,
)
from app.engine.forecasting.validation import validate_non_empty_text, validate_non_negative_int


class ExpiryRiskTier(StrEnum):
    """Expiry wastage risk classification, strictly separate from stockout risk tiers."""

    EXPIRED = "EXPIRED"
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    UNKNOWN = "UNKNOWN"


class RecommendationType(StrEnum):
    """Advisory inventory action recommended for a batch."""

    PRIORITISE_USE = "PRIORITISE_USE"
    REVIEW_TRANSFER_OUT = "REVIEW_TRANSFER_OUT"
    REVIEW_SUPPLIER_RETURN = "REVIEW_SUPPLIER_RETURN"
    NO_ACTION = "NO_ACTION"
    DATA_REVIEW_REQUIRED = "DATA_REVIEW_REQUIRED"


class UrgencyLevel(StrEnum):
    """Operational urgency for coordinator review."""

    IMMEDIATE = "IMMEDIATE"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class ExpiryMedicineInfo(MedicineInfo):
    """Medicine metadata extended with transfer minimum shelf-life constraint."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    minimum_remaining_shelf_life_for_transfer: int = DEFAULT_MIN_TRANSFER_SHELF_LIFE_DAYS

    @field_validator("minimum_remaining_shelf_life_for_transfer", mode="before")
    @classmethod
    def _check_min_transfer_shelf_life(cls, value: object) -> int:
        return validate_non_negative_int(value, "minimum_remaining_shelf_life_for_transfer")


class ExpiryBatch(InventoryBatch):
    """Facility- and medicine-owned inventory batch contract reusing Module 01 validation."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    facility_id: str
    medicine_id: str

    @field_validator("facility_id", "medicine_id", mode="before")
    @classmethod
    def _check_ownership_ids(cls, value: object, info: object) -> str:
        field_name = getattr(info, "field_name", "identifier")
        return validate_non_empty_text(value, str(field_name))


class SupplierReturnPolicy(BaseModel):
    """Explicit supplier return eligibility policy; never assumed by default."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    eligible: bool = False
    minimum_days_before_expiry: int = 0
    policy_reference: str | None = None

    @field_validator("minimum_days_before_expiry", mode="before")
    @classmethod
    def _check_min_days(cls, value: object) -> int:
        return validate_non_negative_int(value, "minimum_days_before_expiry")


class ExpiryConfig(BaseModel):
    """Centralized configuration for expiry window detection and FEFO risk classification."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    expiry_window_days: int = DEFAULT_EXPIRY_WINDOW_DAYS
    fefo_enabled: bool = True
    analysis_horizon_days: int | None = None
    critical_days_threshold: int = DEFAULT_CRITICAL_EXPIRY_DAYS
    high_days_threshold: int = DEFAULT_HIGH_EXPIRY_DAYS
    medium_days_threshold: int = DEFAULT_MEDIUM_EXPIRY_DAYS
    include_sensitivity_scenarios: bool = True

    @model_validator(mode="after")
    def _check_config(self) -> "ExpiryConfig":
        if not self.fefo_enabled:
            raise ExpiryValidationError(
                "FEFO must remain enabled; non-FEFO dispensing simulation is unsupported."
            )
        validate_expiry_thresholds(
            expiry_window_days=self.expiry_window_days,
            critical_days=self.critical_days_threshold,
            high_days=self.high_days_threshold,
            medium_days=self.medium_days_threshold,
            analysis_horizon_days=self.analysis_horizon_days,
        )
        return self

    @property
    def effective_horizon_days(self) -> int:
        """Return the inclusive forward horizon days from ``as_of_date``."""
        return (
            self.analysis_horizon_days
            if self.analysis_horizon_days is not None
            else self.expiry_window_days
        )


class ExpiryInput(BaseModel):
    """Validated, immutable snapshot contract for Module 02 expiry analysis."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    facility: FacilityInfo
    medicine: ExpiryMedicineInfo
    batches: tuple[ExpiryBatch, ...] = ()
    forecast: ForecastResponse
    config: ExpiryConfig = ExpiryConfig()
    supplier_return_policy: SupplierReturnPolicy | None = None

    @model_validator(mode="after")
    def _validate_snapshot_consistency(self) -> "ExpiryInput":
        if self.forecast.facility_id != self.facility.facility_id:
            raise ExpiryValidationError(
                f"Forecast facility_id {self.forecast.facility_id!r} does not match "
                f"facility {self.facility.facility_id!r}."
            )
        if self.forecast.medicine_id != self.medicine.medicine_id:
            raise ExpiryValidationError(
                f"Forecast medicine_id {self.forecast.medicine_id!r} does not match "
                f"medicine {self.medicine.medicine_id!r}."
            )
        validated_batches = validate_owned_batches(
            self.batches,
            expected_facility_id=self.facility.facility_id,
            expected_medicine_id=self.medicine.medicine_id,
        )
        _ = validate_daily_forecasts(
            self.forecast.daily_forecasts,
            as_of_date=self.forecast.as_of_date,
        )
        object.__setattr__(self, "batches", validated_batches)
        return self


class BatchConsumptionAllocation(BaseModel):
    """Batch-level consumption allocation recorded on a single simulation date."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    batch_id: str
    expiry_date: datetime.date
    quantity_consumed: float
    remaining_after_consumption: float


class DailySimulationRecord(BaseModel):
    """Daily ledger record capturing FEFO consumption, unmet demand, and expiries."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    forecast_date: datetime.date
    expected_demand: float
    actual_projected_consumption: float
    unmet_demand: float
    inventory_available_before_consumption: float
    inventory_remaining_after_consumption: float
    expired_at_end_of_day: float
    batches_consumed: tuple[BatchConsumptionAllocation, ...]


class BatchSimulationOutcome(BaseModel):
    """Per-batch FEFO simulation outcome across the analysis period."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    batch_id: str
    expiry_date: datetime.date
    original_quantity: int
    is_already_expired: bool
    projected_consumed: float
    projected_wastage: float
    closing_usable_quantity: float


class FEFOProjection(BaseModel):
    """Complete deterministic output of ``simulate_fefo``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    as_of_date: datetime.date
    simulation_start_date: datetime.date
    simulation_end_date: datetime.date
    opening_usable_inventory: int
    already_expired_inventory: int
    total_expected_demand: float
    total_projected_consumption: float
    total_projected_wastage: float
    total_unmet_demand: float
    closing_usable_inventory: float
    batch_outcomes: tuple[BatchSimulationOutcome, ...]
    daily_ledger: tuple[DailySimulationRecord, ...]


class ScenarioWastageRange(BaseModel):
    """Low/Expected/High demand sensitivity wastage estimates."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    available: bool
    low_demand_wastage: float | None
    expected_demand_wastage: float | None
    high_demand_wastage: float | None
    unavailable_reason: str | None
    disclaimer: str = (
        "Scenario sensitivity range derived from Module 01 forecast bounds; "
        "not a calibrated statistical confidence interval for wastage."
    )


class RecommendationSupportingInputs(BaseModel):
    """Immutable numerical evidence backing an advisory batch recommendation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    original_quantity: int
    projected_consumed: float | None
    projected_wastage: float | None
    days_until_expiry: int
    minimum_remaining_shelf_life_for_transfer: int
    supplier_return_eligible: bool


class BatchRecommendation(BaseModel):
    """Deterministic, advisory-only recommendation for a single medicine batch."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    recommendation_id: str
    facility_id: str
    medicine_id: str
    batch_id: str
    recommendation_type: RecommendationType
    affected_quantity: float | None
    urgency: UrgencyLevel
    reason: str
    supporting_inputs: RecommendationSupportingInputs
    assumptions: tuple[str, ...]
    prerequisites: tuple[str, ...]
    expected_outcome: str
    confidence_status: ConfidenceStatus


class BatchTraceInputs(BaseModel):
    """Structured batch snapshot inputs inside a reasoning trace."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    initial_quantity: int
    expiry_date: datetime.date
    as_of_date: datetime.date
    days_until_expiry: int


class BatchReasoningTrace(BaseModel):
    """Structured, deterministic explanation derived from FEFO simulation calculations."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    batch_id: str
    inputs: BatchTraceInputs
    method: str
    forecast_source: str
    forecast_dates_considered: str
    forecast_demand_used: str
    batch_ordering_rule: str
    consumption_allocation: str
    expiry_day_treatment: str
    projected_consumption: float | None
    remaining_at_expiry: float | None
    expiry_risk: ExpiryRiskTier
    recommended_action: RecommendationType
    decision_reason: str
    uncertainty_warnings: tuple[str, ...]


class BatchExpiryResult(BaseModel):
    """Immutable batch-level expiry intelligence response."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    facility_id: str
    facility_name: str
    medicine_id: str
    medicine_name: str
    unit: str
    batch_id: str
    as_of_date: datetime.date
    expiry_date: datetime.date
    days_until_expiry: int
    within_expiry_window: bool
    original_quantity: int
    projected_consumed: float | None
    projected_wastage: float | None
    projected_wastage_percentage: float | None
    closing_usable_quantity: float | None
    expiry_risk: ExpiryRiskTier
    confidence_status: ConfidenceStatus
    recommendation: BatchRecommendation
    data_quality_warnings: tuple[str, ...]
    reasoning_trace: BatchReasoningTrace


class ExpiringBatchAlert(BaseModel):
    """Deterministically sorted summary record for batches approaching expiry."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    facility_id: str
    medicine_id: str
    batch_id: str
    days_until_expiry: int
    expiry_date: datetime.date
    original_quantity: int
    projected_quantity_consumed: float | None
    projected_wastage: float | None
    projected_wastage_percentage: float | None
    expiry_risk: ExpiryRiskTier
    recommendation_type: RecommendationType


class FacilityMedicineExpirySummary(BaseModel):
    """Aggregate facility-medicine expiry intelligence response derived from batch outcomes."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    facility_id: str
    facility_name: str
    medicine_id: str
    medicine_name: str
    unit: str
    as_of_date: datetime.date
    opening_usable_inventory: int
    already_expired_inventory: int
    projected_consumption: float | None
    total_projected_wastage: float | None
    closing_usable_inventory: float | None
    total_unmet_demand: float | None
    wastage_rate: float | None
    expiring_batch_count: int
    at_risk_batch_count: int
    overall_expiry_status: ExpiryRiskTier
    confidence_status: ConfidenceStatus
    simulation_period: tuple[datetime.date, datetime.date]
    sensitivity_scenarios: ScenarioWastageRange
    data_quality_warnings: tuple[str, ...]
    batch_results: tuple[BatchExpiryResult, ...]
