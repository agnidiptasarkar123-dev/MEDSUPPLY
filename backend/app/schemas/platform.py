import datetime
import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.engine.decision_intelligence.domain import (
    DecisionExplanation,
    ExplanationDepth,
)
from app.engine.digital_twin.domain import (
    DigitalTwinSimulationResult,
)
from app.engine.digital_twin.events import ScenarioEvent
from app.engine.digital_twin.intervention import ScenarioIntervention
from app.engine.expiry.domain import (
    ExpiringBatchAlert,
    ExpiryBatch,
    ExpiryMedicineInfo,
    ExpiryRiskTier,
    FacilityMedicineExpirySummary,
)
from app.engine.forecasting.domain import (
    ForecastResponse,
    RiskTier,
)
from app.engine.network_intelligence.domain import (
    BottleneckFinding,
    ExpiryObservationRecord,
    HistoricalInventoryObservation,
    NetworkIntelligenceReport,
    RouteDisruptionObservation,
    SupplierDeliveryObservation,
    SupplierSupplyShareRecord,
)
from app.engine.procurement.domain import (
    InboundShipment,
    ProcurementNetworkSummary,
    ProcurementSuggestion,
    SupplierOption,
)
from app.engine.redistribution.domain import (
    HistoricalConsumptionSeries,
    RedistributionFacility,
    RejectedCandidate,
    SafetyStockOverride,
    TransferProposal,
    TransitLink,
)
from app.engine.reporting.constants import AuditVerificationState, CsvTableType, PdfCapabilityStatus
from app.engine.reporting.domain import (
    HistoricalComparisonReport,
    PrintReadyReportDocument,
    RegionalOperationalReport,
)

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATE_KEY_NAMES = frozenset(
    {
        "date",
        "as_of_date",
        "expiry_date",
        "expected_arrival_date",
        "expected_batch_expiry_date",
        "expected_date",
        "actual_date",
        "observation_start_date",
        "observation_end_date",
        "disruption_date",
        "observation_date",
        "start_date",
        "end_date",
        "effective_date",
        "scheduled_dispatch_date",
        "assumed_order_date",
        "assumed_delivery_date",
        "forecast_date",
        "simulation_start_date",
        "simulation_end_date",
        "reporting_period_start",
        "reporting_period_end",
        "created_date",
        "updated_date",
        "decided_date",
        "event_date",
        "departure_date",
        "arrival_date",
        "predicted_stockout_date",
        "suggested_order_date",
        "latest_feasible_order_date",
        "donor_batch_expiry_date",
        "first_shortage_date",
        "earliest_projected_stockout_date",
        "earliest_observation_date",
        "latest_observation_date",
    }
)


