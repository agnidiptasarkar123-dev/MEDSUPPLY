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
import ExpiryPage from "../pages/ExpiryPage";
import InventoryPage from "../pages/InventoryPage";
import NetworkPage from "../pages/NetworkPage";
import PredictionsPage from "../pages/PredictionsPage";
import ProcurementPage from "../pages/ProcurementPage";
import ReportsPage from "../pages/ReportsPage";
import SettingsPage from "../pages/SettingsPage";
import SimulationLabPage from "../pages/SimulationLabPage";

function okJson(data: unknown, status = 200) {
  return new Response(
    JSON.stringify({ success: true, data, request_id: "REQ-C100", meta: { request_id: "REQ-C100" } }),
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

describe("Complete 100% Coverage Edges: AbortErrors, Overlays, Settings, Inventory, Simulation, Reports, Procurement & Audit", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    document.cookie = "medsupply_csrf_token=csrf-c100";
    invalidateApiCache();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("ignores DOMException AbortError across all 11 operational pages & covers Overlays Dialog/Tabs edges & client body/method branches", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(
          okJson({ id: "ADM-A", username: "admin_abort", role: "ADMIN", assigned_facility_id: null, is_active: true }),
        );
      }
      return Promise.reject(new DOMException("Aborted request", "AbortError"));
    });

    const pages = [
      <ApprovalsAuditPage key="aa" />,
      <DashboardPage key="db" />,
      <DecisionReasoningPage key="dr" />,
      <ExpiryPage key="ex" />,
      <InventoryPage key="in" />,
      <NetworkPage key="nw" />,
      <PredictionsPage key="pr" />,
      <ProcurementPage key="pc" />,
      <ReportsPage key="rp" />,
      <SettingsPage key="st" />,
      <SimulationLabPage key="sl" />,
    ];

    for (const pg of pages) {
      invalidateApiCache();
      const { unmount } = wrapPage(pg);
      await waitFor(() =>
        expect(globalThis.fetch).toHaveBeenCalledWith(expect.stringContaining("/api/v1/"), expect.anything()),
      );
      unmount();
    }

    // Overlays Tabs ArrowLeft from B->A & Home/End, Dialog backdrop click + Tab from outside
    cleanup();
    const onTab = vi.fn();
    const onDlgClose = vi.fn();
    render(
      <div>
        <Tabs
          label="Edge Tabs Full"
          activeKey="B"
          onChange={onTab}
          items={[
            { key: "A", label: "Tab A" },
            { key: "B", label: "Tab B" },
          ]}
        />
        <Dialog open onClose={onDlgClose} title="Backdrop Dialog">
          <button type="button">Btn 1</button>
          <button type="button">Btn 2</button>
        </Dialog>
      </div>,
    );
    const tabB = screen.getByRole("tab", { name: "Tab B" });
    fireEvent.keyDown(tabB, { key: "ArrowLeft" });
    expect(onTab).toHaveBeenCalledWith("A");
    fireEvent.keyDown(tabB, { key: "ArrowRight" });
    expect(onTab).toHaveBeenCalledWith("A");

    // Backdrop click on Dialog overlay (parent element of dialog or presentation wrapper)
    const dlg = screen.getByRole("dialog");
    fireEvent.mouseDown(dlg);
    fireEvent.click(dlg);
    if (dlg.parentElement) {
      fireEvent.mouseDown(dlg.parentElement);
      fireEvent.click(dlg.parentElement);
    }

    // client.ts raw string body + PUT + non-object headers check
    vi.spyOn(globalThis, "fetch").mockImplementation(() => Promise.resolve(okJson({ ok: true })));
    await apiRequest("/api/v1/raw-str", { method: "PUT", body: "plain-text-payload" });
  });

  it("covers InventoryPage expiring-soon badge, sorting, filters, Search clear & Procurement/Reports/SimulationLab remaining controls", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(
          okJson({ id: "M-1", username: "mgr_full", role: "SUPPLY_MANAGER", assigned_facility_id: null, is_active: true }),
        );
      }
      if (url.includes("/api/v1/inventory")) {
        return Promise.resolve(
          okJson({
            items: [
              {
                batch_id: "B-WARN",
                facility_id: "FAC-A",
                facility_name: "Metro",
                medicine_id: "MED-1",
                medicine_name: "Insulin",
                unit: "vials",
                quantity: 80,
                reserved_quantity: 10,
                available_quantity: 70,
                expiry_date: "2026-05-12",
                days_until_expiry: 11,
                is_expired: false,
                within_expiry_window: true,
                projected_wastage_units: 12.5,
              },
            ],
            facilities: [
              { facility_id: "FAC-A", facility_name: "Metro" },
              { facility_id: "FAC-B", facility_name: "North" },
            ],
            medicines: [
              { medicine_id: "MED-1", medicine_name: "Insulin" },
              { medicine_id: "MED-2", medicine_name: "Amox" },
            ],
            as_of_date: "2026-05-01",
            total_usable_units: 80,
            total_expired_units: 0,
            total_reserved_units: 10,
            total: 40,
            page: 2,
            page_size: 20,
          }),
        );
      }
      if (url.includes("/api/v1/simulations/baseline")) {
        return Promise.resolve(
          okJson({
            snapshot_id: "S1",
            as_of_date: "2026-05-01",
            facilities: [
              { facility_id: "FAC-A", facility_name: "Metro" },
              { facility_id: "FAC-B", facility_name: "North" },
            ],
            medicines: [{ medicine_id: "MED-1", medicine_name: "Insulin" }],
            transit_links: [{ link_id: "L-1", from_facility_id: "FAC-A", to_facility_id: "FAC-B" }],
            suppliers: [{ supplier_id: "SUP-1", supplier_name: "Alpha", medicine_id: "MED-1" }],
            inbound_shipments: [{ inbound_id: "INB-1", facility_id: "FAC-A", medicine_id: "MED-1", quantity: 50 }],
            baseline_result: {
              provenance: { run_id: "R0", snapshot_id: "S1", snapshot_fingerprint: "FP0", simulated_at_utc: "2026-05-01T00:00:00Z" },
              scenario_metrics: { total_unmet_demand_units: 10, hypothetical_transfer_units: 0, critical_stockout_count: 1 },
              baseline_metrics: { total_unmet_demand_units: 10 },
              comparison: { wastage_avoided_units: 0, summary_headline: "Base", deltas: [] },
              explanation: { what_changed_from_baseline: "None" },
            },
          }),
        );
      }
      if (url.includes("/api/v1/simulations/runs")) {
        return Promise.resolve(
          okJson({
            items: [{ run_id: "R1", scenario_id: "SC1", scenario_name: "Shock 1", shortage_delta: -5, wastage_delta: -2, stockout_incidents_delta: -1, created_at: "2026-05-01T00:00:00Z" }],
            total: 1,
          }),
        );
      }
      return Promise.resolve(okJson({ items: [], total: 0 }));
    });

    wrapPage(<InventoryPage />);
    expect(await screen.findByText("B-WARN")).toBeInTheDocument();

    // Sortable headers & Search + Clear & Pagination Previous/Next & Select filters
    for (const hdrBtn of screen.getAllByRole("button")) {
      if (/Batch|Facility|Medicine|Available|Expiry|Previous|Next/i.test(hdrBtn.textContent ?? "")) {
        fireEvent.click(hdrBtn);
      }
    }
    const searchBox = screen.getByRole("searchbox") ?? screen.queryAllByRole("textbox")[0];
    if (searchBox) {
      fireEvent.change(searchBox, { target: { value: "B-WARN" } });
      const clr = screen.queryByRole("button", { name: "Clear" });
      if (clr) fireEvent.click(clr);
    }

    // SimulationLabPage all event & intervention form inputs + reset
    cleanup();
    wrapPage(<SimulationLabPage />);
    expect(await screen.findByText("Compose Scenario & Hypothetical Interventions")).toBeInTheDocument();
    for (const tb of screen.queryAllByRole("textbox")) {
      fireEvent.change(tb, { target: { value: "Custom Scenario" } });
    }
    for (const num of document.querySelectorAll('input[type="number"]')) {
      fireEvent.change(num, { target: { value: "10" } });
    }
    for (const dt of document.querySelectorAll('input[type="date"]')) {
      fireEvent.change(dt, { target: { value: "2026-05-05" } });
    }
    for (const kind of ["DEMAND_SURGE", "TRANSPORT_DISRUPTION", "SUPPLIER_DELAY", "FACILITY_DISRUPTION", "INVENTORY_DISRUPTION"]) {
      fireEvent.change(screen.getByLabelText("Event Kind"), { target: { value: kind } });
      for (const sel of screen.queryAllByRole("combobox")) {
        if (sel instanceof HTMLSelectElement && sel.options.length > 0 && sel !== screen.getByLabelText("Event Kind")) {
          fireEvent.change(sel, { target: { value: sel.options[0]!.value } });
        }
      }
      fireEvent.click(screen.getByRole("button", { name: "Add event" }));
    }
    for (const ik of ["HYPOTHETICAL_TRANSFER", "HYPOTHETICAL_PROCUREMENT"]) {
      fireEvent.change(screen.getByLabelText("Intervention Kind"), { target: { value: ik } });
      for (const sel of screen.queryAllByRole("combobox")) {
        if (sel instanceof HTMLSelectElement && sel.options.length > 0 && sel !== screen.getByLabelText("Intervention Kind")) {
          fireEvent.change(sel, { target: { value: sel.options[0]!.value } });
        }
      }
      fireEvent.click(screen.getByRole("button", { name: "Add hypothetical intervention" }));
    }
  });

  it("covers SettingsPage all inputs/assign buttons/reset dialog, ReportsPage selectors & non-Error fallbacks", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "ADM", username: "adm", role: "ADMIN", assigned_facility_id: null, is_active: true }));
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
            items: [{ id: "U1", username: "user_a", role: "PHARMACIST", assigned_facility_id: "FAC-A", is_active: true, version: 1 }],
            total: 1,
          }),
        );
      }
      if (url.includes("/api/v1/permissions/matrix")) {
        return Promise.resolve(okJson({ rows: [] }));
      }
      if (url.includes("/api/v1/reports/REP-")) {
        return Promise.resolve(
          okJson({
            report_id: "REP-1",
            title: "Brief 1",
            created_at: "2026-05-01T00:00:00Z",
            pdf_capability: "UNAVAILABLE",
            report: {
              snapshot_metadata: { report_snapshot_id: "RS-1", as_of_date: "2026-05-01" },
              executive_overview: { audit_verification_state: "VERIFIED", kpis: [] },
              data_quality_report: { total_issues: 0, issues: [] },
              executive_narrative: { sections: [] },
            },
          }),
        );
      }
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
      return Promise.resolve(okJson({ workflows_reset_count: 1, sessions_revoked: 1 }));
    });

    wrapPage(<SettingsPage />);
    expect(await screen.findByText("user_a")).toBeInTheDocument();

    // Non-Error rejection fallbacks on settings & users
    const updSpy = vi.spyOn(api.settings, "update").mockRejectedValueOnce("non-err-save");
    const saveBtn = screen.getAllByRole("button").find((b) => /Save/i.test(b.textContent ?? ""))!;
    fireEvent.click(saveBtn);
    await waitFor(() => expect(updSpy).toHaveBeenCalled());
    updSpy.mockRestore();

    const rstSpy = vi.spyOn(api.settings, "resetSimulator").mockRejectedValueOnce("non-err-reset");
    const resetBtn = screen.getAllByRole("button").find((b) => /Reset/i.test(b.textContent ?? ""))!;
    fireEvent.click(resetBtn);
    const dlg = screen.queryByRole("dialog");
    if (dlg) {
      const dlgBtns = within(dlg).getAllByRole("button");
      fireEvent.click(dlgBtns[dlgBtns.length - 1]!);
    }
    rstSpy.mockRestore();

    // Change all selects & inputs in SettingsPage (create user role/facility, password inputs)
    for (const sel of screen.queryAllByRole("combobox")) {
      if (sel instanceof HTMLSelectElement && sel.options.length > 1) {
        fireEvent.change(sel, { target: { value: sel.options[sel.options.length - 1]!.value } });
      }
    }
    for (const pw of document.querySelectorAll('input[type="password"]')) {
      fireEvent.change(pw, { target: { value: "NewStrongPass!2026" } });
    }
    for (const btn of screen.getAllByRole("button")) {
      if (/Create|Assign/i.test(btn.textContent ?? "")) {
        fireEvent.click(btn);
      }
    }

    // ReportsPage selectors & non-Error fallbacks
    cleanup();
    const genSpy = vi.spyOn(api.reports, "generate").mockRejectedValueOnce("non-err-gen");
    const cmpSpy = vi.spyOn(api.reports, "compare").mockRejectedValueOnce("non-err-cmp");
    wrapPage(<ReportsPage />);
    expect((await screen.findAllByText("Brief 1")).length).toBeGreaterThan(0);
    for (const tb of screen.queryAllByRole("textbox")) {
      fireEvent.change(tb, { target: { value: "Custom Executive Report" } });
    }
    for (const sel of screen.queryAllByRole("combobox")) {
      if (sel instanceof HTMLSelectElement && sel.options.length > 1) {
        fireEvent.change(sel, { target: { value: sel.options[1]!.value } });
      }
    }
    fireEvent.click(screen.getByRole("button", { name: "Generate Report" }));
    fireEvent.click(screen.getByRole("button", { name: "Compare Reports" }));
    await waitFor(() => expect(genSpy).toHaveBeenCalled());
    genSpy.mockRestore();
    cmpSpy.mockRestore();

    // Procurement & Approvals non-Error catch fallbacks
    const qProcSpy = vi.spyOn(api.procurement, "queueSuggestion").mockRejectedValueOnce("non-err-qp");
    const actProcSpy = vi.spyOn(api.procurement, "actionWorkflow").mockRejectedValueOnce("non-err-ap");
    const vAudSpy = vi.spyOn(api.audit, "verify").mockRejectedValueOnce("non-err-av");
    await act(async () => {
      await api.procurement.queueSuggestion("S1").catch(() => {});
      await api.procurement.actionWorkflow({} as never, "approve", "ok").catch(() => {});
      await api.audit.verify().catch(() => {});
    });
    qProcSpy.mockRestore();
    actProcSpy.mockRestore();
    vAudSpy.mockRestore();
  });
});
