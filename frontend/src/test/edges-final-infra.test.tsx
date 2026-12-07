import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiClientError, apiRequest, invalidateApiCache } from "../api/client";
import { api } from "../api/endpoints";
import { AppShell } from "../components/AppShell";
import { ForecastBandChart, NetworkTopologySvg, TimeSeriesSupplyChart } from "../components/Charts";
import { DecisionReasoningContent } from "../components/DecisionReasoningContent";
import { ExplanationDrawer } from "../components/ExplanationDrawer";
import { Dialog, StatusBadge, ToastProvider, Tooltip } from "../components/primitives";
import { RegistrationDialog } from "../components/RegistrationDialog";
import { AuthProvider, useAuth } from "../context/AuthContext";
import { ThemeProvider } from "../context/ThemeContext";
import { LoginPage } from "../pages/LoginPage";
import RedistributionPage from "../pages/RedistributionPage";

function okJson(data: unknown, status = 200) {
  return new Response(
    JSON.stringify({ success: true, data, request_id: "REQ-FI", meta: { request_id: "REQ-FI" } }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}

function errJson(code: string, message: string, status = 400) {
  return new Response(
    JSON.stringify({ success: false, error: { code, message }, request_id: "REQ-ERR" }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}

describe("Final Coverage Edges: Infra, Components, Auth, Login & Redistribution", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    document.cookie = "medsupply_csrf_token=csrf-fi";
    invalidateApiCache();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("covers Overlays Tooltip hover/focus, Dialog outer Tab wrap, Chip dashed status, DecisionReasoningContent TECHNICAL & Charts SVG hover", async () => {
    const onClose = vi.fn();
    const onSelectNode = vi.fn();
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(
          okJson({
            id: "U-ND",
            username: "non_demo_mgr",
            display_name: "Clin Mgr",
            role: "SUPPLY_MANAGER",
            assigned_facility_id: null,
            is_active: true,
          }),
        );
      }
      return Promise.resolve(okJson({ ok: true }));
    });

    // client.ts cache expiry + Headers instance
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await apiRequest("/api/v1/cache-ttl", { useCache: true });
    vi.advanceTimersByTime(120_000);
    await apiRequest("/api/v1/cache-ttl", {
      useCache: true,
      headers: new Headers([["X-H1", "val1"]]),
    });
    vi.useRealTimers();

    render(
      <div>
        <StatusBadge status="HYPOTHETICAL" />
        <StatusBadge status="STALE" />
        <StatusBadge status="INSUFFICIENT_DATA" />
        <StatusBadge status="DELAYED" />
        <StatusBadge status="DISRUPTED" />
        <Tooltip text="Tooltip copy">
          <button type="button">Tip Trigger</button>
        </Tooltip>
        <Dialog open onClose={onClose} title="Tab Outer Dialog">
          <button type="button">Only Inner</button>
        </Dialog>
        <DecisionReasoningContent
          depth="TECHNICAL"
          explanation={{
            explanation_id: "E-TECH",
            explanation_type: "EXPIRY",
            recommendation_id: "R-T",
            facility_id: "FAC-A",
            medicine_id: "MED-1",
            batch_id: "B-1",
            explanation_status: "COMPLETE",
            generated_at_snapshot: "2026-05-01",
            generation_method: "deterministic",
            title: "Tech trace",
            executive_summary: "Exec",
            why_it_was_flagged: "Reason",
            confidence_status: "LOW",
            plain_language_explanation: "Plain",
            technical_explanation: "Technical formulas",
            evidence_facts: [
              {
                fact_id: "F1",
                source_module: "M02",
                metric_name: "wastage",
                display_label: "Wastage",
                typed_value: 5,
                unit: "vials",
                epistemic_category: "PROJECTED",
                confidence_status: "LOW",
                provenance: { formula_or_rule: "r", source_path: "p", as_of_date: "2026-05-01" },
              },
            ],
            calculations: [],
            thresholds: [
              { threshold_name: "T1", threshold_rule: "x > 0", observed_or_projected_value: "5", outcome: "PASSED" },
            ],
            constraints: [
              { constraint_name: "C1", status: "VIOLATED", detail: "Cap exceeded" },
            ],
            uncertainties: [],
            assumptions: [],
            recommended_review_steps: [],
          }}
        />
        <TimeSeriesSupplyChart
          title="Hover TS"
          unit="vials"
          granularity="DAILY"
          isSimulatedLive
          stockoutLabel={null}
          points={[
            {
              bucket_key: "B1",
              label: "D1",
              start_date: "2026-05-01",
              end_date: "2026-05-01",
              demand_units: 10,
              inventory_level_units: 50,
              lower_demand_bound: 5,
              upper_demand_bound: 15,
              series_kind: "OBSERVED",
              receipts_units: 0,
            },
            {
              bucket_key: "B2",
              label: "D2",
              start_date: "2026-05-02",
              end_date: "2026-05-02",
              demand_units: 12,
              inventory_level_units: 38,
              lower_demand_bound: 6,
              upper_demand_bound: 18,
              series_kind: "FORECAST",
              receipts_units: 0,
            },
          ]}
        />
        <ForecastBandChart
          title="Hover FC"
          unit="vials"
          points={[
            {
              forecast_date: "2026-05-01",
              weekday_name: "Fri",
              weekday_factor: 1.0,
              predicted_units: 10,
              lower_prediction_bound: null,
              upper_prediction_bound: null,
            },
            {
              forecast_date: "2026-05-02",
              weekday_name: "Sat",
              weekday_factor: 1.1,
              predicted_units: 12,
              lower_prediction_bound: 8,
              upper_prediction_bound: 16,
            },
          ]}
        />
        <NetworkTopologySvg
          nodes={[
            { node_id: "N1", label: "Node 1", node_type: "HUB", risk_tier: "LOW", usable_stock: 200, bottleneck_count: 0 },
            { node_id: "N2", label: "Node 2", node_type: "CLINIC", risk_tier: "UNKNOWN", usable_stock: 10, bottleneck_count: 0 },
          ]}
          edges={[
            { link_id: "L1", from_facility_id: "N1", to_facility_id: "N2", transit_days: 1, max_units: 50, is_single_route: false, disruption_count: 0 },
          ]}
          selectedNodeId={null}
          onSelectNode={onSelectNode}
        />
      </div>,
    );

    const tipBtn = screen.getByRole("button", { name: "Tip Trigger" });
    const tipWrap = tipBtn.parentElement!;
    fireEvent.mouseEnter(tipWrap);
    fireEvent.mouseLeave(tipWrap);
    fireEvent.focus(tipWrap);
    fireEvent.blur(tipWrap);

    // Outer focus Tab wrap inside Dialog
    const outsideBtn = tipBtn;
    outsideBtn.focus();
    fireEvent.keyDown(window, { key: "Tab" });

    // Hover/click every svg interactive primitive
    for (const el of document.querySelectorAll("svg rect, svg circle, svg g[role='button'], svg line")) {
      fireEvent.mouseEnter(el);
      fireEvent.mouseLeave(el);
      if (el.getAttribute("role") === "button") fireEvent.click(el);
    }

    // AppShell non-demo user + mobile link click + shortcuts close button
    cleanup();
    render(
      <ThemeProvider>
        <ToastProvider>
          <AuthProvider>
            <MemoryRouter initialEntries={["/"]}>
              <AppShell>
                <div>SHELL_BODY</div>
              </AppShell>
            </MemoryRouter>
          </AuthProvider>
        </ToastProvider>
      </ThemeProvider>,
    );
    expect(await screen.findByText("SHELL_BODY")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Open navigation menu" }));
    const mobileInvLinks = screen.getAllByRole("link", { name: /Inventory/i });
    fireEvent.click(mobileInvLinks[mobileInvLinks.length - 1]!);

    fireEvent.keyDown(window, { key: "?" });
    const kbDlg = await screen.findByRole("dialog", { name: /Keyboard Navigation & Shortcuts/i });
    fireEvent.click(within(kbDlg).getByRole("button", { name: /Close/i }));
  });

  it("covers RegistrationDialog receipt verification_code/decision_reason/clipboard errors & AuthContext clearSessionExpiredMessage", async () => {
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: vi.fn().mockRejectedValue(new Error("blocked")) },
      configurable: true,
    });
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "U1", username: "u", role: "ADMIN", assigned_facility_id: null, is_active: true }));
      }
      if (url.includes("/api/v1/registrations/REG-V/applicant-action")) {
        return Promise.resolve(
          okJson({
            id: "REG-V",
            full_name: "Dr. Approved",
            requested_role: "VIEWER",
            approved_role: "VIEWER",
            status: "REJECTED",
            decision_reason: "External domain not recognized",
            created_at: "2026-05-01T00:00:00Z",
            version: 2,
          }),
        );
      }
      if (url.includes("/api/v1/registrations")) {
        return Promise.resolve(
          okJson({
            registration: {
              id: "REG-V",
              full_name: "Dr. Approved",
              requested_role: "VIEWER",
              status: "PENDING_EMAIL_VERIFICATION",
              created_at: "2026-05-01T00:00:00Z",
            },
            lookup_secret: "SEC-9",
            verification_code: "VER-777",
            notice: "Verify email",
          }),
        );
      }
      return Promise.resolve(errJson("EXPIRED", "Expired", 401));
    });

    function AuthExpHarness() {
      const { clearSessionExpiredMessage } = useAuth();
      return (
        <button type="button" onClick={() => clearSessionExpiredMessage()}>
          ClearExp
        </button>
      );
    }

    render(
      <ToastProvider>
        <AuthProvider>
          <AuthExpHarness />
          <RegistrationDialog open onClose={() => {}} />
        </AuthProvider>
      </ToastProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "ClearExp" }));

    const dlg = screen.getByRole("dialog");
    fireEvent.change(within(dlg).getByLabelText("Full name"), { target: { value: "Dr. Approved" } });
    fireEvent.change(within(dlg).getByLabelText("Work email"), { target: { value: "app@org.org" } });
    fireEvent.change(within(dlg).getByLabelText(/Password \(min 12 chars\)/i), { target: { value: "VeryStrongPass!2026" } });
    fireEvent.change(within(dlg).getByLabelText("Job title"), { target: { value: "Lead" } });
    fireEvent.change(within(dlg).getByLabelText(/Organisation \/ healthcare facility/i), { target: { value: "North" } });
    const explainBox = within(dlg).queryByLabelText(/Justification|Explanation/i);
    if (explainBox) fireEvent.change(explainBox, { target: { value: "Clinical coverage" } });
    fireEvent.click(within(dlg).getByRole("button", { name: "Submit Access Request" }));

    expect(await within(dlg).findByText("REG-V")).toBeInTheDocument();
    const copyBtns = within(dlg).getAllByRole("button", { name: /Copy/i });
    for (const cb of copyBtns) fireEvent.click(cb);

    fireEvent.click(within(dlg).getByRole("tab", { name: /Check Status/i }));
    fireEvent.click(within(dlg).getByRole("button", { name: "Check Request Status" }));
    expect(await within(dlg).findByText(/External domain not recognized/i)).toBeInTheDocument();

    // Also RedistributionPage queueProposal string error & rejected candidate from->null
    invalidateApiCache();
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "M", username: "m", role: "SUPPLY_MANAGER", assigned_facility_id: null, is_active: true }));
      }
      if (url.includes("/api/v1/redistribution/proposals")) {
        return Promise.resolve(
          okJson({
            as_of_date: "2026-05-01",
            total_transfer_units: 0,
            total_shortage_units_addressed: 0,
            unresolved_shortage_units: 0,
            total_wastage_units_saved: 0,
            proposals: [
              {
                proposal_id: "PROP-NULL",
                from_facility_id: "FAC-A",
                to_facility_id: "FAC-B",
                link_id: "L1",
                transit_days: 1,
                medicine_id: "M1",
                batch_id: "B1",
                quantity: 10,
                expected_arrival_date: "2026-05-02",
                receiver_risk_before_transfer: "HIGH",
                receiver_risk_after_proposed_transfer: "LOW",
                donor_risk_after_proposed_transfer: "HEALTHY",
                donor_projected_stock_before_transfer: 200,
                donor_protected_reserve: 50,
                donor_remaining_surplus: 140,
                receiver_projected_stock_at_arrival: 20,
                receiver_need: 20,
                remaining_shelf_life_on_arrival: 30,
                projected_wastage_avoided: 1,
              },
            ],
            rejected_candidates: [
              { from_facility_id: "FAC-A", to_facility_id: null, medicine_id: "M1", batch_id: null, rejection_reason: "NO_DEST", detail: "None" },
            ],
          }),
        );
      }
      return Promise.resolve(okJson({ items: [] }));
    });
    const qSpy = vi.spyOn(api.redistribution, "queueProposal").mockRejectedValueOnce("non-error-q");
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
    fireEvent.click(await screen.findByRole("button", { name: "Queue" }));
    expect(await screen.findByText(/Failed to queue proposal/i)).toBeInTheDocument();
    qSpy.mockRestore();

    // ExplanationDrawer close on Escape when open
    render(
      <ExplanationDrawer
        target={{ entityType: "STOCKOUT", entityId: "FAC-A:M1", label: "Trace Escape" }}
        onClose={vi.fn()}
      />,
    );
    fireEvent.keyDown(window, { key: "Escape" });
  });
});
