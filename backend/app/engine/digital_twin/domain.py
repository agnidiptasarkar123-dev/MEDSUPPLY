import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from app.engine.forecasting.domain import ConfidenceStatus, RiskTier


class MetricPolarity(StrEnum):
    """Directionality rule interpreting metric deltas consistently."""

    LOWER_IS_BETTER = "LOWER_IS_BETTER"
    HIGHER_IS_BETTER = "HIGHER_IS_BETTER"
    CONTEXTUAL = "CONTEXTUAL"


class DeltaAssessment(StrEnum):
    """Structured improvement/regression judgment for one compared metric."""

    IMPROVED = "IMPROVED"
    REGRESSED = "REGRESSED"
    UNCHANGED = "UNCHANGED"
    CONTEXTUAL_CHANGE = "CONTEXTUAL_CHANGE"


class FacilityTimelineEntry(BaseModel):
    """Daily facility-level aggregated state supporting Module 08 bottlenecks."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    date: datetime.date
    facility_id: str
    total_usable_stock_closing: float
    total_expected_demand: float
    total_consumed_units: float
    total_unmet_demand: float
    total_expired_wastage: float
    outbound_transfer_units: float
    inbound_arrived_units: float
    receiving_available: bool
    dispatch_available: bool
    dispensing_available: bool


class MedicineTimelineEntry(BaseModel):
    """Daily network medicine-level conservation and shortage summary for Module 08."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    date: datetime.date
    medicine_id: str
    total_usable_stock_closing: float
    total_expected_demand: float
    total_consumed_units: float
    total_unmet_demand: float
    total_expired_wastage: float


class RouteDisruptionEventRecord(BaseModel):
    """Structured daily route disruption trace for downstream bottleneck intelligence."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    date: datetime.date
    event_id: str
    transit_link_id: str
    from_facility_id: str
    to_facility_id: str
    route_blocked: bool
    effective_transit_days: int
    effective_max_units: int


class ShortageEventRecord(BaseModel):
    """Single-day unmet-demand incident on one facility-medicine pair."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    date: datetime.date
    facility_id: str
    medicine_id: str
    expected_demand: float
    consumed_units: float
    unmet_demand_units: float
    closing_usable_stock: float


class ExpiryEventRecord(BaseModel):
    """Batch-level simulated wastage event emitted when a batch expires at end of day."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    date: datetime.date
    facility_id: str
    medicine_id: str
    batch_id: str
    wasted_units: float


class TransferActivityRecord(BaseModel):
    """Execution trace of a hypothetical transfer intervention (never real Module 06 data)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    intervention_id: str
    source_proposal_id: str | None
    from_facility_id: str
    to_facility_id: str
    medicine_id: str
    batch_id: str
    link_id: str
    quantity: int
    dispatch_date: datetime.date
    expected_arrival_date: datetime.date
    batch_expiry_date: datetime.date
    executed: bool
    status_reason: str
    hypothetical: bool = True


class ProcurementActivityRecord(BaseModel):
    """Execution trace of a hypothetical procurement intervention."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    intervention_id: str
    source_suggestion_id: str | None
    facility_id: str
    medicine_id: str
    supplier_id: str
    quantity: int
    assumed_order_date: datetime.date
    effective_arrival_date: datetime.date
    expected_expiry_date: datetime.date
    hypothetical: bool = True


class UnresolvedShortageRecord(BaseModel):
    """Unresolved facility-medicine shortage surviving all active simulated interventions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    facility_id: str
    medicine_id: str
    first_shortage_date: datetime.date | None
    total_unmet_demand_units: float
    unmet_demand_days: int
    closing_usable_stock: float
    scenario_risk_tier: RiskTier
    confidence_status: ConfidenceStatus


class ScenarioMetrics(BaseModel):
    """Deterministic simulation KPI metrics derived strictly from virtual daily timelines."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    scenario_id: str
    snapshot_fingerprint: str
    simulation_start_date: datetime.date
    simulation_end_date: datetime.date
    facilities_analysed: int
    medicines_analysed: int
    stockout_risk_count: int
    critical_stockout_count: int
    high_stockout_count: int
    total_unmet_demand_units: float
    total_unmet_demand_days: int
    earliest_projected_stockout_date: datetime.date | None
    projected_expiry_wastage_units: float
    at_risk_batch_count: int
    hypothetical_transfer_count: int
    hypothetical_transfer_units: int
    hypothetical_procurement_units: int
    feasible_redistribution_proposal_count: int
    infeasible_transfer_count: int
    baseline_procurement_order_units: int
    committed_procurement_order_units: int
    conditional_procurement_order_units: int
    emergency_procurement_review_count: int
    unresolved_shortage_count: int
    unresolved_shortage_units: float
    blocked_route_count: int
    delayed_delivery_count: int
    donor_safety_violation_count: int
    affected_facilities_count: int
    affected_medicines_count: int
    disruption_event_count: int
    data_quality_warning_count: int


class MetricDelta(BaseModel):
    """Comparison record for a single KPI between Baseline and Scenario runs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    metric_name: str
    baseline_value: float
    scenario_value: float
    absolute_delta: float
    percentage_delta: float | None
    polarity: MetricPolarity
    assessment: DeltaAssessment
    interpretation: str
    affected_facility_references: tuple[str, ...]
    relevant_event_references: tuple[str, ...]


