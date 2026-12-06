import hashlib
import json
from collections.abc import Mapping
from typing import TypeGuard

from app.engine.digital_twin.constants import (
    ENGINE_NAME,
    ENGINE_VERSION,
    SCENARIO_CONTRACT_VERSION,
    SOURCE_MODULE_VERSIONS,
)
from app.engine.digital_twin.events import (
    InventoryDisruptionEvent,
    ScenarioEvent,
    SupplierDelayEvent,
)
from app.engine.digital_twin.intervention import (
    HypotheticalTransferIntervention,
    ScenarioIntervention,
)
from app.engine.digital_twin.scenario import ScenarioDefinition, SimulationConfiguration
from app.engine.digital_twin.snapshot import DigitalTwinSnapshot


def canonicalize_json_value(value: object) -> str:
    """Serialize structured JSON-compatible primitives with stable sorted keys and dates."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _is_object_mapping(value: object) -> TypeGuard[Mapping[object, object]]:
    """Narrow runtime mappings cleanly for strict mypy and Pyright compatibility."""
    return isinstance(value, Mapping)


def _is_object_sequence(value: object) -> TypeGuard[list[object] | tuple[object, ...]]:
    """Narrow runtime list/tuple collections cleanly without unresolved generic types."""
    return isinstance(value, (list, tuple))


def _round_floats(obj: object) -> object:
    if isinstance(obj, float):
        return round(obj, 8)
    if _is_object_mapping(obj):
        items: list[tuple[str, object]] = [(str(k), _round_floats(v)) for k, v in obj.items()]
        items.sort(key=lambda pair: pair[0])
        return dict(items)
    if _is_object_sequence(obj):
        return [_round_floats(item) for item in obj]
    return obj


def _event_sort_key(event: ScenarioEvent) -> tuple[str, str, str]:
    if isinstance(event, (SupplierDelayEvent, InventoryDisruptionEvent)):
        dt = event.effective_date.isoformat()
    else:
        dt = event.start_date.isoformat()
    return (dt, event.event_kind.value, event.event_id)


def _intervention_sort_key(item: ScenarioIntervention) -> tuple[str, str, str]:
    if isinstance(item, HypotheticalTransferIntervention):
        return (
            item.scheduled_dispatch_date.isoformat(),
            item.intervention_kind.value,
            item.intervention_id,
        )
    return (
        item.assumed_order_date.isoformat(),
        item.intervention_kind.value,
        item.intervention_id,
    )


def build_canonical_snapshot_payload(snapshot: DigitalTwinSnapshot) -> dict[str, object]:
    """Produce canonical, collection-order-independent dictionary of simulation inputs."""
    meta = snapshot.metadata
    payload: dict[str, object] = {
        "engine_name": ENGINE_NAME,
        "engine_version": ENGINE_VERSION,
        "source_modules": SOURCE_MODULE_VERSIONS,
        "metadata": {
            "snapshot_id": meta.snapshot_id,
            "as_of_date": meta.as_of_date.isoformat(),
            "source_version": meta.source_version,
            "simulator_seed": meta.simulator_seed,
            "forecast_coverage_days": meta.forecast_coverage_days,
            "forecast_start_date": meta.forecast_start_date.isoformat(),
            "forecast_end_date": meta.forecast_end_date.isoformat(),
        },
        "facilities": [
            f.model_dump(mode="json")
            for f in sorted(snapshot.facilities, key=lambda x: x.facility_id)
        ],
        "medicines": [
            m.model_dump(mode="json")
            for m in sorted(snapshot.medicines, key=lambda x: x.medicine_id)
        ],
        "batches": [
            b.model_dump(mode="json")
            for b in sorted(
                snapshot.batches,
                key=lambda x: (x.facility_id, x.medicine_id, x.expiry_date, x.batch_id),
            )
        ],
        "consumption_histories": [
            {
                "facility_id": h.facility_id,
                "medicine_id": h.medicine_id,
                "records": [
                    r.model_dump(mode="json") for r in sorted(h.records, key=lambda rec: rec.date)
                ],
            }
            for h in sorted(
                snapshot.consumption_histories, key=lambda x: (x.facility_id, x.medicine_id)
            )
        ],
        "forecasts": [
            fc.model_dump(mode="json")
            for fc in sorted(snapshot.forecasts, key=lambda x: (x.facility_id, x.medicine_id))
        ],
        "expiry_summaries": [
            exp.model_dump(mode="json")
            for exp in sorted(
                snapshot.expiry_summaries, key=lambda x: (x.facility_id, x.medicine_id)
            )
        ],
        "transit_links": [
            link.model_dump(mode="json")
            for link in sorted(snapshot.transit_links, key=lambda x: x.link_id)
        ],
        "suppliers": [
            sup.model_dump(mode="json")
            for sup in sorted(snapshot.suppliers, key=lambda x: x.supplier_id)
        ],
        "inbound_shipments": [
            ship.model_dump(mode="json")
            for ship in sorted(snapshot.inbound_shipments, key=lambda x: x.inbound_id)
        ],
        "transfer_proposals": [
            prop.model_dump(mode="json")
            for prop in sorted(snapshot.transfer_proposals, key=lambda x: x.proposal_id)
        ],
        "workflow_states": [
            wf.model_dump(mode="json")
            for wf in sorted(snapshot.workflow_states, key=lambda x: x.workflow_id)
        ],
        "safety_stock_overrides": [
            ov.model_dump(mode="json")
            for ov in sorted(
                snapshot.safety_stock_overrides, key=lambda x: (x.facility_id, x.medicine_id)
            )
        ],
    }
    return payload


def compute_snapshot_fingerprint(snapshot: DigitalTwinSnapshot) -> str:
    """Compute canonical SHA-256 fingerprint independent of collection permutation."""
    normalized = _round_floats(build_canonical_snapshot_payload(snapshot))
    serialized = canonicalize_json_value(normalized)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def compute_config_fingerprint(configuration: SimulationConfiguration) -> str:
    """Compute canonical SHA-256 digest of simulation configuration parameters."""
    serialized = canonicalize_json_value(_round_floats(configuration.model_dump(mode="json")))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def compute_scenario_fingerprint(scenario: ScenarioDefinition) -> str:
    """Compute deterministic SHA-256 digest of scenario specification, events, and interventions."""
    payload = {
        "scenario_id": scenario.scenario_id,
        "scenario_name": scenario.scenario_name,
        "description": scenario.description,
        "base_snapshot_id": scenario.base_snapshot_id,
        "base_snapshot_fingerprint": scenario.base_snapshot_fingerprint,
        "simulation_start_date": scenario.simulation_start_date.isoformat(),
        "simulation_horizon_days": scenario.simulation_horizon_days,
        "scenario_version": scenario.scenario_version,
        "contract_version": SCENARIO_CONTRACT_VERSION,
        "configuration": scenario.configuration.model_dump(mode="json"),
        "events": [
            ev.model_dump(mode="json") for ev in sorted(scenario.events, key=_event_sort_key)
        ],
        "interventions": [
            iv.model_dump(mode="json")
            for iv in sorted(scenario.interventions, key=_intervention_sort_key)
        ],
    }
    serialized = canonicalize_json_value(_round_floats(payload))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def compute_deterministic_run_id(
    *,
    snapshot_fingerprint: str,
    scenario_fingerprint: str,
    configuration_fingerprint: str,
) -> str:
    """Create reproducible simulation run identifier strictly without random UUIDs."""
    material = canonicalize_json_value(
        {
            "engine": f"{ENGINE_NAME}:{ENGINE_VERSION}",
            "snapshot_fingerprint": snapshot_fingerprint,
            "scenario_fingerprint": scenario_fingerprint,
            "configuration_fingerprint": configuration_fingerprint,
        }
    )
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:16].upper()
    return f"SIMRUN-{digest}"
