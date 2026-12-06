import datetime

import pytest
from app.engine.digital_twin import (
    DigitalTwinIsolationError,
    DigitalTwinSnapshot,
    DigitalTwinValidationError,
    SnapshotMetadata,
    WorkflowStateSnapshot,
    compute_config_fingerprint,
    compute_deterministic_run_id,
    compute_scenario_fingerprint,
    compute_snapshot_fingerprint,
    create_digital_twin_snapshot,
    run_scenario_simulation,
    verify_no_sensitive_fields_in_payload,
)
from app.engine.digital_twin.scenario import SimulationConfiguration
from app.engine.expiry.domain import ExpiryBatch
from app.engine.forecasting.domain import Criticality
from app.engine.redistribution.domain import TransitLink
from pydantic import ValidationError
from tests.engine.digital_twin.helpers import (
    AS_OF,
    make_forecast_response,
    make_scenario,
    make_standard_two_facility_snapshot,
)


def test_snapshot_creation_fingerprint_determinism_and_permutation_invariance() -> None:
    s1 = make_standard_two_facility_snapshot()
    # Build identical snapshot with shuffled input tuples
    s2 = create_digital_twin_snapshot(
        snapshot_id=s1.metadata.snapshot_id,
        as_of_date=s1.metadata.as_of_date,
        source_version=s1.metadata.source_version,
        simulator_seed=s1.metadata.simulator_seed,
        facilities=tuple(reversed(s1.facilities)),
        medicines=s1.medicines,
        batches=tuple(reversed(s1.batches)),
        forecasts=tuple(reversed(s1.forecasts)),
        consumption_histories=tuple(reversed(s1.consumption_histories)),
        transit_links=s1.transit_links,
        suppliers=s1.suppliers,
        inbound_shipments=tuple(reversed(s1.inbound_shipments)),
        workflow_states=s1.workflow_states,
        safety_stock_overrides=s1.safety_stock_overrides,
    )
    assert s1.metadata.snapshot_fingerprint != ""
    assert s1.metadata.snapshot_fingerprint == s2.metadata.snapshot_fingerprint
    assert compute_snapshot_fingerprint(s1) == compute_snapshot_fingerprint(s2)

    # Modifying stock, forecast, or transit link changes SHA-256 fingerprint
    s_stock = make_standard_two_facility_snapshot(donor_qty=401)
    assert s_stock.metadata.snapshot_fingerprint != s1.metadata.snapshot_fingerprint

    s_fc = create_digital_twin_snapshot(
        snapshot_id=s1.metadata.snapshot_id,
        as_of_date=AS_OF,
        source_version=s1.metadata.source_version,
        simulator_seed=42,
        facilities=s1.facilities,
        medicines=s1.medicines,
        batches=s1.batches,
        forecasts=(
            s1.forecasts[0],
            make_forecast_response(
                facility_id="FAC-RECV", medicine_id="MED-1", usable_stock=20, daily_units=12.0
            ),
        ),
        transit_links=s1.transit_links,
    )
    assert s_fc.metadata.snapshot_fingerprint != s1.metadata.snapshot_fingerprint

    s_link = create_digital_twin_snapshot(
        snapshot_id=s1.metadata.snapshot_id,
        as_of_date=AS_OF,
        source_version=s1.metadata.source_version,
        simulator_seed=42,
        facilities=s1.facilities,
        medicines=s1.medicines,
        batches=s1.batches,
        forecasts=s1.forecasts,
        transit_links=(
            TransitLink(
                link_id="LNK-D-TO-R",
                from_facility_id="FAC-DONOR",
                to_facility_id="FAC-RECV",
                transit_days=4,
                max_units=100,
            ),
        ),
    )
    assert s_link.metadata.snapshot_fingerprint != s1.metadata.snapshot_fingerprint


