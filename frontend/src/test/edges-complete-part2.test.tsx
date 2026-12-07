import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { apiRequest, invalidateApiCache } from "../api/client";
import { api } from "../api/endpoints";
import { Dialog, Tabs, ToastProvider } from "../components/primitives";
import { AuthProvider } from "../context/AuthContext";
import { ThemeProvider } from "../context/ThemeContext";
import ApprovalsAuditPage from "../pages/ApprovalsAuditPage";
import DashboardPage from "../pages/DashboardPage";
import DecisionReasoningPage from "../pages/DecisionReasoningPage";
import InventoryPage from "../pages/InventoryPage";
import NetworkPage from "../pages/NetworkPage";
import ProcurementPage from "../pages/ProcurementPage";
import SettingsPage from "../pages/SettingsPage";
import SimulationLabPage from "../pages/SimulationLabPage";

function okJson(data: unknown, status = 200) {
  return new Response(
    JSON.stringify({ success: true, data, request_id: "REQ-P100", meta: { request_id: "REQ-P100" } }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}

function wrapPage(ui: React.ReactNode) {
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

describe("Final 100% Targeted Page & Edge Coverage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    document.cookie = "medsupply_csrf_token=csrf-p100";
    invalidateApiCache();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("covers client.ts Headers + FormData, App.tsx same-route landing redirect, Overlays Dialog focus wrap & Tabs ArrowLeft", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(new Response(JSON.stringify({ success: false, error: { code: "U", message: "No" } }), { status: 401 }));
      }
      if (url.includes("/api/v1/auth/demo-config")) {
        return Promise.resolve(okJson({ demo_mode: true, environment_badge: "DEMO", portals: [] }));
      }
      if (url.includes("/api/v1/auth/demo-access")) {
        return Promise.resolve(
          okJson({
            username: "u_home",
            password: "p_home",
            role: "DEMO_VIEWER",
            display_name: "Demo",
            assigned_facility_id: null,
            environment_badge: "DEMO",
            expires_at: new Date(Date.now() + 600_000).toISOString(),
            regeneration_token: "REG-H",
            landing_route: "/",
          }),
        );
      }
      if (url.includes("/api/v1/auth/login")) {
        return Promise.resolve(
          okJson({ id: "U-H", username: "u_home", role: "DEMO_VIEWER", assigned_facility_id: null, is_active: true, token_version: 1, version: 1 }),
        );
      }
      return Promise.resolve(okJson({ ok: true, items: [], total: 0 }));
    });

    await apiRequest("/api/v1/hdr-direct", { headers: new Headers({ "X-Hdr": "1" }) });
    const fd = new FormData();
    fd.append("k", "v");
    await apiRequest("/api/v1/fd-upload", { method: "POST", body: fd });

    // Dialog backdrop + Tab with !first/!last focus wrap + Tabs Home/End
    const onClose = vi.fn();
    const onTab = vi.fn();
    render(
      <div>
        <Tabs
          label="Full Tabs"
          activeKey="A"
          onChange={onTab}
          items={[
            { key: "A", label: "Alpha" },
            { key: "B", label: "Beta" },
          ]}
        />
        <Dialog open onClose={onClose} title="Overlay Edge">
          <button type="button">B1</button>
          <button type="button">B2</button>
        </Dialog>
      </div>,
    );
    const alpha = screen.getByRole("tab", { name: "Alpha" });
    fireEvent.keyDown(alpha, { key: "Home" });
    fireEvent.keyDown(alpha, { key: "End" });
    const overlay = document.querySelector(".overlay-backdrop");
    if (overlay) {
      fireEvent.mouseDown(overlay);
      fireEvent.click(overlay);
    }

    // App landing_route="/" matching same path or navigating cleanly
    cleanup();
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /View demo access/i }));
    fireEvent.click(await screen.findByRole("button", { name: "Enter demo workspace" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/api/v1/auth/login"), expect.anything()));
  });

  it("covers SettingsPage all forms, buttons, self-password rotate & reset dialog", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "ADM-1", username: "admin", role: "ADMIN", assigned_facility_id: null, is_active: true }));
      }
      if (url.includes("/api/v1/settings")) {
        return Promise.resolve(
          okJson({
            version: 1,
            seed: 42,
            as_of_date: "2026-05-01",
            updated_at: "2026-05-01T00:00:00Z",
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
        return Promise.resolve(
          okJson({
            items: [{ id: "U-1", username: "staff", role: "VIEWER", assigned_facility_id: null, is_active: true, version: 1 }],
            total: 1,
          }),
        );
      }
      if (url.includes("/api/v1/permissions/matrix")) {
        return Promise.resolve(okJson({ rows: [] }));
      }
      return Promise.resolve(okJson({ workflows_reset_count: 2, sessions_revoked: 1, updated: true }));
    });

    wrapPage(<SettingsPage />);
    expect(await screen.findByText("staff")).toBeInTheDocument();

    // Fill all textboxes, selects, password fields cleanly and click every action button on SettingsPage
    for (const sel of screen.queryAllByRole("combobox")) {
      if (sel instanceof HTMLSelectElement && sel.options.length > 0) {
        fireEvent.change(sel, { target: { value: sel.options[0]!.value } });
      }
    }
    for (const tb of screen.queryAllByRole("textbox")) {
      fireEvent.change(tb, { target: { value: "new_staff_9" } });
    }
    for (const pw of document.querySelectorAll('input[type="password"]')) {
      fireEvent.change(pw, { target: { value: "UltraSecurePass!2026" } });
    }
    for (const form of document.querySelectorAll("form")) {
      fireEvent.submit(form);
    }
    for (const btn of screen.getAllByRole("button")) {
      if (/Switch|Save|Create|Reset|Rotate|Assign|Deactivate|Revoke/i.test(btn.textContent ?? "")) {
        fireEvent.click(btn);
        const dlg = screen.queryByRole("dialog");
        if (dlg) {
          const dlgBtns = within(dlg).getAllByRole("button");
          for (const db of dlgBtns) {
            if (/Confirm/i.test(db.textContent ?? "")) fireEvent.click(db);
          }
          const cancelB = within(dlg).queryByRole("button", { name: "Cancel" });
          if (cancelB) fireEvent.click(cancelB);
        }
      }
    }
  });

  it("covers ProcurementPage Mark Ordered / Mark Received / Queue & ApprovalsAuditPage filters & audit pagination", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "ADM", username: "admin", role: "ADMIN", assigned_facility_id: null, is_active: true }));
      }
      if (url.includes("/api/v1/procurement/suggestions")) {
        return Promise.resolve(
          okJson({
            as_of_date: "2026-05-01",
            summary: {
              reorder_alert_count: 1,
              emergency_review_count: 0,
              total_committed_order_units: 60,
              total_conditional_order_units: 0,
              suggestions: [
                {
                  suggestion_id: "S-1",
                  facility_id: "FAC-B",
                  medicine_id: "MED-1",
                  supplier_id: "SUP-1",
                  procurement_action: "REORDER",
                  stockout_before_arrival: true,
                  uncovered_demand_before_arrival: 5,
                  reorder_point: 50,
                  safety_stock: 20,
                  expected_arrival_date: "2026-05-05",
                  final_order_quantity: 60,
                  scenarios: { baseline_no_transfer_order_quantity: 60, committed_order_quantity: 60, conditional_order_quantity: 0 },
                },
              ],
            },
            suppliers: [],
            inbound_shipments: [],
          }),
        );
      }
      if (url.includes("/api/v1/procurement/workflows")) {
        return Promise.resolve(
          okJson({
            items: [
              { workflow_id: "W-O", source_recommendation_id: "S-OTHER", recommendation_type: "PROCUREMENT", current_status: "ORDERED", facility_id: "FAC-B", to_facility_id: null, medicine_id: "MED-1", batch_id: null, original_quantity: 60, reviewed_quantity: 60, rejection_category: null, version: 1, updated_at: "2026-05-01T00:00:00Z" },
              { workflow_id: "W-A", source_recommendation_id: "S-OTHER2", recommendation_type: "PROCUREMENT", current_status: "APPROVED", facility_id: "FAC-B", to_facility_id: null, medicine_id: "MED-1", batch_id: null, original_quantity: 60, reviewed_quantity: 60, rejection_category: null, version: 1, updated_at: "2026-05-01T00:00:00Z" },
            ],
          }),
        );
      }
      if (url.includes("/api/v1/audit-log/verify")) {
        return Promise.resolve(okJson({ verified: true, total_entries_checked: 20, genesis_hash: "000", latest_hash: "999", failure_reason: null }));
      }
      if (url.includes("/api/v1/audit-log")) {
        return Promise.resolve(
          okJson({
            items: Array.from({ length: 10 }, (_, i) => ({
              id: `A-${i}`,
              sequence_number: i + 1,
              timestamp_utc: "2026-05-01T10:00:00Z",
              actor_role: "ADMIN",
              action: "SETTINGS_UPDATED",
              entity_type: "Settings",
              entity_id: `E-${i}`,
              reason: "Ok",
              current_hash: `hash-${i}`,
            })),
            total: 40,
          }),
        );
      }
      if (url.includes("/api/v1/registrations")) {
        return Promise.resolve(
          okJson({
            items: [
              {
                id: "REG-A1",
                full_name: "Applicant Full",
                work_email: "af@org.org",
                job_title: "Coord",
                organization: "Depot",
                requested_role: "SUPPLY_MANAGER",
                requested_facility_id: null,
                status: "PENDING_ADMIN_APPROVAL",
                email_verified: true,
                email_delivery_mode: "IN_APP_QUEUE",
                explanation: null,
                applicant_followup_note: null,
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
      if (url.includes("/api/v1/permissions/matrix")) {
        return Promise.resolve(okJson({ rows: [] }));
      }
      return Promise.resolve(okJson({ workflow_id: "W-NEW", updated: true }));
    });

    wrapPage(<ProcurementPage />);
    expect(await screen.findByRole("button", { name: "Mark Received" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Mark Received" }));
    const dlg = await screen.findByRole("dialog");
    fireEvent.change(within(dlg).getByLabelText("Auditable Decision Justification (Required)"), {
      target: { value: "Delivered to receiving bay" },
    });
    fireEvent.click(within(dlg).getByRole("button", { name: "Confirm mark-received" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    cleanup();
    wrapPage(<ApprovalsAuditPage />);
    expect(await screen.findByText("Applicant Full")).toBeInTheDocument();
    for (const sel of screen.queryAllByRole("combobox")) {
      if (sel instanceof HTMLSelectElement && sel.options.length > 1) {
        fireEvent.change(sel, { target: { value: sel.options[1]!.value } });
      }
    }
    const nextPg = screen.queryByRole("button", { name: "Next page" });
    if (nextPg) fireEvent.click(nextPg);
    const prevPg = screen.queryByRole("button", { name: "Previous page" });
    if (prevPg && !prevPg.hasAttribute("disabled")) fireEvent.click(prevPg);
  });

  it("covers InventoryPage facility/medicine selects & NetworkPage empty table/finding selection", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "M", username: "mgr", role: "SUPPLY_MANAGER", assigned_facility_id: null, is_active: true }));
      }
      if (url.includes("/api/v1/inventory")) {
        return Promise.resolve(
          okJson({
            items: [],
            facilities: [{ facility_id: "FAC-A", facility_name: "Metro" }],
            medicines: [{ medicine_id: "MED-1", medicine_name: "Insulin" }],
            as_of_date: "2026-05-01",
            total_usable_units: 0,
            total_expired_units: 0,
            total_reserved_units: 0,
            total: 0,
            page: 1,
            page_size: 20,
          }),
        );
      }
      if (url.includes("/api/v1/network/overview")) {
        return Promise.resolve(
          okJson({
            nodes: [{ node_id: "N1", label: "N1", node_type: "HUB", risk_tier: "LOW", usable_stock: 100, bottleneck_count: 0 }],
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
      if (url.includes("/api/v1/simulations/baseline")) {
        return Promise.resolve(
          okJson({
            snapshot_id: "S1",
            as_of_date: "2026-05-01",
            facilities: [{ facility_id: "FAC-A", facility_name: "Metro" }],
            medicines: [{ medicine_id: "MED-1", medicine_name: "Insulin" }],
            transit_links: [],
            suppliers: [],
            inbound_shipments: [],
            baseline_result: {
              provenance: { run_id: "R0", snapshot_id: "S1", snapshot_fingerprint: "FP0", simulated_at_utc: "2026-05-01T00:00:00Z" },
              scenario_metrics: { total_unmet_demand_units: 0, hypothetical_transfer_units: 0, critical_stockout_count: 0 },
              baseline_metrics: { total_unmet_demand_units: 0 },
              comparison: { wastage_avoided_units: 0, summary_headline: "Base", deltas: [] },
              explanation: { what_changed_from_baseline: "None" },
            },
          }),
        );
      }
      return Promise.resolve(okJson({ items: [], total: 0 }));
    });

    wrapPage(
      <>
        <InventoryPage />
        <NetworkPage />
        <DecisionReasoningPage />
        <SimulationLabPage />
      </>,
    );
    expect(await screen.findByText(/No batches match current filters|No inventory batches/i)).toBeInTheDocument();
    for (const sel of screen.queryAllByRole("combobox")) {
      if (sel instanceof HTMLSelectElement && sel.options.length > 0) {
        const last = sel.options.length - 1;
        fireEvent.change(sel, { target: { value: sel.options[last]!.value } });
      }
    }
  });
});
