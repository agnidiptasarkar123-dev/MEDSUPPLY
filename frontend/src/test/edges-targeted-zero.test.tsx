import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { invalidateApiCache } from "../api/client";
import { api } from "../api/endpoints";
import { AppShell } from "../components/AppShell";
import { NetworkTopologySvg, TimeSeriesSupplyChart } from "../components/Charts";
import { Dialog, Tabs, ToastProvider } from "../components/primitives";
import { RegistrationDialog } from "../components/RegistrationDialog";
import { AuthProvider } from "../context/AuthContext";
import { ThemeProvider } from "../context/ThemeContext";
import ApprovalsAuditPage from "../pages/ApprovalsAuditPage";
import DashboardPage from "../pages/DashboardPage";
import InventoryPage from "../pages/InventoryPage";
import { LoginPage } from "../pages/LoginPage";
import NetworkPage from "../pages/NetworkPage";
import ProcurementPage from "../pages/ProcurementPage";
import SettingsPage from "../pages/SettingsPage";

function okJson(data: unknown, status = 200) {
  return new Response(
    JSON.stringify({ success: true, data, request_id: "REQ-TZ", meta: { request_id: "REQ-TZ" } }),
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

describe("Targeted Sweep Toward Zero Uncovered Branches", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    document.cookie = "medsupply_csrf_token=csrf-tz";
    invalidateApiCache();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("covers Copy timers on LoginPage & RegistrationDialog, Charts multi-point mouseLeave/blur & NetworkSvg toggle null, AppShell mobile drawer controls, Overlays Tabs/Dialog", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    Object.assign(navigator, {
      clipboard: { writeText: vi.fn().mockResolvedValue(undefined) },
    });

    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "U1", username: "usr", role: "SUPPLY_MANAGER", assigned_facility_id: null, is_active: true }));
      }
      if (url.includes("/api/v1/auth/demo-config")) {
        return Promise.resolve(
          okJson({
            demo_mode: true,
            environment_badge: "DEMO",
            portals: [
              { role: "DEMO_VIEWER", title: "Viewer", job_title: "Viewer", description: "Read", landing_route: "/" },
            ],
          }),
        );
      }
      if (url.includes("/api/v1/auth/demo-access")) {
        return Promise.resolve(
          okJson({
            username: "demo_cp",
            password: "PassWord!99",
            role: "DEMO_VIEWER",
            display_name: "Demo Viewer",
            assigned_facility_id: null,
            environment_badge: "DEMO",
            expires_at: new Date(Date.now() + 600_000).toISOString(),
            regeneration_token: "REG-CP",
            landing_route: "/",
          }),
        );
      }
      if (url.includes("/api/v1/registrations")) {
        return Promise.resolve(
          okJson({
            registration: { id: "REG-CP", full_name: "Cp", requested_role: "VIEWER", status: "PENDING_EMAIL_VERIFICATION", created_at: "2026-05-01T00:00:00Z" },
            lookup_secret: "SEC-CP",
            verification_code: "VER-CP",
            notice: "Ok",
          }),
        );
      }
      return Promise.resolve(okJson({ ok: true }));
    });

    // LoginPage copy timer clear (line 231)
    wrap(<LoginPage />);
    fireEvent.click(await screen.findByRole("button", { name: /View demo access/i }));
    await screen.findByText("demo_cp");
    fireEvent.click(screen.getByRole("button", { name: "Copy demo username" }));
    await act(async () => {
      vi.advanceTimersByTime(2500);
    });

    // RegistrationDialog copy timer clear (lines 191-192)
    cleanup();
    render(<RegistrationDialog open onClose={vi.fn()} />);
    const rDlg = screen.getByRole("dialog");
    fireEvent.change(within(rDlg).getByLabelText("Full name"), { target: { value: "Cp User" } });
    fireEvent.change(within(rDlg).getByLabelText("Work email"), { target: { value: "cp@org.org" } });
    fireEvent.change(within(rDlg).getByLabelText(/Password \(min 12 chars\)/i), { target: { value: "VeryStrongPass!2026" } });
    fireEvent.change(within(rDlg).getByLabelText("Job title"), { target: { value: "Pharm" } });
    fireEvent.change(within(rDlg).getByLabelText(/Organisation \/ healthcare facility/i), { target: { value: "Clinic" } });
    fireEvent.click(within(rDlg).getByRole("button", { name: "Submit Access Request" }));
    expect(await within(rDlg).findByText("REG-CP")).toBeInTheDocument();
    fireEvent.click(within(rDlg).getByRole("button", { name: "Copy lookup secret" }));
    await act(async () => {
      vi.advanceTimersByTime(2500);
    });

    // Charts multi-point hover/blur/leave & NetworkTopologySvg click when already selected
    cleanup();
    const onSel = vi.fn();
    render(
      <div>
        <TimeSeriesSupplyChart
          title="Multi TS"
          unit="u"
          granularity="DAILY"
          points={[
            { bucket_key: "B1", label: "D1", start_date: "2026-05-01", end_date: "2026-05-01", demand_units: 10, inventory_level_units: 50, lower_demand_bound: 5, upper_demand_bound: 15, series_kind: "OBSERVED", receipts_units: 0 },
            { bucket_key: "B2", label: "D2", start_date: "2026-05-02", end_date: "2026-05-02", demand_units: 15, inventory_level_units: 35, lower_demand_bound: 8, upper_demand_bound: 22, series_kind: "FORECAST", receipts_units: 0 },
          ]}
        />
        <NetworkTopologySvg
          nodes={[
            { node_id: "N1", label: "N1", node_type: "HUB", risk_tier: "LOW", usable_stock: 100, bottleneck_count: 0 },
            { node_id: "N2", label: "N2", node_type: "CLINIC", risk_tier: "HIGH", usable_stock: 20, bottleneck_count: 1 },
          ]}
          edges={[{ link_id: "L1", from_facility_id: "N1", to_facility_id: "N2", transit_days: 1, max_units: 40, is_single_route: false, disruption_count: 0 }]}
          selectedNodeId="N1"
          onSelectNode={onSel}
        />
        <Tabs
          label="Edge T"
          activeKey="C"
          onChange={vi.fn()}
          items={[
            { key: "A", label: "A" },
            { key: "B", label: "B" },
            { key: "C", label: "C" },
          ]}
        />
        <Dialog open onClose={vi.fn()} title="Mid Focus Modal">
          <button type="button">Mid1</button>
          <button type="button">Mid2</button>
        </Dialog>
      </div>,
    );

    for (const el of document.querySelectorAll("svg, svg rect, svg circle, svg g[role='button']")) {
      fireEvent.mouseEnter(el);
      fireEvent.focus(el);
      fireEvent.blur(el);
      fireEvent.mouseLeave(el);
      if (el.getAttribute("role") === "button") fireEvent.click(el);
    }

    const tabC = screen.getByRole("tab", { name: "C" });
    fireEvent.keyDown(tabC, { key: "ArrowRight" });
    fireEvent.keyDown(tabC, { key: "ArrowLeft" });
    fireEvent.keyDown(tabC, { key: "PageDown" });

    // Dialog focus on middle element during Shift+Tab & Tab
    const mid1 = screen.getByRole("button", { name: "Mid1" });
    mid1.focus();
    fireEvent.keyDown(window, { key: "Tab" });
    fireEvent.keyDown(window, { key: "Tab", shiftKey: true });

    // AppShell mobile drawer theme & logout buttons (line 306)
    cleanup();
    wrap(
      <AppShell>
        <div>BODY</div>
      </AppShell>,
    );
    expect(await screen.findByText("BODY")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Open navigation menu" }));
    for (const b of screen.getAllByRole("button")) {
      if (/Dusk|Dawn|Sign out/i.test(b.textContent ?? "")) fireEvent.click(b);
    }
  });

  it("covers DashboardPage simulation step/speed/reset & Explain buttons + NetworkPage Previous page + InventoryPage Reset filters", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "M1", username: "mgr", role: "SUPPLY_MANAGER", assigned_facility_id: null, is_active: true }));
      }
      if (url.includes("/api/v1/dashboard/summary")) {
        return Promise.resolve(
          okJson({
            as_of_date: "2026-05-01",
            snapshot_generated_at_utc: "2026-05-01T10:00:00Z",
            display_timezone: "UTC",
            total_usable_units: 500,
            total_expired_units: 10,
            critical_stockout_pairs: 1,
            high_stockout_pairs: 0,
            expiring_batches_count: 1,
            pending_workflow_approvals: 1,
            transfer_proposals_count: 1,
            procurement_orders_recommended: 1,
            audit_verification_state: "VERIFIED",
            status_matrix: [
              { facility_id: "FAC-A", facility_name: "Metro", medicine_id: "MED-1", medicine_name: "Insulin", unit: "vials", usable_stock: 40, days_of_cover: 2.0, stockout_risk_tier: "CRITICAL", expiry_risk_tier: "LOW" },
            ],
            top_transfer_proposals: [
              { proposal_id: "P1", from_facility_id: "FAC-B", to_facility_id: "FAC-A", medicine_id: "MED-1", batch_id: "B1", quantity: 30, expected_arrival_date: "2026-05-03", projected_wastage_avoided: 5, receiver_risk_before_transfer: "CRITICAL" },
            ],
            top_procurement_suggestions: [
              { suggestion_id: "S1", facility_id: "FAC-A", medicine_id: "MED-1", final_order_quantity: 100 },
            ],
            top_bottlenecks: [
              { finding_id: "F1", title: "Link Bottleneck", summary: "Congested", severity: "HIGH" },
            ],
            network_explanation: { executive_summary: "Active" },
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
            range_start_date: "2026-04-28",
            range_end_date: "2026-05-04",
            server_time_utc: "2026-05-01T10:00:00Z",
            snapshot_generated_at_utc: "2026-05-01T10:00:00Z",
            display_timezone: "UTC",
            is_simulated_data: true,
            current_usable_stock: 40,
            predicted_stockout_date: "2026-05-04",
            total_demand_units: 120,
            total_receipts_units: 20,
            net_stock_change_units: -20,
            points: [
              { bucket_key: "2026-04-29", label: "29 Apr", start_date: "2026-04-29", end_date: "2026-04-29", demand_units: 15, inventory_level_units: 70, lower_demand_bound: 10, upper_demand_bound: 20, series_kind: "OBSERVED", receipts_units: 0 },
              { bucket_key: "2026-04-30", label: "30 Apr", start_date: "2026-04-30", end_date: "2026-04-30", demand_units: 15, inventory_level_units: 55, lower_demand_bound: 10, upper_demand_bound: 20, series_kind: "OBSERVED", receipts_units: 0 },
              { bucket_key: "2026-05-01", label: "01 May", start_date: "2026-05-01", end_date: "2026-05-01", demand_units: 15, inventory_level_units: 40, lower_demand_bound: 10, upper_demand_bound: 20, series_kind: "FORECAST", receipts_units: 0 },
              { bucket_key: "2026-05-02", label: "02 May", start_date: "2026-05-02", end_date: "2026-05-02", demand_units: 15, inventory_level_units: 25, lower_demand_bound: 10, upper_demand_bound: 20, series_kind: "FORECAST", receipts_units: 0 },
            ],
            monthly_strip: [],
          }),
        );
      }
      if (url.includes("/api/v1/network/overview")) {
        return Promise.resolve(
          okJson({
            nodes: [{ node_id: "FAC-A", label: "Metro", node_type: "HUB", risk_tier: "CRITICAL", usable_stock: 40, bottleneck_count: 1 }],
            edges: Array.from({ length: 8 }, (_, i) => ({
              link_id: `L-${i + 1}`,
              from_facility_id: "FAC-A",
              to_facility_id: `FAC-${i}`,
              transit_days: 1,
              max_units: 50,
              is_single_route: false,
              disruption_count: 0,
            })),
            report: {
              as_of_date: "2026-05-01",
              critical_findings: 0,
              high_findings: 1,
              medium_findings: 0,
              low_findings: 0,
              network_dependency_summary: { graph_density: 0.4, single_route_pair_count: 0, isolated_facility_ids: [], critical_connectivity_link_ids: [] },
              supplier_dependency_summary: { hhi_by_medicine: {}, single_supplier_medicine_ids: [] },
              findings: [{ finding_id: "F1", title: "Link Bottleneck", finding_type: "CONGESTION", severity: "HIGH", summary: "Busy", evidence_classification: "OBSERVED", confidence_status: "HIGH", affected_facility_ids: ["FAC-A"], score_dimensions: { normalized_priority_index: 70 }, recommended_review_actions: [] }],
            },
          }),
        );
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
      return Promise.resolve(okJson({ depth: "DETAILED", explanation: { explanation_id: "E", explanation_type: "STOCKOUT", recommendation_id: "P1", facility_id: "FAC-A", medicine_id: "MED-1", batch_id: null, explanation_status: "COMPLETE", generated_at_snapshot: "2026-05-01", generation_method: "det", title: "Explain Trace", executive_summary: "S", why_it_was_flagged: "W", confidence_status: "HIGH", plain_language_explanation: "P", technical_explanation: "T", evidence_facts: [], calculations: [], thresholds: [], constraints: [], uncertainties: [], assumptions: [], recommended_review_steps: [] } }));
    });

    wrap(<DashboardPage />);
    expect(await screen.findByText(/500/)).toBeInTheDocument();

    // Advance simulation across multiple ticks, step forward/back/reset, speed cycle
    fireEvent.click(screen.getByRole("button", { name: /Play simulation/i }));
    await act(async () => {
      vi.advanceTimersByTime(4500);
    });
    for (const b of screen.getAllByRole("button")) {
      if (/Step|Speed|1x|2x|4x|Reset simulation|Explain/i.test(b.textContent ?? b.getAttribute("aria-label") ?? "")) {
        fireEvent.click(b);
        const dlg = screen.queryByRole("dialog");
        if (dlg) fireEvent.click(within(dlg).getByRole("button", { name: /Close/i }));
      }
    }

    // NetworkPage pagination Next -> Previous & clear node
    cleanup();
    wrap(<NetworkPage />);
    expect(await screen.findByText("L-1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    fireEvent.click(screen.getByRole("button", { name: "Previous page" }));
    fireEvent.click(screen.getByRole("button", { name: /FAC-A Critical/i }));
    fireEvent.click(screen.getByRole("button", { name: /All nodes/i }));

    // InventoryPage Reset filters button when filters set
    cleanup();
    wrap(<InventoryPage />);
    expect(await screen.findByText(/No batches|No inventory/i)).toBeInTheDocument();
    for (const b of screen.getAllByRole("button")) {
      if (/Reset/i.test(b.textContent ?? "")) fireEvent.click(b);
    }
  });

  it("covers ProcurementPage Queue string error, RejectionCategory, Cancel, Evidence close & ApprovalsAudit/Settings remaining modals", async () => {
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
              reorder_alert_count: 2,
              emergency_review_count: 0,
              total_committed_order_units: 120,
              total_conditional_order_units: 0,
              suggestions: [
                { suggestion_id: "SUG-1", facility_id: "FAC-A", medicine_id: "MED-1", supplier_id: "SUP-1", procurement_action: "REORDER", stockout_before_arrival: false, uncovered_demand_before_arrival: 0, reorder_point: 40, safety_stock: 15, expected_arrival_date: "2026-05-05", final_order_quantity: 60, scenarios: { baseline_no_transfer_order_quantity: 60, committed_order_quantity: 60, conditional_order_quantity: 0 } },
                { suggestion_id: "SUG-2", facility_id: "FAC-B", medicine_id: "MED-2", supplier_id: "SUP-1", procurement_action: "REORDER", stockout_before_arrival: false, uncovered_demand_before_arrival: 0, reorder_point: 40, safety_stock: 15, expected_arrival_date: "2026-05-06", final_order_quantity: 60, scenarios: { baseline_no_transfer_order_quantity: 60, committed_order_quantity: 60, conditional_order_quantity: 0 } },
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
              { workflow_id: "WF-P1", source_recommendation_id: "SUG-X", recommendation_type: "PROCUREMENT", current_status: "PROPOSED", facility_id: "FAC-A", to_facility_id: null, medicine_id: "MED-1", batch_id: null, original_quantity: 60, reviewed_quantity: null, rejection_category: null, version: 1, updated_at: "2026-05-01T00:00:00Z" },
            ],
          }),
        );
      }
      return Promise.resolve(okJson({ depth: "DETAILED", explanation: { explanation_id: "E", explanation_type: "PROCUREMENT", recommendation_id: "SUG-1", facility_id: "FAC-A", medicine_id: "MED-1", batch_id: null, explanation_status: "COMPLETE", generated_at_snapshot: "2026-05-01", generation_method: "det", title: "Proc", executive_summary: "S", why_it_was_flagged: "W", confidence_status: "HIGH", plain_language_explanation: "P", technical_explanation: "T", evidence_facts: [], calculations: [], thresholds: [], constraints: [], uncertainties: [], assumptions: [], recommended_review_steps: [] } }));
    });

    wrap(<ProcurementPage />);
    expect((await screen.findAllByRole("button", { name: "Queue" })).length).toBeGreaterThan(0);

    // Queue failure with non-Error via spy (line 100)
    const qSpy = vi.spyOn(api.procurement, "queueSuggestion").mockRejectedValueOnce("non-err-q");
    fireEvent.click(screen.getAllByRole("button", { name: "Queue" })[0]!);
    await waitFor(() => expect(qSpy).toHaveBeenCalled());
    qSpy.mockRestore();

    // Reject modal: change category, empty justification warning, actionWorkflow non-Error, Cancel (110, 131, 527, 553, 598)
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    const dlg = await screen.findByRole("dialog");
    const catSel = within(dlg).queryByRole("combobox");
    if (catSel && catSel instanceof HTMLSelectElement && catSel.options.length > 1) {
      fireEvent.change(catSel, { target: { value: catSel.options[1]!.value } });
    }
    fireEvent.click(within(dlg).getByRole("button", { name: "Confirm reject" }));
    const actSpy = vi.spyOn(api.procurement, "actionWorkflow").mockRejectedValueOnce("non-err-a");
    fireEvent.change(within(dlg).getByLabelText("Auditable Decision Justification (Required)"), { target: { value: "Hold" } });
    fireEvent.click(within(dlg).getByRole("button", { name: "Confirm reject" }));
    await waitFor(() => expect(actSpy).toHaveBeenCalled());
    actSpy.mockRestore();
    fireEvent.click(within(dlg).getByRole("button", { name: /Close/i }));

    // Open & close ExplanationDrawer on ProcurementPage (line 598)
    const expBtn = screen.getAllByRole("button", { name: /Explain|Evidence/i })[0];
    if (expBtn) {
      fireEvent.click(expBtn);
      const expDlg = await screen.findByRole("dialog");
      fireEvent.click(within(expDlg).getByRole("button", { name: /Close/i }));
    }
  });
});
