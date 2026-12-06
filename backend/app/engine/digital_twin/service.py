import datetime

from app.engine.digital_twin.comparison import build_scenario_comparison, rank_scenario_results
from app.engine.digital_twin.constants import (
    DEFAULT_SIMULATION_HORIZON_DAYS,
    ENGINE_NAME,
    ENGINE_VERSION,
    MAX_SCENARIO_COMBINATIONS,
    SOURCE_MODULE_VERSIONS,
)
from app.engine.digital_twin.domain import (
    DigitalTwinSimulationResult,
    MultiScenarioComparisonResult,
    SimulationRunProvenance,
)
from app.engine.digital_twin.engine import execute_simulation_kernel
from app.engine.digital_twin.event_scheduler import (
    ScheduledScenarioPlan,
    validate_and_schedule_scenario,
)
from app.engine.digital_twin.explanations import (
    build_confidence_and_assumptions,
    build_scenario_explanation,
)
from app.engine.digital_twin.fingerprints import (
    compute_config_fingerprint,
    compute_deterministic_run_id,
    compute_scenario_fingerprint,
    compute_snapshot_fingerprint,
)
from app.engine.digital_twin.intervention import (
    HypotheticalTransferIntervention,
    transfer_proposal_to_intervention,
)
from app.engine.digital_twin.metrics import aggregate_scenario_metrics
from app.engine.digital_twin.scenario import ScenarioDefinition, SimulationConfiguration
from app.engine.digital_twin.snapshot import (
    DigitalTwinSnapshot,
    SnapshotMetadata,
    WorkflowStateSnapshot,
)
from app.engine.digital_twin.validation import DigitalTwinValidationError
from app.engine.expiry.domain import (
    ExpiryBatch,
    ExpiryMedicineInfo,
    FacilityMedicineExpirySummary,
)
from app.engine.forecasting.domain import ForecastResponse
from app.engine.procurement.domain import InboundShipment, SupplierOption
from app.engine.redistribution.domain import (
    HistoricalConsumptionSeries,
    RedistributionFacility,
    RedistributionInput,
    SafetyStockOverride,
    SafetyStockResult,
    TransferProposal,
    TransitLink,
)
from app.engine.redistribution.service import plan_redistribution


def create_digital_twin_snapshot(
    *,
    snapshot_id: str,
    as_of_date: datetime.date,
    source_version: str,
    simulator_seed: int,
    facilities: tuple[RedistributionFacility, ...],
    medicines: tuple[ExpiryMedicineInfo, ...],
    batches: tuple[ExpiryBatch, ...],
    forecasts: tuple[ForecastResponse, ...],
    consumption_histories: tuple[HistoricalConsumptionSeries, ...] = (),
    expiry_summaries: tuple[FacilityMedicineExpirySummary, ...] = (),
    transit_links: tuple[TransitLink, ...] = (),
    suppliers: tuple[SupplierOption, ...] = (),
    inbound_shipments: tuple[InboundShipment, ...] = (),
    transfer_proposals: tuple[TransferProposal, ...] = (),
    workflow_states: tuple[WorkflowStateSnapshot, ...] = (),
    safety_stock_overrides: tuple[SafetyStockOverride, ...] = (),
    safety_stock_results: tuple[SafetyStockResult, ...] = (),
) -> DigitalTwinSnapshot:
    """Build and canonically fingerprint one validated, immutable DigitalTwinSnapshot."""
    if not forecasts:
        raise DigitalTwinValidationError(
            "create_digital_twin_snapshot requires non-empty forecasts."
        )

    # Coverage window equals minimum common forecast coverage across all snapshot pairs
    min_len = min(len(fc.daily_forecasts) for fc in forecasts)
    if min_len < 1:
        raise DigitalTwinValidationError("All forecasts must cover at least one calendar day.")
    forecast_end = as_of_date + datetime.timedelta(days=min_len - 1)

    meta = SnapshotMetadata(
        snapshot_id=snapshot_id,
        as_of_date=as_of_date,
        source_version=source_version,
        simulator_seed=simulator_seed,
        forecast_coverage_days=min_len,
        forecast_start_date=as_of_date,
        forecast_end_date=forecast_end,
        snapshot_fingerprint="",
    )
    snap = DigitalTwinSnapshot(
        metadata=meta,
        facilities=facilities,
        medicines=medicines,
        batches=batches,
        consumption_histories=consumption_histories,
        forecasts=forecasts,
        expiry_summaries=expiry_summaries,
        transit_links=transit_links,
        suppliers=suppliers,
        inbound_shipments=inbound_shipments,
        transfer_proposals=transfer_proposals,
        workflow_states=workflow_states,
        safety_stock_overrides=safety_stock_overrides,
        safety_stock_results=safety_stock_results,
    )
    fp = compute_snapshot_fingerprint(snap)
    return snap.model_copy(
        update={"metadata": snap.metadata.model_copy(update={"snapshot_fingerprint": fp})}
    )


