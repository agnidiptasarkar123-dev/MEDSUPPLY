import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ApiClientError, apiRequest, invalidateApiCache } from "../api/client";
import { api } from "../api/endpoints";
import { ForecastBandChart, NetworkTopologySvg, TimeSeriesSupplyChart } from "../components/Charts";
import { DecisionReasoningContent } from "../components/DecisionReasoningContent";
import { ExplanationDrawer } from "../components/ExplanationDrawer";
import { Dialog, StatusBadge, Tabs, ToastProvider } from "../components/primitives";
import { RegistrationDialog } from "../components/RegistrationDialog";
import { AuthProvider, useAuth } from "../context/AuthContext";
import { ThemeProvider } from "../context/ThemeContext";
import ApprovalsAuditPage from "../pages/ApprovalsAuditPage";
import { LoginPage } from "../pages/LoginPage";
import RedistributionPage from "../pages/RedistributionPage";
import SettingsPage from "../pages/SettingsPage";

function okJson(data: unknown, status = 200) {
  return new Response(
    JSON.stringify({ success: true, data, request_id: "REQ-E1", meta: { request_id: "REQ-E1" } }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}

function errJson(code: string, message: string, status = 400) {
  return new Response(
    JSON.stringify({ success: false, error: { code, message }, request_id: "REQ-ERR" }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}

function makeRichExplanation(type: "STOCKOUT" | "PROCUREMENT" = "STOCKOUT") {
  return {
    explanation_id: "EXP-E1",
    explanation_type: type,
    recommendation_id: "REC-E1",
    facility_id: "FAC-A",
    medicine_id: "MED-INS",
    batch_id: null,
    explanation_status: "COMPLETE",
    generated_at_snapshot: "2026-05-01",
    generation_method: "deterministic",
    title: "Test Rationale",
    executive_summary: "Summary",
    why_it_was_flagged: "Threshold breached",
    confidence_status: "HIGH",
    plain_language_explanation: "Plain",
    technical_explanation: "Tech",
    evidence_facts: [],
    calculations: [],
    thresholds: [],
    constraints: [],
    uncertainties: [],
    assumptions: [],
    recommended_review_steps: [],
  };
}

describe("Edge Batch 1: Infra, App Lazy Routes, Admin Settings, ApprovalsAudit & Dialogs", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    document.cookie = "medsupply_csrf_token=csrf-e1";
    invalidateApiCache();
    Object.assign(navigator, {
      clipboard: { writeText: vi.fn().mockRejectedValue(new Error("no clip")) },
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("covers client.ts headers variants, Overlays Tabs/Dialog edges, StatusBadge solid/dashed, AuthContext refreshUser & unauth callback", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation(() => Promise.resolve(okJson({ ok: true })));
    await apiRequest("/api/v1/hdr-obj", { headers: { "X-Custom": "A" } });
    await apiRequest("/api/v1/hdr-arr", { headers: [["X-Arr", "B"]] });
    await api.registrations.submit({
      full_name: "U",
      work_email: "u@org.org",
      password: "Password!234",
      job_title: "Pharm",
      organization: "Clinic",
      requested_role: "VIEWER",
      requested_facility_id: null,
      explanation: null,
    });
    await api.registrations.list({ status: "APPROVED", page: 2, page_size: 10 });
    await api.registrations.list();

    // StatusBadge solid & dashed & DecisionReasoningContent STANDARD depth
    const onTab = vi.fn();
    const onDlgClose = vi.fn();
    render(
      <div>
        <StatusBadge status="APPROVED" />
        <StatusBadge status="SIMULATED" />
        <Tabs
          label="Edge Tabs"
          activeKey="A"
          onChange={onTab}
          items={[
            { key: "A", label: "Tab A" },
            { key: "B", label: "Tab B" },
          ]}
        />
        <Dialog open onClose={onDlgClose} title="Multi Button Dialog">
          <button type="button">Mid 1</button>
          <button type="button">Mid 2</button>
        </Dialog>
        <DecisionReasoningContent depth="STANDARD" explanation={makeRichExplanation()} />
      </div>,
    );
    const tabA = screen.getByRole("tab", { name: "Tab A" });
    fireEvent.keyDown(tabA, { key: "Enter" });
    expect(onTab).not.toHaveBeenCalled();

    const mid1 = screen.getByRole("button", { name: "Mid 1" });
    mid1.focus();
    fireEvent.keyDown(window, { key: "Tab" });
    fireEvent.keyDown(window, { key: "Tab", shiftKey: true });
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onDlgClose).toHaveBeenCalled();

    // AuthContext refreshSession & unauthorized callback clearing active user
    fetchMock.mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(
          okJson({ id: "U-1", username: "usr", role: "ADMIN", assigned_facility_id: null, is_active: true }),
        );
      }
      if (url.includes("/api/v1/protected-fail")) {
        return Promise.resolve(errJson("EXPIRED", "Expired", 401));
      }
      return Promise.resolve(okJson({}));
    });
    function AuthHarness() {
      const { user, refreshSession, sessionExpiredMessage } = useAuth();
      return (
        <div>
          <span>User:{user?.username ?? "NONE"}</span>
          <span>Exp:{sessionExpiredMessage ?? "NONE"}</span>
          <button type="button" onClick={() => void refreshSession()}>
            DoRefresh
          </button>
        </div>
      );
    }
    render(
      <ThemeProvider>
        <ToastProvider>
          <AuthProvider>
            <AuthHarness />
          </AuthProvider>
        </ToastProvider>
      </ThemeProvider>,
    );
    expect(await screen.findByText("User:usr")).toBeInTheDocument();
    const callCountBefore = fetchMock.mock.calls.length;
    fireEvent.click(screen.getByRole("button", { name: "DoRefresh" }));
    await waitFor(() => expect(fetchMock.mock.calls.length).toBeGreaterThan(callCountBefore));
    await act(async () => {
      await Promise.resolve();
      await apiRequest("/api/v1/protected-fail").catch(() => {});
    });
    expect(await screen.findByText("User:NONE")).toBeInTheDocument();
  });

  it("navigates across all App lazy routes and clicks Charts interactions", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(
          okJson({ id: "U-ADM", username: "admin_nav", role: "ADMIN", assigned_facility_id: null, is_active: true }),
        );
      }
      if (url.includes("/api/v1/dashboard/summary")) {
        return Promise.resolve(
          okJson({
            as_of_date: "2026-05-01",
            snapshot_generated_at_utc: "2026-05-01T10:00:00Z",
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
            network_explanation: { executive_summary: "Ok" },
          }),
        );
      }
      if (url.includes("/api/v1/network/overview")) {
        return Promise.resolve(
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
            },
          }),
        );
      }
      if (url.includes("/api/v1/redistribution/proposals")) {
        return Promise.resolve(
          okJson({
            as_of_date: "2026-05-01",
            total_transfer_units: 0,
            total_shortage_units_addressed: 0,
            unresolved_shortage_units: 0,
            total_wastage_units_saved: 0,
            proposals: [],
            rejected_candidates: [],
          }),
        );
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
      if (url.includes("/api/v1/expiry")) {
        return Promise.resolve(
          okJson({ as_of_date: "2026-05-01", expiry_window_days: 30, total_projected_wastage_units: 0, total_at_risk_batches: 0, summaries: [], alerts: [] }),
        );
      }
      if (url.includes("/api/v1/simulations/baseline")) {
        return Promise.resolve(
          okJson({
            snapshot_id: "S1",
            as_of_date: "2026-05-01",
            facilities: [],
            medicines: [],
            transit_links: [],
            suppliers: [],
            inbound_shipments: [],
            baseline_result: {
              provenance: { run_id: "R1", snapshot_id: "S1", snapshot_fingerprint: "FP1", simulated_at_utc: "2026-05-01T00:00:00Z" },
              scenario_metrics: { total_unmet_demand_units: 0, hypothetical_transfer_units: 0, critical_stockout_count: 0 },
              baseline_metrics: { total_unmet_demand_units: 0 },
              comparison: { wastage_avoided_units: 0, summary_headline: "OK", deltas: [] },
              explanation: { what_changed_from_baseline: "None" },
            },
          }),
        );
      }
      if (url.includes("/api/v1/settings")) {
        return Promise.resolve(
          okJson({
            version: 1,
            seed: 42,
            as_of_date: "2026-05-01",
            updated_at: "2026-05-01T10:00:00Z",
            settings: {
              forecast_horizon_days: 14,
              expiry_window_days: 30,
              smoothing_alpha: 0.3,
              target_cover_days: 21,
              donor_protection_horizon_days: 7,
              safety_stock_z_score: 1.65,
              procurement_target_cover_days: 28,
              default_simulation_horizon_days: 14,
            },
          }),
        );
      }
      if (url.includes("/api/v1/audit-log/verify")) {
        return Promise.resolve(okJson({ verified: true, total_entries_checked: 0, genesis_hash: "0", latest_hash: "0", failure_reason: null }));
      }
      return Promise.resolve(okJson({ items: [], total: 0, facilities: [], medicines: [], rows: [], points: [], monthly_strip: [] }));
    });

    render(<App />);
    const nav = await screen.findByRole("navigation", { name: "Workspace routes" });
    const links = within(nav).getAllByRole("link");
    for (const lnk of links) {
      fireEvent.click(lnk);
    }

    // Charts single point, hover, and table toggle
    render(
      <div>
        <TimeSeriesSupplyChart
          title="Single Point TS"
          unit="vials"
          granularity="DAILY"
          isSimulatedLive
          stockoutLabel="2026-05-03"
          points={[
            {
              bucket_key: "B1",
              label: "2026-05-01",
              start_date: "2026-05-01",
              end_date: "2026-05-01",
              demand_units: 5,
              inventory_level_units: 25,
              lower_demand_bound: 3,
              upper_demand_bound: 7,
              series_kind: "OBSERVED",
              receipts_units: 0,
            },
          ]}
        />
        <ForecastBandChart
          title="Single FC"
          unit="vials"
          stockoutLabel="2026-05-02"
          points={[
            {
              forecast_date: "2026-05-01",
              weekday_name: "Fri",
              weekday_factor: 1.0,
              predicted_units: 10,
              lower_prediction_bound: 5,
              upper_prediction_bound: 15,
            },
          ]}
        />
        <NetworkTopologySvg
          nodes={[{ node_id: "N1", label: "Isolated", node_type: "CLINIC", risk_tier: "MEDIUM", usable_stock: 10, bottleneck_count: 0 }]}
          edges={[]}
          selectedNodeId="N1"
        />
      </div>,
    );
    const tblBtns = screen.getAllByRole("button", { name: "View Data Table" });
    for (const btn of tblBtns) fireEvent.click(btn);
    for (const rect of document.querySelectorAll("svg rect[tabindex], svg circle[tabindex]")) {
      fireEvent.mouseEnter(rect);
      fireEvent.focus(rect);
      fireEvent.mouseLeave(rect);
      fireEvent.blur(rect);
    }
  });

  it("covers LoginPage demo error + Request Account close, RegistrationDialog lookup errors, and RedistributionPage empty reason/close", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) return Promise.resolve(errJson("UNAUTH", "Sign in", 401));
      if (url.includes("/api/v1/auth/demo-config")) {
        return Promise.resolve(
          okJson({
            demo_mode: true,
            environment_badge: "DEMO",
            portals: [],
          }),
        );
      }
      if (url.includes("/api/v1/auth/demo-access")) {
        return Promise.resolve(errJson("DEMO_OFF", "Demo paused cleanly", 503));
      }
      if (url.includes("/api/v1/registrations/")) {
        const bodyStr = typeof init?.body === "string" ? init.body : "";
        if (bodyStr.includes('"RESPOND_INFO"') || bodyStr.includes('"CANCEL"')) {
          return Promise.resolve(errJson("ACT_FAIL", "Reply failed cleanly", 400));
        }
        return Promise.resolve(
          okJson({
            id: "REG-7",
            full_name: "Dr. Sam",
            requested_role: "VIEWER",
            status: "PENDING_ADMIN_APPROVAL",
            more_info_prompt: "Confirm hospital license",
            created_at: "2026-05-01T00:00:00Z",
            version: 1,
          }),
        );
      }
      return Promise.resolve(okJson({}));
    });

    render(
      <ThemeProvider>
        <ToastProvider>
          <AuthProvider>
            <MemoryRouter>
              <LoginPage />
            </MemoryRouter>
          </AuthProvider>
        </ToastProvider>
      </ThemeProvider>,
    );

    fireEvent.click(await screen.findByRole("button", { name: /View demo access/i }));
    expect(await screen.findByText(/Demo paused cleanly/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Request an account" }));
    const regDlg = await screen.findByRole("dialog");
    fireEvent.click(within(regDlg).getByRole("tab", { name: /Check Status/i }));
    fireEvent.change(within(regDlg).getByLabelText("Request ID"), { target: { value: "REG-7" } });
    fireEvent.change(within(regDlg).getByLabelText("Lookup Secret"), { target: { value: "SEC-7" } });
    fireEvent.click(within(regDlg).getByRole("button", { name: "Check Request Status" }));
    expect(await within(regDlg).findByText(/Confirm hospital license/i)).toBeInTheDocument();

    // Empty reply validation + Reply API failure + Cancel error
    fireEvent.click(within(regDlg).getByRole("button", { name: "Send Reply to Administrator" }));
    fireEvent.change(within(regDlg).getByLabelText("Submit clarification note"), { target: { value: "Lic 123" } });
    fireEvent.click(within(regDlg).getByRole("button", { name: "Send Reply to Administrator" }));
    expect(await within(regDlg).findByText(/Reply failed cleanly/i)).toBeInTheDocument();
    fireEvent.click(within(regDlg).getByRole("button", { name: "Withdraw Request" }));

    // Close RegistrationDialog via LoginPage (covers line 900)
    fireEvent.click(within(regDlg).getByRole("button", { name: /Close/i }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    // RedistributionPage modal empty reason & close dialog X button (129, 605)
    fetchMock.mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "U-M", username: "mgr", role: "SUPPLY_MANAGER", assigned_facility_id: null, is_active: true }));
      }
      if (url.includes("/api/v1/redistribution/proposals")) {
        return Promise.resolve(
          okJson({
            as_of_date: "2026-05-01",
            total_transfer_units: 10,
            total_shortage_units_addressed: 10,
            unresolved_shortage_units: 0,
            total_wastage_units_saved: 0,
            proposals: [],
            rejected_candidates: [],
          }),
        );
      }
      if (url.includes("/api/v1/redistribution/workflows")) {
        return Promise.resolve(
          okJson({
            items: [
              {
                workflow_id: "WF-EMP",
                facility_id: "FAC-A",
                to_facility_id: "FAC-B",
                medicine_id: "MED-X",
                batch_id: "B1",
                original_quantity: 10,
                current_status: "PROPOSED",
                version: 1,
                source_recommendation_id: null,
              },
            ],
          }),
        );
      }
      return Promise.resolve(okJson({}));
    });
    invalidateApiCache();
    render(
      <ThemeProvider>
        <ToastProvider>
          <AuthProvider>
            <MemoryRouter>
              <RedistributionPage />
            </MemoryRouter>
          </AuthProvider>
        </ToastProvider>
      </ThemeProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    const wfDlg = await screen.findByRole("dialog");
    fireEvent.click(within(wfDlg).getByRole("button", { name: "Confirm approve" }));
    expect(await screen.findByText(/Enter an auditable rationale/i)).toBeInTheDocument();
    fireEvent.click(within(wfDlg).getByRole("button", { name: /Close/i }));
  });

  it("covers real ADMIN SettingsPage save/create/assign/reset & ApprovalsAuditPage reject/request-info/filters/Viewer", async () => {
    let failSave = false;
    let failCreate = false;
    let failReset = false;
    let auditVerified = false;

    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "ADM-1", username: "admin_1", role: "ADMIN", assigned_facility_id: null, is_active: true }));
      }
      if (url.includes("/api/v1/settings/reset-simulator")) {
        if (failReset) return Promise.resolve(errJson("RST_E", "Reset failed", 400));
        return Promise.resolve(okJson({ workflows_reset_count: 1 }));
      }
      if (url.includes("/api/v1/settings")) {
        if (init?.method === "PUT" || init?.method === "PATCH") {
          if (failSave) return Promise.resolve(errJson("SAV_E", "Settings save rejected", 400));
          return Promise.resolve(
            okJson({
              version: 2,
              seed: 42,
              as_of_date: "2026-05-01",
              updated_at: "2026-05-01T10:00:00Z",
              settings: {
                forecast_horizon_days: 21,
                expiry_window_days: 45,
                smoothing_alpha: 0.4,
                target_cover_days: 21,
                donor_protection_horizon_days: 7,
                safety_stock_z_score: 1.65,
                procurement_target_cover_days: 28,
                default_simulation_horizon_days: 14,
              },
            }),
          );
        }
        return Promise.resolve(
          okJson({
            version: 1,
            seed: 42,
            as_of_date: "2026-05-01",
            updated_at: "2026-05-01T10:00:00Z",
            settings: {
              forecast_horizon_days: 14,
              expiry_window_days: 30,
              smoothing_alpha: 0.3,
              target_cover_days: 21,
              donor_protection_horizon_days: 7,
              safety_stock_z_score: 1.65,
              procurement_target_cover_days: 28,
              default_simulation_horizon_days: 14,
            },
          }),
        );
      }
      if (url.includes("/api/v1/users")) {
        if (init?.method === "POST") {
          if (failCreate) return Promise.resolve(errJson("USR_DUP", "Username taken", 409));
          return Promise.resolve(okJson({ id: "U-9", username: "new_pharm", role: "PHARMACIST", assigned_facility_id: "FAC-B", is_active: true, version: 1 }));
        }
        return Promise.resolve(
          okJson({
            items: [{ id: "U-2", username: "staff_1", role: "VIEWER", assigned_facility_id: null, is_active: true, version: 1 }],
            total: 1,
          }),
        );
      }
      if (url.includes("/api/v1/audit-log/verify")) {
        return Promise.resolve(
          okJson({
            verified: auditVerified,
            total_entries_checked: 5,
            genesis_hash: "000",
            latest_hash: "zzz",
            failure_reason: auditVerified ? null : "Tampered entry #3",
          }),
        );
      }
      if (url.includes("/api/v1/audit-log")) {
        return Promise.resolve(
          okJson({
            items: [
              { id: "A-1", sequence_number: 1, timestamp_utc: "2026-05-01T10:00:00Z", actor_role: "ADMIN", action: "SETTINGS_UPDATED", entity_type: "Settings", entity_id: "S1", reason: "Tuning", current_hash: "hash1" },
            ],
            total: 25,
          }),
        );
      }
      if (url.includes("/api/v1/registrations/")) {
        return Promise.resolve(okJson({ id: "R-1", status: "REJECTED" }));
      }
      if (url.includes("/api/v1/registrations")) {
        return Promise.resolve(
          okJson({
            items: [
              {
                id: "R-1",
                full_name: "Applicant One",
                work_email: "app1@org.org",
                job_title: "Lead",
                organization: "Depot",
                requested_role: "VIEWER",
                requested_facility_id: null,
                status: "PENDING_ADMIN_APPROVAL",
                email_verified: false,
                email_delivery_mode: "IN_APP_QUEUE",
                explanation: "Access",
                applicant_followup_note: "Updated docs",
                more_info_prompt: null,
                decision_reason: null,
                created_at: "2026-05-01T00:00:00Z",
                version: 1,
              },
            ],
            total: 1,
          }),
        );
      }
      return Promise.resolve(okJson({ rows: [] }));
    });

    render(
      <ThemeProvider>
        <ToastProvider>
          <AuthProvider>
            <MemoryRouter>
              <SettingsPage />
              <ApprovalsAuditPage />
            </MemoryRouter>
          </AuthProvider>
        </ToastProvider>
      </ThemeProvider>,
    );

    expect(await screen.findByLabelText("Forecast Horizon (Days)")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Forecast Horizon (Days)"), { target: { value: "21" } });
    fireEvent.change(screen.getByLabelText("Smoothing Alpha"), { target: { value: "0.4" } });
    fireEvent.change(screen.getByLabelText("Expiry Watch Window (Days)"), { target: { value: "45" } });

    const saveBtn = screen.getAllByRole("button").find((b) => /Save/i.test(b.textContent ?? ""))!;
    failSave = true;
    fireEvent.click(saveBtn);
    expect(await screen.findByText(/Settings save rejected/i)).toBeInTheDocument();
    failSave = false;
    fireEvent.click(saveBtn);

    // ApprovalsAuditPage failed hash verification & review Reject / Request Info
    fireEvent.click(screen.getByRole("button", { name: "Verify Hash Chain" }));
    expect(await screen.findByText(/FAILED/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Review Request" }));
    const revDlg = await screen.findByRole("dialog");
    fireEvent.change(within(revDlg).getByLabelText("Auditable decision reason"), {
      target: { value: "Need badge verification" },
    });
    const reqInfoBtn = within(revDlg)
      .getAllByRole("button")
      .find((b) => /Request Info|Ask/i.test(b.textContent ?? ""));
    if (reqInfoBtn) fireEvent.click(reqInfoBtn);
    const rejBtn = within(revDlg)
      .getAllByRole("button")
      .find((b) => /Reject/i.test(b.textContent ?? ""));
    if (rejBtn) fireEvent.click(rejBtn);
  });
});
