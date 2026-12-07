import { apiRequest, generateIdempotencyKey } from "./client";
import type {
  AuditLogEntryView,
  AuditVerificationResult,
  AuthenticatedUser,
  DashboardSummaryData,
  DashboardTimeSeriesData,
  DecisionExplanation,
  DemoAccessCredentialsData,
  DemoConfigData,
  ExpiryOverviewData,
  ExplanationDepth,
  ExplanationType,
  ForecastResponse,
  GeneratedReportDetail,
  HealthData,
  NetworkOverviewData,
  PaginatedInventoryBatches,
  PermissionMatrixResponse,
  PlatformSettingsConfig,
  PlatformSettingsView,
  ProcurementOverviewData,
  RedistributionOverviewData,
  RegistrationPublicView,
  RegistrationSubmissionReceipt,
  ReportSummaryListItem,
  RevokeSessionsResponse,
  SimulationBaselineData,
  SimulationResult,
  SimulationRunSummaryItem,
  TimeSeriesRangeKey,
  UserPublicView,
  UserRole,
  WorkflowRecordView,
} from "../types/api";

export const api = {
  health: () =>
    apiRequest<HealthData>("/api/v1/health", {
      skipUnauthorizedBroadcast: true,
    }),

  auth: {
    me: () =>
      apiRequest<AuthenticatedUser>("/api/v1/auth/me", {
        skipUnauthorizedBroadcast: true,
      }),
    login: (username: string, password: string, rememberMe = false) =>
      apiRequest<AuthenticatedUser>("/api/v1/auth/login", {
        method: "POST",
        body: { username, password, remember_me: rememberMe },
        skipUnauthorizedBroadcast: true,
      }),
    demoConfig: (signal?: AbortSignal) =>
      apiRequest<DemoConfigData>("/api/v1/auth/demo-config", {
        skipUnauthorizedBroadcast: true,
        signal,
      }),
    requestDemoAccess: (role?: UserRole, regenerationToken?: string | null) =>
      apiRequest<DemoAccessCredentialsData>("/api/v1/auth/demo-access", {
        method: "POST",
        body: role
          ? {
              role,
              regeneration_token: regenerationToken ?? null,
            }
          : undefined,
        skipUnauthorizedBroadcast: true,
      }),
    logout: () =>
      apiRequest<{ logged_out: boolean }>("/api/v1/auth/logout", {
        method: "POST",
        skipUnauthorizedBroadcast: true,
      }),
    changePassword: (currentPassword: string, newPassword: string) =>
      apiRequest<{ updated: boolean }>("/api/v1/auth/change-password", {
        method: "POST",
        body: {
          current_password: currentPassword,
          new_password: newPassword,
        },
      }),
  },

  dashboard: (signal?: AbortSignal) =>
    apiRequest<DashboardSummaryData>("/api/v1/dashboard/summary", {
      signal,
    }),

  dashboardTimeseries: (
    params: {
      facility_id?: string;
      medicine_id?: string;
      range?: TimeSeriesRangeKey;
      start_date?: string;
      end_date?: string;
    },
    signal?: AbortSignal,
  ) => {
    const qs = new URLSearchParams();
    if (params.facility_id) qs.set("facility_id", params.facility_id);
    if (params.medicine_id) qs.set("medicine_id", params.medicine_id);
    qs.set("range", params.range ?? "1M");
    if (params.start_date) qs.set("start_date", params.start_date);
    if (params.end_date) qs.set("end_date", params.end_date);
    return apiRequest<DashboardTimeSeriesData>(
      `/api/v1/dashboard/timeseries?${qs.toString()}`,
      { signal },
    );
  },

  inventory: (
    params: {
      facility_id?: string;
      medicine_id?: string;
      status?: string;
      page?: number;
      page_size?: number;
    },
    signal?: AbortSignal,
  ) => {
    const qs = new URLSearchParams();
    if (params.facility_id) qs.set("facility_id", params.facility_id);
    if (params.medicine_id) qs.set("medicine_id", params.medicine_id);
    if (params.status) qs.set("status", params.status);
    qs.set("page", String(params.page ?? 1));
    qs.set("page_size", String(params.page_size ?? 25));
    return apiRequest<PaginatedInventoryBatches>(
      `/api/v1/inventory/batches?${qs.toString()}`,
      { signal },
    );
  },

  forecasts: (
    params: { facility_id?: string; medicine_id?: string } = {},
    signal?: AbortSignal,
  ) => {
    const qs = new URLSearchParams();
    if (params.facility_id) qs.set("facility_id", params.facility_id);
    if (params.medicine_id) qs.set("medicine_id", params.medicine_id);
    qs.set("page", "1");
    qs.set("page_size", "50");
    return apiRequest<{ items: ForecastResponse[]; total: number }>(
      `/api/v1/forecasts?${qs.toString()}`,
      { signal },
    );
  },

  expiry: (
    params: {
      facility_id?: string;
      medicine_id?: string;
      risk_tier?: string;
    } = {},
    signal?: AbortSignal,
  ) => {
    const qs = new URLSearchParams();
    if (params.facility_id) qs.set("facility_id", params.facility_id);
    if (params.medicine_id) qs.set("medicine_id", params.medicine_id);
    if (params.risk_tier) qs.set("risk_tier", params.risk_tier);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiRequest<ExpiryOverviewData>(`/api/v1/expiry${suffix}`, {
      signal,
    });
  },

  redistribution: {
    proposals: (signal?: AbortSignal) =>
      apiRequest<RedistributionOverviewData>(
        "/api/v1/redistribution/proposals",
        {
          signal,
        },
      ),
    workflows: (signal?: AbortSignal) =>
      apiRequest<{ items: WorkflowRecordView[] }>(
        "/api/v1/redistribution/workflows",
        { signal },
      ),
    queueProposal: (proposalId: string) =>
      apiRequest<WorkflowRecordView>(
        `/api/v1/redistribution/proposals/${proposalId}/workflows`,
        {
          method: "POST",
          idempotencyKey: generateIdempotencyKey("queue-trf"),
        },
      ),
    actionWorkflow: (
      workflow: WorkflowRecordView,
      action: "approve" | "reject" | "dispatch" | "complete",
      reason: string,
      rejectionCategory = "OTHER",
    ) => {
      const body =
        action === "approve"
          ? {
              source_recommendation_id: workflow.source_recommendation_id,
              reviewed_quantity: workflow.original_quantity,
              expected_version: workflow.version,
              note: reason,
            }
          : action === "reject"
            ? {
                rejection_category: rejectionCategory,
                reason,
                expected_version: workflow.version,
              }
            : {
                expected_version: workflow.version,
                note: reason,
              };
      return apiRequest<WorkflowRecordView>(
        `/api/v1/redistribution/workflows/${workflow.workflow_id}/${action}`,
        {
          method: "POST",
          body,
          idempotencyKey: generateIdempotencyKey(`trf-${action}`),
        },
      );
    },
  },

  procurement: {
    suggestions: (signal?: AbortSignal) =>
      apiRequest<ProcurementOverviewData>("/api/v1/procurement/suggestions", {
        signal,
      }),
    workflows: (signal?: AbortSignal) =>
      apiRequest<{ items: WorkflowRecordView[] }>(
        "/api/v1/procurement/workflows",
        { signal },
      ),
    queueSuggestion: (suggestionId: string) =>
      apiRequest<WorkflowRecordView>(
        `/api/v1/procurement/suggestions/${suggestionId}/workflows`,
        {
          method: "POST",
          idempotencyKey: generateIdempotencyKey("queue-prc"),
        },
      ),
    actionWorkflow: (
      workflow: WorkflowRecordView,
      action: "approve" | "reject" | "mark-ordered" | "mark-received",
      reason: string,
      rejectionCategory = "OTHER",
    ) => {
      const body =
        action === "approve"
          ? {
              source_recommendation_id: workflow.source_recommendation_id,
              reviewed_quantity: workflow.original_quantity,
              expected_version: workflow.version,
              note: reason,
            }
          : action === "reject"
            ? {
                rejection_category: rejectionCategory,
                reason,
                expected_version: workflow.version,
              }
            : {
                expected_version: workflow.version,
                note: reason,
              };
      return apiRequest<WorkflowRecordView>(
        `/api/v1/procurement/workflows/${workflow.workflow_id}/${action}`,
        {
          method: "POST",
          body,
          idempotencyKey: generateIdempotencyKey(`prc-${action}`),
        },
      );
    },
  },

  explanation: (
    entityType: ExplanationType,
    entityId: string,
    depth: ExplanationDepth,
    signal?: AbortSignal,
  ) =>
    apiRequest<{ explanation: DecisionExplanation; depth: ExplanationDepth }>(
      `/api/v1/explanations/${entityType}/${encodeURIComponent(entityId)}?depth=${depth}`,
      { signal, useCache: true },
    ),

  simulations: {
    baseline: (signal?: AbortSignal) =>
      apiRequest<SimulationBaselineData>("/api/v1/simulations/baseline", {
        signal,
      }),
    runs: (signal?: AbortSignal) =>
      apiRequest<{ items: SimulationRunSummaryItem[]; total: number }>(
        "/api/v1/simulations/runs",
        { signal },
      ),
    run: (payload: unknown) =>
      apiRequest<SimulationResult>("/api/v1/simulations/run", {
        method: "POST",
        body: payload,
        idempotencyKey: generateIdempotencyKey("sim-run"),
      }),
    compare: (scenarios: unknown[]) =>
      apiRequest<{
        best_scenario_id: string | null;
        rankings: Array<{
          rank: number;
          scenario_id: string;
          scenario_name: string;
          run_id: string;
          unmet_demand_reduction_units: number;
          unresolved_shortage_reduction_units: number;
          wastage_avoided_units: number;
          total_unmet_demand_units: number;
          projected_expiry_wastage_units: number;
        }>;
        results: SimulationResult[];
      }>("/api/v1/simulations/compare", {
        method: "POST",
        body: { scenarios },
        idempotencyKey: generateIdempotencyKey("sim-cmp"),
      }),
  },

  network: (severity?: string, signal?: AbortSignal) =>
    apiRequest<NetworkOverviewData>(
      severity
        ? `/api/v1/network/overview?severity=${encodeURIComponent(severity)}`
        : "/api/v1/network/overview",
      { signal },
    ),

  reports: {
    list: (signal?: AbortSignal) =>
      apiRequest<{ items: ReportSummaryListItem[]; total: number }>(
        "/api/v1/reports",
        { signal },
      ),
    detail: (reportId: string, signal?: AbortSignal) =>
      apiRequest<GeneratedReportDetail>(`/api/v1/reports/${reportId}`, {
        signal,
      }),
    generate: (payload: {
      title: string;
      facility_ids?: string[];
      medicine_ids?: string[];
      page?: number;
      page_size?: number;
    }) =>
      apiRequest<GeneratedReportDetail>("/api/v1/reports/generate", {
        method: "POST",
        body: payload,
        idempotencyKey: generateIdempotencyKey("rep-gen"),
      }),
    compare: (leftId: string, rightId: string) =>
      apiRequest<{
        baseline_report_id: string;
        candidate_report_id: string;
        summary: string;
        deltas: Array<{
          metric_id: string;
          metric_name: string;
          baseline_value: number | null;
          candidate_value: number | null;
          absolute_delta: number | null;
          interpretation: string;
        }>;
      }>(
        `/api/v1/reports/compare?previous_report_id=${encodeURIComponent(leftId)}&current_report_id=${encodeURIComponent(rightId)}`,
      ),
  },

  audit: {
    list: (
      params: { action?: string; page?: number; page_size?: number } = {},
      signal?: AbortSignal,
    ) => {
      const qs = new URLSearchParams();
      if (params.action) qs.set("action", params.action);
      qs.set("page", String(params.page ?? 1));
      qs.set("page_size", String(params.page_size ?? 50));
      return apiRequest<{
        items: AuditLogEntryView[];
        total: number;
      }>(`/api/v1/audit-log?${qs.toString()}`, { signal });
    },
    verify: () =>
      apiRequest<AuditVerificationResult>("/api/v1/audit-log/verify"),
  },

  settings: {
    get: (signal?: AbortSignal) =>
      apiRequest<PlatformSettingsView>("/api/v1/settings", { signal }),
    update: (settings: PlatformSettingsConfig, expectedVersion: number) =>
      apiRequest<PlatformSettingsView>("/api/v1/settings", {
        method: "PATCH",
        body: { ...settings, expected_version: expectedVersion },
        idempotencyKey: generateIdempotencyKey("set-upd"),
      }),
    resetSimulator: (reason?: string, reseedDemo = true) =>
      apiRequest<{ workflows_reset_count: number; seed?: number }>(
        "/api/v1/simulator/reset",
        {
          method: "POST",
          body: {
            reason:
              reason ??
              "Administrator triggered baseline regional simulation reset.",
            reseed_demo: reseedDemo,
          },
          idempotencyKey: generateIdempotencyKey("sim-rst"),
        },
      ),
  },

  users: {
    list: (signal?: AbortSignal) =>
      apiRequest<{ items: UserPublicView[]; total: number }>("/api/v1/users", {
        signal,
      }),
    create: (payload: {
      username: string;
      password: string;
      role: UserRole;
      assigned_facility_id: string | null;
    }) =>
      apiRequest<UserPublicView>("/api/v1/users", {
        method: "POST",
        body: payload,
        idempotencyKey: generateIdempotencyKey("usr-new"),
      }),
    toggleActive: (userId: string, _isActive: boolean, version: number) =>
      apiRequest<UserPublicView>(
        `/api/v1/users/${userId}/deactivate?expected_version=${version}`,
        {
          method: "POST",
        },
      ),
    updateRoleScope: (
      userId: string,
      payload: {
        role?: UserRole;
        assigned_facility_id?: string | null;
        clear_facility_assignment?: boolean;
        expected_version: number;
      },
    ) =>
      apiRequest<UserPublicView>(`/api/v1/users/${userId}`, {
        method: "PATCH",
        body: payload,
      }),
    revokeSessions: (userId: string, reason?: string) =>
      apiRequest<RevokeSessionsResponse>(
        `/api/v1/users/${userId}/revoke-sessions`,
        {
          method: "POST",
          body: reason ? { reason } : {},
          idempotencyKey: generateIdempotencyKey("usr-rev"),
        },
      ),
  },

  permissions: {
    matrix: (signal?: AbortSignal) =>
      apiRequest<PermissionMatrixResponse>("/api/v1/permissions/matrix", {
        signal,
      }),
  },

  registrations: {
    submit: (payload: {
      full_name: string;
      work_email: string;
      password: string;
      job_title: string;
      organization: string;
      requested_role: UserRole;
      requested_facility_id: string | null;
      explanation: string | null;
      submit_as_draft?: boolean;
      require_email_verification?: boolean;
    }) =>
      apiRequest<RegistrationSubmissionReceipt>("/api/v1/registrations", {
        method: "POST",
        body: payload,
        skipUnauthorizedBroadcast: true,
      }),
    applicantAction: (
      registrationId: string,
      payload: {
        lookup_secret: string;
        action:
          "STATUS" | "SUBMIT" | "VERIFY_EMAIL" | "RESPOND_INFO" | "CANCEL";
        verification_code?: string | null;
        followup_note?: string | null;
      },
    ) =>
      apiRequest<RegistrationPublicView>(
        `/api/v1/registrations/${registrationId}/applicant-action`,
        {
          method: "POST",
          body: payload,
          skipUnauthorizedBroadcast: true,
        },
      ),
    list: (
      params: { status?: string; page?: number; page_size?: number } = {},
      signal?: AbortSignal,
    ) => {
      const qs = new URLSearchParams();
      if (params.status) qs.set("status", params.status);
      qs.set("page", String(params.page ?? 1));
      qs.set("page_size", String(params.page_size ?? 50));
      return apiRequest<{
        items: RegistrationPublicView[];
        total: number;
      }>(`/api/v1/registrations?${qs.toString()}`, { signal });
    },
    approve: (
      registrationId: string,
      payload: {
        confirm_authorized: boolean;
        assigned_role: UserRole;
        assigned_facility_id: string | null;
        reason: string;
        expected_version: number;
      },
    ) =>
      apiRequest<RegistrationPublicView>(
        `/api/v1/registrations/${registrationId}/approve`,
        {
          method: "POST",
          body: payload,
          idempotencyKey: generateIdempotencyKey("reg-app"),
        },
      ),
    reject: (
      registrationId: string,
      payload: { reason: string; expected_version: number },
    ) =>
      apiRequest<RegistrationPublicView>(
        `/api/v1/registrations/${registrationId}/reject`,
        {
          method: "POST",
          body: payload,
          idempotencyKey: generateIdempotencyKey("reg-rej"),
        },
      ),
    requestInfo: (
      registrationId: string,
      payload: { prompt: string; expected_version: number },
    ) =>
      apiRequest<RegistrationPublicView>(
        `/api/v1/registrations/${registrationId}/request-info`,
        {
          method: "POST",
          body: payload,
        },
      ),
  },
};