def test_deterministic_scenario_and_run_id_reproducibility() -> None:
    snap = make_standard_two_facility_snapshot()
    sc = make_scenario(snap, scenario_id="SCEN-REP", horizon_days=10)
    sc_fp = compute_scenario_fingerprint(sc)
    cfg_fp = compute_config_fingerprint(SimulationConfiguration())
    r1 = compute_deterministic_run_id(
        snapshot_fingerprint=snap.metadata.snapshot_fingerprint,
        scenario_fingerprint=sc_fp,
        configuration_fingerprint=cfg_fp,
    )
    r2 = compute_deterministic_run_id(
        snapshot_fingerprint=snap.metadata.snapshot_fingerprint,
        scenario_fingerprint=sc_fp,
        configuration_fingerprint=cfg_fp,
    )
    assert r1 == r2
    assert r1.startswith("SIMRUN-")

    res1 = run_scenario_simulation(snap, sc)
    res2 = run_scenario_simulation(snap, sc)
    assert res1 == res2


def test_snapshot_validation_rejects_mixed_dates_unknown_refs_and_sensitive_fields() -> None:
    snap = make_standard_two_facility_snapshot()

    with pytest.raises(DigitalTwinIsolationError):
        verify_no_sensitive_fields_in_payload({"snapshot_id": "S1", "password_hash": "leak"})
    verify_no_sensitive_fields_in_payload({"snapshot_id": "S1"})

    with pytest.raises(DigitalTwinValidationError):
        create_digital_twin_snapshot(
            snapshot_id="BAD-EMPTY",
            as_of_date=AS_OF,
            source_version="1.0",
            simulator_seed=1,
            facilities=snap.facilities,
            medicines=snap.medicines,
            batches=snap.batches,
            forecasts=(),
        )

    # Mixed as_of_date in forecast rejected
    mixed_fc = make_forecast_response(
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        as_of_date=AS_OF + datetime.timedelta(days=1),
        usable_stock=20,
    )
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        DigitalTwinSnapshot(
            metadata=snap.metadata,
            facilities=snap.facilities,
            medicines=snap.medicines,
            batches=snap.batches,
            forecasts=(snap.forecasts[0], mixed_fc),
        )

    # Unknown batch facility rejected
    bad_batch = ExpiryBatch(
        batch_id="BAD-B",
        facility_id="FAC-MISSING",
        medicine_id="MED-1",
        quantity=10,
        expiry_date=AS_OF + datetime.timedelta(days=30),
    )
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        DigitalTwinSnapshot(
            metadata=snap.metadata,
            facilities=snap.facilities,
            medicines=snap.medicines,
            batches=(bad_batch,),
            forecasts=snap.forecasts,
        )

    # Unknown workflow batch rejected
    bad_wf = WorkflowStateSnapshot(
        workflow_id="WF-BAD",
        recommendation_type="TRANSFER",
        facility_id="FAC-DONOR",
        to_facility_id="FAC-RECV",
        medicine_id="MED-1",
        batch_id="BATCH-UNKNOWN",
        quantity=10,
        status="PROPOSED",
    )
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        DigitalTwinSnapshot(
            metadata=snap.metadata,
            facilities=snap.facilities,
            medicines=snap.medicines,
            batches=snap.batches,
            forecasts=snap.forecasts,
            workflow_states=(bad_wf,),
        )

    # Metadata window errors
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        SnapshotMetadata(
            snapshot_id="S-BAD",
            as_of_date=AS_OF,
            source_version="1.0",
            simulator_seed=1,
            forecast_coverage_days=5,
            forecast_start_date=AS_OF + datetime.timedelta(days=1),
            forecast_end_date=AS_OF + datetime.timedelta(days=5),
        )
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        SnapshotMetadata(
            snapshot_id="S-BAD-LEN",
            as_of_date=AS_OF,
            source_version="1.0",
            simulator_seed=1,
            forecast_coverage_days=10,
            forecast_start_date=AS_OF,
            forecast_end_date=AS_OF + datetime.timedelta(days=4),
        )
    _ = Criticality


def test_canonical_rounding_handles_nested_mappings_sequences_and_floats() -> None:
    from app.engine.digital_twin.fingerprints import _round_floats, canonicalize_json_value

    nested = {
        "z_tuple": (1.123456789, {"b": [2.987654321, "ok"], "a": None}),
        "a_float": 3.0,
    }
    rounded = _round_floats(nested)
    assert isinstance(rounded, dict)
    serialized = canonicalize_json_value(rounded)
    assert '"a_float":3.0' in serialized
    assert "1.12345679" in serialized
    assert "2.98765432" in serialized
