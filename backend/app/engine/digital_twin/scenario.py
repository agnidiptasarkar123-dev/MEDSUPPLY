import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, field_validator

from app.engine.digital_twin.constants import (
    DEFAULT_SIMULATION_HORIZON_DAYS,
    MAX_DEMAND_MULTIPLIER,
    MAX_EVENTS_PER_SCENARIO,
    MAX_INTERVENTIONS_PER_SCENARIO,
    SCENARIO_CONTRACT_VERSION,
)
from app.engine.digital_twin.events import ScenarioEvent
from app.engine.digital_twin.intervention import ScenarioIntervention
from app.engine.digital_twin.validation import (
    DigitalTwinValidationError,
    validate_finite_multiplier,
    validate_horizon_days,
    validate_text_id,
)
from app.engine.forecasting.validation import validate_date_value
from app.engine.procurement.domain import ProcurementConfig
from app.engine.redistribution.domain import RedistributionConfig


class DemandOverlayConflictPolicy(StrEnum):
    """Explicit rule for multiple demand multipliers hitting the same facility-medicine-date."""

    REJECT_CONFLICTS = "REJECT_CONFLICTS"
    MULTIPLICATIVE = "MULTIPLICATIVE"


class SimulationConfiguration(BaseModel):
    """Centralized, bounded configuration governing one Digital Twin simulation execution."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    demand_overlay_conflict_policy: DemandOverlayConflictPolicy = (
        DemandOverlayConflictPolicy.REJECT_CONFLICTS
    )
    max_demand_multiplier: float = MAX_DEMAND_MULTIPLIER
    max_events: int = MAX_EVENTS_PER_SCENARIO
    max_interventions: int = MAX_INTERVENTIONS_PER_SCENARIO
    recalculate_network_intelligence: bool = True
    redistribution_config: RedistributionConfig = RedistributionConfig()
    procurement_config: ProcurementConfig = ProcurementConfig()

    @field_validator("max_demand_multiplier", mode="before")
    @classmethod
    def _check_max_mult(cls, value: object) -> float:
        return validate_finite_multiplier(value, "max_demand_multiplier")


class ScenarioDefinition(BaseModel):
    """Immutable, code-free scenario specification driving a Digital Twin run."""

    model_config = ConfigDict(frozen=True, from_attributes=True, extra="forbid")

    scenario_id: str
    scenario_name: str
    description: str
    base_snapshot_id: str
    base_snapshot_fingerprint: str
    simulation_start_date: datetime.date
    simulation_horizon_days: int = DEFAULT_SIMULATION_HORIZON_DAYS
    events: tuple[ScenarioEvent, ...] = ()
    interventions: tuple[ScenarioIntervention, ...] = ()
    configuration: SimulationConfiguration = SimulationConfiguration()
    created_by_reference: str | None = None
    scenario_version: str = SCENARIO_CONTRACT_VERSION

    @field_validator(
        "scenario_id",
        "scenario_name",
        "description",
        "base_snapshot_id",
        "base_snapshot_fingerprint",
        "scenario_version",
        mode="before",
    )
    @classmethod
    def _check_texts(cls, value: object, info: object) -> str:
        return validate_text_id(value, str(getattr(info, "field_name", "text")))

    @field_validator("created_by_reference", mode="before")
    @classmethod
    def _check_created_by_ref(cls, value: object) -> str | None:
        if value is None:
            return None
        cleaned = validate_text_id(value, "created_by_reference")
        lowered = cleaned.lower()
        if any(marker in lowered for marker in ("bearer ", "eyj", "password", "secret")):
            raise DigitalTwinValidationError(
                "created_by_reference must be a privacy-safe opaque reference, not a credential."
            )
        return cleaned

    @field_validator("simulation_start_date", mode="before")
    @classmethod
    def _check_start_date(cls, value: object) -> datetime.date:
        return validate_date_value(value, "simulation_start_date")

    @field_validator("simulation_horizon_days", mode="before")
    @classmethod
    def _check_horizon(cls, value: object) -> int:
        return validate_horizon_days(value)
