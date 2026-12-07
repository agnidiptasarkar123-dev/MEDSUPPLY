import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AppShell } from "../components/AppShell";
import { ForecastBandChart, NetworkTopologySvg, TimeSeriesSupplyChart } from "../components/Charts";
import { DecisionReasoningContent } from "../components/DecisionReasoningContent";
import { ExplanationDrawer } from "../components/ExplanationDrawer";
import { RegistrationDialog } from "../components/RegistrationDialog";
import { Dialog, ToastProvider } from "../components/primitives";
import { apiRequest, invalidateApiCache } from "../api/client";
import { api } from "../api/endpoints";
import { AuthProvider } from "../context/AuthContext";
import { ThemeProvider } from "../context/ThemeContext";
import ApprovalsAuditPage from "../pages/ApprovalsAuditPage";
import DashboardPage from "../pages/DashboardPage";
import DecisionReasoningPage from "../pages/DecisionReasoningPage";
import ExpiryPage from "../pages/ExpiryPage";
import InventoryPage from "../pages/InventoryPage";
import { LoginPage } from "../pages/LoginPage";
import NetworkPage from "../pages/NetworkPage";
import ProcurementPage from "../pages/ProcurementPage";
import ReportsPage from "../pages/ReportsPage";
import SettingsPage from "../pages/SettingsPage";
import SimulationLabPage from "../pages/SimulationLabPage";

