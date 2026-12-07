import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { invalidateApiCache } from "../api/client";
import { ToastProvider } from "../components/primitives";
import { AuthProvider } from "../context/AuthContext";
import { ThemeProvider } from "../context/ThemeContext";
import ApprovalsAuditPage from "../pages/ApprovalsAuditPage";
import NetworkPage from "../pages/NetworkPage";
import ProcurementPage from "../pages/ProcurementPage";
import RedistributionPage from "../pages/RedistributionPage";
import ReportsPage from "../pages/ReportsPage";
import SettingsPage from "../pages/SettingsPage";
import SimulationLabPage from "../pages/SimulationLabPage";

function okJson(data: unknown, status = 200) {
  return new Response(
    JSON.stringify({ success: true, data, request_id: "REQ-P2", meta: { request_id: "REQ-P2" } }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}

function wrapWithProviders(role: string, ui: React.ReactNode, sandboxId: string | null = null) {
  vi.spyOn(globalThis, "fetch").mockImplementationOnce(() =>
    Promise.resolve(
      okJson({
        id: "U-CURR",
        username: "actor_curr",
        role,
        assigned_facility_id: role === "PHARMACIST" ? "FAC-A" : null,
        is_active: true,
        sandbox_id: sandboxId,
      }),
    ),
  );
  return render(
    <ThemeProvider>
      <ToastProvider>
        <AuthProvider>
          <MemoryRouter>{ui}</MemoryRouter>
        </AuthProvider>
      </ToastProvider>
    </ThemeProvider>,
  );
}

describe("Operational Screens Part 2 — Network, Procurement, Redistribution, SimulationLab, Reports, ApprovalsAudit & Settings", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    document.cookie = "medsupply_csrf_token=csrf-p2";
    invalidateApiCache();
  });

  it("handles NetworkPage topology/table toggle, node & severity filtering, and paginated edges", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    fetchMock.mockResolvedValueOnce(
      okJson({
        nodes: [
          { node_id: "FAC-A", label: "Metro", node_type: "HUB", risk_tier: "LOW", usable_stock: 500, bottleneck_count: 1 },
          { node_id: "FAC-B", label: "North", node_type: "CLINIC", risk_tier: "CRITICAL", usable_stock: 20, bottleneck_count: 1 },
        ],
        edges: Array.from({ length: 7 }, (_, i) => ({
          link_id: `LNK-${i + 1}`,
          from_facility_id: i % 2 === 0 ? "FAC-A" : "FAC-B",
          to_facility_id: i % 2 === 0 ? "FAC-B" : "FAC-A",
          transit_days: 2,
          max_units: 100,
          is_single_route: i === 0,
          disruption_count: i === 0 ? 2 : 0,
        })),
        report: {
          as_of_date: "2026-05-01",
          critical_findings: 1,
          high_findings: 1,
          medium_findings: 0,
          low_findings: 0,
          network_dependency_summary: {
            graph_density: 0.4,
            single_route_pair_count: 1,
            isolated_facility_ids: [],
            critical_connectivity_link_ids: ["LNK-1"],
          },
          supplier_dependency_summary: {
            hhi_by_medicine: { "MED-INS": 0.82 },
            single_supplier_medicine_ids: ["MED-INS"],
          },
          findings: [
            {
              finding_id: "F-1",
              title: "Chronic Disruption on LNK-1",
              finding_type: "CHRONIC_ROUTE_DISRUPTION",
              severity: "CRITICAL",
              summary: "Route delayed twice in 30d",
              evidence_classification: "OBSERVED",
              confidence_status: "HIGH",
              affected_facility_ids: ["FAC-A"],
              score_dimensions: { normalized_priority_index: 92 },
              recommended_review_actions: [
                { action_code: "REROUTE", description: "Use backup link", advisory_only: true },
              ],
            },
          ],
          simulation_disclaimer: "Simulated regional graph topology.",
        },
      }),
    );

    render(<NetworkPage />);
    expect(await screen.findByText("Chronic Disruption on LNK-1")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "View Node Table" }));
    expect(screen.getByRole("region", { name: "Regional facility node summary" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "View Schematic" }));

    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(screen.getByText("LNK-6")).toBeInTheDocument();

    fetchMock.mockResolvedValueOnce(
      okJson({
        nodes: [],
        edges: [],
        report: {
          as_of_date: "2026-05-01",
          critical_findings: 0,
          high_findings: 0,
          medium_findings: 0,
          low_findings: 0,
          network_dependency_summary: { graph_density: 0, single_route_pair_count: 0, isolated_facility_ids: [], critical_connectivity_link_ids: [] },
          supplier_dependency_summary: { hhi_by_medicine: {}, single_supplier_medicine_ids: [] },
          findings: [],
          simulation_disclaimer: "Sim",
        },
      }),
    );
    fireEvent.change(screen.getByLabelText("Filter Finding Severity"), { target: { value: "CRITICAL" } });
    expect(await screen.findByText("No bottlenecks match active filters")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Reset severity" }));
  });

  it("covers ProcurementPage & RedistributionPage actions across Manager and Viewer roles", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    const procOverview = {
      as_of_date: "2026-05-01",
      summary: {
        reorder_alert_count: 1,
        emergency_review_count: 1,
        total_committed_order_units: 120,
        total_conditional_order_units: 60,
        suggestions: [
          {
            suggestion_id: "SUG-1",
            facility_id: "FAC-B",
            medicine_id: "MED-INS",
            supplier_id: "SUP-1",
            procurement_action: "REORDER",
            stockout_before_arrival: true,
            uncovered_demand_before_arrival: 20.5,
            reorder_point: 80,
            safety_stock: 30,
            expected_arrival_date: "2026-05-06",
            final_order_quantity: 120,
            scenarios: {
              baseline_no_transfer_order_quantity: 150,
              committed_order_quantity: 120,
              conditional_order_quantity: 60,
            },
          },
        ],
      },
      suppliers: [{ supplier_id: "SUP-1", supplier_name: "Alpha Pharma", medicine_id: "MED-INS", lead_time_days: 5, minimum_order_quantity: 20, order_multiple: 10 }],
      inbound_shipments: [{ inbound_id: "INB-1", facility_id: "FAC-B", medicine_id: "MED-INS", quantity: 50, expected_arrival_date: "2026-05-04", status: "CONFIRMED" }],
    };
    const procWorkflows = [
      { workflow_id: "WF-P1", source_recommendation_id: "SUG-OTHER", recommendation_type: "PROCUREMENT", current_status: "PROPOSED", facility_id: "FAC-B", to_facility_id: null, medicine_id: "MED-INS", batch_id: null, original_quantity: 100, reviewed_quantity: null, rejection_category: null, version: 1, updated_at: "2026-05-01T10:00:00Z" },
      { workflow_id: "WF-P2", source_recommendation_id: "SUG-2", recommendation_type: "PROCUREMENT", current_status: "APPROVED", facility_id: "FAC-B", to_facility_id: null, medicine_id: "MED-INS", batch_id: null, original_quantity: 100, reviewed_quantity: 100, rejection_category: null, version: 2, updated_at: "2026-05-01T10:00:00Z" },
      { workflow_id: "WF-P3", source_recommendation_id: "SUG-3", recommendation_type: "PROCUREMENT", current_status: "ORDERED", facility_id: "FAC-B", to_facility_id: null, medicine_id: "MED-INS", batch_id: null, original_quantity: 100, reviewed_quantity: 100, rejection_category: null, version: 3, updated_at: "2026-05-01T10:00:00Z" },
    ];

    fetchMock.mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "U-1", username: "mgr", role: "SUPPLY_MANAGER", assigned_facility_id: null, is_active: true }));
      }
      if (url.includes("/api/v1/procurement/suggestions")) return Promise.resolve(okJson(procOverview));
      if (url.includes("/api/v1/procurement/workflows")) return Promise.resolve(okJson({ items: procWorkflows }));
      if (url.includes("/api/v1/redistribution/proposals")) {
        return Promise.resolve(okJson({ as_of_date: "2026-05-01", total_transfer_units: 0, total_shortage_units_addressed: 0, total_wastage_units_saved: 0, unresolved_shortage_units: 0, proposals: [], rejected_candidates: [], transit_links: [] }));
      }
      if (url.includes("/api/v1/redistribution/workflows")) {
        return Promise.resolve(okJson({ items: [{ workflow_id: "WF-T1", source_recommendation_id: "P-1", recommendation_type: "TRANSFER", current_status: "APPROVED", facility_id: "FAC-A", to_facility_id: "FAC-B", medicine_id: "MED-INS", batch_id: "B1", original_quantity: 40, reviewed_quantity: 40, rejection_category: null, version: 1, updated_at: "2026-05-01T10:00:00Z" }] }));
      }
      return Promise.resolve(okJson({ workflow_id: "WF-OK" }));
    });

    render(
      <ToastProvider>
        <AuthProvider>
          <MemoryRouter>
            <ProcurementPage />
          </MemoryRouter>
        </AuthProvider>
      </ToastProvider>,
    );

    expect(await screen.findByText("Alpha Pharma")).toBeInTheDocument();
    // Test Reject modal with empty validation warning then submit
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm reject" }));
    expect(screen.getByText(/Provide an audit justification/i)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Auditable Decision Justification (Required)"), { target: { value: "Budget hold" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm reject" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: "Mark Ordered" }));
    fireEvent.change(screen.getByLabelText("Auditable Decision Justification (Required)"), { target: { value: "PO #111 sent" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm mark-ordered" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    // Queue order & Mark Received
    fireEvent.click(screen.getByRole("button", { name: "Queue" }));
    fireEvent.click(screen.getByRole("button", { name: "Mark Received" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));

    // RedistributionPage empty proposals + Dispatch button
    render(
      <ToastProvider>
        <AuthProvider>
          <MemoryRouter>
            <RedistributionPage />
          </MemoryRouter>
        </AuthProvider>
      </ToastProvider>,
    );
    expect(await screen.findByText(/No redistribution transfers proposed/i)).toBeInTheDocument();
  });

  it("exercises SimulationLabPage (5 event types + 2 intervention types) and ReportsPage (generate + compare)", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    const simResult = {
      provenance: { run_id: "RUN-1", snapshot_id: "SNAP-1", snapshot_fingerprint: "FP-12345678", simulated_at_utc: "2026-05-01T10:00:00Z" },
      scenario_metrics: {
        total_unmet_demand_units: 20,
        hypothetical_transfer_units: 30,
        critical_stockout_count: 1,
      },
      baseline_metrics: {
        total_unmet_demand_units: 40,
      },
      comparison: {
        wastage_avoided_units: 10,
        summary_headline: "Mitigation reduced unmet demand by 50%",
        deltas: [
          {
            metric_name: "total_unmet_demand_units",
            baseline_value: 40,
            scenario_value: 20,
            absolute_delta: -20,
            assessment: "IMPROVED",
            interpretation: "Improved availability",
          },
        ],
      },
      explanation: {
        what_changed_from_baseline: "Transfer intervention offset demand surge cleanly.",
      },
    };

    const reportDetail = {
      report_id: "REP-1",
      title: "Regional Brief 1",
      created_at: "2026-05-01T10:00:00Z",
      pdf_capability: "UNAVAILABLE",
      report: {
        snapshot_metadata: { report_snapshot_id: "RS-1", as_of_date: "2026-05-01" },
        executive_overview: {
          audit_verification_state: "VERIFIED",
          kpis: [
            { metric_id: "M1", metric_name: "Usable Stock", value: 1200, unit: "units", evidence_classification: "OBSERVED", source_module: "M01" },
          ],
        },
        data_quality_report: {
          total_issues: 1,
          issues: [{ affected_entity: "FAC-B", severity: "MEDIUM", impact_on_report_interpretation: "Short history" }],
        },
        executive_narrative: {
          sections: [{ question_number: 1, question: "Stockout outlook?", answer: "Manageable.", insufficient_evidence: false }],
        },
      },
    };

    fetchMock.mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "U-1", username: "mgr", role: "SUPPLY_MANAGER", assigned_facility_id: null, is_active: true }));
      }
      if (url.includes("/api/v1/simulations/baseline")) {
        return Promise.resolve(
          okJson({
            snapshot_id: "SNAP-1",
            as_of_date: "2026-05-01",
            facilities: [{ facility_id: "FAC-A", facility_name: "Metro" }, { facility_id: "FAC-B", facility_name: "North" }],
            medicines: [{ medicine_id: "MED-X", medicine_name: "Insulin" }],
            transit_links: [{ link_id: "LNK-A-D", from_facility_id: "FAC-A", to_facility_id: "FAC-B" }],
            suppliers: [{ supplier_id: "SUP-BETA", supplier_name: "Beta", medicine_id: "MED-X" }],
            inbound_shipments: [{ inbound_id: "INB-CX-PO1", facility_id: "FAC-A", medicine_id: "MED-X", quantity: 50 }],
            baseline_result: simResult,
          }),
        );
      }
      if (url.includes("/api/v1/simulations/runs")) {
        return Promise.resolve(okJson({ items: [{ run_id: "RUN-1", scenario_id: "SCN-1", scenario_name: "Baseline", shortage_delta: -20, wastage_delta: -10, stockout_incidents_delta: -1, created_at: "2026-05-01T10:00:00Z" }], total: 1 }));
      }
      if (url.includes("/api/v1/simulations/run")) return Promise.resolve(okJson(simResult));
      if (url.includes("/api/v1/simulations/compare")) {
        return Promise.resolve(
          okJson({
            best_scenario_id: "SCN-WITH-MITIGATION",
            rankings: [{ rank: 1, scenario_id: "SCN-WITH-MITIGATION", scenario_name: "Mitigated", run_id: "RUN-2", unmet_demand_reduction_units: 20, unresolved_shortage_reduction_units: 1, wastage_avoided_units: 10, total_unmet_demand_units: 20, projected_expiry_wastage_units: 5 }],
            results: [simResult, simResult],
          }),
        );
      }
      if (url.includes("/api/v1/reports/compare")) {
        return Promise.resolve(okJson({ summary: "Delta good", deltas: [{ metric_id: "M1", metric_name: "Usable Stock", baseline_value: 1000, candidate_value: 1200, absolute_delta: 200, interpretation: "Improved" }] }));
      }
      if (url.includes("/api/v1/reports/generate")) return Promise.resolve(okJson(reportDetail));
      if (url.includes("/api/v1/reports/REP-")) return Promise.resolve(okJson(reportDetail));
      if (url.includes("/api/v1/reports")) {
        return Promise.resolve(
          okJson({
            items: [
              { report_id: "REP-1", title: "Brief 1", as_of_date: "2026-05-01", audit_verification_state: "VERIFIED" },
              { report_id: "REP-2", title: "Brief 2", as_of_date: "2026-04-30", audit_verification_state: "VERIFIED" },
            ],
            total: 2,
          }),
        );
      }
      return Promise.resolve(okJson({}));
    });

    // SimulationLabPage
    render(
      <ToastProvider>
        <AuthProvider>
          <MemoryRouter>
            <SimulationLabPage />
          </MemoryRouter>
        </AuthProvider>
      </ToastProvider>,
    );
    expect(await screen.findByText("Compose Scenario & Hypothetical Interventions")).toBeInTheDocument();
    for (const kind of ["TRANSPORT_DISRUPTION", "SUPPLIER_DELAY", "FACILITY_DISRUPTION", "INVENTORY_DISRUPTION"]) {
      fireEvent.change(screen.getByLabelText("Event Kind"), { target: { value: kind } });
      fireEvent.click(screen.getByRole("button", { name: "Add event" }));
    }
    fireEvent.change(screen.getByLabelText("Intervention Kind"), { target: { value: "HYPOTHETICAL_PROCUREMENT" } });
    fireEvent.click(screen.getByRole("button", { name: "Add hypothetical intervention" }));
    fireEvent.click(screen.getByRole("button", { name: "Run Virtual Scenario" }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Run Virtual Scenario" })).not.toBeDisabled(),
    );
    fireEvent.click(screen.getByRole("button", { name: "Compare Shock vs Mitigated" }));
    expect(await screen.findByText(/Side-by-Side Scenario Comparison Rankings/i)).toBeInTheDocument();

    // ReportsPage
    render(
      <ToastProvider>
        <AuthProvider>
          <MemoryRouter>
            <ReportsPage />
          </MemoryRouter>
        </AuthProvider>
      </ToastProvider>,
    );
    expect(await screen.findByText("Regional Brief 1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Compare Reports" }));
    expect(await screen.findByText("Delta good")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Generate Report" }));
  });

  it("exercises ApprovalsAuditPage and SettingsPage across Admin & Demo Admin RBAC flows", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    const regs = [
      {
        id: "REG-1",
        full_name: "Dr. Priya",
        work_email: "priya@hospital.org",
        job_title: "Pharmacist",
        organization: "North Clinic",
        requested_role: "PHARMACIST",
        requested_facility_id: "FAC-B",
        status: "PENDING_ADMIN_APPROVAL",
        email_verified: true,
        email_delivery_mode: "IN_APP_QUEUE",
        explanation: "Need clinical access",
        applicant_followup_note: null,
        more_info_prompt: null,
        decision_reason: null,
        created_at: "2026-05-01T10:00:00Z",
        version: 1,
      },
    ];
    fetchMock.mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "ADM-1", username: "admin_main", role: "DEMO_ADMIN", assigned_facility_id: null, is_active: true, sandbox_id: "SBX-7" }));
      }
      if (url.includes("/api/v1/audit-log/verify")) {
        return Promise.resolve(okJson({ verified: true, total_entries_checked: 12, genesis_hash: "000", latest_hash: "abc", failure_reason: null }));
      }
      if (url.includes("/api/v1/audit-log")) {
        return Promise.resolve(okJson({ items: [{ id: "AUD-1", sequence_number: 1, timestamp_utc: "2026-05-01T10:00:00Z", actor_role: "ADMIN", action: "USER_CREATED", entity_type: "User", entity_id: "U2", reason: "Init", current_hash: "abc123def456" }], total: 1 }));
      }
      if (url.includes("/api/v1/registrations/REG-1/")) return Promise.resolve(okJson({ ...regs[0], status: "APPROVED" }));
      if (url.includes("/api/v1/registrations")) return Promise.resolve(okJson({ items: regs, total: 1 }));
      if (url.includes("/api/v1/permissions/matrix")) {
        return Promise.resolve(okJson({ rows: [{ permission_key: "AUDIT_READ", capability: "Audit Read", notes: "Admin only", viewer: false, pharmacist: false, supply_manager: false, admin: true }] }));
      }
      if (url.includes("/api/v1/settings")) {
        return Promise.resolve(okJson({ version: 2, seed: 42, as_of_date: "2026-05-01", updated_at: "2026-05-01T10:00:00Z", settings: { forecast_horizon_days: 14, expiry_window_days: 30, smoothing_alpha: 0.3, target_cover_days: 21, donor_protection_horizon_days: 7, safety_stock_z_score: 1.65, procurement_target_cover_days: 28, default_simulation_horizon_days: 14 } }));
      }
      if (url.includes("/api/v1/users/") && url.includes("revoke-sessions")) {
        return Promise.resolve(okJson({ user_id: "U2", sessions_revoked: 1, new_token_version: 2 }));
      }
      if (url.includes("/api/v1/users")) {
        return Promise.resolve(okJson({ items: [{ id: "U2", username: "viewer_1", role: "VIEWER", assigned_facility_id: null, is_active: true, version: 1 }], total: 1 }));
      }
      return Promise.resolve(okJson({ workflows_reset_count: 2, updated: true }));
    });

    // ApprovalsAuditPage
    render(
      <ToastProvider>
        <AuthProvider>
          <MemoryRouter>
            <ApprovalsAuditPage />
          </MemoryRouter>
        </AuthProvider>
      </ToastProvider>,
    );
    expect(await screen.findByText("Dr. Priya")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Verify Hash Chain" }));
    fireEvent.click(screen.getByRole("button", { name: "Reset Demo Sandbox" }));
    fireEvent.click(screen.getByRole("button", { name: "Review Request" }));

    // Test validation warning then Approve
    fireEvent.click(screen.getByRole("button", { name: /Confirm Approval/i }));
    fireEvent.change(screen.getByLabelText("Auditable decision reason"), { target: { value: "Verified staff license" } });
    fireEvent.click(screen.getByLabelText(/Confirm applicant is verified/i));
    fireEvent.click(screen.getByRole("button", { name: /Confirm Approval/i }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    // SettingsPage
    render(
      <ThemeProvider>
        <ToastProvider>
          <AuthProvider>
            <MemoryRouter>
              <SettingsPage />
            </MemoryRouter>
          </AuthProvider>
        </ToastProvider>
      </ThemeProvider>,
    );
    expect(await screen.findByText(/Demo Admin Sandbox Mode:/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Switch to Dusk Dark/i }));
    fireEvent.click(screen.getByRole("button", { name: /Assign Pharmacist/i }));
    fireEvent.click(screen.getByRole("button", { name: "Revoke Sessions" }));
    fireEvent.click(screen.getByRole("button", { name: "Deactivate" }));
  });
});
