import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from app.engine.digital_twin.constants import (
    MAX_ADDITIONAL_DELAY_DAYS,
    MAX_ADDITIONAL_TRANSIT_DAYS,
    EventKind,
)
from app.engine.digital_twin.validation import (
    DigitalTwinValidationError,
    validate_bounded_non_neg_int,
    validate_bounded_positive_int,
    validate_date_span,
    validate_finite_multiplier,
    validate_text_id,
)
from app.engine.forecasting.validation import validate_date_value


class FacilityDemandBehavior(StrEnum):
    """Explicit demand policy while a facility experiences a disruption."""

    CONTINUE = "CONTINUE"
    SUPPRESS = "SUPPRESS"
    MULTIPLIED = "MULTIPLIED"


class DemandShockEvent(BaseModel):
    """Hypothetical scenario overlay adjusting forecast demand via validated multiplier."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    event_kind: Literal[EventKind.DEMAND_SHOCK] = EventKind.DEMAND_SHOCK
    event_id: str
    facility_id: str
    medicine_id: str
    start_date: datetime.date
    end_date: datetime.date
    demand_multiplier: float

    @field_validator("event_id", "facility_id", "medicine_id", mode="before")
    @classmethod
    def _check_ids(cls, value: object, info: object) -> str:
        return validate_text_id(value, str(getattr(info, "field_name", "identifier")))

    @field_validator("demand_multiplier", mode="before")
    @classmethod
    def _check_multiplier(cls, value: object) -> float:
        return validate_finite_multiplier(value, "demand_multiplier")

    @model_validator(mode="after")
    def _check_dates(self) -> "DemandShockEvent":
        validate_date_span(self.start_date, self.end_date)
        return self


class SupplierDelayEvent(BaseModel):
    """Hypothetical supplier delivery delay applied only to an unreceived shipment."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    event_kind: Literal[EventKind.SUPPLIER_DELAY] = EventKind.SUPPLIER_DELAY
    event_id: str
    supplier_id: str
    inbound_shipment_id: str
    effective_date: datetime.date
    additional_delay_days: int
    supplier_unavailable: bool = False

    @field_validator("event_id", "supplier_id", "inbound_shipment_id", mode="before")
    @classmethod
    def _check_ids(cls, value: object, info: object) -> str:
        return validate_text_id(value, str(getattr(info, "field_name", "identifier")))

    @field_validator("effective_date", mode="before")
    @classmethod
    def _check_effective_date(cls, value: object) -> datetime.date:
        return validate_date_value(value, "effective_date")

    @field_validator("additional_delay_days", mode="before")
    @classmethod
    def _check_delay(cls, value: object) -> int:
        return validate_bounded_non_neg_int(
            value, "additional_delay_days", max_value=MAX_ADDITIONAL_DELAY_DAYS
        )


class FacilityDisruptionEvent(BaseModel):
    """Hypothetical facility outage governing receiving, dispatch, dispensing, and demand."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    event_kind: Literal[EventKind.FACILITY_DISRUPTION] = EventKind.FACILITY_DISRUPTION
    event_id: str
    facility_id: str
    start_date: datetime.date
    end_date: datetime.date
    can_receive_shipments: bool
    can_dispatch_shipments: bool
    dispensing_available: bool
    demand_behavior: FacilityDemandBehavior
    demand_multiplier: float | None = None

    @field_validator("event_id", "facility_id", mode="before")
    @classmethod
    def _check_ids(cls, value: object, info: object) -> str:
        return validate_text_id(value, str(getattr(info, "field_name", "identifier")))

    @field_validator("demand_multiplier", mode="before")
    @classmethod
    def _check_opt_multiplier(cls, value: object) -> float | None:
        if value is None:
            return None
        return validate_finite_multiplier(value, "demand_multiplier")

    @model_validator(mode="after")
    def _check_policy(self) -> "FacilityDisruptionEvent":
        validate_date_span(self.start_date, self.end_date)
        if self.demand_behavior == FacilityDemandBehavior.MULTIPLIED:
            if self.demand_multiplier is None:
                raise DigitalTwinValidationError(
                    "FacilityDisruptionEvent with MULTIPLIED demand_behavior requires "
                    "an explicit demand_multiplier."
                )
        elif self.demand_multiplier is not None:
            raise DigitalTwinValidationError(
                f"demand_multiplier must be None when demand_behavior is {self.demand_behavior}."
            )
        return self


class TransportDisruptionEvent(BaseModel):
    """Hypothetical directed TransitLink outage, delay, or shared capacity reduction."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    event_kind: Literal[EventKind.TRANSPORT_DISRUPTION] = EventKind.TRANSPORT_DISRUPTION
    event_id: str
    transit_link_id: str
    start_date: datetime.date
    end_date: datetime.date
    route_blocked: bool = False
    additional_transit_days: int = 0
    capacity_multiplier: float = 1.0
    affects_in_transit_shipments: bool = False

    @field_validator("event_id", "transit_link_id", mode="before")
    @classmethod
    def _check_ids(cls, value: object, info: object) -> str:
        return validate_text_id(value, str(getattr(info, "field_name", "identifier")))

    @field_validator("additional_transit_days", mode="before")
    @classmethod
    def _check_transit(cls, value: object) -> int:
        return validate_bounded_non_neg_int(
            value, "additional_transit_days", max_value=MAX_ADDITIONAL_TRANSIT_DAYS
        )

    @field_validator("capacity_multiplier", mode="before")
    @classmethod
    def _check_cap_mult(cls, value: object) -> float:
        return validate_finite_multiplier(value, "capacity_multiplier", max_value=1.0)

    @model_validator(mode="after")
    def _check_dates(self) -> "TransportDisruptionEvent":
        validate_date_span(self.start_date, self.end_date)
        return self


class InventoryDisruptionEvent(BaseModel):
    """Hypothetical synthetic reduction in virtual usable stock (never real-world loss)."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    event_kind: Literal[EventKind.INVENTORY_DISRUPTION] = EventKind.INVENTORY_DISRUPTION
    event_id: str
    facility_id: str
    medicine_id: str
    effective_date: datetime.date
    quantity_removed: int
    reason: str
    batch_id: str | None = None
    synthetic_label: str = "SIMULATED_SCENARIO_ADJUSTMENT"

    @field_validator(
        "event_id", "facility_id", "medicine_id", "reason", "synthetic_label", mode="before"
    )
    @classmethod
    def _check_texts(cls, value: object, info: object) -> str:
        return validate_text_id(value, str(getattr(info, "field_name", "text")))

    @field_validator("batch_id", mode="before")
    @classmethod
    def _check_batch(cls, value: object) -> str | None:
        if value is None:
            return None
        return validate_text_id(value, "batch_id")

    @field_validator("effective_date", mode="before")
    @classmethod
    def _check_date(cls, value: object) -> datetime.date:
        return validate_date_value(value, "effective_date")

    @field_validator("quantity_removed", mode="before")
    @classmethod
    def _check_qty(cls, value: object) -> int:
        return validate_bounded_positive_int(value, "quantity_removed")


ScenarioEvent = (
    DemandShockEvent
    | SupplierDelayEvent
    | FacilityDisruptionEvent
    | TransportDisruptionEvent
    | InventoryDisruptionEvent
)
