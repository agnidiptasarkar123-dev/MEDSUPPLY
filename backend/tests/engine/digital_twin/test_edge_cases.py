import datetime

import pytest
from app.engine.digital_twin import (
    DailyPairLedger,
    DemandShockEvent,
    DigitalTwinInvariantError,
    DigitalTwinSnapshot,
    DigitalTwinValidationError,
    FacilityDemandBehavior,
    FacilityDisruptionEvent,
    HypotheticalProcurementIntervention,
    HypotheticalTransferIntervention,
    InventoryDisruptionEvent,
    PendingVirtualArrival,
    ScenarioDefinition,
    ScheduledScenarioPlan,
    SimulationConfiguration,
    SnapshotMetadata,
    SupplierDelayEvent,
    TransportDisruptionEvent,
    VirtualSupplyState,
    WorkflowStateSnapshot,
    build_scenario_comparison,
    compare_scenarios,
    create_digital_twin_snapshot,
    execute_simulation_kernel,
    rank_scenario_results,
    run_scenario_simulation,
    validate_and_schedule_scenario,
)
from app.engine.digital_twin.demand_overlay import build_demand_schedule
from app.engine.digital_twin.scenario import DemandOverlayConflictPolicy
from app.engine.digital_twin.validation import (
    ensure_unique_ids,
    validate_bounded_non_neg_int,
    validate_bounded_positive_int,
    validate_date_span,
    validate_finite_multiplier,
    validate_horizon_days,
)
from app.engine.expiry.domain import (
    ExpiryBatch,
    ExpiryConfig,
    ExpiryInput,
    ExpiryMedicineInfo,
)
from app.engine.expiry.service import analyze_facility_medicine_expiry
from app.engine.forecasting.domain import ConfidenceStatus, Criticality, FacilityInfo
from app.engine.procurement.domain import (
    InboundShipment,
    InboundSourceType,
    InboundStatus,
    SupplierOption,
)
from app.engine.redistribution.domain import (
    ConstraintStatus,
    ProposalConstraintChecks,
    ProposalReasonTrace,
    ProposalStatus,
    ProposalTraceCalculations,
    ProposalTraceInputs,
    RedistributionFacility,
    TransferProposal,
    TransitLink,
)
from pydantic import ValidationError
from tests.engine.digital_twin.helpers import (
    AS_OF,
    make_forecast_response,
    make_scenario,
    make_standard_two_facility_snapshot,
)


def test_validation_primitives_events_interventions_and_scenario_guards() -> None:
    with pytest.raises(DigitalTwinValidationError):
        validate_finite_multiplier("bad", "mult")
    with pytest.raises(DigitalTwinValidationError):
        validate_finite_multiplier(99.0, "mult")
    with pytest.raises(DigitalTwinValidationError):
        validate_horizon_days(0)
    with pytest.raises(DigitalTwinValidationError):
        validate_horizon_days(999)
    with pytest.raises(DigitalTwinValidationError):
        validate_bounded_positive_int(True, "qty")
    with pytest.raises(DigitalTwinValidationError):
        validate_bounded_positive_int(0, "qty")
    with pytest.raises(DigitalTwinValidationError):
        validate_bounded_non_neg_int(100, "delay", max_value=30)
    with pytest.raises(DigitalTwinValidationError):
        validate_date_span(AS_OF + datetime.timedelta(days=2), AS_OF)
    with pytest.raises(DigitalTwinValidationError):
        ensure_unique_ids(["A", "A"], "id")

    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        FacilityDisruptionEvent(
            event_id="FD-BAD",
            facility_id="F1",
            start_date=AS_OF,
            end_date=AS_OF,
            can_receive_shipments=True,
            can_dispatch_shipments=True,
            dispensing_available=True,
            demand_behavior=FacilityDemandBehavior.CONTINUE,
            demand_multiplier=1.2,
        )

    inv_ev = InventoryDisruptionEvent(
        event_id="INV-B",
        facility_id="FAC-DONOR",
        medicine_id="MED-1",
        effective_date=AS_OF,
        quantity_removed=5,
        reason="Batch hold",
        batch_id="B-DONOR-1",
    )
    assert inv_ev.batch_id == "B-DONOR-1"

    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        HypotheticalTransferIntervention(
            intervention_id="XSELF",
            from_facility_id="FAC-A",
            to_facility_id="FAC-A",
            medicine_id="MED-1",
            batch_id="B1",
            link_id="L1",
            quantity=10,
            scheduled_dispatch_date=AS_OF,
            source_proposal_id="PROP-1",
        )
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        HypotheticalProcurementIntervention(
            intervention_id="PBAD-1",
            facility_id="FAC-A",
            medicine_id="MED-1",
            supplier_id="SUP-1",
            quantity=10,
            assumed_order_date=AS_OF + datetime.timedelta(days=3),
            assumed_delivery_date=AS_OF,
            source_suggestion_id="SUG-1",
            guaranteed_min_shelf_life_days=90,
        )
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        HypotheticalProcurementIntervention(
            intervention_id="PBAD-2",
            facility_id="FAC-A",
            medicine_id="MED-1",
            supplier_id="SUP-1",
            quantity=10,
            assumed_order_date=AS_OF,
            assumed_delivery_date=AS_OF + datetime.timedelta(days=5),
            expected_batch_expiry_date=AS_OF + datetime.timedelta(days=2),
        )

    snap = make_standard_two_facility_snapshot(horizon_days=14)
    sc_ref = ScenarioDefinition(
        scenario_id="SC-REF",
        scenario_name="Ref test",
        description="Ref test",
        base_snapshot_id=snap.metadata.snapshot_id,
        base_snapshot_fingerprint=snap.metadata.snapshot_fingerprint,
        simulation_start_date=AS_OF,
        simulation_horizon_days=7,
        created_by_reference="COORDINATOR-REF-01",
    )
    assert sc_ref.created_by_reference == "COORDINATOR-REF-01"
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        ScenarioDefinition(
            scenario_id="SC-LEAK",
            scenario_name="Leak test",
            description="Leak test",
            base_snapshot_id=snap.metadata.snapshot_id,
            base_snapshot_fingerprint=snap.metadata.snapshot_fingerprint,
            simulation_start_date=AS_OF,
            created_by_reference="Bearer secret-token",
        )
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        WorkflowStateSnapshot(
            workflow_id="WF-PRC",
            recommendation_type="PROCUREMENT",
            facility_id="FAC-RECV",
            to_facility_id=None,
            medicine_id="MED-1",
            batch_id=None,
            quantity=0,
            status="PENDING",
        )
    # Also test valid procurement workflow snapshot
    wf_ok = WorkflowStateSnapshot(
        workflow_id="WF-PRC-OK",
        recommendation_type="PROCUREMENT",
        facility_id="FAC-RECV",
        to_facility_id=None,
        medicine_id="MED-1",
        batch_id=None,
        quantity=50,
        status="PENDING",
    )
    assert wf_ok.to_facility_id is None


