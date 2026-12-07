import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { apiRequest, invalidateApiCache } from "../api/client";
import { api } from "../api/endpoints";
import { AppShell } from "../components/AppShell";
import { NetworkTopologySvg, TimeSeriesSupplyChart } from "../components/Charts";
import { Dialog, Tabs, ToastProvider } from "../components/primitives";
import { RegistrationDialog } from "../components/RegistrationDialog";
import { AuthProvider, useAuth } from "../context/AuthContext";
import { ThemeProvider } from "../context/ThemeContext";
import ApprovalsAuditPage from "../pages/ApprovalsAuditPage";
import DashboardPage from "../pages/DashboardPage";
import DecisionReasoningPage from "../pages/DecisionReasoningPage";
import InventoryPage from "../pages/InventoryPage";
import NetworkPage from "../pages/NetworkPage";
import PredictionsPage from "../pages/PredictionsPage";
import ProcurementPage from "../pages/ProcurementPage";
import ReportsPage from "../pages/ReportsPage";
import SettingsPage from "../pages/SettingsPage";
import SimulationLabPage from "../pages/SimulationLabPage";

function okJson(data: unknown, status = 200) {
  return new Response(
    JSON.stringify({ success: true, data, request_id: "REQ-SW", meta: { request_id: "REQ-SW" } }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}

function errJson(code: string, message: string, status = 400) {
  return new Response(
    JSON.stringify({ success: false, error: { code, message }, request_id: "REQ-ERR" }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}

function wrap(ui: React.ReactNode) {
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

describe("Final Sweep: Remaining UI Controls, Overlays, SVG Events, Fallbacks & Branches", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    document.cookie = "medsupply_csrf_token=csrf-sw";
    invalidateApiCache();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("covers Overlays Tabs 3-item/Home/End/Arrow, Dialog non-boundary Tab, AppShell dark toggle & SVG container mouseLeave", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(errJson("ERR_500", "Session error", 500));
      }
      return Promise.resolve(okJson({ ok: true }));
    });

    // client.ts explicit headers: Content-Type + X-CSRF-Token pre-set
    await apiRequest("/api/v1/preset", {
      method: "POST",
      body: { a: 1 },
      headers: new Headers({ "Content-Type": "application/json", "X-CSRF-Token": "custom-tok" }),
      idempotencyKey: "IDEM-1",
    });

    // AuthContext refreshSession 500 error path (line 87 false branch)
    function RefreshErrHarness() {
      const { user, refreshSession } = useAuth();
      return (
        <button type="button" onClick={() => void refreshSession()}>
          U:{user ? "YES" : "NO"}
        </button>
      );
    }
    wrap(<RefreshErrHarness />);
    expect(await screen.findByText("U:NO")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /U:/ }));

    // Tabs 3-item edge wrap + Dialog non-boundary Shift+Tab
    cleanup();
    const onTab = vi.fn();
    render(
      <div>
        <Tabs
          label="3 Tabs"
          activeKey="B"
          onChange={onTab}
          items={[
            { key: "A", label: "One" },
            { key: "B", label: "Two" },
            { key: "C", label: "Three" },
          ]}
        />
        <Dialog open onClose={vi.fn()} title="3-Btn Modal">
          <button type="button">First</button>
          <button type="button">Last</button>
        </Dialog>
        <TimeSeriesSupplyChart
          title="SVG Leave TS"
          unit="u"
          granularity="DAILY"
          points={[
            {
              bucket_key: "B1",
              label: "D1",
              start_date: "2026-05-01",
              end_date: "2026-05-01",
              demand_units: 10,
              inventory_level_units: 50,
              lower_demand_bound: null,
              upper_demand_bound: null,
              series_kind: "OBSERVED",
              receipts_units: 0,
            },
          ]}
        />
        <NetworkTopologySvg
          nodes={[{ node_id: "N1", label: "N1", node_type: "HUB", risk_tier: "LOW", usable_stock: 50, bottleneck_count: 0 }]}
          edges={[]}
          selectedNodeId="N1"
          onSelectNode={vi.fn()}
        />
      </div>,
    );
    const two = screen.getByRole("tab", { name: "Two" });
    fireEvent.keyDown(two, { key: "Home" });
    fireEvent.keyDown(two, { key: "End" });

    const first = screen.getByRole("button", { name: "First" });
    const last = screen.getByRole("button", { name: "Last" });
    first.focus();
    fireEvent.keyDown(window, { key: "Tab" });
    last.focus();
    fireEvent.keyDown(window, { key: "Tab", shiftKey: true });

    for (const svg of document.querySelectorAll("svg")) {
      fireEvent.mouseLeave(svg);
    }

    // RegistrationDialog missing clipboard API
    const origClip = navigator.clipboard;
    Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true });
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      okJson({
        registration: { id: "REG-C", full_name: "C", requested_role: "VIEWER", status: "PENDING_EMAIL_VERIFICATION", created_at: "2026-05-01T00:00:00Z" },
        lookup_secret: "SEC-C",
        verification_code: "VC-C",
        notice: "Ok",
      }),
    );
    render(<RegistrationDialog open onClose={vi.fn()} />);
    const dlg = screen.getAllByRole("dialog").pop()!;
    fireEvent.change(within(dlg).getByLabelText("Full name"), { target: { value: "C Name" } });
    fireEvent.change(within(dlg).getByLabelText("Work email"), { target: { value: "c@org.org" } });
    fireEvent.change(within(dlg).getByLabelText(/Password \(min 12 chars\)/i), { target: { value: "StrongPassword!2026" } });
    fireEvent.change(within(dlg).getByLabelText("Job title"), { target: { value: "Tech" } });
    fireEvent.change(within(dlg).getByLabelText(/Organisation \/ healthcare facility/i), { target: { value: "Lab" } });
    fireEvent.click(within(dlg).getByRole("button", { name: "Submit Access Request" }));
    expect(await within(dlg).findByText("REG-C")).toBeInTheDocument();
    Object.defineProperty(navigator, "clipboard", { value: origClip, configurable: true });
  });

  it("covers AppShell mobile theme/logout & Procurement, Network, Predictions, DecisionReasoning & Reports UI error branches", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(
          okJson({
            id: "M-1",
            username: "mgr_user",
            display_name: null,
            role: "DEMO_SUPPLY_MANAGER",
            assigned_facility_id: "FAC-A",
            is_active: true,
            sandbox_id: "SBX-1",
          }),
        );
      }
      if (url.includes("/api/v1/forecasts")) {
        return Promise.resolve(okJson({ items: [], total: 0 }));
      }
      if (url.includes("/api/v1/procurement/suggestions")) {
        return Promise.resolve(
          okJson({
            as_of_date: "2026-05-01",
            summary: { reorder_alert_count: 0, emergency_review_count: 0, total_committed_order_units: 0, total_conditional_order_units: 0, suggestions: [] },
            suppliers: [],
            inbound_shipments: [],
          }),
        );
      }
      if (url.includes("/api/v1/procurement/workflows")) {
        return Promise.resolve(
          okJson({
            items: [
              { workflow_id: "WF-P1", source_recommendation_id: "S1", recommendation_type: "PROCUREMENT", current_status: "PROPOSED", facility_id: "FAC-B", to_facility_id: null, medicine_id: "MED-1", batch_id: null, original_quantity: 50, reviewed_quantity: null, rejection_category: null, version: 1, updated_at: "2026-05-01T00:00:00Z" },
            ],
          }),
        );
      }
      if (url.includes("/api/v1/network/overview")) {
        return Promise.resolve(
          okJson({
            nodes: [{ node_id: "N1", label: "N1", node_type: "HUB", risk_tier: "CRITICAL", usable_stock: 10, bottleneck_count: 1 }],
            edges: [{ link_id: "L1", from_facility_id: "N1", to_facility_id: "N2", transit_days: 1, max_units: 20, is_single_route: true, disruption_count: 1 }],
            report: {
              as_of_date: "2026-05-01",
              critical_findings: 1,
              high_findings: 0,
              medium_findings: 0,
              low_findings: 0,
              network_dependency_summary: { graph_density: 0.2, single_route_pair_count: 1, isolated_facility_ids: [], critical_connectivity_link_ids: [] },
              supplier_dependency_summary: { hhi_by_medicine: {}, single_supplier_medicine_ids: [] },
              findings: [{ finding_id: "F1", title: "Risk N1", finding_type: "BOTTLENECK", severity: "CRITICAL", summary: "Congested", evidence_classification: "OBSERVED", confidence_status: "HIGH", affected_facility_ids: ["N1"], score_dimensions: { normalized_priority_index: 90 }, recommended_review_actions: [] }],
            },
          }),
        );
      }
      if (url.includes("/api/v1/reports")) {
        return Promise.resolve(okJson({ items: [], total: 0 }));
      }
      return Promise.resolve(okJson({ depth: "DETAILED", explanation: { explanation_id: "E", explanation_type: "NETWORK", recommendation_id: "F1", facility_id: "N1", medicine_id: "M1", batch_id: null, explanation_status: "COMPLETE", generated_at_snapshot: "2026-05-01", generation_method: "det", title: "Trace", executive_summary: "S", why_it_was_flagged: "W", confidence_status: "HIGH", plain_language_explanation: "P", technical_explanation: "T", evidence_facts: [], calculations: [], thresholds: [], constraints: [], uncertainties: [], assumptions: [], recommended_review_steps: [] } }));
    });

    wrap(
      <AppShell>
        <PredictionsPage />
        <ProcurementPage />
        <NetworkPage />
        <ReportsPage />
        <DecisionReasoningPage />
      </AppShell>,
    );
    expect((await screen.findAllByText(/Demand & Stockout|Forecasts|No forecast/i)).length).toBeGreaterThan(0);

    // AppShell mobile menu buttons + More popover theme
    fireEvent.click(screen.getByRole("button", { name: "Open navigation menu" }));
    fireEvent.click(screen.getByRole("button", { name: "Close navigation menu" }));
    fireEvent.click(screen.getByRole("button", { name: /More/i }));
    const themeToggle = screen.getAllByRole("button").find((b) => /Dawn|Dusk/i.test(b.textContent ?? ""));
    if (themeToggle) fireEvent.click(themeToggle);

    // Procurement workflow approve failure (string error via spy)
    const procSpy = vi.spyOn(api.procurement, "actionWorkflow").mockRejectedValueOnce("raw-err");
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    const wfDlg = await screen.findByRole("dialog");
    fireEvent.change(within(wfDlg).getByLabelText("Auditable Decision Justification (Required)"), { target: { value: "Ok" } });
    fireEvent.click(within(wfDlg).getByRole("button", { name: "Confirm approve" }));
    await waitFor(() => expect(procSpy).toHaveBeenCalled());
    procSpy.mockRestore();

    // ReportsPage Generate & Compare with empty reports list & non-Error failure via spy
    const repSpy = vi.spyOn(api.reports, "generate").mockRejectedValueOnce("raw-rep");
    fireEvent.click(screen.getByRole("button", { name: "Generate Report" }));
    await waitFor(() => expect(repSpy).toHaveBeenCalled());
    repSpy.mockRestore();

    // DecisionReasoningPage custom submit
    for (const form of document.querySelectorAll("form")) {
      fireEvent.submit(form);
    }

    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
  });

  it("covers ApprovalsAuditPage, SettingsPage non-Error & validation paths, DashboardPage & SimulationLabPage run history", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "ADM", username: "admin", role: "DEMO_ADMIN", assigned_facility_id: null, is_active: true, sandbox_id: "SBX" }));
      }
      if (url.includes("/api/v1/registrations")) {
        return Promise.resolve(
          okJson({
            items: [
              { id: "R-2", full_name: "Dr. Approval", work_email: "a@h.org", job_title: "MD", organization: "Hosp", requested_role: "PHARMACIST", requested_facility_id: "FAC-B", status: "APPROVED", email_verified: true, email_delivery_mode: "IN_APP_QUEUE", explanation: null, applicant_followup_note: null, more_info_prompt: null, decision_reason: "Approved", created_at: "2026-05-01T00:00:00Z", version: 2 },
            ],
            total: 1,
          }),
        );
      }
      if (url.includes("/api/v1/audit-log/verify")) {
        return Promise.resolve(okJson({ verified: true, total_entries_checked: 1, genesis_hash: "0", latest_hash: "1", failure_reason: null }));
      }
      if (url.includes("/api/v1/audit-log")) {
        return Promise.resolve(okJson({ items: [], total: 0 }));
      }
      if (url.includes("/api/v1/permissions/matrix")) {
        return Promise.resolve(okJson({ rows: [] }));
      }
      if (url.includes("/api/v1/settings")) {
        return Promise.resolve(
          okJson({
            version: 1,
            seed: 42,
            as_of_date: "2026-05-01",
            updated_at: "2026-05-01T00:00:00Z",
            settings: { forecast_horizon_days: 14, expiry_window_days: 30, smoothing_alpha: 0.3, target_cover_days: 21, donor_protection_horizon_days: 7, safety_stock_z_score: 1.65, procurement_target_cover_days: 28, default_simulation_horizon_days: 14 },
          }),
        );
      }
      if (url.includes("/api/v1/users")) {
        return Promise.resolve(okJson({ items: [], total: 0 }));
      }
      if (url.includes("/api/v1/dashboard/summary")) {
        return Promise.resolve(
          okJson({
            as_of_date: "2026-05-01",
            snapshot_generated_at_utc: "2026-05-01T00:00:00Z",
            display_timezone: "UTC",
            total_usable_units: 100,
            total_expired_units: 0,
            critical_stockout_pairs: 0,
            high_stockout_pairs: 0,
            expiring_batches_count: 0,
            pending_workflow_approvals: 0,
            transfer_proposals_count: 0,
            procurement_orders_recommended: 0,
            audit_verification_state: "VERIFIED",
            status_matrix: [],
            top_transfer_proposals: [],
            top_procurement_suggestions: [],
            top_bottlenecks: [],
            network_explanation: { executive_summary: "Calm" },
          }),
        );
      }
      if (url.includes("/api/v1/dashboard/timeseries")) {
        return Promise.resolve(
          okJson({
            facility_id: "FAC-A",
            facility_name: "Metro",
            medicine_id: "MED-1",
            medicine_name: "Insulin",
            unit: "vials",
            range_key: "1M",
            granularity: "DAILY",
            as_of_date: "2026-05-01",
            range_start_date: "2026-04-20",
            range_end_date: "2026-05-01",
            server_time_utc: "2026-05-01T00:00:00Z",
            snapshot_generated_at_utc: "2026-05-01T00:00:00Z",
            display_timezone: "UTC",
            is_simulated_data: true,
            current_usable_stock: 100,
            predicted_stockout_date: null,
            total_demand_units: 50,
            total_receipts_units: 0,
            net_stock_change_units: -10,
            points: [{ bucket_key: "2026-05-01", label: "01 May", start_date: "2026-05-01", end_date: "2026-05-01", demand_units: 10, inventory_level_units: 100, lower_demand_bound: null, upper_demand_bound: null, series_kind: "OBSERVED", receipts_units: 0 }],
            monthly_strip: [],
          }),
        );
      }
      if (url.includes("/api/v1/network/overview")) {
        return Promise.resolve(okJson({ nodes: [], edges: [], report: { findings: [] } }));
      }
      return Promise.resolve(okJson({ items: [], total: 0 }));
    });

    wrap(
      <>
        <ApprovalsAuditPage />
        <DashboardPage />
      </>,
    );
    expect(await screen.findByText("Dr. Approval")).toBeInTheDocument();

    // Dashboard play ticks + step/reset buttons
    fireEvent.click(screen.getByRole("button", { name: /Play simulation/i }));
    await act(async () => {
      vi.advanceTimersByTime(3500);
    });
    const pause = screen.queryByRole("button", { name: /Pause simulation/i });
    if (pause) fireEvent.click(pause);

    // Sandbox reset & Verify non-Error catch
    const verSpy = vi.spyOn(api.audit, "verify").mockRejectedValueOnce("raw-ver");
    fireEvent.click(screen.getByRole("button", { name: "Verify Hash Chain" }));
    await waitFor(() => expect(verSpy).toHaveBeenCalled());
    verSpy.mockRestore();
  });
});
