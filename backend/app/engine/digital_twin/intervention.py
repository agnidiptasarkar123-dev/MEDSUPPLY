import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from app.engine.digital_twin.constants import InterventionKind
from app.engine.digital_twin.validation import (
    DigitalTwinValidationError,
    validate_bounded_positive_int,
    validate_text_id,
)
from app.engine.forecasting.validation import validate_date_value, validate_non_negative_int
from app.engine.redistribution.domain import TransferProposal


class HypotheticalTransferIntervention(BaseModel):
    """Virtual redistribution assumption simulated inside isolated state (never Module 06)."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    intervention_kind: Literal[InterventionKind.HYPOTHETICAL_TRANSFER] = (
        InterventionKind.HYPOTHETICAL_TRANSFER
    )
    intervention_id: str
    from_facility_id: str
    to_facility_id: str
    medicine_id: str
    batch_id: str
    link_id: str
    quantity: int
    scheduled_dispatch_date: datetime.date
    source_proposal_id: str | None = None
    hypothetical: Literal[True] = True

    @field_validator(
        "intervention_id",
        "from_facility_id",
        "to_facility_id",
        "medicine_id",
        "batch_id",
        "link_id",
        mode="before",
    )
    @classmethod
    def _check_ids(cls, value: object, info: object) -> str:
        return validate_text_id(value, str(getattr(info, "field_name", "identifier")))

    @field_validator("source_proposal_id", mode="before")
    @classmethod
    def _check_opt_prop_id(cls, value: object) -> str | None:
        if value is None:
            return None
        return validate_text_id(value, "source_proposal_id")

    @field_validator("quantity", mode="before")
    @classmethod
    def _check_quantity(cls, value: object) -> int:
        return validate_bounded_positive_int(value, "quantity")

    @field_validator("scheduled_dispatch_date", mode="before")
    @classmethod
    def _check_dispatch_date(cls, value: object) -> datetime.date:
        return validate_date_value(value, "scheduled_dispatch_date")

    @model_validator(mode="after")
    def _reject_self_transfer(self) -> "HypotheticalTransferIntervention":
        if self.from_facility_id == self.to_facility_id:
            raise DigitalTwinValidationError(
                f"Hypothetical self-transfer is forbidden for {self.from_facility_id!r}."
            )
        return self


class HypotheticalProcurementIntervention(BaseModel):
    """Virtual procurement delivery assumption simulated without creating Module 06 orders."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    intervention_kind: Literal[InterventionKind.HYPOTHETICAL_PROCUREMENT] = (
        InterventionKind.HYPOTHETICAL_PROCUREMENT
    )
    intervention_id: str
    facility_id: str
    medicine_id: str
    supplier_id: str
    quantity: int
    assumed_order_date: datetime.date
    assumed_delivery_date: datetime.date | None = None
    expected_batch_expiry_date: datetime.date | None = None
    guaranteed_min_shelf_life_days: int | None = None
    source_suggestion_id: str | None = None
    hypothetical: Literal[True] = True

    @field_validator("intervention_id", "facility_id", "medicine_id", "supplier_id", mode="before")
    @classmethod
    def _check_ids(cls, value: object, info: object) -> str:
        return validate_text_id(value, str(getattr(info, "field_name", "identifier")))

    @field_validator("source_suggestion_id", mode="before")
    @classmethod
    def _check_opt_sug_id(cls, value: object) -> str | None:
        if value is None:
            return None
        return validate_text_id(value, "source_suggestion_id")

    @field_validator("quantity", mode="before")
    @classmethod
    def _check_qty(cls, value: object) -> int:
        return validate_bounded_positive_int(value, "quantity")

    @field_validator("assumed_order_date", mode="before")
    @classmethod
    def _check_order_date(cls, value: object) -> datetime.date:
        return validate_date_value(value, "assumed_order_date")

    @field_validator("assumed_delivery_date", "expected_batch_expiry_date", mode="before")
    @classmethod
    def _check_opt_dates(cls, value: object, info: object) -> datetime.date | None:
        if value is None:
            return None
        return validate_date_value(value, str(getattr(info, "field_name", "date")))

    @field_validator("guaranteed_min_shelf_life_days", mode="before")
    @classmethod
    def _check_min_sl(cls, value: object) -> int | None:
        if value is None:
            return None
        return validate_non_negative_int(value, "guaranteed_min_shelf_life_days")

    @model_validator(mode="after")
    def _check_dates(self) -> "HypotheticalProcurementIntervention":
        if (
            self.assumed_delivery_date is not None
            and self.assumed_delivery_date < self.assumed_order_date
        ):
            raise DigitalTwinValidationError(
                f"assumed_delivery_date ({self.assumed_delivery_date.isoformat()}) cannot precede "
                f"assumed_order_date ({self.assumed_order_date.isoformat()})."
            )
        if (
            self.expected_batch_expiry_date is not None
            and self.assumed_delivery_date is not None
            and self.expected_batch_expiry_date < self.assumed_delivery_date
        ):
            raise DigitalTwinValidationError(
                "expected_batch_expiry_date cannot precede assumed_delivery_date."
            )
        return self


ScenarioIntervention = HypotheticalTransferIntervention | HypotheticalProcurementIntervention


def transfer_proposal_to_intervention(
    proposal: TransferProposal,
    *,
    intervention_id: str | None = None,
    scheduled_dispatch_date: datetime.date | None = None,
) -> HypotheticalTransferIntervention:
    """Convert a read-only Module 03 ``TransferProposal`` into a hypothetical simulation input."""
    return HypotheticalTransferIntervention(
        intervention_id=intervention_id or f"INT-{proposal.proposal_id}",
        from_facility_id=proposal.from_facility_id,
        to_facility_id=proposal.to_facility_id,
        medicine_id=proposal.medicine_id,
        batch_id=proposal.batch_id,
        link_id=proposal.link_id,
        quantity=proposal.quantity,
        scheduled_dispatch_date=scheduled_dispatch_date or proposal.departure_date,
        source_proposal_id=proposal.proposal_id,
    )
