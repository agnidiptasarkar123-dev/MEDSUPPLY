export type UserRole =
  | "VIEWER"
  | "DEMO_REVIEWER"
  | "DEMO_VIEWER"
  | "DEMO_PHARMACIST"
  | "DEMO_SUPPLY_MANAGER"
  | "DEMO_ADMIN"
  | "PHARMACIST"
  | "SUPPLY_MANAGER"
  | "ADMIN";
export type RiskTier = "CRITICAL" | "HIGH" | "MEDIUM" | "LOW" | "UNKNOWN";
export type ExpiryRiskTier = "CRITICAL" | "HIGH" | "MEDIUM" | "LOW" | "UNKNOWN";
export type ExplanationDepth = "STANDARD" | "DETAILED" | "TECHNICAL";
export type ExplanationType =
  "STOCKOUT" | "EXPIRY" | "REDISTRIBUTION" | "PROCUREMENT" | "NETWORK";
export type AuditVerificationState = "VERIFIED" | "FAILED" | "NOT_VERIFIED";
export type PdfCapabilityStatus =
  "AVAILABLE" | "UNAVAILABLE_NO_DEPENDENCY" | "RENDER_FAILED";

export interface PaginationMeta {
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface ResponseMeta {
  request_id: string;
  pagination?: PaginationMeta | null;
}

export interface ApiSuccessResponse<T> {
  success: true;
  data: T;
  request_id: string;
  meta?: ResponseMeta;
}

export interface ApiErrorResponse {
  success: false;
  error: {
    code: string;
    message: string;
    details?: Record<string, string | number | boolean | null>;
  };
  request_id: string;
  meta?: ResponseMeta;
}

export interface AuthenticatedUser {
  id: string;
  username: string;
  role: UserRole;
  assigned_facility_id: string | null;
  display_name?: string | null;
  job_title?: string | null;
  sandbox_id?: string | null;
  expires_at?: string | null;
  is_active: boolean;
  token_version: number;
  version: number;
}

export interface DemoPortalInfo {
  role: UserRole;
  title: string;
  job_title: string;
  description: string;
  landing_route: string;
}

export interface DemoConfigData {
  demo_mode: boolean;
  environment_badge: string;
  ttl_minutes: number;
  role_label: string;
  portals?: DemoPortalInfo[];
}

export interface DemoAccessCredentialsData {
  display_name: string;
  job_title: string;
  username: string;
  password: string;
  role: UserRole;
  assigned_facility_id?: string | null;
  sandbox_id?: string | null;
  landing_route?: string;
  environment_badge: string;
  expires_at: string;
  ttl_seconds: number;
  regeneration_token?: string;
}

export interface UserPublicView extends AuthenticatedUser {
  created_at: string;
  updated_at: string;
}

export type RegistrationStatus =
  | "DRAFT"
  | "EMAIL_VERIFICATION_PENDING"
  | "PENDING_ADMIN_APPROVAL"
  | "APPROVED"
  | "REJECTED"
  | "EXPIRED"
  | "CANCELLED";

export interface RegistrationPublicView {
  id: string;
  full_name: string;
  work_email: string;
  requested_username: string;
  job_title: string;
  organization: string;
  requested_role: UserRole | string;
  requested_facility_id: string | null;
  explanation: string | null;
  status: RegistrationStatus;
  email_verified: boolean;
  email_delivery_mode: string;
  more_info_prompt: string | null;
  applicant_followup_note: string | null;
  approved_role: string | null;
  approved_facility_id: string | null;
  decision_reason: string | null;
  decided_by_user_id: string | null;
  decided_at: string | null;
  created_user_id: string | null;
  sandbox_id: string | null;
  expires_at: string | null;
  created_at: string;
  updated_at: string;
  version: number;
}

export interface RegistrationSubmissionReceipt {
  registration: RegistrationPublicView;
  lookup_secret: string;
  verification_code: string | null;
  notice: string;
}

export interface PermissionMatrixRow {
  permission_key: string;
  capability: string;
  notes: string;
  viewer: boolean;
  pharmacist: boolean;
  supply_manager: boolean;
  admin: boolean;
}

export interface PermissionMatrixResponse {
  rows: PermissionMatrixRow[];
}

export interface RevokeSessionsResponse {
  user_id: string;
  sessions_revoked: number;
  new_token_version: number;
}

export interface HealthData {
  status: string;
  environment: string;
  database_ready: boolean;
  regional_state_seeded: boolean;
  pdf_capability: PdfCapabilityStatus;
  server_time_utc?: string;
  display_timezone?: string;
  demo_mode?: boolean;
}

export interface EvidenceFact {
  fact_id: string;
  source_module: string;
  metric_name: string;
  display_label: string;
  typed_value: string | number | boolean | null;
  unit: string;
  epistemic_category: string;
  confidence_status: string;
  provenance: {
    formula_or_rule: string;
    source_path: string;
    as_of_date: string;
  };
}

export interface CalculationStep {
  name: string;
  formula: string;
  inputs: string;
  output: string;
  epistemic_category: string;
}

export interface ThresholdCheck {
  threshold_name: string;
  threshold_rule: string;
  observed_or_projected_value: string;
  outcome: string;
}

export interface ConstraintEvaluation {
  constraint_name: string;
  status: string;
  detail: string;
}

export interface UncertaintyNote {
  kind: string;
  source_module: string;
  confidence_status: string | null;
  summary: string;
}

export interface DecisionExplanation {
  explanation_id: string;
  explanation_type: ExplanationType;
  recommendation_id: string;
  facility_id: string;
  medicine_id: string;
  batch_id: string | null;
  title: string;
  executive_summary: string;
  plain_language_explanation: string;
  technical_explanation: string;
  why_it_was_flagged: string;
  evidence_facts: EvidenceFact[];
  calculations: CalculationStep[];
  thresholds: ThresholdCheck[];
  constraints: ConstraintEvaluation[];
  uncertainties: UncertaintyNote[];
  assumptions: string[];
  recommended_review_steps: string[];
  confidence_status: string;
  explanation_status: string;
  generation_method: string;
  generated_at_snapshot: string;
  depth: ExplanationDepth;
}

export interface TransferProposal {
  proposal_id: string;
  as_of_date: string;
  from_facility_id: string;
  to_facility_id: string;
  medicine_id: string;
  batch_id: string;
  link_id: string;
  quantity: number;
  transit_days: number;
  departure_date: string;
  expected_arrival_date: string;
  donor_projected_stock_before_transfer: number;
  donor_protected_reserve: number;
  donor_remaining_surplus: number;
  receiver_projected_stock_at_arrival: number;
  receiver_need: number;
  receiver_risk_before_transfer: RiskTier;
  receiver_risk_after_proposed_transfer: RiskTier;
  donor_risk_after_proposed_transfer: RiskTier;
  remaining_shelf_life_on_arrival: number;
  projected_wastage_avoided: number;
  status: string;
  confidence_status: string;
}

export interface ProcurementSuggestion {
  suggestion_id: string;
  facility_id: string;
  medicine_id: string;
  supplier_id: string | null;
  as_of_date: string;
  lead_time_days: number | null;
  expected_arrival_date: string | null;
  usable_stock: number;
  lead_time_demand: number | null;
  safety_stock: number | null;
  reorder_point: number | null;
  inventory_position: number;
  raw_order_quantity: number | null;
  final_order_quantity: number | null;
  stockout_before_arrival: boolean;
  uncovered_demand_before_arrival: number;
  post_arrival_expiry_risk: string;
  procurement_action: string;
  confidence_status: string;
  scenarios: {
    baseline_no_transfer_order_quantity: number | null;
    committed_order_quantity: number | null;
    conditional_order_quantity: number | null;
    committed_transfer_inbound_units: number;
    conditional_transfer_inbound_units: number;
  };
}

export interface BottleneckFinding {
  finding_id: string;
  finding_type: string;
  severity: RiskTier;
  evidence_classification: string;
  title: string;
  summary: string;
  affected_facility_ids: string[];
  affected_medicine_ids: string[];
  affected_supplier_ids: string[];
  affected_transit_link_ids: string[];
  contributing_factors: string[];
  confidence_status: string;
  score_dimensions: {
    severity: RiskTier;
    normalized_priority_index: number;
    scoring_rationale: string;
  };
  recommended_review_actions: Array<{
    action_code: string;
    description: string;
    advisory_only: boolean;
  }>;
}

export interface FacilityMedicineStatusRow {
  facility_id: string;
  facility_name: string;
  medicine_id: string;
  medicine_name: string;
  unit: string;
  usable_stock: number;
  expired_stock: number;
  forecast_daily_demand: number | null;
  days_of_cover: number | null;
  stockout_risk_tier: RiskTier;
  expiry_risk_tier: ExpiryRiskTier;
  projected_wastage_units: number | null;
  reserved_outbound_units: number;
}

export interface DashboardSummaryData {
  as_of_date: string;
  server_time_utc: string;
  snapshot_generated_at_utc: string;
  display_timezone: string;
  is_simulated_data: boolean;
  simulator_seed: number;
  facilities_count: number;
  medicines_count: number;
  total_usable_units: number;
  total_expired_units: number;
  critical_stockout_pairs: number;
  high_stockout_pairs: number;
  expiring_batches_count: number;
  projected_wastage_units: number;
  transfer_proposals_count: number;
  procurement_orders_recommended: number;
  pending_workflow_approvals: number;
  critical_bottlenecks_count: number;
  high_bottlenecks_count: number;
  audit_verification_state: AuditVerificationState;
  status_matrix: FacilityMedicineStatusRow[];
  top_transfer_proposals: TransferProposal[];
  top_procurement_suggestions: ProcurementSuggestion[];
  top_bottlenecks: BottleneckFinding[];
  network_explanation: DecisionExplanation;
}

export type TimeSeriesRangeKey = "7D" | "1M" | "6M" | "1Y" | "CUSTOM";

export interface DashboardTimeSeriesPoint {
  bucket_key: string;
  label: string;
  start_date: string;
  end_date: string;
  demand_units: number;
  inventory_level_units: number;
  lower_demand_bound: number | null;
  upper_demand_bound: number | null;
  series_kind: "OBSERVED" | "FORECAST";
  receipts_units: number;
}

export interface MonthlyNavBucket {
  month_key: string;
  label: string;
  total_demand_units: number;
  closing_inventory_units: number;
  days_count: number;
}

export interface DashboardTimeSeriesData {
  facility_id: string;
  facility_name: string;
  medicine_id: string;
  medicine_name: string;
  unit: string;
  range_key: TimeSeriesRangeKey;
  granularity: "DAILY" | "MONTHLY";
  as_of_date: string;
  range_start_date: string;
  range_end_date: string;
  server_time_utc: string;
  snapshot_generated_at_utc: string;
  display_timezone: string;
  is_simulated_data: boolean;
  current_usable_stock: number;
  predicted_stockout_date: string | null;
  total_demand_units: number;
  total_receipts_units: number;
  net_stock_change_units: number;
  points: DashboardTimeSeriesPoint[];
  monthly_strip: MonthlyNavBucket[];
}

export interface FacilityRef {
  facility_id: string;
  facility_name: string;
  facility_type: string;
  transport_capacity: number | null;
}

export interface MedicineRef {
  medicine_id: string;
  medicine_name: string;
  unit: string;
  criticality: string;
}

export interface InventoryBatchView {
  batch_id: string;
  facility_id: string;
  facility_name: string;
  medicine_id: string;
  medicine_name: string;
  unit: string;
  quantity: number;
  reserved_quantity: number;
  available_quantity: number;
  expiry_date: string;
  days_until_expiry: number;
  is_expired: boolean;
  within_expiry_window: boolean;
  projected_wastage_units: number | null;
}

export interface PaginatedInventoryBatches {
  items: InventoryBatchView[];
  facilities: FacilityRef[];
  medicines: MedicineRef[];
  as_of_date: string;
  total_usable_units: number;
  total_expired_units: number;
  total_reserved_units: number;
  total: number;
  page: number;
  page_size: number;
}

export interface DailyForecastPoint {
  forecast_date: string;
  weekday_name: string;
  weekday_factor: number;
  predicted_units: number | null;
  lower_prediction_bound: number | null;
  upper_prediction_bound: number | null;
}

export interface ForecastResponse {
  facility_id: string;
  facility_name: string;
  medicine_id: string;
  medicine_name: string;
  unit: string;
  as_of_date: string;
  usable_stock: number;
  expired_stock: number;
  forecast_daily_demand: number | null;
  demand_lower_bound: number | null;
  demand_upper_bound: number | null;
  days_of_cover: number | null;
  predicted_stockout_date: string | null;
  risk_tier: RiskTier;
  observation_count: number;
  observation_coverage: number;
  confidence_status: string;
  data_quality_warnings: string[];
  daily_forecasts: DailyForecastPoint[];
}

export interface ExpiringBatchAlert {
  facility_id: string;
  medicine_id: string;
  batch_id: string;
  days_until_expiry: number;
  expiry_date: string;
  original_quantity: number;
  projected_quantity_consumed: number | null;
  projected_wastage: number | null;
  projected_wastage_percentage: number | null;
  expiry_risk: ExpiryRiskTier;
  recommendation_type: string;
}

export interface FacilityMedicineExpirySummary {
  facility_id: string;
  facility_name: string;
  medicine_id: string;
  medicine_name: string;
  unit: string;
  opening_usable_inventory: number;
  already_expired_inventory: number;
  projected_consumption: number | null;
  total_projected_wastage: number | null;
  wastage_rate: number | null;
  at_risk_batch_count: number;
  overall_expiry_status: ExpiryRiskTier;
  sensitivity_scenarios: {
    available: boolean;
    low_demand_wastage: number | null;
    expected_demand_wastage: number | null;
    high_demand_wastage: number | null;
  };
}

export interface ExpiryOverviewData {
  as_of_date: string;
  expiry_window_days: number;
  total_projected_wastage_units: number;
  total_at_risk_batches: number;
  summaries: FacilityMedicineExpirySummary[];
  alerts: ExpiringBatchAlert[];
}

export interface TransitLink {
  link_id: string;
  from_facility_id: string;
  to_facility_id: string;
  transit_days: number;
  max_units: number;
}

export interface RejectedCandidate {
  from_facility_id: string | null;
  to_facility_id: string | null;
  medicine_id: string;
  batch_id: string | null;
  link_id: string | null;
  rejection_reason: string;
  detail: string;
}

export interface RedistributionOverviewData {
  as_of_date: string;
  proposals: TransferProposal[];
  rejected_candidates: RejectedCandidate[];
  transit_links: TransitLink[];
  total_transfer_units: number;
  total_shortage_units_addressed: number;
  total_wastage_units_saved: number;
  unresolved_shortage_units: number;
}

export interface SupplierOption {
  supplier_id: string;
  supplier_name: string;
  medicine_id: string;
  lead_time_days: number;
  minimum_order_quantity: number;
  order_multiple: number;
}

export interface InboundShipment {
  inbound_id: string;
  facility_id: string;
  medicine_id: string;
  quantity: number;
  expected_arrival_date: string;
  status: string;
}

export interface ProcurementOverviewData {
  as_of_date: string;
  summary: {
    planning_as_of_date: string;
    facilities_analysed: number;
    reorder_alert_count: number;
    emergency_review_count: number;
    total_committed_order_units: number;
    total_conditional_order_units: number;
    suggestions: ProcurementSuggestion[];
  };
  suppliers: SupplierOption[];
  inbound_shipments: InboundShipment[];
}

export interface WorkflowRecordView {
  workflow_id: string;
  source_recommendation_id: string;
  recommendation_type: "TRANSFER" | "PROCUREMENT";
  source_module: string;
  facility_id: string;
  to_facility_id: string | null;
  medicine_id: string;
  batch_id: string | null;
  original_quantity: number;
  current_status: string;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface AuditLogEntryView {
  sequence_number: number;
  event_id: string;
  actor_user_id: string | null;
  actor_role: string;
  action: string;
  entity_type: string;
  entity_id: string;
  previous_status: string | null;
  new_status: string | null;
  reason: string | null;
  event_timestamp_iso: string;
  request_id: string;
  previous_hash: string;
  current_hash: string;
}

export interface AuditVerificationResult {
  verified: boolean;
  total_entries_checked: number;
  first_invalid_sequence: number | null;
  chain_head_hash: string | null;
  verification_timestamp: string;
}

export interface SimulationMetrics {
  scenario_id: string;
  stockout_risk_count: number;
  critical_stockout_count: number;
  total_unmet_demand_units: number;
  projected_expiry_wastage_units: number;
  hypothetical_transfer_units: number;
  hypothetical_procurement_units: number;
  unresolved_shortage_units: number;
  blocked_route_count: number;
}

export interface SimulationResult {
  provenance: {
    run_id: string;
    scenario_id: string;
    snapshot_fingerprint: string;
  };
  baseline_metrics: SimulationMetrics;
  scenario_metrics: SimulationMetrics;
  comparison: {
    wastage_avoided_units: number;
    unmet_demand_reduced_units: number;
    summary_headline: string;
    deltas: Array<{
      metric_name: string;
      baseline_value: number;
      scenario_value: number;
      absolute_delta: number;
      assessment: string;
      interpretation: string;
    }>;
  };
  explanation: {
    what_changed_from_baseline: string;
    applied_events_summary: string[];
    limiting_assumptions: string[];
  };
}

export interface SimulationBaselineData {
  snapshot_id: string;
  snapshot_fingerprint: string;
  as_of_date: string;
  default_horizon_days: number;
  facilities: FacilityRef[];
  medicines: MedicineRef[];
  transit_links: TransitLink[];
  suppliers: SupplierOption[];
  inbound_shipments: InboundShipment[];
  baseline_result: SimulationResult;
}

export interface SimulationRunSummaryItem {
  run_id: string;
  scenario_id: string;
  scenario_name: string;
  created_at: string;
  shortage_delta: number;
  wastage_delta: number;
  stockout_incidents_delta: number;
}

export interface GraphNodeView {
  node_id: string;
  label: string;
  node_type: string;
  risk_tier: string;
  usable_stock: number;
  bottleneck_count: number;
}

export interface GraphEdgeView {
  link_id: string;
  from_facility_id: string;
  to_facility_id: string;
  transit_days: number;
  max_units: number;
  is_single_route: boolean;
  disruption_count: number;
}

export interface NetworkOverviewData {
  report: {
    report_id: string;
    as_of_date: string;
    critical_findings: number;
    high_findings: number;
    medium_findings: number;
    low_findings: number;
    findings: BottleneckFinding[];
    network_dependency_summary: {
      total_nodes: number;
      total_edges: number;
      directed_transit_links: number;
      connected_facility_pairs: number;
      single_route_link_count: number;
      network_fragmentation_components: number;
      weakly_connected_components: number;
      strongly_connected_components: number;
      disconnected_components: number;
    };
    supplier_dependency_summary: {
      medicines_with_suppliers: number;
      single_supplier_medicines: number;
      high_concentration_medicines: number;
      hhi_by_medicine: Record<string, number | null>;
    };
    simulation_disclaimer: string;
  };
  nodes: GraphNodeView[];
  edges: GraphEdgeView[];
}

export interface ReportSummaryListItem {
  report_id: string;
  snapshot_id: string;
  title: string;
  as_of_date: string;
  created_at: string;
  audit_verification_state: AuditVerificationState;
}

export interface GeneratedReportDetail {
  report_id: string;
  title: string;
  created_at: string;
  pdf_capability: PdfCapabilityStatus;
  report: {
    report_id: string;
    snapshot_metadata: {
      as_of_date: string;
      report_snapshot_id: string;
    };
    executive_overview: {
      audit_verification_state: AuditVerificationState;
      kpis: Array<{
        metric_id: string;
        metric_name: string;
        value: string | number | boolean | null;
        unit: string;
        evidence_classification: string;
        source_module: string;
      }>;
    };
    executive_narrative: {
      sections: Array<{
        question_number: number;
        question: string;
        answer: string;
        insufficient_evidence: boolean;
      }>;
    };
    data_quality_report: {
      total_issues: number;
      issues: Array<{
        affected_entity: string;
        source_module: string;
        issue_type: string;
        severity: string;
        impact_on_report_interpretation: string;
      }>;
    };
  };
}

export interface PlatformSettingsConfig {
  forecast_horizon_days: number;
  smoothing_alpha: number;
  expiry_window_days: number;
  donor_protection_horizon_days: number;
  target_cover_days: number;
  safety_stock_z_score: number;
  procurement_target_cover_days: number;
  default_simulation_horizon_days: number;
}

export interface PlatformSettingsView {
  settings: PlatformSettingsConfig;
  version: number;
  seed: number;
  as_of_date: string;
  updated_at: string;
}