def build_baseline_scenario(
    snapshot: DigitalTwinSnapshot,
    *,
    simulation_horizon_days: int = DEFAULT_SIMULATION_HORIZON_DAYS,
    configuration: SimulationConfiguration | None = None,
    scenario_id: str = "BASELINE",
) -> ScenarioDefinition:
    """Create the deterministic zero-disruption baseline scenario matching a snapshot."""
    cfg = configuration if configuration is not None else SimulationConfiguration()
    snap_fp = snapshot.metadata.snapshot_fingerprint or compute_snapshot_fingerprint(snapshot)
    return ScenarioDefinition(
        scenario_id=scenario_id,
        scenario_name="Baseline Equivalent Simulation",
        description="Unmodified baseline simulation with zero hypothetical events.",
        base_snapshot_id=snapshot.metadata.snapshot_id,
        base_snapshot_fingerprint=snap_fp,
        simulation_start_date=snapshot.metadata.as_of_date,
        simulation_horizon_days=simulation_horizon_days,
        events=(),
        interventions=(),
        configuration=cfg,
    )


def run_baseline_simulation(
    snapshot: DigitalTwinSnapshot,
    *,
    simulation_horizon_days: int = DEFAULT_SIMULATION_HORIZON_DAYS,
    configuration: SimulationConfiguration | None = None,
) -> DigitalTwinSimulationResult:
    """Run an isolated baseline simulation comparing identically against itself."""
    baseline = build_baseline_scenario(
        snapshot,
        simulation_horizon_days=simulation_horizon_days,
        configuration=configuration,
    )
    return run_scenario_simulation(snapshot, baseline)


def run_scenario_simulation(
    snapshot: DigitalTwinSnapshot,
    scenario: ScenarioDefinition,
) -> DigitalTwinSimulationResult:
    """Validate and execute baseline + scenario on independent isolated virtual copies."""
    snap_fp = snapshot.metadata.snapshot_fingerprint or compute_snapshot_fingerprint(snapshot)
    if snapshot.metadata.snapshot_fingerprint != snap_fp:
        snapshot = snapshot.model_copy(
            update={
                "metadata": snapshot.metadata.model_copy(update={"snapshot_fingerprint": snap_fp})
            }
        )

    scen_plan = validate_and_schedule_scenario(snapshot, scenario)
    baseline_def = build_baseline_scenario(
        snapshot,
        simulation_horizon_days=scenario.simulation_horizon_days,
        configuration=scenario.configuration,
    )
    base_plan = ScheduledScenarioPlan(
        simulation_start_date=scen_plan.simulation_start_date,
        simulation_end_date=scen_plan.simulation_end_date,
        ordered_events=(),
        ordered_interventions=(),
    )

    baseline_kernel = execute_simulation_kernel(
        snapshot=snapshot,
        scenario_id=baseline_def.scenario_id,
        plan=base_plan,
        configuration=scenario.configuration,
    )
    if scenario.events or scenario.interventions:
        scenario_kernel = execute_simulation_kernel(
            snapshot=snapshot,
            scenario_id=scenario.scenario_id,
            plan=scen_plan,
            configuration=scenario.configuration,
        )
    else:
        scenario_kernel = baseline_kernel

    baseline_metrics = aggregate_scenario_metrics(
        snapshot=snapshot,
        kernel_output=baseline_kernel,
        ordered_events=(),
    )
    scenario_metrics = aggregate_scenario_metrics(
        snapshot=snapshot,
        kernel_output=scenario_kernel,
        ordered_events=scen_plan.ordered_events,
    )
    assumptions = build_confidence_and_assumptions(
        snapshot=snapshot,
        scenario_kernel=scenario_kernel,
        ordered_events=scen_plan.ordered_events,
        ordered_interventions=scen_plan.ordered_interventions,
    )

    affected_facs_temp = tuple(sorted({s.facility_id for s in scenario_kernel.shortage_events}))
    comparison = build_scenario_comparison(
        baseline_metrics=baseline_metrics,
        scenario_metrics=scenario_metrics,
        ordered_events=scen_plan.ordered_events,
        affected_facilities=affected_facs_temp,
    )
    explanation = build_scenario_explanation(
        baseline_kernel=baseline_kernel,
        scenario_kernel=scenario_kernel,
        baseline_metrics=baseline_metrics,
        scenario_metrics=scenario_metrics,
        comparison=comparison,
        ordered_events=scen_plan.ordered_events,
        ordered_interventions=scen_plan.ordered_interventions,
        assumptions=assumptions,
    )
    # Sync comparison's affected_facility_references cleanly with complete affected facilities list
    final_comparison = comparison.model_copy(
        update={
            "deltas": tuple(
                d.model_copy(
                    update={"affected_facility_references": explanation.affected_facilities}
                )
                for d in comparison.deltas
            )
        }
    )

    scen_fp = compute_scenario_fingerprint(scenario)
    cfg_fp = compute_config_fingerprint(scenario.configuration)
    run_id = compute_deterministic_run_id(
        snapshot_fingerprint=snap_fp,
        scenario_fingerprint=scen_fp,
        configuration_fingerprint=cfg_fp,
    )
    ev_refs = [f"SNAPSHOT:{snapshot.metadata.snapshot_id}:{snap_fp[:12]}"]
    ev_refs.extend(f"EVENT:{ev.event_id}" for ev in scen_plan.ordered_events)
    ev_refs.extend(f"INTERVENTION:{iv.intervention_id}" for iv in scen_plan.ordered_interventions)
    if scenario_kernel.redistribution_summary is not None:
        ev_refs.extend(
            f"M03_PROPOSAL:{p.proposal_id}"
            for p in scenario_kernel.redistribution_summary.proposals
        )
    if scenario_kernel.procurement_summary is not None:
        ev_refs.extend(
            f"M04_SUGGESTION:{s.suggestion_id}"
            for s in scenario_kernel.procurement_summary.suggestions
        )

    provenance = SimulationRunProvenance(
        run_id=run_id,
        engine_name=ENGINE_NAME,
        engine_version=ENGINE_VERSION,
        snapshot_id=snapshot.metadata.snapshot_id,
        snapshot_fingerprint=snap_fp,
        scenario_id=scenario.scenario_id,
        scenario_fingerprint=scen_fp,
        configuration_fingerprint=cfg_fp,
        source_module_versions=dict(SOURCE_MODULE_VERSIONS),
        evidence_references=tuple(ev_refs),
    )

    return DigitalTwinSimulationResult(
        provenance=provenance,
        baseline_metrics=baseline_metrics,
        scenario_metrics=scenario_metrics,
        comparison=final_comparison,
        confidence_and_assumptions=assumptions,
        explanation=explanation,
        facility_timeline=scenario_kernel.facility_timeline,
        medicine_timeline=scenario_kernel.medicine_timeline,
        route_disruption_history=scenario_kernel.route_disruption_history,
        shortage_events=scenario_kernel.shortage_events,
        expiry_events=scenario_kernel.expiry_events,
        transfer_activity=scenario_kernel.transfer_activity,
        procurement_activity=scenario_kernel.procurement_activity,
        unresolved_shortages=scenario_kernel.unresolved_shortages,
        event_ledger=scenario_kernel.event_ledger,
    )