def test_snapshot_validation_complete_error_matrix() -> None:
    snap = make_standard_two_facility_snapshot(horizon_days=14)
    empty_meta = SnapshotMetadata(
        snapshot_id="M1",
        as_of_date=AS_OF,
        source_version="1.0",
        simulator_seed=1,
        forecast_coverage_days=14,
        forecast_start_date=AS_OF,
        forecast_end_date=AS_OF + datetime.timedelta(days=13),
    )

    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        DigitalTwinSnapshot(
            metadata=empty_meta,
            facilities=(),
            medicines=snap.medicines,
            forecasts=snap.forecasts,
        )
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        DigitalTwinSnapshot(
            metadata=empty_meta,
            facilities=snap.facilities,
            medicines=(),
            forecasts=snap.forecasts,
        )
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        DigitalTwinSnapshot(
            metadata=empty_meta,
            facilities=snap.facilities,
            medicines=snap.medicines,
            forecasts=(),
        )
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        create_digital_twin_snapshot(
            snapshot_id="EMPTY-FC-PTS",
            as_of_date=AS_OF,
            source_version="1.0",
            simulator_seed=1,
            facilities=snap.facilities,
            medicines=snap.medicines,
            batches=snap.batches,
            forecasts=(snap.forecasts[0].model_copy(update={"daily_forecasts": ()}),),
        )

    # Forecast unknown fac/med, duplicate pair, insufficient coverage window
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        DigitalTwinSnapshot(
            metadata=empty_meta,
            facilities=snap.facilities,
            medicines=snap.medicines,
            batches=snap.batches,
            forecasts=(make_forecast_response(facility_id="FAC-NOPE", medicine_id="MED-1"),),
        )
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        DigitalTwinSnapshot(
            metadata=empty_meta,
            facilities=snap.facilities,
            medicines=snap.medicines,
            batches=snap.batches,
            forecasts=(snap.forecasts[0], snap.forecasts[0]),
        )
    short_fc = make_forecast_response(
        facility_id="FAC-DONOR", medicine_id="MED-1", horizon_days=5, usable_stock=400
    )
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        DigitalTwinSnapshot(
            metadata=empty_meta,
            facilities=snap.facilities,
            medicines=snap.medicines,
            batches=snap.batches,
            forecasts=(short_fc,),
        )

    # Expiry summary unknown entity & mixed as_of_date
    exp_valid = analyze_facility_medicine_expiry(
        ExpiryInput(
            facility=FacilityInfo(facility_id="FAC-RECV", facility_name="Rural Clinic"),
            medicine=snap.medicines[0],
            batches=(snap.batches[1],),
            forecast=snap.forecasts[1],
            config=ExpiryConfig(expiry_window_days=14),
        )
    )
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        DigitalTwinSnapshot(
            metadata=empty_meta,
            facilities=snap.facilities,
            medicines=snap.medicines,
            batches=snap.batches,
            forecasts=snap.forecasts,
            expiry_summaries=(exp_valid.model_copy(update={"facility_id": "FAC-X"}),),
        )
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        DigitalTwinSnapshot(
            metadata=empty_meta,
            facilities=snap.facilities,
            medicines=snap.medicines,
            batches=snap.batches,
            forecasts=snap.forecasts,
            expiry_summaries=(
                exp_valid.model_copy(update={"as_of_date": AS_OF + datetime.timedelta(days=1)}),
            ),
        )

    # Unknown transit link / supplier medicine / inbound / proposal / workflow entities
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        DigitalTwinSnapshot(
            metadata=empty_meta,
            facilities=snap.facilities,
            medicines=snap.medicines,
            batches=snap.batches,
            forecasts=snap.forecasts,
            transit_links=(
                TransitLink(
                    link_id="L-BAD",
                    from_facility_id="FAC-DONOR",
                    to_facility_id="FAC-NOPE",
                    transit_days=1,
                    max_units=10,
                ),
            ),
        )
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        DigitalTwinSnapshot(
            metadata=empty_meta,
            facilities=snap.facilities,
            medicines=snap.medicines,
            batches=snap.batches,
            forecasts=snap.forecasts,
            suppliers=(
                SupplierOption(
                    supplier_id="S-BAD",
                    supplier_name="Bad",
                    medicine_id="MED-NOPE",
                    lead_time_days=3,
                ),
            ),
        )
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        DigitalTwinSnapshot(
            metadata=empty_meta,
            facilities=snap.facilities,
            medicines=snap.medicines,
            batches=snap.batches,
            forecasts=snap.forecasts,
            inbound_shipments=(
                InboundShipment(
                    inbound_id="IB-BAD",
                    facility_id="FAC-NOPE",
                    medicine_id="MED-1",
                    quantity=10,
                    expected_arrival_date=AS_OF + datetime.timedelta(days=2),
                    status=InboundStatus.CONFIRMED,
                    source_type=InboundSourceType.SUPPLIER_PO,
                ),
            ),
        )

    dummy_prop = TransferProposal(
        proposal_id="P-DUMMY",
        as_of_date=AS_OF + datetime.timedelta(days=1),
        from_facility_id="FAC-DONOR",
        to_facility_id="FAC-RECV",
        medicine_id="MED-1",
        batch_id="B-DONOR-1",
        link_id="LNK-D-TO-R",
        quantity=10,
        transit_days=2,
        departure_date=AS_OF,
        expected_arrival_date=AS_OF + datetime.timedelta(days=2),
        donor_projected_stock_before_transfer=400,
        donor_protected_reserve=80.0,
        donor_remaining_surplus=310,
        receiver_projected_stock_at_arrival=10.0,
        receiver_need=50,
        receiver_risk_before_transfer="CRITICAL",
        receiver_risk_after_proposed_transfer="LOW",
        donor_risk_after_proposed_transfer="LOW",
        donor_batch_expiry_date=AS_OF + datetime.timedelta(days=120),
        remaining_shelf_life_on_arrival=118,
        projected_wastage_avoided=0.0,
        status=ProposalStatus.PROPOSED,
        confidence_status=ConfidenceStatus.HIGH,
        reason_trace=ProposalReasonTrace(
            proposal_id="P-DUMMY",
            medicine_id="MED-1",
            source_facility="FAC-DONOR",
            destination_facility="FAC-RECV",
            inputs=ProposalTraceInputs(
                donor_usable_stock=400,
                donor_safety_stock=15,
                donor_protection_demand=70.0,
                recipient_projected_stock_at_arrival=10.0,
                transit_days=2,
                batch_expiry=AS_OF + datetime.timedelta(days=120),
            ),
            calculations=ProposalTraceCalculations(
                donor_protected_reserve=80.0,
                donor_surplus_before_transfer=320,
                donor_surplus_after_transfer=310,
                receiver_need_at_arrival=50,
                receiver_absorption_capacity=100,
                projected_wastage_avoided=0.0,
            ),
            constraints=ProposalConstraintChecks(
                donor_safety=ConstraintStatus.PASS,
                transit_timing=ConstraintStatus.PASS,
                minimum_shelf_life=ConstraintStatus.PASS,
                link_capacity=ConstraintStatus.PASS,
                receiver_absorption=ConstraintStatus.PASS,
            ),
            decision=ProposalStatus.PROPOSED,
            receiver_selection_reason="ok",
            donor_selection_reason="ok",
            safety_stock_explanation="ok",
            surplus_explanation="ok",
            quantity_derivation="ok",
            transport_feasibility_explanation="ok",
            batch_suitability_explanation="ok",
            wastage_avoidance_explanation="ok",
            rejected_alternatives_summary=(),
        ),
        rejected_alternatives=(),
    )
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        DigitalTwinSnapshot(
            metadata=empty_meta,
            facilities=snap.facilities,
            medicines=snap.medicines,
            batches=snap.batches,
            forecasts=snap.forecasts,
            transfer_proposals=(dummy_prop,),
        )
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        DigitalTwinSnapshot(
            metadata=empty_meta,
            facilities=snap.facilities,
            medicines=snap.medicines,
            batches=snap.batches,
            forecasts=snap.forecasts,
            transfer_proposals=(
                dummy_prop.model_copy(update={"as_of_date": AS_OF, "to_facility_id": "FAC-NOPE"}),
            ),
        )
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        DigitalTwinSnapshot(
            metadata=empty_meta,
            facilities=snap.facilities,
            medicines=snap.medicines,
            batches=snap.batches,
            forecasts=snap.forecasts,
            workflow_states=(
                WorkflowStateSnapshot(
                    workflow_id="W-BADF",
                    recommendation_type="TRANSFER",
                    facility_id="FAC-NOPE",
                    to_facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    quantity=10,
                    status="PROPOSED",
                ),
            ),
        )
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        DigitalTwinSnapshot(
            metadata=empty_meta,
            facilities=snap.facilities,
            medicines=snap.medicines,
            batches=snap.batches,
            forecasts=snap.forecasts,
            workflow_states=(
                WorkflowStateSnapshot(
                    workflow_id="W-BADT",
                    recommendation_type="TRANSFER",
                    facility_id="FAC-DONOR",
                    to_facility_id="FAC-NOPE",
                    medicine_id="MED-1",
                    quantity=10,
                    status="PROPOSED",
                ),
            ),
        )