class ScenarioComparison(BaseModel):
    """Complete side-by-side baseline-to-scenario comparison."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    baseline_metrics: ScenarioMetrics
    scenario_metrics: ScenarioMetrics
    deltas: tuple[MetricDelta, ...]
    wastage_avoided_units: float
    unmet_demand_reduced_units: float
    summary_headline: str


class ScenarioConfidenceAndAssumptions(BaseModel):
    """Explicit separation of statistical baseline confidence from scenario assumptions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    baseline_forecast_confidences: dict[str, int]
    demand_overlay_assumptions: tuple[str, ...]
    supplier_delay_assumptions: tuple[str, ...]
    transport_and_facility_assumptions: tuple[str, ...]
    intervention_assumptions: tuple[str, ...]
    expiry_and_conservation_notes: tuple[str, ...]
    data_coverage_statement: str
    synthetic_disclaimer: str = (
        "Outputs are deterministic simulations on synthetic operational data using explicit "
        "what-if assumptions, not observed real-world outcomes or clinical predictions."
    )


class ScenarioExplanation(BaseModel):
    """Deterministic provenance-linked explanation answering all coordinator questions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    what_changed_from_baseline: str
    applied_events_summary: tuple[str, ...]
    affected_facilities: tuple[str, ...]
    affected_medicines: tuple[str, ...]
    demand_change_summary: str
    delivery_schedule_changes: tuple[str, ...]
    route_changes_summary: tuple[str, ...]
    days_of_cover_summary: str
    stockout_date_shifts: tuple[str, ...]
    expiry_wastage_summary: str
    interventions_summary: tuple[str, ...]
    infeasible_proposals_summary: tuple[str, ...]
    procurement_needs_summary: str
    unresolved_shortages_summary: tuple[str, ...]
    limiting_assumptions: tuple[str, ...]


class SimulationRunProvenance(BaseModel):
    """Reproducibility ledger recording exact version and fingerprint metadata."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    engine_name: str
    engine_version: str
    snapshot_id: str
    snapshot_fingerprint: str
    scenario_id: str
    scenario_fingerprint: str
    configuration_fingerprint: str
    source_module_versions: dict[str, str]
    evidence_references: tuple[str, ...]


class DigitalTwinSimulationResult(BaseModel):
    """Complete immutable output of running baseline + scenario in the Digital Twin."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provenance: SimulationRunProvenance
    baseline_metrics: ScenarioMetrics
    scenario_metrics: ScenarioMetrics
    comparison: ScenarioComparison
    confidence_and_assumptions: ScenarioConfidenceAndAssumptions
    explanation: ScenarioExplanation
    facility_timeline: tuple[FacilityTimelineEntry, ...]
    medicine_timeline: tuple[MedicineTimelineEntry, ...]
    route_disruption_history: tuple[RouteDisruptionEventRecord, ...]
    shortage_events: tuple[ShortageEventRecord, ...]
    expiry_events: tuple[ExpiryEventRecord, ...]
    transfer_activity: tuple[TransferActivityRecord, ...]
    procurement_activity: tuple[ProcurementActivityRecord, ...]
    unresolved_shortages: tuple[UnresolvedShortageRecord, ...]
    event_ledger: tuple[str, ...]


class ScenarioRankingEntry(BaseModel):
    """Ranked scenario comparison entry ordered deterministically by shortage mitigation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rank: int
    scenario_id: str
    scenario_name: str
    run_id: str
    unmet_demand_reduction_units: float
    unresolved_shortage_reduction_units: float
    wastage_avoided_units: float
    total_unmet_demand_units: float
    projected_expiry_wastage_units: float


class MultiScenarioComparisonResult(BaseModel):
    """Ranked comparison across multiple isolated candidate scenarios on one snapshot."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    snapshot_id: str
    snapshot_fingerprint: str
    baseline_metrics: ScenarioMetrics
    rankings: tuple[ScenarioRankingEntry, ...]
    best_scenario_id: str
    results: tuple[DigitalTwinSimulationResult, ...]