def compare_scenarios(
    snapshot: DigitalTwinSnapshot,
    scenarios: tuple[ScenarioDefinition, ...],
) -> MultiScenarioComparisonResult:
    """Execute and rank multiple isolated candidate scenarios against identical baseline."""
    if not scenarios or len(scenarios) > MAX_SCENARIO_COMBINATIONS:
        raise DigitalTwinValidationError(
            f"Scenario comparison count must be in [1, {MAX_SCENARIO_COMBINATIONS}], "
            f"got {len(scenarios)}."
        )
    seen_ids: set[str] = set()
    for sc in scenarios:
        if sc.scenario_id in seen_ids:
            raise DigitalTwinValidationError(f"Duplicate scenario_id: {sc.scenario_id!r}.")
        seen_ids.add(sc.scenario_id)

    results = tuple(run_scenario_simulation(snapshot, sc) for sc in scenarios)
    rankings = rank_scenario_results(results)
    snap_fp = snapshot.metadata.snapshot_fingerprint or compute_snapshot_fingerprint(snapshot)
    return MultiScenarioComparisonResult(
        snapshot_id=snapshot.metadata.snapshot_id,
        snapshot_fingerprint=snap_fp,
        baseline_metrics=results[0].baseline_metrics,
        rankings=rankings,
        best_scenario_id=rankings[0].scenario_id,
        results=results,
    )


def generate_candidate_transfer_interventions(
    snapshot: DigitalTwinSnapshot,
    *,
    configuration: SimulationConfiguration | None = None,
) -> tuple[HypotheticalTransferIntervention, ...]:
    """Generate hypothetical transfer interventions cleanly using Module 03 read-only."""
    cfg = configuration if configuration is not None else SimulationConfiguration()
    summary = plan_redistribution(
        RedistributionInput(
            as_of_date=snapshot.metadata.as_of_date,
            facilities=snapshot.facilities,
            medicines=snapshot.medicines,
            batches=snapshot.batches,
            forecasts=snapshot.forecasts,
            expiry_summaries=snapshot.expiry_summaries,
            transit_links=snapshot.transit_links,
            consumption_histories=snapshot.consumption_histories,
            safety_stock_overrides=snapshot.safety_stock_overrides,
            config=cfg.redistribution_config,
        )
    )
    return tuple(transfer_proposal_to_intervention(prop) for prop in summary.proposals)