def test_event_scheduler_complete_validation_matrix() -> None:
    snap = make_standard_two_facility_snapshot(horizon_days=14)

    # Snapshot mismatch checks & start date mismatch & max bounds
    bad_sc_cases = [
        ScenarioDefinition(
            scenario_id="B1",
            scenario_name="B1",
            description="B1",
            base_snapshot_id="WRONG-SNAP",
            base_snapshot_fingerprint=snap.metadata.snapshot_fingerprint,
            simulation_start_date=AS_OF,
        ),
        ScenarioDefinition(
            scenario_id="B2",
            scenario_name="B2",
            description="B2",
            base_snapshot_id=snap.metadata.snapshot_id,
            base_snapshot_fingerprint="wrong-fp",
            simulation_start_date=AS_OF,
        ),
        ScenarioDefinition(
            scenario_id="B3",
            scenario_name="B3",
            description="B3",
            base_snapshot_id=snap.metadata.snapshot_id,
            base_snapshot_fingerprint=snap.metadata.snapshot_fingerprint,
            simulation_start_date=AS_OF + datetime.timedelta(days=1),
        ),
        make_scenario(
            snap,
            events=(
                DemandShockEvent(
                    event_id="E1",
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    start_date=AS_OF,
                    end_date=AS_OF,
                    demand_multiplier=1.2,
                ),
            ),
            configuration=SimulationConfiguration(max_events=0),
        ),
        make_scenario(
            snap,
            interventions=(
                HypotheticalProcurementIntervention(
                    intervention_id="P1",
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    supplier_id="SUP-1",
                    quantity=20,
                    assumed_order_date=AS_OF,
                ),
            ),
            configuration=SimulationConfiguration(max_interventions=0),
        ),
        # DemandShock bad entity / multiplier > max / date out of window
        make_scenario(
            snap,
            events=(
                DemandShockEvent(
                    event_id="E-UNK",
                    facility_id="FAC-NOPE",
                    medicine_id="MED-1",
                    start_date=AS_OF,
                    end_date=AS_OF,
                    demand_multiplier=1.2,
                ),
            ),
        ),
        make_scenario(
            snap,
            events=(
                DemandShockEvent(
                    event_id="E-MAX",
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    start_date=AS_OF,
                    end_date=AS_OF,
                    demand_multiplier=8.0,
                ),
            ),
            configuration=SimulationConfiguration(max_demand_multiplier=2.0),
        ),
        make_scenario(
            snap,
            events=(
                DemandShockEvent(
                    event_id="E-OUT",
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    start_date=AS_OF + datetime.timedelta(days=20),
                    end_date=AS_OF + datetime.timedelta(days=20),
                    demand_multiplier=1.2,
                ),
            ),
            horizon_days=14,
        ),
        # Facility disruption bad entity / window / max mult / overlapping
        make_scenario(
            snap,
            events=(
                FacilityDisruptionEvent(
                    event_id="F-UNK",
                    facility_id="FAC-NOPE",
                    start_date=AS_OF,
                    end_date=AS_OF,
                    can_receive_shipments=True,
                    can_dispatch_shipments=True,
                    dispensing_available=True,
                    demand_behavior=FacilityDemandBehavior.CONTINUE,
                ),
            ),
        ),
        make_scenario(
            snap,
            events=(
                FacilityDisruptionEvent(
                    event_id="F-OUT",
                    facility_id="FAC-RECV",
                    start_date=AS_OF + datetime.timedelta(days=20),
                    end_date=AS_OF + datetime.timedelta(days=20),
                    can_receive_shipments=True,
                    can_dispatch_shipments=True,
                    dispensing_available=True,
                    demand_behavior=FacilityDemandBehavior.CONTINUE,
                ),
            ),
            horizon_days=14,
        ),
        make_scenario(
            snap,
            events=(
                FacilityDisruptionEvent(
                    event_id="F-MAXM",
                    facility_id="FAC-RECV",
                    start_date=AS_OF,
                    end_date=AS_OF,
                    can_receive_shipments=True,
                    can_dispatch_shipments=True,
                    dispensing_available=True,
                    demand_behavior=FacilityDemandBehavior.MULTIPLIED,
                    demand_multiplier=6.0,
                ),
            ),
            configuration=SimulationConfiguration(max_demand_multiplier=2.0),
        ),
        make_scenario(
            snap,
            events=(
                FacilityDisruptionEvent(
                    event_id="F-O1",
                    facility_id="FAC-RECV",
                    start_date=AS_OF,
                    end_date=AS_OF + datetime.timedelta(days=2),
                    can_receive_shipments=True,
                    can_dispatch_shipments=True,
                    dispensing_available=True,
                    demand_behavior=FacilityDemandBehavior.CONTINUE,
                ),
                FacilityDisruptionEvent(
                    event_id="F-O2",
                    facility_id="FAC-RECV",
                    start_date=AS_OF + datetime.timedelta(days=1),
                    end_date=AS_OF + datetime.timedelta(days=3),
                    can_receive_shipments=True,
                    can_dispatch_shipments=True,
                    dispensing_available=True,
                    demand_behavior=FacilityDemandBehavior.CONTINUE,
                ),
            ),
        ),
        # Transport disruption unknown link / outside window / overlapping
        make_scenario(
            snap,
            events=(
                TransportDisruptionEvent(
                    event_id="T-UNK", transit_link_id="LNK-NOPE", start_date=AS_OF, end_date=AS_OF
                ),
            ),
        ),
        make_scenario(
            snap,
            events=(
                TransportDisruptionEvent(
                    event_id="T-OUT",
                    transit_link_id="LNK-D-TO-R",
                    start_date=AS_OF + datetime.timedelta(days=20),
                    end_date=AS_OF + datetime.timedelta(days=20),
                ),
            ),
            horizon_days=14,
        ),
        make_scenario(
            snap,
            events=(
                TransportDisruptionEvent(
                    event_id="T-O1",
                    transit_link_id="LNK-D-TO-R",
                    start_date=AS_OF,
                    end_date=AS_OF + datetime.timedelta(days=2),
                ),
                TransportDisruptionEvent(
                    event_id="T-O2",
                    transit_link_id="LNK-D-TO-R",
                    start_date=AS_OF + datetime.timedelta(days=1),
                    end_date=AS_OF + datetime.timedelta(days=3),
                ),
            ),
        ),
        # Supplier delay bad supplier / inbound / effective_date / duplicate shipment
        make_scenario(
            snap,
            events=(
                SupplierDelayEvent(
                    event_id="S-UNK",
                    supplier_id="SUP-NOPE",
                    inbound_shipment_id="INB-CON-1",
                    effective_date=AS_OF,
                    additional_delay_days=2,
                ),
            ),
        ),
        make_scenario(
            snap,
            events=(
                SupplierDelayEvent(
                    event_id="S-NOIB",
                    supplier_id="SUP-1",
                    inbound_shipment_id="INB-NOPE",
                    effective_date=AS_OF,
                    additional_delay_days=2,
                ),
            ),
        ),
        make_scenario(
            snap,
            events=(
                SupplierDelayEvent(
                    event_id="S-OUT",
                    supplier_id="SUP-1",
                    inbound_shipment_id="INB-CON-1",
                    effective_date=AS_OF + datetime.timedelta(days=20),
                    additional_delay_days=2,
                ),
            ),
            horizon_days=14,
        ),
        make_scenario(
            snap,
            events=(
                SupplierDelayEvent(
                    event_id="S-D1",
                    supplier_id="SUP-1",
                    inbound_shipment_id="INB-CON-1",
                    effective_date=AS_OF,
                    additional_delay_days=2,
                ),
                SupplierDelayEvent(
                    event_id="S-D2",
                    supplier_id="SUP-1",
                    inbound_shipment_id="INB-CON-1",
                    effective_date=AS_OF,
                    additional_delay_days=3,
                ),
            ),
        ),
        # Inventory disruption unknown fac / outside date / bad batch / batch over-removal
        make_scenario(
            snap,
            events=(
                InventoryDisruptionEvent(
                    event_id="I-UNK",
                    facility_id="FAC-NOPE",
                    medicine_id="MED-1",
                    effective_date=AS_OF,
                    quantity_removed=5,
                    reason="bad fac",
                ),
            ),
        ),
        make_scenario(
            snap,
            events=(
                InventoryDisruptionEvent(
                    event_id="I-OUT",
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    effective_date=AS_OF + datetime.timedelta(days=20),
                    quantity_removed=5,
                    reason="out window",
                ),
            ),
            horizon_days=14,
        ),
        make_scenario(
            snap,
            events=(
                InventoryDisruptionEvent(
                    event_id="I-BB",
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    effective_date=AS_OF,
                    quantity_removed=5,
                    reason="wrong batch",
                    batch_id="B-DONOR-1",
                ),
            ),
        ),
        make_scenario(
            snap,
            events=(
                InventoryDisruptionEvent(
                    event_id="I-BOVER",
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    effective_date=AS_OF,
                    quantity_removed=999,
                    reason="exceeds batch",
                    batch_id="B-RECV-1",
                ),
            ),
        ),
        # Transfer intervention unknown fac/med/link/batch/date & procurement constraints
        make_scenario(
            snap,
            interventions=(
                HypotheticalTransferIntervention(
                    intervention_id="XT-UF",
                    from_facility_id="FAC-NOPE",
                    to_facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    batch_id="B-DONOR-1",
                    link_id="LNK-D-TO-R",
                    quantity=10,
                    scheduled_dispatch_date=AS_OF,
                ),
            ),
        ),
        make_scenario(
            snap,
            interventions=(
                HypotheticalTransferIntervention(
                    intervention_id="XT-UM",
                    from_facility_id="FAC-DONOR",
                    to_facility_id="FAC-RECV",
                    medicine_id="MED-NOPE",
                    batch_id="B-DONOR-1",
                    link_id="LNK-D-TO-R",
                    quantity=10,
                    scheduled_dispatch_date=AS_OF,
                ),
            ),
        ),
        make_scenario(
            snap,
            interventions=(
                HypotheticalTransferIntervention(
                    intervention_id="XT-UL",
                    from_facility_id="FAC-DONOR",
                    to_facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    batch_id="B-DONOR-1",
                    link_id="LNK-NOPE",
                    quantity=10,
                    scheduled_dispatch_date=AS_OF,
                ),
            ),
        ),
        make_scenario(
            snap,
            interventions=(
                HypotheticalTransferIntervention(
                    intervention_id="XT-UB",
                    from_facility_id="FAC-DONOR",
                    to_facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    batch_id="B-NOPE",
                    link_id="LNK-D-TO-R",
                    quantity=10,
                    scheduled_dispatch_date=AS_OF,
                ),
            ),
        ),
        make_scenario(
            snap,
            interventions=(
                HypotheticalTransferIntervention(
                    intervention_id="XT-OD",
                    from_facility_id="FAC-DONOR",
                    to_facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    batch_id="B-DONOR-1",
                    link_id="LNK-D-TO-R",
                    quantity=10,
                    scheduled_dispatch_date=AS_OF + datetime.timedelta(days=20),
                ),
            ),
            horizon_days=14,
        ),
        make_scenario(
            snap,
            interventions=(
                HypotheticalProcurementIntervention(
                    intervention_id="PR-UF",
                    facility_id="FAC-NOPE",
                    medicine_id="MED-1",
                    supplier_id="SUP-1",
                    quantity=20,
                    assumed_order_date=AS_OF,
                ),
            ),
        ),
        make_scenario(
            snap,
            interventions=(
                HypotheticalProcurementIntervention(
                    intervention_id="PR-US",
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    supplier_id="SUP-NOPE",
                    quantity=20,
                    assumed_order_date=AS_OF,
                ),
            ),
        ),
        make_scenario(
            snap,
            interventions=(
                HypotheticalProcurementIntervention(
                    intervention_id="PR-OD",
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    supplier_id="SUP-1",
                    quantity=20,
                    assumed_order_date=AS_OF + datetime.timedelta(days=20),
                ),
            ),
            horizon_days=14,
        ),
        make_scenario(
            snap,
            interventions=(
                HypotheticalProcurementIntervention(
                    intervention_id="PR-MOQ",
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    supplier_id="SUP-1",
                    quantity=10,
                    assumed_order_date=AS_OF,
                ),
            ),
        ),
        make_scenario(
            snap,
            interventions=(
                HypotheticalProcurementIntervention(
                    intervention_id="PR-MAX",
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    supplier_id="SUP-1",
                    quantity=600,
                    assumed_order_date=AS_OF,
                ),
            ),
        ),
        make_scenario(
            snap,
            interventions=(
                HypotheticalProcurementIntervention(
                    intervention_id="PR-MUL",
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    supplier_id="SUP-1",
                    quantity=25,
                    assumed_order_date=AS_OF,
                ),
            ),
        ),
        make_scenario(
            snap,
            events=(
                FacilityDisruptionEvent(
                    event_id="FD-RECV-P",
                    facility_id="FAC-RECV",
                    start_date=AS_OF + datetime.timedelta(days=4),
                    end_date=AS_OF + datetime.timedelta(days=4),
                    can_receive_shipments=False,
                    can_dispatch_shipments=True,
                    dispensing_available=True,
                    demand_behavior=FacilityDemandBehavior.CONTINUE,
                ),
            ),
            interventions=(
                HypotheticalProcurementIntervention(
                    intervention_id="PR-OUTAGE",
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    supplier_id="SUP-1",
                    quantity=40,
                    assumed_order_date=AS_OF,
                ),
            ),
        ),
    ]
    for bad_sc in bad_sc_cases:
        with pytest.raises(DigitalTwinValidationError):
            validate_and_schedule_scenario(snap, bad_sc)

    # Also test supplier mismatch on med_id & non-SUPPLIER_PO inbound shipment delay
    snap_extra = create_digital_twin_snapshot(
        snapshot_id="SNAP-EXTRA",
        as_of_date=AS_OF,
        source_version="1.0",
        simulator_seed=1,
        facilities=snap.facilities,
        medicines=(
            snap.medicines[0],
            ExpiryMedicineInfo(
                medicine_id="MED-2",
                medicine_name="Insulin",
                unit="vials",
                criticality=Criticality.ESSENTIAL,
            ),
        ),
        batches=snap.batches,
        forecasts=(
            snap.forecasts[0],
            snap.forecasts[1],
            make_forecast_response(
                facility_id="FAC-RECV", medicine_id="MED-2", usable_stock=0, daily_units=2.0
            ),
        ),
        suppliers=(
            snap.suppliers[0],
            SupplierOption(
                supplier_id="SUP-2",
                supplier_name="Cold Chain",
                medicine_id="MED-2",
                lead_time_days=3,
            ),
        ),
        inbound_shipments=(
            InboundShipment(
                inbound_id="INB-TRF-STATUS",
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                quantity=20,
                expected_arrival_date=AS_OF + datetime.timedelta(days=2),
                status=InboundStatus.APPROVED,
                source_type=InboundSourceType.INTER_FACILITY_TRANSFER,
            ),
            InboundShipment(
                inbound_id="INB-PROP",
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                quantity=20,
                expected_arrival_date=AS_OF + datetime.timedelta(days=2),
                status=InboundStatus.PROPOSED,
                source_type=InboundSourceType.SUPPLIER_PO,
                minimum_shelf_life_on_delivery=30,
            ),
        ),
    )
    with pytest.raises(DigitalTwinValidationError):
        validate_and_schedule_scenario(
            snap_extra,
            make_scenario(
                snap_extra,
                events=(
                    SupplierDelayEvent(
                        event_id="S-WMED",
                        supplier_id="SUP-2",
                        inbound_shipment_id="INB-PROP",
                        effective_date=AS_OF,
                        additional_delay_days=2,
                    ),
                ),
            ),
        )
    with pytest.raises(DigitalTwinValidationError):
        validate_and_schedule_scenario(
            snap_extra,
            make_scenario(
                snap_extra,
                events=(
                    SupplierDelayEvent(
                        event_id="S-NTYP",
                        supplier_id="SUP-1",
                        inbound_shipment_id="INB-TRF-STATUS",
                        effective_date=AS_OF,
                        additional_delay_days=2,
                    ),
                ),
            ),
        )
    # DemandShock without forecast pair
    with pytest.raises(DigitalTwinValidationError):
        validate_and_schedule_scenario(
            snap_extra,
            make_scenario(
                snap_extra,
                events=(
                    DemandShockEvent(
                        event_id="DS-NOFC",
                        facility_id="FAC-DONOR",
                        medicine_id="MED-2",
                        start_date=AS_OF,
                        end_date=AS_OF,
                        demand_multiplier=1.5,
                    ),
                ),
            ),
        )


