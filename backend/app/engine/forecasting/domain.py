import datetime
from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from app.engine.forecasting.constants import (
    DEFAULT_FORECAST_HORIZON_DAYS,
    DEFAULT_SMOOTHING_ALPHA,
)
from app.engine.forecasting.validation import (
    validate_alpha,
    validate_consumption_history,
    validate_date_value,
    validate_forecast_horizon,
    validate_inventory_batches,
    validate_non_empty_text,
    validate_non_negative_finite_float,
    validate_non_negative_int,
)


class Criticality(StrEnum):
    """Clinical criticality classification for a medicine."""

    ESSENTIAL = "essential"
    STANDARD = "standard"


class RiskTier(StrEnum):
    """Stockout risk classification tier derived from days of cover."""

    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    UNKNOWN = "UNKNOWN"


class ConfidenceStatus(StrEnum):
    """Data-quality-informed confidence classification for a forecast."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INSUFFICIENT_DATA = "insufficient_data"


class FacilityInfo(BaseModel):
    """Immutable facility metadata for a forecasting request."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    facility_id: str
    facility_name: str

    @field_validator("facility_id", "facility_name", mode="before")
    @classmethod
    def _check_text(cls, value: object, info: object) -> str:
        field_name = getattr(info, "field_name", "text")
        return validate_non_empty_text(value, str(field_name))


class MedicineInfo(BaseModel):
    """Immutable medicine metadata for a forecasting request."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    medicine_id: str
    medicine_name: str
    unit: str
    criticality: Criticality

    @field_validator("medicine_id", "medicine_name", "unit", mode="before")
    @classmethod
    def _check_text(cls, value: object, info: object) -> str:
        field_name = getattr(info, "field_name", "text")
        return validate_non_empty_text(value, str(field_name))


class DailyConsumptionRecord(BaseModel):
    """Immutable single-day consumption observation."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    date: datetime.date
    units_used: float

    @field_validator("date", mode="before")
    @classmethod
    def _check_date(cls, value: object) -> datetime.date:
        return validate_date_value(value, "date")

    @field_validator("units_used", mode="before")
    @classmethod
    def _check_units_used(cls, value: object) -> float:
        return validate_non_negative_finite_float(value, "units_used")


class InventoryBatch(BaseModel):
    """Immutable inventory batch record with expiry tracking."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    batch_id: str
    quantity: int
    expiry_date: datetime.date

    @field_validator("batch_id", mode="before")
    @classmethod
    def _check_batch_id(cls, value: object) -> str:
        return validate_non_empty_text(value, "batch_id")

    @field_validator("quantity", mode="before")
    @classmethod
    def _check_quantity(cls, value: object) -> int:
        return validate_non_negative_int(value, "quantity")

    @field_validator("expiry_date", mode="before")
    @classmethod
    def _check_expiry_date(cls, value: object) -> datetime.date:
        return validate_date_value(value, "expiry_date")


class ForecastInput(BaseModel):
    """Validated, immutable input contract for forecasting one facility-medicine pair."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    facility: FacilityInfo
    medicine: MedicineInfo
    as_of_date: datetime.date
    consumption_history: tuple[DailyConsumptionRecord, ...] = ()
    inventory_batches: tuple[InventoryBatch, ...] = ()
    forecast_horizon_days: int = DEFAULT_FORECAST_HORIZON_DAYS
    alpha: float = DEFAULT_SMOOTHING_ALPHA

    @field_validator("as_of_date", mode="before")
    @classmethod
    def _check_as_of_date(cls, value: object) -> datetime.date:
        return validate_date_value(value, "as_of_date")

    @field_validator("forecast_horizon_days", mode="before")
    @classmethod
    def _check_horizon(cls, value: object) -> int:
        return validate_forecast_horizon(value)

    @field_validator("alpha", mode="before")
    @classmethod
    def _check_alpha(cls, value: object) -> float:
        return validate_alpha(value)

    @model_validator(mode="after")
    def _validate_collections(self) -> "ForecastInput":
        sorted_history = validate_consumption_history(self.consumption_history, self.as_of_date)
        validated_batches = validate_inventory_batches(self.inventory_batches)
        object.__setattr__(self, "consumption_history", sorted_history)
        object.__setattr__(self, "inventory_batches", validated_batches)
        return self


@dataclass(frozen=True, slots=True)
class InventorySummary:
    """Immutable inventory summary separating usable and expired batches."""

    usable_stock: int
    expired_stock: int
    usable_batch_count: int
    expired_batch_count: int
    total_batch_count: int


@dataclass(frozen=True, slots=True)
class DemandWindowSummary:
    """Immutable summary of the 90-day historical demand window."""

    window_start: datetime.date
    window_end: datetime.date
    expected_days: int
    observed_records: tuple[DailyConsumptionRecord, ...]
    missing_dates: tuple[datetime.date, ...]
    zero_consumption_count: int
    out_of_window_count: int
    global_mean: float | None


@dataclass(frozen=True, slots=True)
class SeasonalityResult:
    """Immutable weekday seasonality factors indexed 0 (Monday) through 6 (Sunday)."""

    weekday_factors: tuple[float, ...]
    weekday_counts: tuple[int, ...]
    fallback_weekdays: tuple[int, ...]
    applied: bool


@dataclass(frozen=True, slots=True)
class SmoothingResult:
    """Immutable Simple Exponential Smoothing output and one-step-ahead residuals."""

    initial_level: float
    final_level: float
    smoothed_levels: tuple[float, ...]
    one_step_forecasts: tuple[float, ...]
    residuals: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class UncertaintyAssessment:
    """Immutable residual uncertainty and data-quality assessment."""

    residual_std: float | None
    residual_count: int
    observation_count: int
    observation_coverage: float
    confidence_status: ConfidenceStatus
    degradation_reasons: tuple[str, ...]


class DailyForecastPoint(BaseModel):
    """Immutable single-day demand prediction with uncertainty bounds."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    forecast_date: datetime.date
    weekday: int
    weekday_name: str
    weekday_factor: float
    predicted_units: float
    lower_prediction_bound: float
    upper_prediction_bound: float


class ReasoningTrace(BaseModel):
    """Structured, deterministic explanation generated from actual calculations."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    inputs_used: str
    historical_period: str
    usable_inventory_calculation: str
    smoothing_alpha: str
    weekday_adjustment_method: str
    forecast_daily_demand: str
    confidence_interval_methodology: str
    days_of_cover_formula: str
    risk_threshold_applied: str
    predicted_stockout_date: str
    data_quality_warnings: tuple[str, ...]


class ForecastResponse(BaseModel):
    """Strongly typed output contract consumed by downstream MedSupply modules."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    facility_id: str
    facility_name: str
    medicine_id: str
    medicine_name: str
    unit: str
    criticality: Criticality
    as_of_date: datetime.date
    usable_stock: int
    expired_stock: int
    forecast_daily_demand: float | None
    demand_std: float | None
    demand_lower_bound: float | None
    demand_upper_bound: float | None
    days_of_cover: float | None
    predicted_stockout_date: datetime.date | None
    risk_tier: RiskTier
    observation_count: int
    observation_coverage: float
    confidence_status: ConfidenceStatus
    data_quality_warnings: tuple[str, ...]
    forecast_horizon_days: int
    daily_forecasts: tuple[DailyForecastPoint, ...]
    reasoning_trace: ReasoningTrace