def coerce_json_dates(obj: object, *, key_name: str = "") -> object:
    """Recursively convert ISO YYYY-MM-DD strings on known date fields into datetime.date."""
    if isinstance(obj, dict):
        return {str(k): coerce_json_dates(v, key_name=str(k)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [coerce_json_dates(item, key_name=key_name) for item in obj]
    if isinstance(obj, tuple):
        return tuple(coerce_json_dates(item, key_name=key_name) for item in obj)
    if (
        isinstance(obj, str)
        and (key_name in _DATE_KEY_NAMES or key_name.endswith("_date"))
        and _ISO_DATE_RE.match(obj)
    ):
        return datetime.date.fromisoformat(obj)
    return obj


class PlatformSettingsConfig(BaseModel):
    """Persisted tunable engine configuration validated within safe bounds."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    forecast_horizon_days: Annotated[int, Field(ge=7, le=90)] = 30
    smoothing_alpha: Annotated[float, Field(ge=0.05, le=0.95)] = 0.30
    expiry_window_days: Annotated[int, Field(ge=7, le=180)] = 45
    donor_protection_horizon_days: Annotated[int, Field(ge=3, le=60)] = 14
    target_cover_days: Annotated[int, Field(ge=7, le=60)] = 14
    safety_stock_z_score: Annotated[float, Field(ge=0.0, le=3.0)] = 1.65
    procurement_target_cover_days: Annotated[int, Field(ge=7, le=90)] = 14
    default_simulation_horizon_days: Annotated[int, Field(ge=7, le=30)] = 14


class UpdatePlatformSettingsRequest(BaseModel):
    """Admin-only settings mutation payload with mandatory audit reason."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    settings: PlatformSettingsConfig
    reason: Annotated[str, Field(min_length=5, max_length=500)]
    expected_version: Annotated[int, Field(ge=1)]


class PlatformSettingsView(BaseModel):
    """Current platform engine settings with optimistic concurrency version."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    settings: PlatformSettingsConfig
    version: int
    seed: int
    as_of_date: datetime.date
    updated_at: datetime.datetime


class RegionalWorldData(BaseModel):
    """Validated simulated healthcare network snapshot powering all nine modules."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    seed: int
    as_of_date: datetime.date
    facilities: tuple[RedistributionFacility, ...]
    medicines: tuple[ExpiryMedicineInfo, ...]
    batches: tuple[ExpiryBatch, ...]
    consumption_histories: tuple[HistoricalConsumptionSeries, ...]
    transit_links: tuple[TransitLink, ...]
    suppliers: tuple[SupplierOption, ...]
    inbound_shipments: tuple[InboundShipment, ...]
    safety_stock_overrides: tuple[SafetyStockOverride, ...] = ()
    historical_inventory_observations: tuple[HistoricalInventoryObservation, ...] = ()
    supplier_deliveries: tuple[SupplierDeliveryObservation, ...] = ()
    supplier_shares: tuple[SupplierSupplyShareRecord, ...] = ()
    route_disruption_observations: tuple[RouteDisruptionObservation, ...] = ()
    expiry_observations: tuple[ExpiryObservationRecord, ...] = ()

    @model_validator(mode="before")
    @classmethod
    def _coerce_dates(cls, value: object) -> object:
        return coerce_json_dates(value)


class HealthResponse(BaseModel):
    """Public service health & readiness payload (no internal stack or secrets)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: str
    environment: str
    database_ready: bool
    regional_state_seeded: bool
    pdf_capability: PdfCapabilityStatus
    server_time_utc: datetime.datetime
    display_timezone: str
    demo_mode: bool


class FacilityMedicineStatusRow(BaseModel):
    """Aggregated stockout and expiry matrix cell derived strictly from Modules 01 and 02."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    facility_id: str
    facility_name: str
    medicine_id: str
    medicine_name: str
    unit: str
    usable_stock: int
    expired_stock: int
    forecast_daily_demand: float | None
    days_of_cover: float | None
    stockout_risk_tier: RiskTier
    expiry_risk_tier: ExpiryRiskTier
    projected_wastage_units: float | None
    reserved_outbound_units: int


class DashboardSummaryResponse(BaseModel):
    """Top-level command center overview computed strictly from Modules 01-09."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    as_of_date: datetime.date
    server_time_utc: datetime.datetime
    snapshot_generated_at_utc: datetime.datetime
    display_timezone: str
    is_simulated_data: bool = True
    simulator_seed: int
    facilities_count: int
    medicines_count: int
    total_usable_units: int
    total_expired_units: int
    critical_stockout_pairs: int
    high_stockout_pairs: int
    expiring_batches_count: int
    projected_wastage_units: float
    transfer_proposals_count: int
    procurement_orders_recommended: int
    pending_workflow_approvals: int
    critical_bottlenecks_count: int
    high_bottlenecks_count: int
    audit_verification_state: AuditVerificationState
    status_matrix: tuple[FacilityMedicineStatusRow, ...]
    top_transfer_proposals: tuple[TransferProposal, ...]
    top_procurement_suggestions: tuple[ProcurementSuggestion, ...]
    top_bottlenecks: tuple[BottleneckFinding, ...]
    network_explanation: DecisionExplanation


class DashboardTimeSeriesPoint(BaseModel):
    """Unified observed/projected demand and inventory trajectory bucket."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    bucket_key: str
    label: str
    start_date: datetime.date
    end_date: datetime.date
    demand_units: float
    inventory_level_units: float
    lower_demand_bound: float | None = None
    upper_demand_bound: float | None = None
    series_kind: str  # "OBSERVED" | "FORECAST"
    receipts_units: float = 0.0


class MonthlyNavBucket(BaseModel):
    """Compact month summary selector for 6M/1Y dashboard windows."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    month_key: str
    label: str
    total_demand_units: float
    closing_inventory_units: float
    days_count: int


class DashboardTimeSeriesResponse(BaseModel):
    """Aggregated backend time-series payload across 7D, 1M, 6M, 1Y, and CUSTOM ranges."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    facility_id: str
    facility_name: str
    medicine_id: str
    medicine_name: str
    unit: str
    range_key: str
    granularity: str  # "DAILY" | "MONTHLY"
    as_of_date: datetime.date
    range_start_date: datetime.date
    range_end_date: datetime.date
    server_time_utc: datetime.datetime
    snapshot_generated_at_utc: datetime.datetime
    display_timezone: str
    is_simulated_data: bool = True
    current_usable_stock: int
    predicted_stockout_date: datetime.date | None
    total_demand_units: float
    total_receipts_units: float
    net_stock_change_units: float
    points: tuple[DashboardTimeSeriesPoint, ...]
    monthly_strip: tuple[MonthlyNavBucket, ...]


class InventoryBatchView(BaseModel):
    """Batch-level inventory record combining observed batch state with FEFO status."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    batch_id: str
    facility_id: str
    facility_name: str
    medicine_id: str
    medicine_name: str
    unit: str
    quantity: int
    reserved_quantity: int
    available_quantity: int
    expiry_date: datetime.date
    days_until_expiry: int
    is_expired: bool
    within_expiry_window: bool
    projected_wastage_units: float | None


class PaginatedInventoryBatchesResponse(BaseModel):
    """Paginated batch inventory view with network totals."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    items: tuple[InventoryBatchView, ...]
    facilities: tuple[RedistributionFacility, ...]
    medicines: tuple[ExpiryMedicineInfo, ...]
    as_of_date: datetime.date
    total_usable_units: int
    total_expired_units: int
    total_reserved_units: int
    total: int
    page: int
    page_size: int


class PaginatedForecastsResponse(BaseModel):
    """Paginated Module 01 forecast list."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    items: tuple[ForecastResponse, ...]
    as_of_date: datetime.date
    total: int
    page: int
    page_size: int


class ExpiryOverviewResponse(BaseModel):
    """Authoritative Module 02 FEFO expiry summary and alerts."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    as_of_date: datetime.date
    expiry_window_days: int
    total_projected_wastage_units: float
    total_at_risk_batches: int
    summaries: tuple[FacilityMedicineExpirySummary, ...]
    alerts: tuple[ExpiringBatchAlert, ...]


class RedistributionOverviewResponse(BaseModel):
    """Authoritative Module 03 transfer optimization plan."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    as_of_date: datetime.date
    proposals: tuple[TransferProposal, ...]
    rejected_candidates: tuple[RejectedCandidate, ...]
    transit_links: tuple[TransitLink, ...]
    total_transfer_units: int
    total_shortage_units_addressed: int
    total_wastage_units_saved: float
    unresolved_shortage_units: int


class ProcurementOverviewResponse(BaseModel):
    """Authoritative Module 04 procurement suggestions across Scenarios A/B/C."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    as_of_date: datetime.date
    summary: ProcurementNetworkSummary
    suppliers: tuple[SupplierOption, ...]
    inbound_shipments: tuple[InboundShipment, ...]


class ExplanationQueryResponse(BaseModel):
    """Module 05 evidence-grounded explanation envelope."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    explanation: DecisionExplanation
    depth: ExplanationDepth


class SimulationBaselineResponse(BaseModel):
    """Read-only baseline Digital Twin state and catalog options for building scenarios."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    snapshot_id: str
    snapshot_fingerprint: str
    as_of_date: datetime.date
    default_horizon_days: int
    facilities: tuple[RedistributionFacility, ...]
    medicines: tuple[ExpiryMedicineInfo, ...]
    transit_links: tuple[TransitLink, ...]
    suppliers: tuple[SupplierOption, ...]
    inbound_shipments: tuple[InboundShipment, ...]
    baseline_result: DigitalTwinSimulationResult


class RunSimulationRequest(BaseModel):
    """Digital Twin scenario run request (strictly read-only relative to live state)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    scenario_id: Annotated[str, Field(min_length=2, max_length=80)]
    scenario_name: Annotated[str, Field(min_length=2, max_length=160)]
    description: Annotated[str, Field(min_length=3, max_length=500)]
    simulation_horizon_days: Annotated[int, Field(ge=1, le=30)] = 14
    events: tuple[ScenarioEvent, ...] = ()
    interventions: tuple[ScenarioIntervention, ...] = ()

    @model_validator(mode="before")
    @classmethod
    def _coerce_dates(cls, value: object) -> object:
        return coerce_json_dates(value)


class CompareScenariosRequest(BaseModel):
    """Multi-scenario comparison request executed against an identical isolated snapshot."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    scenarios: Annotated[tuple[RunSimulationRequest, ...], Field(min_length=1, max_length=6)]


class SimulationRunSummaryItem(BaseModel):
    """Compact summary item for persisted Digital Twin scenario runs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    scenario_id: str
    scenario_name: str
    base_snapshot_fingerprint: str
    created_at: datetime.datetime
    shortage_delta: float
    wastage_delta: float
    stockout_incidents_delta: int


class PaginatedSimulationRunsResponse(BaseModel):
    """Paginated history of saved simulation runs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    items: tuple[SimulationRunSummaryItem, ...]
    total: int
    page: int
    page_size: int


class GraphNodeView(BaseModel):
    """Interactive topology node view for Module 08 regional network map."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    node_id: str
    label: str
    node_type: str
    risk_tier: str
    usable_stock: int
    bottleneck_count: int


class GraphEdgeView(BaseModel):
    """Directed transit edge view for Module 08 network visualization."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    link_id: str
    from_facility_id: str
    to_facility_id: str
    transit_days: int
    max_units: int
    is_single_route: bool
    disruption_count: int


class NetworkOverviewResponse(BaseModel):
    """Complete Module 08 regional topology and bottleneck findings."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    report: NetworkIntelligenceReport
    nodes: tuple[GraphNodeView, ...]
    edges: tuple[GraphEdgeView, ...]


class GenerateReportRequest(BaseModel):
    """Request to generate and persist a deterministic Module 09 report."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    title: Annotated[str, Field(min_length=3, max_length=160)] = "Regional Operational Report"
    facility_ids: tuple[str, ...] = ()
    medicine_ids: tuple[str, ...] = ()
    page: Annotated[int, Field(ge=1)] = 1
    page_size: Annotated[int, Field(ge=1, le=100)] = 25


class ReportSummaryListItem(BaseModel):
    """Metadata summary of a generated persisted operational report."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    report_id: str
    snapshot_id: str
    title: str
    as_of_date: datetime.date
    created_at: datetime.datetime
    audit_verification_state: AuditVerificationState


class PaginatedReportSummariesResponse(BaseModel):
    """Paginated generated report archive."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    items: tuple[ReportSummaryListItem, ...]
    total: int
    page: int
    page_size: int


class GeneratedReportDetailResponse(BaseModel):
    """Full structured Module 09 report with explicit PDF availability status."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    report_id: str
    title: str
    created_at: datetime.datetime
    pdf_capability: PdfCapabilityStatus
    report: RegionalOperationalReport


class ReportPdfCapabilityResponse(BaseModel):
    """Honest Module 09 PDF export response when native PDF library is absent or available."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: PdfCapabilityStatus
    message: str
    print_ready_document: PrintReadyReportDocument | None = None


class ReportCsvExportResponse(BaseModel):
    """Sanitized CSV export bundle returned cleanly via API or downloaded directly."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    table_type: CsvTableType
    filename: str
    content: str


class ReportCompareResponse(BaseModel):
    """Side-by-side deterministic report comparison result."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    comparison: HistoricalComparisonReport