def test_runtime_kernel_edge_cases_and_direct_state_invariants() -> None:
    # 1. Runtime donor safety violations, unavailable supplier procurement delay,
    #    expired on arrival, insufficient shelf-life on arrival, blocked route, <7d forecast.
    snap = make_standard_two_facility_snapshot(
        donor_qty=90,
        recv_qty=10,
        donor_expiry_days=16,
        horizon_days=6,
        include_inbound=False,
    )
    # Transfer 40 when donor_qty=90, safety_stock=15, prot_demand=5*14=70 -> 90-40=50 < 70
    iv_unsafe = HypotheticalTransferIntervention(
        intervention_id="IV-UNSAFE",
        from_facility_id="FAC-DONOR",
        to_facility_id="FAC-RECV",
        medicine_id="MED-1",
        batch_id="B-DONOR-1",
        link_id="LNK-D-TO-R",
        quantity=40,
        scheduled_dispatch_date=AS_OF,
    )
    # Schedule procurement intervention with supplier_unavailable=True
    sup_unavail = SupplierDelayEvent(
        event_id="SUP-UNAV",
        supplier_id="SUP-1",
        inbound_shipment_id="INB-NONE-DUMMY",
        effective_date=AS_OF,
        additional_delay_days=2,
        supplier_unavailable=True,
    )
    _ = sup_unavail  # checked on snap with real shipment below

    res_short = run_scenario_simulation(
        snap,
        make_scenario(
            snap,
            scenario_id="RUNTIME-SHORT",
            interventions=(iv_unsafe,),
            horizon_days=5,
        ),
    )
    assert res_short.transfer_activity[0].executed is False
    assert res_short.transfer_activity[0].status_reason == "DONOR_SAFETY_RESERVE_VIOLATED"
    assert res_short.scenario_metrics.donor_safety_violation_count >= 1

    # Also test donor batch insufficient shelf life on arrival
    snap_sl = make_standard_two_facility_snapshot(
        donor_qty=400, recv_qty=10, donor_expiry_days=10, horizon_days=10, include_inbound=False
    )
    res_sl = run_scenario_simulation(
        snap_sl,
        make_scenario(
            snap_sl,
            scenario_id="RUNTIME-SL",
            interventions=(iv_unsafe,),
            horizon_days=8,
        ),
    )
    assert res_sl.transfer_activity[0].status_reason == "INSUFFICIENT_SHELF_LIFE_ON_ARRIVAL"

    # Already-expired opening batch + expired-on-arrival shipment + unavailable delay on PO
    snap_exp = create_digital_twin_snapshot(
        snapshot_id="SNAP-EXP",
        as_of_date=AS_OF,
        source_version="1.0",
        simulator_seed=1,
        facilities=snap.facilities,
        medicines=snap.medicines,
        batches=(
            ExpiryBatch(
                batch_id="B-DONOR-1",
                facility_id="FAC-DONOR",
                medicine_id="MED-1",
                quantity=400,
                expiry_date=AS_OF + datetime.timedelta(days=100),
            ),
            ExpiryBatch(
                batch_id="B-EXPIRED",
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                quantity=25,
                expiry_date=AS_OF - datetime.timedelta(days=1),
            ),
        ),
        forecasts=(
            make_forecast_response(
                facility_id="FAC-DONOR",
                medicine_id="MED-1",
                usable_stock=400,
                daily_units=5.0,
                horizon_days=10,
                confidence_status=ConfidenceStatus.INSUFFICIENT_DATA,
            ),
            make_forecast_response(
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                usable_stock=0,
                daily_units=5.0,
                horizon_days=10,
            ),
        ),
        transit_links=snap.transit_links,
        suppliers=snap.suppliers,
        inbound_shipments=(
            InboundShipment(
                inbound_id="INB-WILLEXP",
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                quantity=20,
                expected_arrival_date=AS_OF + datetime.timedelta(days=1),
                status=InboundStatus.CONFIRMED,
                source_type=InboundSourceType.SUPPLIER_PO,
                expected_batch_expiry_date=AS_OF + datetime.timedelta(days=2),
            ),
        ),
    )
    res_exp = run_scenario_simulation(
        snap_exp,
        make_scenario(
            snap_exp,
            scenario_id="EXP-ARR",
            events=(
                SupplierDelayEvent(
                    event_id="SD-UNAV",
                    supplier_id="SUP-1",
                    inbound_shipment_id="INB-WILLEXP",
                    effective_date=AS_OF,
                    additional_delay_days=3,
                    supplier_unavailable=True,
                ),
            ),
            interventions=(
                iv_unsafe,
                HypotheticalProcurementIntervention(
                    intervention_id="PO-UNAV",
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    supplier_id="SUP-1",
                    quantity=20,
                    assumed_order_date=AS_OF,
                ),
            ),
            horizon_days=10,
            configuration=SimulationConfiguration(recalculate_network_intelligence=False),
        ),
    )
    assert res_exp.transfer_activity[0].status_reason == "DONOR_FORECAST_INSUFFICIENT"
    assert res_exp.scenario_metrics.projected_expiry_wastage_units >= 20.0
    assert res_exp.procurement_activity[0].effective_arrival_date == AS_OF + datetime.timedelta(
        days=7
    )

    # Test virtual_state guard methods & demand_overlay missing coverage directly
    st = VirtualSupplyState.from_snapshot_batches(
        as_of_date=AS_OF,
        batches=(
            ExpiryBatch(
                batch_id="BX",
                facility_id="F1",
                medicine_id="M1",
                quantity=10,
                expiry_date=AS_OF + datetime.timedelta(days=5),
            ),
        ),
        all_pairs=(),
    )
    assert st.consume_fefo(facility_id="F1", medicine_id="M1", demand_units=0.0, date=AS_OF) == (
        0.0,
        0.0,
    )
    assert (
        st.remove_virtual_inventory(
            facility_id="F1", medicine_id="M1", quantity_removed=4, date=AS_OF
        )
        == 4.0
    )
    with pytest.raises(DigitalTwinValidationError):
        st.remove_virtual_inventory(
            facility_id="F1", medicine_id="M1", quantity_removed=10, date=AS_OF
        )
    with pytest.raises(DigitalTwinValidationError):
        st.dispatch_from_batch(
            facility_id="F1", medicine_id="M1", batch_id="MISSING", quantity=1, date=AS_OF
        )
    w_arr = st.add_arrived_batch(
        arrival=PendingVirtualArrival(
            shipment_id="S-NEW",
            from_facility_id=None,
            to_facility_id="F-NEW",
            medicine_id="M-NEW",
            batch_id="B-NEW",
            source_batch_reference="S-NEW",
            quantity=5,
            original_arrival_date=AS_OF,
            effective_arrival_date=AS_OF,
            expiry_date=AS_OF + datetime.timedelta(days=5),
            origin_type="HYPOTHETICAL_PROCUREMENT",
            is_hypothetical=True,
        ),
        arrival_date=AS_OF,
    )
    assert w_arr == 0.0
    st.batches_by_pair[("F1", "M1")][0].remaining_quantity = -1.0
    with pytest.raises(DigitalTwinInvariantError):
        st.verify_global_conservation(AS_OF)
    st.batches_by_pair[("F1", "M1")][0].remaining_quantity = 99.0
    with pytest.raises(DigitalTwinInvariantError):
        st.verify_global_conservation(AS_OF)

    with pytest.raises(DigitalTwinValidationError):
        build_demand_schedule(
            snapshot=snap,
            ordered_events=(),
            sim_start=AS_OF,
            sim_end=AS_OF + datetime.timedelta(days=25),
            conflict_policy=DemandOverlayConflictPolicy.REJECT_CONFLICTS,
        )
    with pytest.raises(DigitalTwinValidationError):
        rank_scenario_results(())
    with pytest.raises(DigitalTwinValidationError):
        build_scenario_comparison(
            baseline_metrics=res_short.baseline_metrics,
            scenario_metrics=res_exp.scenario_metrics.model_copy(
                update={"snapshot_fingerprint": res_short.baseline_metrics.snapshot_fingerprint}
            ),
            ordered_events=(),
            affected_facilities=(),
        )
    _ = DailyPairLedger


