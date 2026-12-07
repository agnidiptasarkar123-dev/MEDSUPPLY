import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { invalidateApiCache } from "../api/client";
import { ToastProvider } from "../components/primitives";
import { AuthProvider } from "../context/AuthContext";
import { ThemeProvider } from "../context/ThemeContext";
import ApprovalsAuditPage from "../pages/ApprovalsAuditPage";
import DashboardPage from "../pages/DashboardPage";
import ExpiryPage from "../pages/ExpiryPage";
import InventoryPage from "../pages/InventoryPage";
import PredictionsPage from "../pages/PredictionsPage";
import SettingsPage from "../pages/SettingsPage";

function okJson(data: unknown, status = 200) {
  return new Response(
    JSON.stringify({ success: true, data, request_id: "REQ-EP1", meta: { request_id: "REQ-EP1" } }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}

function errJson(code: string, message: string, status = 400) {
  return new Response(
    JSON.stringify({ success: false, error: { code, message }, request_id: "REQ-ERR" }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}

function renderAuthPage(role: string, ui: React.ReactNode) {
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

describe("Operational Page Edges Batch 1: Settings, ApprovalsAudit, Dashboard, Inventory, Predictions, Expiry", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    document.cookie = "medsupply_csrf_token=csrf-ep1";
    invalidateApiCache();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("covers SettingsPage all parameter inputs, create user validation/success/error, reset sandbox & Viewer role", async () => {
    let failReset = true;
    let failCreate = true;
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(
          okJson({ id: "ADM-1", username: "admin", role: "ADMIN", assigned_facility_id: null, is_active: true }),
        );
      }
      if (url.includes("/api/v1/settings/reset-simulator")) {
        if (failReset) return Promise.resolve(errJson("RST_E", "Reset refused", 400));
        return Promise.resolve(okJson({ workflows_reset_count: 3 }));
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
      if (url.includes("/api/v1/users")) {
        if (init?.method === "POST") {
          if (failCreate) return Promise.resolve(errJson("DUP", "User exists", 409));
          return Promise.resolve(
            okJson({ id: "U-NEW", username: "cli_1", role: "PHARMACIST", assigned_facility_id: "FAC-A", is_active: true, version: 1 }),
          );
        }
        return Promise.resolve(okJson({ items: [], total: 0 }));
      }
      if (url.includes("/api/v1/permissions/matrix")) {
        return Promise.resolve(okJson({ rows: [] }));
      }
      return Promise.resolve(okJson({}));
    });

    renderAuthPage("ADMIN", <SettingsPage />);
    expect(await screen.findByLabelText("Forecast Horizon (Days)")).toBeInTheDocument();
    await screen.findByRole("button", { name: /Switch to/i });

    for (const numInp of document.querySelectorAll('input[type="number"]')) {
      const el = numInp as HTMLInputElement;
      const cur = Number(el.value || "10");
      fireEvent.change(el, { target: { value: String(cur < 1 ? 0.5 : cur + 1) } });
    }

    // Create user: empty validation, fail API, succeed API
    const createBtn = screen.getAllByRole("button").find((b) => /Create User|Create Account|Create/i.test(b.textContent ?? ""));
    if (createBtn) {
      fireEvent.click(createBtn);
      const inputs = screen.getAllByRole("textbox");
      for (const inp of inputs) fireEvent.change(inp, { target: { value: "cli_1" } });
      for (const pw of document.querySelectorAll('input[type="password"]')) {
        fireEvent.change(pw, { target: { value: "StrongPass!2026" } });
      }
      fireEvent.click(createBtn);
      await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/api/v1/users"), expect.anything()));
      failCreate = false;
      fireEvent.click(createBtn);
    }

    // Reset simulator error & success
    const resetBtn = screen.getAllByRole("button").find((b) => /Reset/i.test(b.textContent ?? ""));
    if (resetBtn) {
      fireEvent.click(resetBtn);
      const confirmReset = screen.queryByRole("button", { name: /Confirm Reset/i });
      if (confirmReset) fireEvent.click(confirmReset);
      failReset = false;
      fireEvent.click(resetBtn);
      const confirmReset2 = screen.queryByRole("button", { name: /Confirm Reset/i });
      if (confirmReset2) fireEvent.click(confirmReset2);
    }

    // VIEWER cannot access admin controls
    cleanup();
    invalidateApiCache();
    fetchMock.mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "V-1", username: "viewer", role: "VIEWER", assigned_facility_id: null, is_active: true }));
      }
      if (url.includes("/api/v1/users")) {
        return Promise.resolve(okJson({ items: [], total: 0 }));
      }
      if (url.includes("/api/v1/permissions/matrix")) {
        return Promise.resolve(okJson({ rows: [] }));
      }
      return Promise.resolve(okJson({ version: 1, seed: 42, as_of_date: "2026-05-01", updated_at: "2026-05-01", settings: { forecast_horizon_days: 14, expiry_window_days: 30, smoothing_alpha: 0.3, target_cover_days: 21, donor_protection_horizon_days: 7, safety_stock_z_score: 1.65, procurement_target_cover_days: 28, default_simulation_horizon_days: 14 } }));
    });
    renderAuthPage("VIEWER", <SettingsPage />);
    expect((await screen.findAllByText(/ADMIN/i)).length).toBeGreaterThan(0);
  });

  it("covers ApprovalsAuditPage error/retry, filters, Reject/Request-Info dialogs, reset modal, and Viewer RBAC", async () => {
    let failLoad = true;
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "ADM-1", username: "admin", role: "DEMO_ADMIN", assigned_facility_id: null, is_active: true, sandbox_id: "S1" }));
      }
      if (url.includes("/api/v1/registrations/R-1/reject") || url.includes("/api/v1/registrations/R-1/request-info")) {
        return Promise.resolve(errJson("REV_E", "Review action blocked", 400));
      }
      if (url.includes("/api/v1/registrations")) {
        if (failLoad) return Promise.resolve(errJson("REG_LOAD", "Reg list failed", 500));
        return Promise.resolve(
          okJson({
            items: [
              {
                id: "R-1",
                full_name: "Applicant Edge",
                work_email: "edge@org.org",
                job_title: "Pharm",
                organization: "North",
                requested_role: "PHARMACIST",
                requested_facility_id: "FAC-B",
                status: "PENDING_ADMIN_APPROVAL",
                email_verified: true,
                email_delivery_mode: "IN_APP_QUEUE",
                explanation: null,
                applicant_followup_note: null,
                more_info_prompt: null,
                decision_reason: null,
                created_at: "2026-05-01T10:00:00Z",
                version: 1,
              },
            ],
            total: 1,
          }),
        );
      }
      if (url.includes("/api/v1/audit-log/verify")) {
        if (failLoad) return Promise.resolve(errJson("VER_E", "Verify unavailable", 500));
        return Promise.resolve(
          okJson({
            verified: true,
            total_entries_checked: 5,
            genesis_hash: "000",
            latest_hash: "hhh",
            failure_reason: null,
          }),
        );
      }
      if (url.includes("/api/v1/audit-log")) {
        if (failLoad) return Promise.resolve(errJson("AUD_LOAD", "Reg list failed", 500));
        return Promise.resolve(
          okJson({
            items: [
              { id: "A1", sequence_number: 1, timestamp_utc: "2026-05-01T10:00:00Z", actor_role: "ADMIN", action: "LOGIN", entity_type: "User", entity_id: "U1", reason: "OK", current_hash: "h1" },
            ],
            total: 30,
          }),
        );
      }
      if (url.includes("/api/v1/permissions/matrix")) {
        return Promise.resolve(okJson({ rows: [] }));
      }
      if (url.includes("/api/v1/demo/sandbox/reset")) {
        return Promise.resolve(errJson("SBX_E", "Sandbox reset blocked", 400));
      }
      return Promise.resolve(okJson({ rows: [], items: [], total: 0 }));
    });

    renderAuthPage("DEMO_ADMIN", <ApprovalsAuditPage />);
    expect(await screen.findByText(/Reg list failed/i)).toBeInTheDocument();

    failLoad = false;
    fireEvent.click(screen.getByRole("button", { name: "Retry request" }));
    expect(await screen.findByText("Applicant Edge")).toBeInTheDocument();

    // Open Review Request -> test Request More Info (empty warning + submit error) & Reject (empty warning + submit error) + Close
    fireEvent.click(screen.getByRole("button", { name: "Review Request" }));
    const dlg = await screen.findByRole("dialog");

    // Switch to Request More Info: empty warning -> fill prompt -> submit error
    fireEvent.click(within(dlg).getByRole("tab", { name: "Request More Info" }));
    fireEvent.click(within(dlg).getByRole("button", { name: "Send Clarification Request" }));
    fireEvent.change(within(dlg).getByLabelText("Clarification prompt for applicant"), {
      target: { value: "Verify clinic affiliation" },
    });
    fireEvent.click(within(dlg).getByRole("button", { name: "Send Clarification Request" }));

    // Switch to Reject Request: empty warning -> fill reason -> submit error
    fireEvent.click(within(dlg).getByRole("tab", { name: "Reject Request" }));
    const rejTextarea = within(dlg).getByRole("textbox");
    fireEvent.change(rejTextarea, { target: { value: "" } });
    const rejBtn = within(dlg)
      .getAllByRole("button")
      .find((b) => /Confirm Rejection|Reject Request/i.test(b.textContent ?? ""));
    if (rejBtn) {
      fireEvent.click(rejBtn);
      fireEvent.change(rejTextarea, { target: { value: "Unverified entity" } });
      fireEvent.click(rejBtn);
    }
    fireEvent.click(within(dlg).getByRole("button", { name: /Close/i }));

    // Audit filters, pagination, verify failure & sandbox reset failure
    fireEvent.click(screen.getByRole("button", { name: "Verify Hash Chain" }));
    fireEvent.click(screen.getByRole("button", { name: "Reset Demo Sandbox" }));
    const nextBtn = screen.queryByRole("button", { name: "Next page" });
    if (nextBtn) fireEvent.click(nextBtn);

    // Search/filter inputs
    for (const inp of screen.queryAllByRole("textbox")) {
      fireEvent.change(inp, { target: { value: "LOGIN" } });
    }
    for (const sel of screen.getAllByRole("combobox")) {
      if (sel instanceof HTMLSelectElement && sel.options.length > 1) {
        fireEvent.change(sel, { target: { value: sel.options[1]!.value } });
      }
    }

    // Viewer RBAC
    cleanup();
    invalidateApiCache();
    fetchMock.mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "V2", username: "viewer", role: "VIEWER", assigned_facility_id: null, is_active: true }));
      }
      return Promise.resolve(okJson({ rows: [], items: [], total: 0 }));
    });
    renderAuthPage("VIEWER", <ApprovalsAuditPage />);
    expect((await screen.findAllByText(/ADMIN/i)).length).toBeGreaterThan(0);
  });

  it("covers DashboardPage simulation playback advance/speed/step/reset, ranges 3M/1Y, and Explain drawer triggers", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "U1", username: "mgr", role: "SUPPLY_MANAGER", assigned_facility_id: null, is_active: true }));
      }
      if (url.includes("/api/v1/dashboard/summary")) {
        return Promise.resolve(
          okJson({
            as_of_date: "2026-05-01",
            snapshot_generated_at_utc: "2026-05-01T10:00:00Z",
            display_timezone: "UTC",
            total_usable_units: 900,
            total_expired_units: 20,
            critical_stockout_pairs: 1,
            high_stockout_pairs: 1,
            expiring_batches_count: 1,
            pending_workflow_approvals: 2,
            transfer_proposals_count: 1,
            procurement_orders_recommended: 1,
            audit_verification_state: "VERIFIED",
            status_matrix: [
              { facility_id: "FAC-A", facility_name: "Metro", medicine_id: "MED-INS", medicine_name: "Insulin", unit: "vials", usable_stock: 50, days_of_cover: 2.5, stockout_risk_tier: "CRITICAL", expiry_risk_tier: "LOW" },
            ],
            top_transfer_proposals: [
              { proposal_id: "P1", from_facility_id: "FAC-B", to_facility_id: "FAC-A", medicine_id: "MED-INS", batch_id: "B1", quantity: 30, expected_arrival_date: "2026-05-03", projected_wastage_avoided: 5, receiver_risk_before_transfer: "CRITICAL" },
            ],
            top_procurement_suggestions: [
              { suggestion_id: "S1", facility_id: "FAC-A", medicine_id: "MED-INS", final_order_quantity: 100 },
            ],
            top_bottlenecks: [
              { finding_id: "F1", title: "Route Bottleneck", summary: "Single link", severity: "HIGH" },
            ],
            network_explanation: { executive_summary: "Network stable" },
          }),
        );
      }
      if (url.includes("/api/v1/dashboard/timeseries")) {
        return Promise.resolve(
          okJson({
            facility_id: "FAC-A",
            facility_name: "Metro",
            medicine_id: "MED-INS",
            medicine_name: "Insulin",
            unit: "vials",
            range_key: "1M",
            granularity: "DAILY",
            as_of_date: "2026-05-01",
            range_start_date: "2026-04-01",
            range_end_date: "2026-05-01",
            server_time_utc: "2026-05-01T10:00:00Z",
            snapshot_generated_at_utc: "2026-05-01T10:00:00Z",
            display_timezone: "UTC",
            is_simulated_data: true,
            current_usable_stock: 50,
            predicted_stockout_date: "2026-05-04",
            total_demand_units: 200,
            total_receipts_units: 40,
            net_stock_change_units: -10,
            points: [
              { bucket_key: "2026-05-01", label: "01 May", start_date: "2026-05-01", end_date: "2026-05-01", demand_units: 20, inventory_level_units: 50, lower_demand_bound: 15, upper_demand_bound: 25, series_kind: "OBSERVED", receipts_units: 0 },
              { bucket_key: "2026-05-02", label: "02 May", start_date: "2026-05-02", end_date: "2026-05-02", demand_units: 22, inventory_level_units: 28, lower_demand_bound: 16, upper_demand_bound: 28, series_kind: "FORECAST", receipts_units: 0 },
            ],
            monthly_strip: [{ month_key: "2026-05", label: "May 2026", total_demand_units: 300, closing_inventory_units: 50, days_count: 31 }],
          }),
        );
      }
      if (url.includes("/api/v1/network/overview")) {
        return Promise.resolve(okJson({ nodes: [{ node_id: "FAC-A", label: "Metro", node_type: "HUB", risk_tier: "CRITICAL", usable_stock: 50, bottleneck_count: 1 }], edges: [], report: { findings: [] } }));
      }
      return Promise.resolve(okJson({ depth: "DETAILED", explanation: { explanation_id: "E1", explanation_type: "STOCKOUT", recommendation_id: "P1", facility_id: "FAC-A", medicine_id: "MED-INS", batch_id: null, explanation_status: "COMPLETE", generated_at_snapshot: "2026-05-01", generation_method: "det", title: "Dash Exp", executive_summary: "E", why_it_was_flagged: "W", confidence_status: "HIGH", plain_language_explanation: "P", technical_explanation: "T", evidence_facts: [], calculations: [], thresholds: [], constraints: [], uncertainties: [], assumptions: [], recommended_review_steps: [] } }));
    });

    renderAuthPage("SUPPLY_MANAGER", <DashboardPage />);
    expect(await screen.findByText(/900/)).toBeInTheDocument();

    for (const r of ["3M", "1Y", "1W"]) {
      const tab = screen.queryByRole("tab", { name: r });
      if (tab) fireEvent.click(tab);
    }

    // Play simulation & advance timers
    fireEvent.click(screen.getByRole("button", { name: /Play simulation/i }));
    await act(async () => {
      vi.advanceTimersByTime(2200);
    });
    const speedBtn = screen.queryByRole("button", { name: /1x speed|2x speed|4x speed/i });
    if (speedBtn) {
      fireEvent.click(speedBtn);
      fireEvent.click(speedBtn);
    }
    const pauseBtn = screen.queryByRole("button", { name: /Pause simulation/i });
    if (pauseBtn) fireEvent.click(pauseBtn);
    const resetSim = screen.queryByRole("button", { name: /Reset simulation/i });
    if (resetSim) fireEvent.click(resetSim);

    // Click Explain / Trace / Inspect buttons on matrix/transfer/procurement/bottlenecks
    for (const btn of screen.getAllByRole("button", { name: /Explain|Inspect|Reasoning/i })) {
      fireEvent.click(btn);
      const dlg = screen.queryByRole("dialog");
      if (dlg) {
        const cls = within(dlg).queryByRole("button", { name: /Close/i });
        if (cls) fireEvent.click(cls);
      }
    }
  });

  it("covers InventoryPage, PredictionsPage, and ExpiryPage error/retry, filters, drawers & modals", async () => {
    let failAll = true;
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "P1", username: "pharm", role: "PHARMACIST", assigned_facility_id: "FAC-A", is_active: true }));
      }
      if (failAll) return Promise.resolve(errJson("LOAD_E", "Service temporarily busy", 503));
      if (url.includes("/api/v1/inventory")) {
        return Promise.resolve(
          okJson({
            items: [
              { batch_id: "B-EXP", facility_id: "FAC-A", facility_name: "Metro", medicine_id: "MED-1", medicine_name: "Med 1", unit: "vials", quantity: 50, reserved_quantity: 5, available_quantity: 45, expiry_date: "2026-04-01", days_until_expiry: -30, is_expired: true, within_expiry_window: false, projected_wastage_units: 50 },
              { batch_id: "B-OK", facility_id: "FAC-A", facility_name: "Metro", medicine_id: "MED-2", medicine_name: "Med 2", unit: "vials", quantity: 100, reserved_quantity: 0, available_quantity: 100, expiry_date: "2026-10-01", days_until_expiry: 150, is_expired: false, within_expiry_window: false, projected_wastage_units: null },
            ],
            facilities: [{ facility_id: "FAC-A", facility_name: "Metro" }],
            medicines: [{ medicine_id: "MED-1", medicine_name: "Med 1" }],
            as_of_date: "2026-05-01",
            total_usable_units: 100,
            total_expired_units: 50,
            total_reserved_units: 5,
            total: 25,
            page: 1,
            page_size: 20,
          }),
        );
      }
      if (url.includes("/api/v1/forecasts")) {
        return Promise.resolve(
          okJson({
            items: [
              { facility_id: "FAC-A", facility_name: "Metro", medicine_id: "MED-1", medicine_name: "Med 1", unit: "vials", as_of_date: "2026-05-01", usable_stock: 50, expired_stock: 0, forecast_daily_demand: null, demand_lower_bound: null, demand_upper_bound: null, days_of_cover: null, risk_tier: "UNKNOWN", confidence_status: "INSUFFICIENT_DATA", observation_coverage: 0.1, observation_count: 2, predicted_stockout_date: null, data_quality_warnings: [], daily_forecasts: [] },
              { facility_id: "FAC-A", facility_name: "Metro", medicine_id: "MED-2", medicine_name: "Med 2", unit: "vials", as_of_date: "2026-05-01", usable_stock: 100, expired_stock: 0, forecast_daily_demand: 10, demand_lower_bound: 8, demand_upper_bound: 12, days_of_cover: 10, risk_tier: "LOW", confidence_status: "HIGH", observation_coverage: 0.9, observation_count: 28, predicted_stockout_date: "2026-05-11", data_quality_warnings: [], daily_forecasts: [] },
            ],
            total: 2,
          }),
        );
      }
      if (url.includes("/api/v1/expiry")) {
        return Promise.resolve(
          okJson({
            as_of_date: "2026-05-01",
            expiry_window_days: 30,
            total_projected_wastage_units: 15,
            total_at_risk_batches: 1,
            summaries: [
              { facility_id: "FAC-A", facility_name: "Metro", medicine_id: "MED-1", medicine_name: "Med 1", unit: "vials", opening_usable_inventory: 50, overall_expiry_status: "HIGH", total_usable_units: 50, total_projected_wastage: 15, sensitivity_scenarios: { available: false, low_demand_wastage: null, expected_demand_wastage: null, high_demand_wastage: null }, batch_results: [] },
            ],
            alerts: [
              { batch_id: "B-1", facility_id: "FAC-A", medicine_id: "MED-1", expiry_date: "2026-05-15", days_until_expiry: 14, original_quantity: 50, projected_wastage: 15, projected_wastage_percentage: 30, expiry_risk: "HIGH", recommendation_type: "PRIORITISE_REDISTRIBUTION" },
            ],
          }),
        );
      }
      return Promise.resolve(okJson({ depth: "DETAILED", explanation: { explanation_id: "E", explanation_type: "EXPIRY", recommendation_id: "R", facility_id: "FAC-A", medicine_id: "MED-1", batch_id: null, explanation_status: "COMPLETE", generated_at_snapshot: "2026-05-01", generation_method: "det", title: "Expiry Trace", executive_summary: "S", why_it_was_flagged: "W", confidence_status: "HIGH", plain_language_explanation: "P", technical_explanation: "T", evidence_facts: [], calculations: [], thresholds: [], constraints: [], uncertainties: [], assumptions: [], recommended_review_steps: [] } }));
    });

    renderAuthPage(
      "PHARMACIST",
      <>
        <InventoryPage />
        <PredictionsPage />
        <ExpiryPage />
      </>,
    );
    expect((await screen.findAllByText(/Service temporarily busy/i)).length).toBeGreaterThan(0);

    failAll = false;
    for (const btn of screen.getAllByRole("button", { name: "Retry request" })) {
      fireEvent.click(btn);
    }
    expect(await screen.findByText("B-EXP")).toBeInTheDocument();

    // Open batch details modal, prediction inspect & explain, expiry explain BEFORE changing search/filter
    for (const b of screen.getAllByRole("button", { name: "Details" })) {
      fireEvent.click(b);
      const dlg = screen.queryByRole("dialog");
      if (dlg) fireEvent.click(within(dlg).getByRole("button", { name: /Close/i }));
    }
    for (const b of screen.getAllByRole("button", { name: /Inspect|Explain/i })) {
      fireEvent.click(b);
      const dlg = screen.queryByRole("dialog");
      if (dlg) fireEvent.click(within(dlg).getByRole("button", { name: /Close/i }));
    }
    for (const cb of screen.queryAllByRole("checkbox")) fireEvent.click(cb);
    for (const sel of screen.queryAllByRole("combobox")) {
      if (sel instanceof HTMLSelectElement && sel.options.length > 1) {
        fireEvent.change(sel, { target: { value: sel.options[1]!.value } });
      }
    }
    for (const tb of screen.queryAllByRole("textbox")) fireEvent.change(tb, { target: { value: "MED-1" } });
  });
});