function okJson(data: unknown, status = 200) {
  return new Response(
    JSON.stringify({ success: true, data, request_id: "REQ-F100", meta: { request_id: "REQ-F100" } }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}

function wrap(ui: React.ReactNode, route = "/") {
  return render(
    <ThemeProvider>
      <ToastProvider>
        <AuthProvider>
          <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
        </AuthProvider>
      </ToastProvider>
    </ThemeProvider>,
  );
}

function baseDashPayload() {
  return {
    as_of_date: "2026-04-01",
    server_time_utc: "2026-04-01T12:00:00Z",
    snapshot_generated_at_utc: "2026-04-01T12:00:00Z",
    display_timezone: "UTC",
    is_simulated_data: true,
    simulator_seed: 42,
    facilities_count: 4,
    medicines_count: 3,
    total_usable_units: 250,
    total_expired_units: 5,
    critical_stockout_pairs: 0,
    high_stockout_pairs: 1,
    expiring_batches_count: 1,
    projected_wastage_units: 12,
    transfer_proposals_count: 1,
    procurement_orders_recommended: 1,
    pending_workflow_approvals: 1,
    critical_bottlenecks_count: 0,
    high_bottlenecks_count: 1,
    audit_verification_state: "VERIFIED" as const,
    status_matrix: [
      {
        facility_id: "FAC-A",
        facility_name: "Central Hospital",
        medicine_id: "MED-X",
        medicine_name: "Amoxicillin",
        unit: "vials",
        usable_stock: 40,
        expired_stock: 2,
        forecast_daily_demand: 20,
        days_of_cover: 2.0,
        stockout_risk_tier: "HIGH",
        expiry_risk_tier: "MEDIUM",
        projected_wastage_units: 4,
        reserved_outbound_units: 0,
      },
      {
        facility_id: "FAC-A",
        facility_name: "Central Hospital",
        medicine_id: "MED-Y",
        medicine_name: "Insulin",
        unit: "vials",
        usable_stock: 40,
        expired_stock: 0,
        forecast_daily_demand: 20,
        days_of_cover: 2.0,
        stockout_risk_tier: "LOW",
        expiry_risk_tier: "LOW",
        projected_wastage_units: null,
        reserved_outbound_units: 0,
      },
      {
        facility_id: "FAC-B",
        facility_name: "North Clinic",
        medicine_id: "MED-X",
        medicine_name: "Amoxicillin",
        unit: "vials",
        usable_stock: 50,
        expired_stock: 0,
        forecast_daily_demand: 10,
        days_of_cover: 5.0,
        stockout_risk_tier: "LOW",
        expiry_risk_tier: "LOW",
        projected_wastage_units: null,
        reserved_outbound_units: 0,
      },
    ],
    top_transfer_proposals: [
      {
        proposal_id: "REC-F1",
        from_facility_id: "FAC-B",
        to_facility_id: "FAC-A",
        medicine_id: "MED-X",
        batch_id: "B-BX-1",
        quantity: 20,
        expected_arrival_date: "2026-04-02",
        projected_wastage_avoided: 8,
        receiver_risk_before_transfer: "HIGH",
      },
    ],
    top_procurement_suggestions: [],
    top_bottlenecks: [
      {
        finding_id: "BN-1",
        finding_type: "SINGLE_ROUTE",
        severity: "HIGH",
        evidence_classification: "OBSERVED",
        title: "Single corridor link",
        summary: "Single corridor dependency",
        affected_facility_ids: ["FAC-A"],
        affected_medicine_ids: ["MED-X"],
        affected_supplier_ids: [],
        affected_transit_link_ids: ["L-1"],
        contributing_factors: [],
        confidence_status: "HIGH",
        score_dimensions: { severity: "HIGH", normalized_priority_index: 0.8, scoring_rationale: "Single link" },
        recommended_review_actions: [],
      },
    ],
    network_explanation: {
      target_type: "NETWORK",
      target_id: "NET-1",
      headline: "H",
      plain_language_summary: "P",
      confidence_level: "HIGH",
      supporting_factors: [],
      constraints: [],
      caveats: [],
    },
  };
}

describe("Final 100% Frontier Edge Coverage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
    window.localStorage.clear();
    document.cookie = "medsupply_csrf_token=csrf-f100";
    invalidateApiCache();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("covers client.ts prefix/cookie/no-document, AppShell interval/unknown-route/sandbox-null/help-btn, and Overlays empty focusables", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(
        okJson({
          id: "DA-1",
          username: "demo_admin",
          role: "DEMO_ADMIN",
          assigned_facility_id: null,
          sandbox_id: null,
          is_active: true,
        }),
      ),
    );
    await apiRequest("/api/v1/dashboard");
    invalidateApiCache("/api/v1/inventory");

    // Cookie parsing with segment lacking '='
    const origDesc = Object.getOwnPropertyDescriptor(Document.prototype, "cookie");
    Object.defineProperty(document, "cookie", {
      configurable: true,
      get: () => "malformed_no_equals; medsupply_csrf_token=tok123",
      set: () => {},
    });
    await apiRequest("/api/v1/inventory/transfers", { method: "POST", body: { a: 1 } });
    if (origDesc) Object.defineProperty(Document.prototype, "cookie", origDesc);

    // typeof document === "undefined"
    const docStub = vi.stubGlobal("document", undefined);
    await apiRequest("/api/v1/inventory/transfers", { method: "POST", body: { a: 2 } });
    docStub.unstubAllGlobals();

    // AppShell: unknown route + sandbox_id null + clock interval + help icon click
    vi.useFakeTimers();
    wrap(
      <AppShell>
        <div>Shell Child</div>
      </AppShell>,
      "/unmapped-route",
    );
    await act(async () => {
      await vi.advanceTimersByTimeAsync(100);
    });
    expect(screen.getByText(/SYNTHETIC DEMO SANDBOX$/)).toBeInTheDocument();
    await act(async () => {
      vi.advanceTimersByTime(30_000);
    });
    vi.useRealTimers();
    fireEvent.click(screen.getByLabelText("Keyboard shortcuts help"));
    expect(screen.getByText(/Keyboard Navigation & Shortcuts/)).toBeInTheDocument();

    // Overlays Dialog Tab when querySelectorAll returns 0 focusables
    cleanup();
    const qsSpy = vi.spyOn(HTMLDivElement.prototype, "querySelectorAll").mockReturnValue([] as unknown as NodeListOf<Element>);
    render(
      <Dialog open={true} title="Empty Focus Dialog" onClose={() => {}}>
        <p>Body only</p>
      </Dialog>,
    );
    fireEvent.keyDown(window, { key: "Tab" });
    qsSpy.mockRestore();
  });

  it("covers RegistrationDialog non-ApiClientError catches, double-submit guard, and Submit Another Request", async () => {
    let resolveSubmit!: (r: Response) => void;
    let shouldFailRaw = false;
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) return Promise.resolve(okJson(null));
      if (url.includes("/api/v1/registrations") && !url.includes("applicant-action")) {
        if (shouldFailRaw) return Promise.reject(new Error("raw submit err"));
        return new Promise<Response>((res) => {
          resolveSubmit = res;
        });
      }
      return Promise.reject(new Error("network offline raw"));
    });

    wrap(<RegistrationDialog open={true} onClose={() => {}} />);
    fireEvent.change(screen.getByLabelText("Full name"), { target: { value: "Dr. Pat Lee" } });
    fireEvent.change(screen.getByLabelText("Work email"), { target: { value: "pat@hosp.org" } });
    fireEvent.change(screen.getByLabelText("Job title"), { target: { value: "Pharmacist" } });
    fireEvent.change(screen.getByLabelText("Organisation / healthcare facility"), { target: { value: "North Hub" } });
    fireEvent.change(screen.getByLabelText("Password (min 12 chars)"), { target: { value: "StrongPass9!XY" } });

    const form = screen.getByRole("button", { name: /Submit Access Request/i }).closest("form")!;
    fireEvent.submit(form);
    await waitFor(() => expect(resolveSubmit).toBeTypeOf("function"));
    // Double submit while submitting === true hits line 61
    fireEvent.submit(form);
    await act(async () => {
      resolveSubmit(
        okJson({
          registration: {
            id: "REG-99",
            full_name: "Dr. Pat Lee",
            work_email: "pat@hosp.org",
            requested_role: "VIEWER",
            status: "PENDING_ADMIN_APPROVAL",
            version: 1,
          },
          lookup_secret: "SEC-99",
          notice: "Recorded",
        }),
      );
    });
    expect(await screen.findByText(/REG-99/)).toBeInTheDocument();

    // Check status catches plain Error -> line 110 fallback
    fireEvent.click(screen.getByRole("button", { name: "Check Request Status" }));
    vi.spyOn(api.registrations, "applicantAction").mockRejectedValueOnce(new Error("raw applicant"));
    fireEvent.click(screen.getByRole("button", { name: "Check Request Status" }));
    expect(await screen.findByText(/Failed to check registration status/)).toBeInTheDocument();

    // Back to Submit tab -> Submit Another Request -> lines 191-192
    fireEvent.click(screen.getByRole("tab", { name: "Submit Request" }));
    fireEvent.click(screen.getByRole("button", { name: "Submit Another Request" }));

    // Submit catches plain Error -> line 81 fallback
    shouldFailRaw = true;
    vi.spyOn(api.registrations, "submit").mockRejectedValueOnce(new Error("raw submit"));
    fireEvent.change(screen.getByLabelText("Password (min 12 chars)"), { target: { value: "StrongPass9!XY" } });
    fireEvent.submit(screen.getByRole("button", { name: /Submit Access Request/i }).closest("form")!);
    expect(await screen.findByText(/Unable to submit access request/)).toBeInTheDocument();
  });

  it("covers ApprovalsAuditPage DEMO_ADMIN sandbox reset/err, PHARMACIST approval, rejection, cancel, and decided-reason modal", async () => {
    let failResetWithString = true;
    let approveFailMode: "api" | "raw" | "ok" = "api";
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(
          okJson({ id: "DA-1", username: "demo_admin", role: "DEMO_ADMIN", assigned_facility_id: null, sandbox_id: "SBX-1", is_active: true }),
        );
      }
      if (url.includes("/api/v1/audit-log/verify")) {
        return Promise.resolve(
          okJson({
            verified: true,
            total_entries_checked: 5,
            chain_head_hash: null,
            verification_timestamp: "2026-04-01T10:00:00Z",
          }),
        );
      }
      if (url.includes("/api/v1/audit-log")) {
        return Promise.resolve(
          okJson({
            items: [
              {
                event_id: "AUD-1",
                sequence_number: 1,
                created_at: "2026-04-01T10:00:00Z",
                actor_username: "demo_admin",
                actor_role: "DEMO_ADMIN",
                action: "SIMULATOR_RESET",
                entity_type: "SIMULATOR",
                entity_id: "SBX-1",
                previous_status: null,
                new_status: "READY",
                reason: null,
                current_hash: "abcdef1234567890",
              },
            ],
            total: 30,
          }),
        );
      }
      if (url.includes("/api/v1/registrations/REG-PEND/approve")) {
        if (approveFailMode === "api") {
          return Promise.resolve(
            new Response(JSON.stringify({ success: false, error: { code: "CONFLICT", message: "Version mismatch" } }), { status: 409 }),
          );
        }
        if (approveFailMode === "raw") return Promise.reject(new Error("raw approve"));
        return Promise.resolve(okJson({ ok: true }));
      }
      if (url.includes("/api/v1/registrations/REG-PEND/reject")) {
        return Promise.resolve(okJson({ ok: true }));
      }
      if (url.includes("/api/v1/registrations")) {
        return Promise.resolve(
          okJson({
            items: [
              {
                id: "REG-PEND",
                full_name: "Alice Req",
                work_email: "alice@hosp.org",
                requested_username: "alice_req",
                job_title: "Lead",
                organization: "Central",
                requested_role: "ADMIN",
                requested_facility_id: null,
                explanation: "Need access",
                status: "PENDING_ADMIN_APPROVAL",
                email_verified: true,
                email_delivery_mode: "DEV_PREVIEW",
                more_info_prompt: null,
                applicant_followup_note: null,
                approved_role: null,
                approved_facility_id: null,
                decision_reason: null,
                decided_by_user_id: null,
                decided_at: null,
                created_user_id: null,
                sandbox_id: "SBX-1",
                created_at: "2026-04-01T08:00:00Z",
                version: 1,
              },
              {
                id: "REG-DONE",
                full_name: "Bob Done",
                work_email: "bob@hosp.org",
                requested_username: "bob_done",
                job_title: "Staff",
                organization: "North",
                requested_role: "VIEWER",
                requested_facility_id: "FAC-B",
                explanation: null,
                status: "APPROVED",
                email_verified: false,
                email_delivery_mode: "DEV_PREVIEW",
                more_info_prompt: null,
                applicant_followup_note: null,
                approved_role: "VIEWER",
                approved_facility_id: null,
                decision_reason: null,
                decided_by_user_id: "ADM-1",
                decided_at: "2026-03-30T08:00:00Z",
                created_user_id: "USR-B",
                sandbox_id: "SBX-1",
                created_at: "2026-03-29T08:00:00Z",
                version: 2,
              },
            ],
            total: 2,
          }),
        );
      }
      if (url.includes("/api/v1/permissions")) {
        return Promise.resolve(
          okJson({
            rows: [
              {
                permission_key: "VIEW_DASHBOARD",
                capability: "View Dashboard",
                viewer: true,
                pharmacist: false,
                supply_manager: true,
                admin: true,
                notes: "Core view",
              },
            ],
          }),
        );
      }
      if (url.includes("/api/v1/simulator/reset")) {
        if (failResetWithString) return Promise.reject("raw reset failure");
        return Promise.resolve(okJson({ workflows_reset_count: 2 }));
      }
      return Promise.resolve(okJson({}));
    });

    wrap(<ApprovalsAuditPage />);
    await screen.findByText(/Alice Req/);

    // Verify Hash Chain failure (non-Error) -> line 131
    vi.spyOn(api.audit, "verify").mockRejectedValueOnce("verify-str-err");
    fireEvent.click(screen.getByRole("button", { name: /Verify Hash Chain/i }));
    expect(await screen.findByText(/Verification call failed/)).toBeInTheDocument();

    // Reset Demo Sandbox failure (non-Error) then success
    const resetBtn = screen.getByRole("button", { name: /Reset Demo Sandbox/i });
    vi.spyOn(api.settings, "resetSimulator").mockRejectedValueOnce("raw reset failure");
    fireEvent.click(resetBtn);
    expect(await screen.findByText(/Demo sandbox reset failed/)).toBeInTheDocument();
    failResetWithString = false;
    fireEvent.click(resetBtn);
    expect(await screen.findByText(/Isolated Demo Admin sandbox reset/)).toBeInTheDocument();

    // Open decided registration modal with null decision_reason -> line 758
    fireEvent.click(screen.getByRole("button", { name: /View Detail/i }));
    expect(await screen.findByText(/No recorded reason/)).toBeInTheDocument();
    fireEvent.click(screen.getAllByLabelText(/Close Access Request Review/i)[0]!);

    // Open pending registration (DEMO_ADMIN requesting ADMIN -> coerced to SUPPLY_MANAGER)
    fireEvent.click(screen.getByRole("button", { name: /Review Request/i }));
    const dlg = await screen.findByRole("dialog");

    // Unchecked authorization warning -> line 183
    fireEvent.change(within(dlg).getByPlaceholderText(/Document identity verification/i), { target: { value: "Verified identity cleanly" } });
    fireEvent.click(within(dlg).getByRole("button", { name: /Confirm Approval/i }));
    expect(await screen.findByText(/Confirm applicant authorization checkbox/)).toBeInTheDocument();

    // Select PHARMACIST & FAC-B -> lines 198, 675, 688
    fireEvent.change(within(dlg).getByLabelText(/Final Granted Role/i), { target: { value: "PHARMACIST" } });
    fireEvent.change(within(dlg).getByLabelText(/Assigned Facility Scope/i), { target: { value: "FAC-B" } });
    fireEvent.click(within(dlg).getByRole("checkbox"));

    // ApiClientError catch -> line 225-227
    fireEvent.click(within(dlg).getByRole("button", { name: /Confirm Approval/i }));
    expect(await screen.findByText(/Version mismatch/)).toBeInTheDocument();

    // Generic Error catch -> line 228
    vi.spyOn(api.registrations, "approve").mockRejectedValueOnce(new Error("raw approve"));
    fireEvent.click(within(dlg).getByRole("button", { name: /Confirm Approval/i }));
    expect(await screen.findByText(/Decision could not be recorded/)).toBeInTheDocument();

    // Approve succeeds
    approveFailMode = "ok";
    fireEvent.click(within(dlg).getByRole("button", { name: /Confirm Approval/i }));
    expect(await screen.findByText(/Approved Alice Req as PHARMACIST/)).toBeInTheDocument();

    // Open again, switch to Reject, submit, then open and Cancel
    fireEvent.click(screen.getByRole("button", { name: /Review Request/i }));
    const dlg2 = await screen.findByRole("dialog");
    fireEvent.click(within(dlg2).getByRole("tab", { name: /Reject Request/i }));
    fireEvent.change(within(dlg2).getByPlaceholderText(/Document identity verification/i), { target: { value: "Outside scope policy" } });
    fireEvent.click(within(dlg2).getByRole("button", { name: /Confirm Rejection/i }));
    expect(await screen.findByText(/Rejected request REG-PEND/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Review Request/i }));
    const dlg3 = await screen.findByRole("dialog");
    fireEvent.click(within(dlg3).getByRole("button", { name: /^Cancel$/i }));
  });

  it("covers DashboardPage polling, pollInFlight, silent failure, timeseries failure, custom dates & playback", async () => {
    let dashCallCount = 0;
    let rejectNextSeries = false;
    let holdSecondPoll: ((r: Response) => void) | null = null;
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "ADM-1", username: "admin", role: "ADMIN", assigned_facility_id: null, is_active: true }));
      }
      if (url.includes("/api/v1/network")) {
        return Promise.resolve(okJson({ nodes: [], edges: [], findings: [], bottlenecks: [], network_score: 80, resilience_tier: "GOOD" }));
      }
      if (url.includes("/api/v1/dashboard/timeseries")) {
        if (rejectNextSeries) return Promise.reject(new Error("timeseries fail"));
        return Promise.resolve(
          okJson({
            facility_id: "FAC-A",
            facility_name: "Central Hospital",
            medicine_id: "MED-X",
            medicine_name: "Amoxicillin",
            unit: "vials",
            range_key: "1M",
            granularity: "DAILY",
            as_of_date: "2026-04-01",
            range_start_date: "2026-03-01",
            range_end_date: "2026-04-01",
            server_time_utc: "2026-04-01T12:00:00Z",
            snapshot_generated_at_utc: "2026-04-01T12:00:00Z",
            display_timezone: "UTC",
            is_simulated_data: true,
            current_usable_stock: 40,
            predicted_stockout_date: "2026-04-03",
            total_demand_units: 20,
            total_receipts_units: 0,
            net_stock_change_units: -20,
            points: [
              {
                bucket_key: "B1",
                label: "Apr 1",
                start_date: "2026-04-01",
                end_date: "bad-date",
                demand_units: 20,
                inventory_level_units: 40,
                lower_demand_bound: null,
                upper_demand_bound: null,
                series_kind: "OBSERVED",
                receipts_units: 0,
              },
            ],
            monthly_strip: [],
          }),
        );
      }
      if (url.includes("/api/v1/dashboard")) {
        dashCallCount++;
        if (dashCallCount === 2) {
          return new Promise<Response>((res) => {
            holdSecondPoll = res;
          });
        }
        if (dashCallCount >= 3) return Promise.reject(new Error("silent poll err"));
        return Promise.resolve(okJson(baseDashPayload()));
      }
      return Promise.resolve(okJson({}));
    });

    vi.useFakeTimers();
    wrap(<DashboardPage />);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(150);
    });
    expect(screen.getAllByText(/Amoxicillin/).length).toBeGreaterThan(0);

    // Advance 30s -> triggers silent poll #2 (in-flight), advance another 30s -> hits pollInFlight guard!
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    // Resolve #2, then advance 30s -> poll #3 rejects silently (hits !silent false branches lines 188, 191)
    await act(async () => {
      holdSecondPoll?.(okJson(baseDashPayload()));
      await vi.advanceTimersByTimeAsync(30_000);
    });
    vi.useRealTimers();

    // Custom date range inputs -> lines 552, 558
    fireEvent.click(screen.getByRole("tab", { name: "Custom" }));
    fireEvent.change(screen.getByLabelText("Range start date"), { target: { value: "2026-02-01" } });
    fireEvent.change(screen.getByLabelText("Range end date"), { target: { value: "2026-04-01" } });

    // Playback Play + 5x speed + bad-date addDaysIso (line 65) + Reset playback (535-536)
    vi.useFakeTimers();
    fireEvent.click(screen.getByRole("button", { name: /Play/i }));
    fireEvent.click(screen.getByRole("button", { name: /1x speed/i }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(400);
    });
    vi.useRealTimers();
    fireEvent.click(screen.getByRole("button", { name: /Reset playback/i }));

    // Trigger timeseries reject -> line 225
    rejectNextSeries = true;
    fireEvent.click(screen.getByRole("tab", { name: "6M" }));
    expect(await screen.findByText(/Retry/i)).toBeInTheDocument();
  });

  it("covers SettingsPage cancel/reset/deactivate/create-pharmacist/non-Error catches & SimulationLabPage/Reports/Procurement/Network/Inventory/Decision/Expiry/Charts", async () => {
    let repTwoItems = false;
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "ADM-1", username: "admin", role: "ADMIN", assigned_facility_id: null, is_active: true }));
      }
      if (url.includes("/api/v1/auth/change-password")) return Promise.reject("raw pw err");
      if (url.includes("/api/v1/simulator/reset")) {
        return Promise.resolve(okJson({ workflows_reset_count: 1 }));
      }
      if (url.includes("/api/v1/settings")) {
        return Promise.resolve(
          okJson({
            settings: {
              forecast_horizon_days: 14,
              near_expiry_days_threshold: 30,
              safety_stock_z_score: 1.65,
              target_cover_days: 14,
            },
            version: 1,
            updated_at: "2026-04-01T00:00:00Z",
          }),
        );
      }
      if (url.includes("/api/v1/users") && init?.method === "POST") {
        return Promise.resolve(okJson({ id: "U2", username: "pharm_new", role: "PHARMACIST", assigned_facility_id: "FAC-B", is_active: true, version: 1 }));
      }
      if (url.includes("/api/v1/users/U-OTHER/deactivate")) {
        return Promise.resolve(okJson({ id: "U-OTHER", is_active: false }));
      }
      if (url.includes("/api/v1/users")) {
        return Promise.resolve(
          okJson({
            items: [
              { id: "ADM-1", username: "admin", role: "ADMIN", assigned_facility_id: null, is_active: true, version: 1 },
              { id: "U-OTHER", username: "viewer1", role: "VIEWER", assigned_facility_id: null, is_active: true, version: 1 },
            ],
            total: 2,
          }),
        );
      }
      if (url.includes("/api/v1/simulations/baseline")) {
        return Promise.resolve(
          okJson({
            as_of_date: "2026-04-01",
            facilities: [
              { facility_id: "FAC-A", name: "Hub" },
              { facility_id: "FAC-B", name: "Branch" },
              { facility_id: "FAC-C", name: "Clinic" },
              { facility_id: "FAC-D", name: "Outpost" },
            ],
            medicines: [
              { medicine_id: "MED-X", name: "Med X" },
              { medicine_id: "MED-Y", name: "Med Y" },
              { medicine_id: "MED-Z", name: "Med Z" },
            ],
            transit_links: [
              { link_id: "L-BA", from_facility_id: "FAC-B", to_facility_id: "FAC-A", transit_days: 1, max_units: 100 },
              { link_id: "L-AB", from_facility_id: "FAC-A", to_facility_id: "FAC-B", transit_days: 1, max_units: 100 },
              { link_id: "L-CB", from_facility_id: "FAC-C", to_facility_id: "FAC-B", transit_days: 1, max_units: 100 },
            ],
            suppliers: [{ supplier_id: "SUP-BETA", name: "Beta", medicine_id: "MED-X" }],
            inbound_shipments: [{ inbound_id: "INB-1", facility_id: "FAC-A", medicine_id: "MED-X" }],
            latest_results: [],
          }),
        );
      }
      if (url.includes("/api/v1/simulations/runs")) {
        return Promise.resolve(okJson({ items: [], total: 0 }));
      }
      if (url.includes("/api/v1/simulations/run")) {
        return Promise.resolve(
          okJson({
            scenario_id: "S1",
            scenario_name: "Sim",
            baseline_metrics: { total_unmet_demand_units: 10, critical_stockout_count: 1, projected_expiry_wastage_units: 5, hypothetical_transfer_units: 0 },
            scenario_metrics: { total_unmet_demand_units: 5, critical_stockout_count: 0, projected_expiry_wastage_units: 2, hypothetical_transfer_units: 20 },
            comparison: { summary_headline: "Improved", wastage_avoided_units: 3, deltas: [] },
            explanation: { what_changed_from_baseline: "Better" },
            provenance: { snapshot_fingerprint: "1234567890", run_id: "RUN-1" },
          }),
        );
      }
      if (url.includes("/api/v1/simulations/compare")) {
        return Promise.resolve(okJson({ best_scenario_id: "S1", rankings: [], results: [null, null] }));
      }
      if (url.includes("/api/v1/simulations")) {
        return Promise.resolve(okJson({ items: [], total: 0 }));
      }
      if (url.includes("/api/v1/procurement/workflow")) {
        return Promise.resolve(okJson({ items: [], total: 0 }));
      }
      if (url.includes("/api/v1/procurement")) {
        if (init?.method === "POST") return Promise.reject("raw proc err");
        return Promise.resolve(
          okJson({
            summary: {
              reorder_alert_count: 1,
              emergency_review_count: 0,
              total_committed_order_units: 0,
              total_conditional_order_units: 0,
              suggestions: [
                {
                  suggestion_id: "P-NULL",
                  facility_id: "FAC-A",
                  medicine_id: "MED-X",
                  supplier_id: null,
                  procurement_action: "MONITOR",
                  scenarios: { baseline_no_transfer_order_quantity: null, committed_order_quantity: null, conditional_order_quantity: null },
                  reorder_point: null,
                  safety_stock: null,
                  expected_arrival_date: null,
                  final_order_quantity: null,
                  stockout_before_arrival: false,
                  uncovered_demand_before_arrival: 0,
                },
                {
                  suggestion_id: "P-Q",
                  facility_id: "FAC-B",
                  medicine_id: "MED-Y",
                  supplier_id: "SUP-BETA",
                  procurement_action: "ORDER_NOW",
                  scenarios: { baseline_no_transfer_order_quantity: 25, committed_order_quantity: 25, conditional_order_quantity: 25 },
                  reorder_point: 10,
                  safety_stock: 5,
                  expected_arrival_date: "2026-04-05",
                  final_order_quantity: 25,
                  stockout_before_arrival: false,
                  uncovered_demand_before_arrival: 0,
                },
              ],
            },
            inbound_shipments: [],
            suppliers: [],
          }),
        );
      }
      if (url.includes("/api/v1/reports/compare")) {
        return Promise.resolve(
          okJson({
            summary: "Delta ok",
            deltas: [{ metric_id: "m1", metric_name: "Units", baseline_value: null, candidate_value: null, absolute_delta: null, interpretation: "Flat" }],
          }),
        );
      }
      if (url.includes("/api/v1/reports/generate")) {
        repTwoItems = true;
        return Promise.resolve(
          okJson({
            report_id: "R2",
            title: "Regional Supply Report",
            generated_at_utc: "2026-04-02T00:00:00Z",
            generated_by: "admin",
            pdf_capability: "UNAVAILABLE",
            report: {
              snapshot_metadata: { report_snapshot_id: "SNP-2", as_of_date: "2026-04-02" },
              executive_overview: {
                kpis: [{ metric_id: "K1", metric_name: "Null Metric", value: null, unit: "u", evidence_classification: "OBSERVED", source_module: "M01" }],
              },
              data_quality_report: { total_issues: 0, issues: [] },
              executive_narrative: { sections: [] },
            },
          }),
        );
      }
      if (url.includes("/api/v1/reports/R1") || url.includes("/api/v1/reports/R2")) {
        return Promise.resolve(
          okJson({
            report_id: url.includes("R2") ? "R2" : "R1",
            title: "Single Report",
            generated_at_utc: "2026-04-01T00:00:00Z",
            generated_by: "admin",
            pdf_capability: "UNAVAILABLE",
            report: {
              snapshot_metadata: { report_snapshot_id: "SNP-1", as_of_date: "2026-04-01" },
              executive_overview: {
                kpis: [{ metric_id: "K1", metric_name: "Null Metric", value: null, unit: "u", evidence_classification: "OBSERVED", source_module: "M01" }],
              },
              data_quality_report: { total_issues: 0, issues: [] },
              executive_narrative: { sections: [] },
            },
          }),
        );
      }
      if (url.includes("/api/v1/reports")) {
        const items = repTwoItems
          ? [
              { report_id: "R1", title: "Single Report", as_of_date: "2026-04-01", audit_verification_state: "VERIFIED", generated_at_utc: "2026-04-01T00:00:00Z" },
              { report_id: "R2", title: "Second Report", as_of_date: "2026-04-02", audit_verification_state: "VERIFIED", generated_at_utc: "2026-04-02T00:00:00Z" },
            ]
          : [{ report_id: "R1", title: "Single Report", as_of_date: "2026-04-01", audit_verification_state: "VERIFIED", generated_at_utc: "2026-04-01T00:00:00Z" }];
        return Promise.resolve(okJson({ items, total: items.length }));
      }
      if (url.includes("/api/v1/network")) {
        return Promise.resolve(
          okJson({
            report: {
              report_id: "NET-R1",
              as_of_date: "2026-04-01",
              critical_findings: 0,
              high_findings: 1,
              medium_findings: 0,
              low_findings: 0,
              findings: url.includes("severity=CRITICAL")
                ? []
                : [
                    {
                      finding_id: "F1",
                      finding_type: "SINGLE_ROUTE",
                      severity: "HIGH",
                      evidence_classification: "OBSERVED",
                      title: "Bottleneck F1",
                      summary: "Bottleneck F1 summary",
                      affected_facility_ids: ["FAC-A"],
                      affected_medicine_ids: [],
                      affected_supplier_ids: [],
                      affected_transit_link_ids: ["L-AB"],
                      contributing_factors: [],
                      confidence_status: "HIGH",
                      score_dimensions: { severity: "HIGH", normalized_priority_index: 0.8, scoring_rationale: "Single route" },
                      recommended_review_actions: [],
                    },
                  ],
              network_dependency_summary: {
                total_nodes: 1,
                total_edges: 1,
                directed_transit_links: 1,
                connected_facility_pairs: 1,
                single_route_link_count: 1,
                network_fragmentation_components: 1,
                weakly_connected_components: 1,
                strongly_connected_components: 1,
                disconnected_components: 0,
              },
              supplier_dependency_summary: {
                medicines_with_suppliers: 1,
                single_supplier_medicines: 0,
                high_concentration_medicines: 0,
                hhi_by_medicine: {},
              },
              simulation_disclaimer: "Advisory topology analysis.",
            },
            nodes: [{ node_id: "FAC-A", label: "Hub", node_type: "HUB", risk_tier: "HIGH", usable_stock: 100, bottleneck_count: 1 }],
            edges: [{ link_id: "L-AB", from_facility_id: "FAC-A", to_facility_id: "FAC-B", transit_days: 2, max_units: 80, is_single_route: true, disruption_count: 1 }],
          }),
        );
      }
      if (url.includes("/api/v1/inventory/batches")) {
        return Promise.resolve(
          okJson({
            items: [
              {
                batch_id: "B-1",
                facility_id: "FAC-A",
                facility_name: "Central Hub",
                medicine_id: "MED-X",
                medicine_name: "Amoxicillin",
                unit: "vials",
                quantity: 10,
                reserved_quantity: 0,
                available_quantity: 10,
                days_until_expiry: 15,
                expiry_date: "2026-04-16",
                is_expired: false,
                within_expiry_window: true,
                projected_wastage_units: null,
              },
            ],
            facilities: [{ facility_id: "FAC-A", facility_name: "Central Hub", facility_type: "HUB", transport_capacity: 100 }],
            medicines: [{ medicine_id: "MED-X", medicine_name: "Amoxicillin", unit: "vials", criticality: "ESSENTIAL" }],
            as_of_date: "2026-04-01",
            total_usable_units: 10,
            total_expired_units: 0,
            total_reserved_units: 0,
            total: 1,
            page: 1,
            page_size: 25,
          }),
        );
      }
      if (url.includes("/api/v1/expiry")) {
        return Promise.resolve(
          okJson({
            as_of_date: "2026-04-01",
            expiry_window_days: 30,
            total_projected_wastage_units: 0,
            total_at_risk_batches: 1,
            summaries: [],
            alerts: [
              {
                batch_id: "B-EXP",
                facility_id: "FAC-A",
                medicine_id: "MED-X",
                expiry_date: "2026-04-20",
                days_until_expiry: 19,
                original_quantity: 20,
                projected_wastage: null,
                projected_wastage_percentage: null,
                expiry_risk: "MEDIUM",
                recommendation_type: "MONITOR",
              },
            ],
          }),
        );
      }
      if (url.includes("/api/v1/explanations/")) {
        return Promise.resolve(
          okJson({
            explanation: {
              explanation_id: "EXP-1",
              explanation_type: "TRANSFER",
              recommendation_id: "CUSTOM-1",
              facility_id: "FAC-A",
              medicine_id: "MED-X",
              batch_id: null,
              title: "Reason Headline",
              executive_summary: "Executive summary text",
              plain_language_explanation: "Plain",
              technical_explanation: "Tech",
              why_it_was_flagged: "Low cover",
              evidence_facts: [],
              calculations: [],
              thresholds: [{ threshold_name: "Min Cover", threshold_rule: ">= 3d", observed_or_projected_value: "1.5d", outcome: "BREACHED" }],
              constraints: [],
              uncertainties: [],
              assumptions: [],
              recommended_review_steps: [],
              confidence_status: "MEDIUM",
              explanation_status: "COMPLETE",
              generation_method: "DETERMINISTIC",
              generated_at_snapshot: "2026-04-01",
              depth: "STANDARD",
            },
            depth: "STANDARD",
          }),
        );
      }
      return Promise.resolve(okJson({}));
    });

    // SettingsPage
    wrap(<SettingsPage />);
    await screen.findByText(/viewer1/);
    vi.spyOn(api.auth, "changePassword").mockRejectedValueOnce("raw pw err");
    fireEvent.change(screen.getByLabelText("Current Password"), { target: { value: "oldpass12" } });
    fireEvent.change(screen.getByLabelText(/New Password/i), { target: { value: "NewPass123!" } });
    fireEvent.click(screen.getByRole("button", { name: /Update Password/i }));
    expect(await screen.findByText(/Password change rejected/)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Role"), { target: { value: "PHARMACIST" } });
    fireEvent.change(screen.getByLabelText("Assigned Facility"), { target: { value: "FAC-B" } });
    fireEvent.change(screen.getByLabelText("New Username"), { target: { value: "pharm_new" } });
    fireEvent.change(screen.getByLabelText("Initial Password"), { target: { value: "PassWord99!" } });
    fireEvent.click(screen.getByRole("button", { name: /Create Account/i }));
    await screen.findByText(/User account provisioned/);

    fireEvent.click(screen.getAllByRole("button", { name: "Deactivate" })[1]!);
    await screen.findByText(/Deactivated viewer1/);

    // Reset modal Cancel then Confirm success & raw fail
    fireEvent.click(screen.getByRole("button", { name: /Reset Simulated Regional Baseline/i }));
    fireEvent.click(await screen.findByRole("button", { name: /^Cancel$/i }));
    fireEvent.click(screen.getByRole("button", { name: /Reset Simulated Regional Baseline/i }));
    fireEvent.click(await screen.findByRole("button", { name: /Confirm Baseline Reset/i }));
    await screen.findByText(/authoritative baseline seed/);
    vi.spyOn(api.users, "create").mockRejectedValueOnce("raw user err");
    fireEvent.change(screen.getByLabelText("New Username"), { target: { value: "fail_u" } });
    fireEvent.change(screen.getByLabelText("Initial Password"), { target: { value: "PassWord99!" } });
    fireEvent.click(screen.getByRole("button", { name: /Create Account/i }));
    expect(await screen.findByText(/Unable to provision user/)).toBeInTheDocument();
    vi.spyOn(api.settings, "resetSimulator").mockRejectedValueOnce("raw reset err");
    fireEvent.click(screen.getByRole("button", { name: /Reset Simulated Regional Baseline/i }));
    fireEvent.click(await screen.findByRole("button", { name: /Confirm Baseline Reset/i }));
    expect(await screen.findByText(/Reset failed/)).toBeInTheDocument();

    // SimulationLabPage
    cleanup();
    wrap(<SimulationLabPage />);
    await screen.findByText(/Compose Scenario & Hypothetical Interventions/);
    fireEvent.change(screen.getByLabelText("Event Kind"), { target: { value: "TRANSPORT_DISRUPTION" } });
    fireEvent.change(screen.getByLabelText(/Extra Delay Days/), { target: { value: "0" } });
    fireEvent.click(screen.getByRole("button", { name: /Add event/i }));
    fireEvent.change(screen.getByLabelText("Event Kind"), { target: { value: "SUPPLIER_DELAY" } });
    fireEvent.click(screen.getByRole("button", { name: /Add event/i }));
    fireEvent.change(screen.getByLabelText("Event Kind"), { target: { value: "FACILITY_DISRUPTION" } });
    fireEvent.click(screen.getByRole("button", { name: /Add event/i }));
    fireEvent.change(screen.getByLabelText("Event Kind"), { target: { value: "INVENTORY_DISRUPTION" } });
    fireEvent.change(screen.getByLabelText("Quantity Removed"), { target: { value: "7" } });
    fireEvent.click(screen.getByRole("button", { name: /Add event/i }));

    // Interventions: unconnected warning + B/X, A/Y, C/Z, fallback + Procurement
    const intMedSelect = screen.getAllByLabelText("Medicine").at(-1)!;
    fireEvent.change(screen.getByLabelText("Donor Facility"), { target: { value: "FAC-D" } });
    fireEvent.click(screen.getByRole("button", { name: /Add hypothetical intervention/i }));
    expect(await screen.findByText(/No direct transit link/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Donor Facility"), { target: { value: "FAC-B" } });
    fireEvent.click(screen.getByRole("button", { name: /Add hypothetical intervention/i }));
    fireEvent.change(screen.getByLabelText("Donor Facility"), { target: { value: "FAC-A" } });
    fireEvent.change(screen.getByLabelText("Receiving Facility"), { target: { value: "FAC-B" } });
    fireEvent.change(intMedSelect, { target: { value: "MED-Y" } });
    fireEvent.click(screen.getByRole("button", { name: /Add hypothetical intervention/i }));
    fireEvent.change(screen.getByLabelText("Donor Facility"), { target: { value: "FAC-C" } });
    fireEvent.change(intMedSelect, { target: { value: "MED-Z" } });
    fireEvent.click(screen.getByRole("button", { name: /Add hypothetical intervention/i }));
    fireEvent.change(intMedSelect, { target: { value: "MED-X" } });
    fireEvent.click(screen.getByRole("button", { name: /Add hypothetical intervention/i }));
    fireEvent.change(screen.getByLabelText("Intervention Kind"), { target: { value: "HYPOTHETICAL_PROCUREMENT" } });
    fireEvent.click(screen.getByRole("button", { name: /Add hypothetical intervention/i }));

    fireEvent.change(screen.getByLabelText(/Horizon \(Days/), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: /Compare Shock vs Mitigated/i }));
    await screen.findByText(/Multi-scenario Digital Twin comparison completed/);
    vi.spyOn(api.simulations, "run").mockRejectedValueOnce("raw sim run err");
    fireEvent.click(screen.getByRole("button", { name: /Run Virtual Scenario/i }));
    expect(await screen.findByText(/Simulation execution failed/)).toBeInTheDocument();
    vi.spyOn(api.simulations, "compare").mockRejectedValueOnce("raw sim cmp err");
    fireEvent.click(screen.getByRole("button", { name: /Compare Shock vs Mitigated/i }));
    expect(await screen.findByText(/Scenario comparison failed/)).toBeInTheDocument();

    // ProcurementPage nulls + raw POST error
    cleanup();
    wrap(<ProcurementPage />);
    await screen.findByText(/No supplier/);
    vi.spyOn(api.procurement, "queueSuggestion").mockRejectedValueOnce("raw proc err");
    fireEvent.click(screen.getByRole("button", { name: /^Queue$/i }));
    expect(await screen.findByText(/Unable to queue order/)).toBeInTheDocument();

    // ReportsPage <2 reports + empty title + raw generate fail -> then generate 2nd report + compare null deltas
    cleanup();
    wrap(<ReportsPage />);
    await screen.findAllByText("Single Report");
    vi.spyOn(api.reports, "generate").mockRejectedValueOnce("raw rep gen");
    fireEvent.change(screen.getByLabelText("Report Title"), { target: { value: "   " } });
    fireEvent.click(screen.getByRole("button", { name: /Generate Report/i }));
    expect(await screen.findByText(/Unable to generate report/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Generate Report/i }));
    fireEvent.click(await screen.findByRole("button", { name: /Compare Reports/i }));
    await screen.findByText("Delta ok");

    // NetworkPage Clear node filter & Reset all filters
    cleanup();
    wrap(<NetworkPage />);
    await screen.findByText(/Bottleneck F1 summary/);
    fireEvent.click(screen.getAllByText("FAC-A")[0]!);
    fireEvent.click(screen.getByRole("button", { name: "Clear node filter" }));
    fireEvent.change(screen.getByLabelText("Filter Finding Severity"), { target: { value: "CRITICAL" } });
    fireEvent.click(await screen.findByRole("button", { name: "Reset all filters" }));

    // InventoryPage Shelf Life sort
    cleanup();
    wrap(<InventoryPage />);
    await screen.findByText("B-1");
    fireEvent.click(screen.getByRole("button", { name: /Shelf Life/i }));

    // ExpiryPage null projected_wastage
    cleanup();
    wrap(<ExpiryPage />);
    await screen.findByText("B-EXP");

    // DecisionReasoningPage custom URL param
    cleanup();
    wrap(<DecisionReasoningPage />, "/reasoning?type=TRANSFER&id=CUSTOM-1");
    await screen.findByText("Reason Headline");
    fireEvent.change(screen.getByLabelText(/Select decision or alert target/i), { target: { value: "NETWORK:NET-01" } });

    // Charts direct clicks & nulls
    cleanup();
    const onSelectNode = vi.fn();
    render(
      <div>
        <TimeSeriesSupplyChart
          title="Trend"
          unit="vials"
          granularity="DAILY"
          points={[
            {
              bucket_key: "K1",
              label: "Apr 1",
              start_date: "2026-04-01",
              end_date: "2026-04-01",
              demand_units: 10,
              inventory_level_units: 50,
              lower_demand_bound: null,
              upper_demand_bound: null,
              series_kind: "OBSERVED",
              receipts_units: 0,
            },
          ]}
        />
        <ForecastBandChart
          title="Band"
          unit="vials"
          points={[
            { forecast_date: "2026-04-01", weekday_name: "Wed", weekday_factor: 1, predicted_units: null, lower_prediction_bound: null, upper_prediction_bound: null },
          ]}
        />
        <NetworkTopologySvg
          nodes={[{ node_id: "FAC-A", label: "Hub", facility_type: "HUB", risk_tier: "HIGH", outgoing_links: 1, incoming_links: 0, vulnerability_count: 1 }]}
          edges={[{ link_id: "L1", from_facility_id: "FAC-A", to_facility_id: "FAC-B", transit_days: 2, max_units: 50, is_single_route: false, disruption_count: 1 }]}
          selectedNodeId="FAC-A"
          onSelectNode={onSelectNode}
        />
        <DecisionReasoningContent
          viewMode="coordinator"
          explanation={{
            explanation_id: "EXP-2",
            explanation_type: "NETWORK",
            recommendation_id: "N1",
            facility_id: "FAC-A",
            medicine_id: "MED-X",
            batch_id: null,
            title: "H",
            executive_summary: "Exec",
            plain_language_explanation: "Plain",
            technical_explanation: "Tech",
            why_it_was_flagged: "Flag",
            evidence_facts: [],
            calculations: [],
            thresholds: [{ threshold_name: "Cap Check", threshold_rule: "<= 100", observed_or_projected_value: "80", outcome: "PASS" }],
            constraints: [],
            uncertainties: [],
            assumptions: [],
            recommended_review_steps: [],
            confidence_status: "HIGH",
            explanation_status: "COMPLETE",
            generation_method: "DETERMINISTIC",
            generated_at_snapshot: "2026-04-01",
            depth: "STANDARD",
          }}
        />
        <ExplanationDrawer target={{ entityType: "NETWORK", entityId: "N1", label: "N1" }} onClose={() => {}} />
      </div>,
    );
    fireEvent.click(document.querySelectorAll("g[style*='cursor: pointer']")[0]!);
    fireEvent.click(screen.getAllByRole("button", { name: "View Data Table" })[1]!);
    fireEvent.click(screen.getAllByText("FAC-A")[0]!);
    expect(onSelectNode).toHaveBeenCalledWith(null);

    // LoginPage double submit on form while promise pending
    cleanup();
    let resolveLogin!: (r: Response) => void;
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/login")) {
        return new Promise<Response>((res) => {
          resolveLogin = res;
        });
      }
      return Promise.resolve(okJson(null));
    });
    wrap(<LoginPage />);
    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "admin" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "StrongPass9!XY" } });
    const loginForm = screen.getByRole("button", { name: /Sign In/i }).closest("form")!;
    fireEvent.submit(loginForm);
    fireEvent.submit(loginForm);
    await act(async () => {
      resolveLogin(new Response(JSON.stringify({ success: false, error: { code: "BAD", message: "Bad" } }), { status: 401 }));
    });
  });
});