def test_complete_remaining_digital_twin_branches() -> None:
    snap = make_standard_two_facility_snapshot(
        donor_qty=400, recv_qty=20, include_inbound=True, horizon_days=14
    )

    # 1. Optional intervention fields & valid InventoryDisruption batch_id
    iv_opt = HypotheticalTransferIntervention(
        intervention_id="IV-OPT",
        from_facility_id="FAC-DONOR",
        to_facility_id="FAC-RECV",
        medicine_id="MED-1",
        batch_id="B-DONOR-1",
        link_id="LNK-D-TO-R",
        quantity=20,
        scheduled_dispatch_date=AS_OF,
        source_proposal_id="PROP-REF-1",
    )
    proc_opt = HypotheticalProcurementIntervention(
        intervention_id="PR-OPT",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        supplier_id="SUP-1",
        quantity=40,
        assumed_order_date=AS_OF,
        expected_batch_expiry_date=AS_OF + datetime.timedelta(days=150),
        guaranteed_min_shelf_life_days=90,
        source_suggestion_id="SUG-REF-1",
    )
    inv_batch_ok = InventoryDisruptionEvent(
        event_id="INV-B-OK",
        facility_id="FAC-DONOR",
        medicine_id="MED-1",
        effective_date=AS_OF,
        quantity_removed=5,
        reason="Batch sample check",
        batch_id="B-DONOR-1",
    )
    t_all_blk = TransportDisruptionEvent(
        event_id="T-ALL-BLK",
        transit_link_id="LNK-D-TO-R",
        start_date=AS_OF + datetime.timedelta(days=2),
        end_date=AS_OF + datetime.timedelta(days=13),
        route_blocked=True,
        affects_in_transit_shipments=True,
    )
    res_opt = run_scenario_simulation(
        snap,
        make_scenario(
            snap,
            scenario_id="SC-OPT",
            events=(inv_batch_ok, t_all_blk),
            interventions=(iv_opt, proc_opt),
            horizon_days=14,
        ),
    )
    assert res_opt.scenario_metrics.blocked_route_count == 1

    # 2. All-days blocked route skipped in Module 03 _build_scenario_transit_links
    t_full = TransportDisruptionEvent(
        event_id="T-FULL",
        transit_link_id="LNK-D-TO-R",
        start_date=AS_OF,
        end_date=AS_OF + datetime.timedelta(days=13),
        route_blocked=True,
    )
    res_full_blk = run_scenario_simulation(
        snap,
        make_scenario(snap, scenario_id="SC-FULL-BLK", events=(t_full,), horizon_days=14),
    )
    assert res_full_blk.scenario_metrics.blocked_route_count == 1

    # 3. Direct snapshot without precomputed fingerprint & compare_scenarios duplicate ID check
    snap_nofp = snap.model_copy(
        update={"metadata": snap.metadata.model_copy(update={"snapshot_fingerprint": ""})}
    )
    sc_base = make_scenario(snap, scenario_id="SC-DUPL", horizon_days=7)
    res_nofp = run_scenario_simulation(snap_nofp, sc_base)
    assert res_nofp.provenance.snapshot_fingerprint == snap.metadata.snapshot_fingerprint
    with pytest.raises(DigitalTwinValidationError):
        compare_scenarios(snap, (sc_base, sc_base))

    # 4. Snapshot metadata invalid forecast_end < forecast_start + proposal bad from_facility_id
    with pytest.raises((DigitalTwinValidationError, ValidationError)):
        SnapshotMetadata(
            snapshot_id="BAD-END",
            as_of_date=AS_OF,
            source_version="1.0",
            simulator_seed=1,
            forecast_coverage_days=1,
            forecast_start_date=AS_OF,
            forecast_end_date=AS_OF - datetime.timedelta(days=1),
        )

    # 5. Forecast <7 days + demand_lower_bound=None & build_demand_schedule conflict branch
    fc_short = make_forecast_response(
        facility_id="FAC-DONOR",
        medicine_id="MED-1",
        usable_stock=400,
        daily_units=5.0,
        horizon_days=5,
    ).model_copy(update={"demand_lower_bound": None, "demand_upper_bound": None})
    fc_recv_s = make_forecast_response(
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        usable_stock=20,
        daily_units=10.0,
        horizon_days=5,
    ).model_copy(update={"demand_lower_bound": None, "demand_upper_bound": None})
    snap_short = create_digital_twin_snapshot(
        snapshot_id="SNAP-SHORT-5",
        as_of_date=AS_OF,
        source_version="1.0",
        simulator_seed=1,
        facilities=snap.facilities,
        medicines=snap.medicines,
        batches=snap.batches,
        forecasts=(fc_short, fc_recv_s),
        transit_links=snap.transit_links,
        suppliers=snap.suppliers,
        inbound_shipments=(
            InboundShipment(
                inbound_id="INB-PROP-IGN",
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                quantity=20,
                expected_arrival_date=AS_OF + datetime.timedelta(days=1),
                status=InboundStatus.PROPOSED,
                source_type=InboundSourceType.SUPPLIER_PO,
                minimum_shelf_life_on_delivery=30,
            ),
            InboundShipment(
                inbound_id="INB-CONF-NOSL",
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                quantity=15,
                expected_arrival_date=AS_OF + datetime.timedelta(days=2),
                status=InboundStatus.CONFIRMED,
                source_type=InboundSourceType.SUPPLIER_PO,
                minimum_shelf_life_on_delivery=45,
            ),
        ),
    )
    res_5 = run_scenario_simulation(
        snap_short, make_scenario(snap_short, scenario_id="SC-5D", horizon_days=5)
    )
    assert res_5.scenario_metrics.simulation_end_date == AS_OF + datetime.timedelta(days=4)

    d_a = DemandShockEvent(
        event_id="DA",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        start_date=AS_OF,
        end_date=AS_OF + datetime.timedelta(days=1),
        demand_multiplier=1.2,
    )
    d_b = DemandShockEvent(
        event_id="DB",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        start_date=AS_OF,
        end_date=AS_OF + datetime.timedelta(days=1),
        demand_multiplier=1.3,
    )
    with pytest.raises(DigitalTwinValidationError):
        build_demand_schedule(
            snapshot=snap_short,
            ordered_events=(d_a, d_b),
            sim_start=AS_OF,
            sim_end=AS_OF + datetime.timedelta(days=2),
            conflict_policy=DemandOverlayConflictPolicy.REJECT_CONFLICTS,
        )

    # 6. Direct execute_simulation_kernel tests for defensive runtime intervention guards:
    #    - ORIGIN_DISPATCH_UNAVAILABLE
    #    - ROUTE_BLOCKED
    #    - INSUFFICIENT_DONOR_STOCK
    #    - DONOR_SAFETY_STOCK_UNKNOWN
    #    - DONOR_POST_TRANSFER_AT_RISK
    #    - DONOR_BATCH_UNAVAILABLE
    #    - TransportDisruption matching & non-matching event_id in metrics
    #    - Multi-batch partial removal stopping cleanly at exact boundary
    snap_nohist = create_digital_twin_snapshot(
        snapshot_id="SNAP-NOHIST",
        as_of_date=AS_OF,
        source_version="1.0",
        simulator_seed=1,
        facilities=snap.facilities,
        medicines=snap.medicines,
        batches=(
            ExpiryBatch(
                batch_id="B-D1",
                facility_id="FAC-DONOR",
                medicine_id="MED-1",
                quantity=50,
                expiry_date=AS_OF + datetime.timedelta(days=60),
            ),
            ExpiryBatch(
                batch_id="B-D2",
                facility_id="FAC-DONOR",
                medicine_id="MED-1",
                quantity=300,
                expiry_date=AS_OF + datetime.timedelta(days=90),
            ),
            ExpiryBatch(
                batch_id="B-RECV-1",
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                quantity=20,
                expiry_date=AS_OF + datetime.timedelta(days=60),
            ),
        ),
        forecasts=(
            make_forecast_response(
                facility_id="FAC-DONOR",
                medicine_id="MED-1",
                usable_stock=350,
                daily_units=10.0,
                horizon_days=14,
            ),
            snap.forecasts[1],
        ),
        transit_links=snap.transit_links,
        suppliers=snap.suppliers,
    )
    direct_plan = ScheduledScenarioPlan(
        simulation_start_date=AS_OF,
        simulation_end_date=AS_OF + datetime.timedelta(days=6),
        ordered_events=(
            FacilityDisruptionEvent(
                event_id="FD-NODISP-DIRECT",
                facility_id="FAC-DONOR",
                start_date=AS_OF,
                end_date=AS_OF,
                can_receive_shipments=True,
                can_dispatch_shipments=False,
                dispensing_available=True,
                demand_behavior=FacilityDemandBehavior.CONTINUE,
            ),
            TransportDisruptionEvent(
                event_id="TD-BLK-DIRECT",
                transit_link_id="LNK-D-TO-R",
                start_date=AS_OF + datetime.timedelta(days=1),
                end_date=AS_OF + datetime.timedelta(days=1),
                route_blocked=True,
            ),
            InventoryDisruptionEvent(
                event_id="INV-PART-MULTI",
                facility_id="FAC-DONOR",
                medicine_id="MED-1",
                effective_date=AS_OF + datetime.timedelta(days=2),
                quantity_removed=20,
                reason="Drains partial batch",
            ),
        ),
        ordered_interventions=(
            HypotheticalTransferIntervention(
                intervention_id="D-NODISP",
                from_facility_id="FAC-DONOR",
                to_facility_id="FAC-RECV",
                medicine_id="MED-1",
                batch_id="B-D2",
                link_id="LNK-D-TO-R",
                quantity=10,
                scheduled_dispatch_date=AS_OF,
            ),
            HypotheticalTransferIntervention(
                intervention_id="D-BLK",
                from_facility_id="FAC-DONOR",
                to_facility_id="FAC-RECV",
                medicine_id="MED-1",
                batch_id="B-D2",
                link_id="LNK-D-TO-R",
                quantity=10,
                scheduled_dispatch_date=AS_OF + datetime.timedelta(days=1),
            ),
            HypotheticalTransferIntervention(
                intervention_id="D-NOHIST",
                from_facility_id="FAC-DONOR",
                to_facility_id="FAC-RECV",
                medicine_id="MED-1",
                batch_id="B-D2",
                link_id="LNK-D-TO-R",
                quantity=10,
                scheduled_dispatch_date=AS_OF + datetime.timedelta(days=2),
            ),
            HypotheticalTransferIntervention(
                intervention_id="D-TOOMUCH",
                from_facility_id="FAC-DONOR",
                to_facility_id="FAC-RECV",
                medicine_id="MED-1",
                batch_id="B-D2",
                link_id="LNK-D-TO-R",
                quantity=100,
                scheduled_dispatch_date=AS_OF + datetime.timedelta(days=3),
            ),
        ),
    )
    kern_out = execute_simulation_kernel(
        snapshot=snap_nohist,
        scenario_id="DIRECT-KERN",
        plan=direct_plan,
        configuration=SimulationConfiguration(recalculate_network_intelligence=False),
    )
    reasons = {t.intervention_id: t.status_reason for t in kern_out.transfer_activity}
    assert reasons["D-NODISP"] == "ORIGIN_DISPATCH_UNAVAILABLE"
    assert reasons["D-BLK"] == "ROUTE_BLOCKED"
    assert reasons["D-NOHIST"] == "DONOR_SAFETY_STOCK_UNKNOWN"
    assert reasons["D-TOOMUCH"] == "DONOR_SAFETY_STOCK_UNKNOWN"

    # Direct kernel test for INSUFFICIENT_DONOR_STOCK (quantity <= link.max_units, > donor_usable)
    from app.engine.redistribution.domain import RedistributionConfig, SafetyStockOverride

    snap_low_donor = create_digital_twin_snapshot(
        snapshot_id="SNAP-LOWD",
        as_of_date=AS_OF,
        source_version="1.0",
        simulator_seed=1,
        facilities=snap.facilities,
        medicines=snap.medicines,
        batches=(
            ExpiryBatch(
                batch_id="B-D2",
                facility_id="FAC-DONOR",
                medicine_id="MED-1",
                quantity=30,
                expiry_date=AS_OF + datetime.timedelta(days=90),
            ),
            ExpiryBatch(
                batch_id="B-RECV-1",
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                quantity=10,
                expiry_date=AS_OF + datetime.timedelta(days=60),
            ),
        ),
        forecasts=(
            make_forecast_response(
                facility_id="FAC-DONOR",
                medicine_id="MED-1",
                usable_stock=30,
                daily_units=1.0,
                horizon_days=7,
            ),
            snap.forecasts[1],
        ),
        transit_links=snap.transit_links,
        safety_stock_overrides=(
            SafetyStockOverride(facility_id="FAC-DONOR", medicine_id="MED-1", safety_stock_units=5),
        ),
    )
    res_low_donor = run_scenario_simulation(
        snap_low_donor,
        make_scenario(
            snap_low_donor,
            scenario_id="SC-LOWD",
            interventions=(
                HypotheticalTransferIntervention(
                    intervention_id="D-LOWSTOCK",
                    from_facility_id="FAC-DONOR",
                    to_facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    batch_id="B-D2",
                    link_id="LNK-D-TO-R",
                    quantity=50,
                    scheduled_dispatch_date=AS_OF,
                ),
            ),
            horizon_days=7,
            configuration=SimulationConfiguration(recalculate_network_intelligence=False),
        ),
    )
    assert res_low_donor.transfer_activity[0].status_reason == "INSUFFICIENT_DONOR_STOCK"

    # Also test DONOR_POST_TRANSFER_AT_RISK & DONOR_BATCH_UNAVAILABLE directly
    snap_postrisk = create_digital_twin_snapshot(
        snapshot_id="SNAP-PRISK",
        as_of_date=AS_OF,
        source_version="1.0",
        simulator_seed=1,
        facilities=snap.facilities,
        medicines=snap.medicines,
        batches=(
            ExpiryBatch(
                batch_id="B-D1",
                facility_id="FAC-DONOR",
                medicine_id="MED-1",
                quantity=60,
                expiry_date=AS_OF + datetime.timedelta(days=90),
            ),
            ExpiryBatch(
                batch_id="B-D2",
                facility_id="FAC-DONOR",
                medicine_id="MED-1",
                quantity=30,
                expiry_date=AS_OF + datetime.timedelta(days=95),
            ),
            ExpiryBatch(
                batch_id="B-RECV-1",
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                quantity=20,
                expiry_date=AS_OF + datetime.timedelta(days=60),
            ),
        ),
        forecasts=(
            make_forecast_response(
                facility_id="FAC-DONOR",
                medicine_id="MED-1",
                usable_stock=90,
                daily_units=10.0,
                horizon_days=14,
            ),
            snap.forecasts[1],
        ),
        transit_links=snap.transit_links,
        safety_stock_overrides=(),
        consumption_histories=(),
    )

    snap_prisk_ov = create_digital_twin_snapshot(
        snapshot_id="SNAP-PRISK-OV",
        as_of_date=AS_OF,
        source_version="1.0",
        simulator_seed=1,
        facilities=snap_postrisk.facilities,
        medicines=snap_postrisk.medicines,
        batches=snap_postrisk.batches,
        forecasts=(
            make_forecast_response(
                facility_id="FAC-DONOR",
                medicine_id="MED-1",
                usable_stock=90,
                daily_units=10.0,
                horizon_days=14,
            ),
            snap.forecasts[1],
        ),
        transit_links=snap.transit_links,
        safety_stock_overrides=(
            SafetyStockOverride(facility_id="FAC-DONOR", medicine_id="MED-1", safety_stock_units=5),
        ),
        consumption_histories=(),
    )
    res_prisk = run_scenario_simulation(
        snap_prisk_ov,
        make_scenario(
            snap_prisk_ov,
            scenario_id="SC-PRISK",
            interventions=(
                HypotheticalTransferIntervention(
                    intervention_id="IV-PRISK",
                    from_facility_id="FAC-DONOR",
                    to_facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    batch_id="B-D1",
                    link_id="LNK-D-TO-R",
                    quantity=25,
                    scheduled_dispatch_date=AS_OF,
                ),
                HypotheticalTransferIntervention(
                    intervention_id="IV-BATCH-SMALL",
                    from_facility_id="FAC-DONOR",
                    to_facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    batch_id="B-D2",
                    link_id="LNK-D-TO-R",
                    quantity=75,
                    scheduled_dispatch_date=AS_OF,
                ),
            ),
            horizon_days=14,
            configuration=SimulationConfiguration(
                redistribution_config=RedistributionConfig(donor_protection_horizon_days=2)
            ),
        ),
    )
    prisk_reasons = {t.intervention_id: t.status_reason for t in res_prisk.transfer_activity}
    assert prisk_reasons["IV-PRISK"] == "DONOR_POST_TRANSFER_AT_RISK"
    assert prisk_reasons["IV-BATCH-SMALL"] == "DONOR_SAFETY_RESERVE_VIOLATED"

    # Donor has 220 total (20 in B-D2, 200 in B-D1) -> qty=40 hits DONOR_BATCH_UNAVAILABLE
    snap_batch_unavail = create_digital_twin_snapshot(
        snapshot_id="SNAP-BU",
        as_of_date=AS_OF,
        source_version="1.0",
        simulator_seed=1,
        facilities=snap.facilities,
        medicines=snap.medicines,
        batches=(
            ExpiryBatch(
                batch_id="B-D1",
                facility_id="FAC-DONOR",
                medicine_id="MED-1",
                quantity=200,
                expiry_date=AS_OF + datetime.timedelta(days=90),
            ),
            ExpiryBatch(
                batch_id="B-D2",
                facility_id="FAC-DONOR",
                medicine_id="MED-1",
                quantity=20,
                expiry_date=AS_OF + datetime.timedelta(days=95),
            ),
            ExpiryBatch(
                batch_id="B-RECV-1",
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                quantity=20,
                expiry_date=AS_OF + datetime.timedelta(days=60),
            ),
        ),
        forecasts=(
            make_forecast_response(
                facility_id="FAC-DONOR",
                medicine_id="MED-1",
                usable_stock=220,
                daily_units=5.0,
                horizon_days=14,
            ),
            snap.forecasts[1],
        ),
        transit_links=snap.transit_links,
        safety_stock_overrides=(
            SafetyStockOverride(facility_id="FAC-DONOR", medicine_id="MED-1", safety_stock_units=5),
        ),
    )
    res_bu = run_scenario_simulation(
        snap_batch_unavail,
        make_scenario(
            snap_batch_unavail,
            scenario_id="SC-BU",
            interventions=(
                HypotheticalTransferIntervention(
                    intervention_id="IV-BU",
                    from_facility_id="FAC-DONOR",
                    to_facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    batch_id="B-D2",
                    link_id="LNK-D-TO-R",
                    quantity=40,
                    scheduled_dispatch_date=AS_OF,
                ),
            ),
            horizon_days=14,
            configuration=SimulationConfiguration(
                redistribution_config=RedistributionConfig(donor_protection_horizon_days=2)
            ),
        ),
    )
    assert res_bu.transfer_activity[0].status_reason == "DONOR_BATCH_UNAVAILABLE"


