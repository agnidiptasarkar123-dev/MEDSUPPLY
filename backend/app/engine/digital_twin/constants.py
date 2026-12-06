from enum import StrEnum

ENGINE_NAME: str = "medsupply_digital_twin"
ENGINE_VERSION: str = "0.7.0"
SCENARIO_CONTRACT_VERSION: str = "1.0.0"

SOURCE_MODULE_VERSIONS: dict[str, str] = {
    "forecasting": "01",
    "expiry": "02",
    "redistribution": "03",
    "procurement": "04",
    "decision_intelligence": "05",
    "workflow": "06",
}

DEFAULT_SIMULATION_HORIZON_DAYS: int = 30
MAX_SIMULATION_HORIZON_DAYS: int = 90
MIN_SIMULATION_HORIZON_DAYS: int = 1

MAX_FACILITIES: int = 250
MAX_MEDICINES: int = 500
MAX_EVENTS_PER_SCENARIO: int = 200
MAX_INTERVENTIONS_PER_SCENARIO: int = 200
MAX_SCENARIO_COMBINATIONS: int = 20

MAX_DEMAND_MULTIPLIER: float = 10.0
MIN_DEMAND_MULTIPLIER: float = 0.0
MAX_ADDITIONAL_DELAY_DAYS: int = 60
MAX_ADDITIONAL_TRANSIT_DAYS: int = 30
MAX_INVENTORY_REMOVAL_UNITS: int = 1_000_000

CONSERVATION_TOLERANCE: float = 1e-6


class EventKind(StrEnum):
    """Canonical event classification tags for discrete-event ordering and provenance."""

    FACILITY_DISRUPTION = "FACILITY_DISRUPTION"
    TRANSPORT_DISRUPTION = "TRANSPORT_DISRUPTION"
    SUPPLIER_DELAY = "SUPPLIER_DELAY"
    DEMAND_SHOCK = "DEMAND_SHOCK"
    INVENTORY_DISRUPTION = "INVENTORY_DISRUPTION"


class InterventionKind(StrEnum):
    """Hypothetical intervention categories simulated without altering Module 06 state."""

    HYPOTHETICAL_TRANSFER = "HYPOTHETICAL_TRANSFER"
    HYPOTHETICAL_PROCUREMENT = "HYPOTHETICAL_PROCUREMENT"


# Deterministic same-day priority order matching daily Step 1-4 semantics:
# day-start facility/transport conditions -> supplier/inventory adjustments -> demand overlays
EVENT_TYPE_PRIORITY: dict[EventKind, int] = {
    EventKind.FACILITY_DISRUPTION: 10,
    EventKind.TRANSPORT_DISRUPTION: 20,
    EventKind.SUPPLIER_DELAY: 30,
    EventKind.INVENTORY_DISRUPTION: 40,
    EventKind.DEMAND_SHOCK: 50,
}

INTERVENTION_TYPE_PRIORITY: dict[InterventionKind, int] = {
    InterventionKind.HYPOTHETICAL_TRANSFER: 10,
    InterventionKind.HYPOTHETICAL_PROCUREMENT: 20,
}

SENSITIVE_KEY_MARKERS: frozenset[str] = frozenset(
    {"password", "secret", "token", "jwt", "cookie", "csrf", "hash", "session_id"}
)