def test_remaining_validators_null_branches_and_recalc_fallbacks() -> None:
    """Cover explicit None optional validator paths, proposals, and metric edge cases."""
    from app.engine.digital_twin.event_scheduler import ScheduledScenarioPlan
    from app.engine.digital_twin.intervention import transfer_proposal_to_intervention
    from app.engine.digital_twin.metrics import aggregate_scenario_metrics
    from app.engine.digital_twin.scenario import ScenarioDefinition
    from app.engine.expiry.domain import ExpiryBatch
    from app.engine.forecasting.domain import ConfidenceStatus, RiskTier
    from app.engine.redistribution.domain import (
        RedistributionConfig,
        RedistributionInput,
        SafetyStockOverride,
        TransitLink,
    )
    from app.engine.redistribution.service import plan_redistribution
    from tests.engine.redistribution.helpers import make_expiry_summary, make_forecast

    ev_null_batch = InventoryDisruptionEvent(
        event_id="INV-NULL-BATCH",
        facility_id="FAC-DONOR",
        medicine_id="MED-1",
        effective_date=AS_OF,
        quantity_removed=5,
        batch_id=None,
        reason="FEFO drain without batch_id",
    )
    assert ev_null_batch.batch_id is None

    iv_t = HypotheticalTransferIntervention(
        intervention_id="IV-NULL-SRC",
        from_facility_id="FAC-DONOR",
        to_facility_id="FAC-RECV",
        medicine_id="MED-1",
        batch_id="B-D1",
        link_id="LNK-D-TO-R",
        quantity=10,
        scheduled_dispatch_date=AS_OF,
        source_proposal_id=None,
    )
    assert iv_t.source_proposal_id is None

    iv_p = HypotheticalProcurementIntervention(
        intervention_id="IV-P-NULL",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        supplier_id="SUP-1",
        quantity=25,
        assumed_order_date=AS_OF,
        assumed_delivery_date=None,
        expected_batch_expiry_date=None,
        guaranteed_min_shelf_life_days=None,
        source_suggestion_id=None,
    )
    assert iv_p.source_suggestion_id is None

    snap_prop_src = make_standard_two_facility_snapshot(
        donor_qty=250, recv_qty=20, include_inbound=False, horizon_days=30
    )
    b_don_exp = ExpiryBatch(
        batch_id="B-DON-EXP",
        facility_id="FAC-DONOR",
        medicine_id="MED-1",
        quantity=250,
        expiry_date=AS_OF + datetime.timedelta(days=20),
    )
    b_rec = snap_prop_src.batches[1].model_copy(update={"quantity": 50})
    fc_rec_p = make_forecast(
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        as_of_date=AS_OF,
        usable_stock=50,
        daily_demands=[10.0] * 31,
    )
    fc_don_p = make_forecast(
        facility_id="FAC-DONOR",
        medicine_id="MED-1",
        as_of_date=AS_OF,
        usable_stock=250,
        daily_demands=[5.0] * 31,
    )
    exp_rec_p = make_expiry_summary(
        facility=snap_prop_src.facilities[1],
        medicine=snap_prop_src.medicines[0],
        batches=(b_rec,),
        forecast=fc_rec_p,
    )
    exp_don_p = make_expiry_summary(
        facility=snap_prop_src.facilities[0],
        medicine=snap_prop_src.medicines[0],
        batches=(b_don_exp,),
        forecast=fc_don_p,
    )
    ov_p = SafetyStockOverride(facility_id="FAC-DONOR", medicine_id="MED-1", safety_stock_units=20)
    redist_out = plan_redistribution(
        RedistributionInput(
            as_of_date=AS_OF,
            facilities=snap_prop_src.facilities,
            medicines=snap_prop_src.medicines,
            batches=(b_rec, b_don_exp),
            forecasts=(fc_rec_p, fc_don_p),
            expiry_summaries=(exp_rec_p, exp_don_p),
            transit_links=snap_prop_src.transit_links,
            safety_stock_overrides=(ov_p,),
        )
    )
    assert redist_out.proposals
    prop = redist_out.proposals[0]
    converted = transfer_proposal_to_intervention(prop)
    assert converted.source_proposal_id == prop.proposal_id
    assert converted.quantity == prop.quantity

    snap = make_standard_two_facility_snapshot(donor_qty=400, recv_qty=20)
    snap_with_prop = create_digital_twin_snapshot(
        snapshot_id="SNAP-WITH-PROP",
        as_of_date=AS_OF,
        source_version="1.0",
        simulator_seed=1,
        facilities=snap_prop_src.facilities,
        medicines=snap_prop_src.medicines,
        batches=(b_rec, b_don_exp),
        forecasts=(fc_rec_p, fc_don_p),
        transit_links=snap_prop_src.transit_links,
        suppliers=snap_prop_src.suppliers,
        transfer_proposals=(prop,),
        safety_stock_overrides=(ov_p,),
    )
    assert len(snap_with_prop.transfer_proposals) == 1

    # Duplicate directed transit link triggers ValueError fallback in engine recalculation cleanly
    snap_dup_links = create_digital_twin_snapshot(
        snapshot_id="SNAP-DUP-LNK",
        as_of_date=AS_OF,
        source_version="1.0",
        simulator_seed=1,
        facilities=(
            RedistributionFacility(
                facility_id="FAC-DONOR",
                facility_name="Central Hub",
                facility_type="hospital",
                transport_capacity=500,
            ),
            RedistributionFacility(
                facility_id="FAC-RECV",
                facility_name="Rural Clinic",
                facility_type="clinic",
                transport_capacity=200,
            ),
        ),
        medicines=snap.medicines,
        batches=snap.batches,
        forecasts=snap.forecasts,
        transit_links=(
            TransitLink(
                link_id="LNK-D-TO-R",
                from_facility_id="FAC-DONOR",
                to_facility_id="FAC-RECV",
                transit_days=2,
                max_units=100,
            ),
            TransitLink(
                link_id="LNK-D-TO-R-ALT",
                from_facility_id="FAC-DONOR",
                to_facility_id="FAC-RECV",
                transit_days=3,
                max_units=50,
            ),
        ),
    )
    res_dup_links = run_scenario_simulation(
        snap_dup_links,
        make_scenario(snap_dup_links, scenario_id="SC-DUP-LNK", horizon_days=3),
    )
    assert res_dup_links.scenario_metrics.feasible_redistribution_proposal_count == 0

    # Overdue IN_TRANSIT inbound triggers ProcurementValidationError ValueError fallback cleanly
    from app.engine.procurement.domain import InboundShipment, InboundSourceType, InboundStatus

    snap_overdue_inb = create_digital_twin_snapshot(
        snapshot_id="SNAP-OVERDUE-INB",
        as_of_date=AS_OF,
        source_version="1.0",
        simulator_seed=1,
        facilities=snap.facilities,
        medicines=snap.medicines,
        batches=snap.batches,
        forecasts=snap.forecasts,
        inbound_shipments=(
            InboundShipment(
                inbound_id="INB-LATE-1",
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                quantity=30,
                expected_arrival_date=AS_OF - datetime.timedelta(days=1),
                status=InboundStatus.IN_TRANSIT,
                source_type=InboundSourceType.SUPPLIER_PO,
            ),
        ),
    )
    res_overdue = run_scenario_simulation(
        snap_overdue_inb,
        make_scenario(snap_overdue_inb, scenario_id="SC-OVERDUE", horizon_days=3),
    )
    assert res_overdue.scenario_metrics.committed_procurement_order_units == 0

    sc_null_ref = ScenarioDefinition(
        scenario_id="SC-NULL-REF",
        scenario_name="Null created_by_reference",
        description="Checks created_by_reference=None validator branch.",
        base_snapshot_id=snap.metadata.snapshot_id,
        base_snapshot_fingerprint=snap.metadata.snapshot_fingerprint,
        created_by_reference=None,
        simulation_start_date=AS_OF,
        simulation_horizon_days=3,
    )
    assert sc_null_ref.created_by_reference is None

    # Donor forecast with demand=None and short schedule checks fallback and avg_daily None
    fc_none_donor = snap.forecasts[0].model_copy(
        update={
            "usable_stock": 100,
            "confidence_status": ConfidenceStatus.LOW,
            "forecast_daily_demand": None,
            "demand_std": None,
            "demand_lower_bound": None,
            "demand_upper_bound": None,
            "days_of_cover": None,
            "predicted_stockout_date": None,
            "risk_tier": RiskTier.UNKNOWN,
            "forecast_horizon_days": 1,
            "daily_forecasts": (
                snap.forecasts[0]
                .daily_forecasts[0]
                .model_copy(
                    update={
                        "predicted_units": 0.0,
                        "lower_prediction_bound": 0.0,
                        "upper_prediction_bound": 0.0,
                    }
                ),
            ),
        }
    )
    snap_none_fc = create_digital_twin_snapshot(
        snapshot_id="SNAP-NONE-FC",
        as_of_date=AS_OF,
        source_version="1.0",
        simulator_seed=1,
        facilities=snap.facilities,
        medicines=snap.medicines,
        batches=(
            ExpiryBatch(
                batch_id="B-D1",
                facility_id="FAC-DONOR",
                medicine_id="MED-1",
                quantity=100,
                expiry_date=AS_OF + datetime.timedelta(days=90),
            ),
            ExpiryBatch(
                batch_id="B-R1",
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                quantity=10,
                expiry_date=AS_OF + datetime.timedelta(days=90),
            ),
        ),
        forecasts=(fc_none_donor, snap.forecasts[1]),
        transit_links=snap.transit_links,
        safety_stock_overrides=(
            SafetyStockOverride(
                facility_id="FAC-DONOR", medicine_id="MED-1", safety_stock_units=10
            ),
        ),
    )
    res_none_fc = run_scenario_simulation(
        snap_none_fc,
        make_scenario(
            snap_none_fc,
            scenario_id="SC-NONE-FC",
            interventions=(
                HypotheticalTransferIntervention(
                    intervention_id="IV-OK-NONE-FC",
                    from_facility_id="FAC-DONOR",
                    to_facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    batch_id="B-D1",
                    link_id="LNK-D-TO-R",
                    quantity=20,
                    scheduled_dispatch_date=AS_OF,
                ),
            ),
            horizon_days=1,
            configuration=SimulationConfiguration(
                redistribution_config=RedistributionConfig(donor_protection_horizon_days=5),
                recalculate_network_intelligence=False,
            ),
        ),
    )
    assert res_none_fc.transfer_activity[0].status_reason == "EXECUTED_HYPOTHETICAL_TRANSFER"

    # Empty-pairs snapshot via execute_simulation_kernel checks if proc_items: False cleanly
    snap_empty_pairs = snap.model_copy(
        update={
            "batches": (),
            "forecasts": (),
            "consumption_histories": (),
            "expiry_summaries": (),
            "inbound_shipments": (),
            "transfer_proposals": (),
            "workflow_states": (),
            "safety_stock_overrides": (),
            "safety_stock_results": (),
        }
    )
    empty_kern_out = execute_simulation_kernel(
        snapshot=snap_empty_pairs,
        scenario_id="SC-EMPTY-PAIRS",
        plan=ScheduledScenarioPlan(
            simulation_start_date=AS_OF,
            simulation_end_date=AS_OF,
            ordered_events=(),
            ordered_interventions=(),
        ),
        configuration=SimulationConfiguration(recalculate_network_intelligence=True),
    )
    assert empty_kern_out.procurement_summary is None

    # Multiple TransportDisruptionEvents + missing inbound shipment in aggregate_scenario_metrics
    sc_multi_td = make_scenario(
        snap,
        scenario_id="SC-MULTI-TD",
        events=(
            TransportDisruptionEvent(
                event_id="TD-1",
                transit_link_id="LNK-D-TO-R",
                start_date=AS_OF,
                end_date=AS_OF,
                additional_transit_days=1,
            ),
            TransportDisruptionEvent(
                event_id="TD-2",
                transit_link_id="LNK-D-TO-R",
                start_date=AS_OF + datetime.timedelta(days=1),
                end_date=AS_OF + datetime.timedelta(days=1),
                additional_transit_days=1,
            ),
        ),
        horizon_days=3,
    )
    res_multi_td = run_scenario_simulation(snap, sc_multi_td)
    unmatched_delay = SupplierDelayEvent(
        event_id="SD-UNMATCHED",
        supplier_id="SUP-1",
        inbound_shipment_id="INB-MISSING",
        effective_date=AS_OF,
        additional_delay_days=2,
    )
    # Call aggregate_scenario_metrics from a direct plan execution with an unmatched delay event
    plan_for_metrics = ScheduledScenarioPlan(
        simulation_start_date=AS_OF,
        simulation_end_date=AS_OF + datetime.timedelta(days=2),
        ordered_events=(*sc_multi_td.events, unmatched_delay),
        ordered_interventions=(),
    )
    direct_metrics = aggregate_scenario_metrics(
        snapshot=snap,
        ordered_events=plan_for_metrics.ordered_events,
        kernel_output=execute_simulation_kernel(
            snapshot=snap,
            scenario_id="SC-MULTI-TD-M",
            plan=ScheduledScenarioPlan(
                simulation_start_date=AS_OF,
                simulation_end_date=AS_OF + datetime.timedelta(days=2),
                ordered_events=sc_multi_td.events,
                ordered_interventions=(),
            ),
            configuration=SimulationConfiguration(recalculate_network_intelligence=False),
        ),
    )
    assert len(res_multi_td.route_disruption_history) == 2
    assert direct_metrics.affected_facilities_count >= 2
