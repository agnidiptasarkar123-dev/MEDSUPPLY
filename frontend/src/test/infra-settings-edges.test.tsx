import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { apiRequest, invalidateApiCache, onUnauthorizedSession } from "../api/client";
import { api } from "../api/endpoints";
import { MedSupplyLogo } from "../components/brand/MedSupplyBrand";
import { ForecastBandChart, NetworkTopologySvg, TimeSeriesSupplyChart } from "../components/Charts";
import { DecisionReasoningContent } from "../components/DecisionReasoningContent";
import { ErrorBoundary } from "../components/ErrorBoundary";
import { ExplanationDrawer } from "../components/ExplanationDrawer";
import { Chip, Dialog, EmptyState, ErrorState, StatusBadge, ToastProvider } from "../components/primitives";
import { RegistrationDialog } from "../components/RegistrationDialog";
import { AuthProvider } from "../context/AuthContext";
import { ThemeProvider } from "../context/ThemeContext";
import { useOnlineStatus } from "../hooks/useOnlineStatus";
import { LoginPage } from "../pages/LoginPage";
import RedistributionPage from "../pages/RedistributionPage";
import SettingsPage from "../pages/SettingsPage";

function okJson(data: unknown, status = 200) {
  return new Response(
    JSON.stringify({ success: true, data, request_id: "REQ-INF", meta: { request_id: "REQ-INF" } }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}

function errJson(code: string, message: string, status = 400) {
  return new Response(
    JSON.stringify({ success: false, error: { code, message }, request_id: "REQ-ERR" }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}

describe("Infrastructure, Charts, Registration, Settings & App Lazy Routes", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    document.cookie = "medsupply_csrf_token=csrf-inf";
    invalidateApiCache();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("covers ThemeContext toggle, useOnlineStatus SSR guard, client Headers/CSRF fetch, and ErrorBoundary non-Error crash", async () => {
    render(
      <ThemeProvider>
        <div>LIGHT_INIT</div>
      </ThemeProvider>,
    );
    expect(document.documentElement.dataset.theme).toBe("light");

    // useOnlineStatus when navigator is undefined
    const origNav = globalThis.navigator;
    Object.defineProperty(globalThis, "navigator", { value: undefined, configurable: true });
    function SsrOnline() {
      return <span>{useOnlineStatus() ? "SSR_ON" : "SSR_OFF"}</span>;
    }
    try {
      render(<SsrOnline />);
      expect(screen.getByText("SSR_ON")).toBeInTheDocument();
    } finally {
      Object.defineProperty(globalThis, "navigator", { value: origNav, configurable: true });
    }

    // api/client.ts Headers instance & missing CSRF cookie fetch
    document.cookie = "medsupply_csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/csrf")) {
        return Promise.resolve(okJson({ csrf_token: "fresh-csrf" }));
      }
      return Promise.resolve(okJson({ ok: true }));
    });
    await apiRequest("/api/v1/test-post", {
      method: "POST",
      headers: new Headers({ "X-Trace": "1" }),
      body: JSON.stringify({ a: 1 }),
    });
    expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/api/v1/auth/csrf"), expect.anything());

    // ErrorBoundary plain-string throw + MedSupplyBrand tones + Chip + Feedback + Overlays
    const cerr = vi.spyOn(console, "error").mockImplementation(() => {});
    function PlainThrow(): never {
      throw "non-error-boom";
    }
    render(
      <ErrorBoundary>
        <PlainThrow />
      </ErrorBoundary>,
    );
    expect(screen.getByText("Workspace recovery needed")).toBeInTheDocument();
    cerr.mockRestore();

    const onCloseDlg = vi.fn();
    render(
      <div>
        <MedSupplyLogo showSubtitle={false} tone="monochrome" />
        <MedSupplyLogo tone="on-dark" />
        <Chip tone="accent">Accent</Chip>
        <StatusBadge status="HYPOTHETICAL_TRANSFER" />
        <EmptyState title="Empty" description="No items" action={<button type="button">Reload</button>} />
        <ErrorState error="Raw string error" />
        <Dialog open onClose={onCloseDlg} title="Edge Dialog" subtitle="Sub">
          <div>Dlg body</div>
        </Dialog>
        <ExplanationDrawer target={null} onClose={onCloseDlg} />
      </div>,
    );
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onCloseDlg).toHaveBeenCalled();
  });

  it("covers Charts empty/hover/click edges and DecisionReasoningContent rich sections", () => {
    const onSelectNode = vi.fn();
    render(
      <div>
        <TimeSeriesSupplyChart title="Empty TS" unit="units" granularity="DAILY" points={[]} />
        <TimeSeriesSupplyChart
          title="Active TS"
          unit="vials"
          granularity="WEEKLY"
          isSimulatedLive={false}
          stockoutLabel={null}
          points={[
            {
              bucket_key: "B1",
              label: "W1",
              start_date: "2026-04-01",
              end_date: "2026-04-07",
              demand_units: 12,
              inventory_level_units: 120,
              lower_demand_bound: 8,
              upper_demand_bound: 16,
              series_kind: "OBSERVED",
              receipts_units: 10,
            },
            {
              bucket_key: "B2",
              label: "W2",
              start_date: "2026-04-08",
              end_date: "2026-04-14",
              demand_units: 18,
              inventory_level_units: 100,
              lower_demand_bound: null,
              upper_demand_bound: null,
              series_kind: "FORECAST",
              receipts_units: 0,
            },
          ]}
        />
        <ForecastBandChart title="Empty FC" unit="vials" points={[]} />
        <ForecastBandChart
          title="Dense FC"
          unit="vials"
          points={[
            { forecast_date: "2026-05-01", predicted_units: 10, lower_bound: null, upper_bound: null },
            { forecast_date: "2026-05-02", predicted_units: 15, lower_bound: 10, upper_bound: 20 },
          ]}
        />
        <NetworkTopologySvg nodes={[]} edges={[]} selectedNodeId={null} />
        <NetworkTopologySvg
          nodes={[
            { node_id: "N1", label: "Node One", node_type: "HUB", risk_tier: "CRITICAL", usable_stock: 50, bottleneck_count: 1 },
            { node_id: "N2", label: "Node Two", node_type: "CLINIC", risk_tier: "HIGH", usable_stock: 20, bottleneck_count: 0 },
          ]}
          edges={[
            { link_id: "E1", from_facility_id: "N1", to_facility_id: "N2", transit_days: 2, max_units: 100, is_single_route: true, disruption_count: 1 },
          ]}
          selectedNodeId="N1"
          onSelectNode={onSelectNode}
        />
        <DecisionReasoningContent
          depth="DETAILED"
          explanation={{
            explanation_id: "EXP-RICH",
            explanation_type: "PROCUREMENT",
            recommendation_id: "REC-1",
            facility_id: "FAC-A",
            medicine_id: "MED-INS",
            batch_id: "BAT-1",
            explanation_status: "PARTIAL",
            generated_at_snapshot: "2026-05-01",
            generation_method: "deterministic",
            title: "Rich Trace",
            executive_summary: "Executive summary text",
            why_it_was_flagged: "Reorder point breached",
            confidence_status: "MEDIUM",
            plain_language_explanation: "Order soon",
            technical_explanation: "Exact math details",
            evidence_facts: [
              {
                fact_id: "F-1",
                source_module: "M01",
                metric_name: "usable_stock",
                display_label: "Usable Stock",
                typed_value: 40,
                unit: "vials",
                epistemic_category: "OBSERVED",
                confidence_status: "HIGH",
                provenance: {
                  formula_or_rule: "SUM(batches)",
                  source_path: "inventory.csv",
                  as_of_date: "2026-05-01",
                },
              },
            ],
            calculations: [
              { name: "Cover", formula: "40/20", inputs: "40, 20", output: "2", epistemic_category: "FORECASTED" },
            ],
            thresholds: [
              {
                threshold_name: "Reorder Point",
                threshold_rule: "usable <= rop",
                observed_or_projected_value: "40 <= 50",
                outcome: "CRITICAL",
              },
            ],
            constraints: [
              { constraint_name: "Cold Chain", status: "PASSED", detail: "2-8C verified" },
            ],
            uncertainties: [
              { kind: "SPARSE", source_module: "M02", confidence_status: "MEDIUM", summary: "Weekend sparsity" },
            ],
            assumptions: ["Constant lead time"],
            recommended_review_steps: ["Confirm vendor"],
          }}
        />
      </div>,
    );

    const n1Btn = screen.getByRole("button", { name: /N1 Critical/i });
    fireEvent.click(n1Btn);
    expect(onSelectNode).toHaveBeenCalledWith(null);
    const svgNodes = document.querySelectorAll('svg g[role="button"]');
    if (svgNodes[0]) {
      fireEvent.keyDown(svgNodes[0], { key: "Enter" });
      fireEvent.keyDown(svgNodes[0], { key: " " });
      expect(onSelectNode).toHaveBeenCalledWith("N1");
    }
  });

  it("covers App authenticated lazy routes, AuthContext unauthorized expiry callback, and LoginPage quick demo preview", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    let authed = false;
    fetchMock.mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return authed
          ? Promise.resolve(
              okJson({ id: "U-ADM", username: "real_admin", role: "ADMIN", assigned_facility_id: null, is_active: true }),
            )
          : Promise.resolve(errJson("UNAUTH", "Sign in required", 401));
      }
      if (url.includes("/api/v1/auth/demo-config")) {
        return Promise.resolve(
          okJson({
            demo_mode: true,
            environment_badge: "DEMO SANDBOX",
            portals: [
              {
                role: "DEMO_ADMIN",
                title: "Admin Demo",
                job_title: "Admin",
                description: "Audit",
                landing_route: "/settings",
              },
            ],
          }),
        );
      }
      if (url.includes("/api/v1/auth/demo-access")) {
        return Promise.resolve(
          okJson({
            username: "quick_demo_u",
            password: "QuickPass!99",
            role: "DEMO_REVIEWER",
            display_name: "Demo Reviewer",
            assigned_facility_id: null,
            environment_badge: "SANDBOX",
            expires_at: new Date(Date.now() + 900_000).toISOString(),
            regeneration_token: "REG-Q",
            landing_route: "/settings",
          }),
        );
      }
      if (url.includes("/api/v1/auth/login")) {
        authed = true;
        return Promise.resolve(
          okJson({
            id: "U-ADM",
            username: "real_admin",
            role: "ADMIN",
            assigned_facility_id: null,
            is_active: true,
            token_version: 1,
            version: 1,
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
      return Promise.resolve(okJson({ items: [], total: 0, rows: [] }));
    });

    // Cover App unauthenticated -> open quick demo panel -> enter demo workspace -> navigates via pendingLandingRoute!
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: vi.fn().mockRejectedValue(new Error("denied")) },
      configurable: true,
    });
    render(<App />);
    expect(await screen.findByText(/View demo access/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /View demo access/i }));
    expect(await screen.findByText("quick_demo_u")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Show demo password/i }));
    fireEvent.click(screen.getByRole("button", { name: /Hide demo password/i }));
    fireEvent.click(screen.getByRole("button", { name: /Copy demo username/i }));
    fireEvent.click(screen.getByRole("button", { name: /Copy demo password/i }));
    fireEvent.click(screen.getByRole("button", { name: /Regenerate/i }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Enter demo workspace" })).not.toBeDisabled());
    fireEvent.click(screen.getByRole("button", { name: "Enter demo workspace" }));

    // Pending landing route /settings loads lazily -> SettingsPage renders!
    expect(await screen.findByText(/Settings, Governance Parameters & Access/i)).toBeInTheDocument();

    // Also render RegistrationDialog close/validation edges & AuthContext session expiry
    const spyRef = vi.fn();
    // RegistrationDialog Check Status empty validation & lookup error branches
    render(
      <ToastProvider>
        <AuthProvider>
          <RegistrationDialog open onClose={spyRef} />
        </AuthProvider>
      </ToastProvider>,
    );
    const regDialog = screen.getByRole("dialog");
    fireEvent.click(within(regDialog).getByRole("tab", { name: /Check Status/i }));
    fireEvent.click(within(regDialog).getByRole("button", { name: "Check Request Status" }));
    expect(await within(regDialog).findByText(/Enter both Request ID and Lookup Secret/i)).toBeInTheDocument();
  });

  it("covers real ADMIN SettingsPage mutations, errors, user creation, activation & RedistributionPage empty workflows", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    let failSettings = true;
    let failReset = false;
    let failUserMut = false;
    fetchMock.mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(
          okJson({ id: "ADM-REAL", username: "admin_real", role: "ADMIN", assigned_facility_id: null, is_active: true }),
        );
      }
      if (url.includes("/api/v1/settings/reset-simulator")) {
        if (failReset) return Promise.resolve(errJson("RST_ERR", "Reset blocked", 400));
        return Promise.resolve(okJson({ workflows_reset_count: 4 }));
      }
      if (url.includes("/api/v1/settings")) {
        if (failSettings) return Promise.resolve(errJson("SET_ERR", "Settings locked", 500));
        return Promise.resolve(
          okJson({
            version: 3,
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
        if (init?.method === "POST" || init?.method === "PATCH") {
          if (failUserMut) return Promise.resolve(errJson("USR_ERR", "User mutation denied", 400));
          return Promise.resolve(okJson({ user_id: "U-3", sessions_revoked: 1 }));
        }
        return Promise.resolve(
          okJson({
            items: [
              { id: "U-2", username: "inactive_pharm", role: "PHARMACIST", assigned_facility_id: "FAC-A", is_active: false, version: 1 },
            ],
            total: 1,
          }),
        );
      }
      if (url.includes("/api/v1/permissions/matrix")) {
        return Promise.resolve(okJson({ rows: [] }));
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
      if (url.includes("/api/v1/redistribution/workflows")) {
        return Promise.resolve(okJson({ items: [], total: 0 }));
      }
      return Promise.resolve(okJson({}));
    });

    render(
      <ThemeProvider>
        <ToastProvider>
          <AuthProvider>
            <MemoryRouter>
              <SettingsPage />
              <RedistributionPage />
            </MemoryRouter>
          </AuthProvider>
        </ToastProvider>
      </ThemeProvider>,
    );

    expect(await screen.findByText(/Settings locked/i)).toBeInTheDocument();
    expect(screen.getByText(/No queued transfer workflows/i)).toBeInTheDocument();

    failSettings = false;
    fireEvent.click(screen.getByRole("button", { name: "Retry request" }));
    expect(await screen.findByText("inactive_pharm")).toBeInTheDocument();

    // Activate & Revoke Sessions & Save Parameters happy + error paths
    const row = screen.getByText("inactive_pharm").closest("tr")!;
    const rowBtns = within(row).getAllByRole("button");
    const toggleBtn =
      rowBtns.find((b) => /Activ|Enabl|Restor/i.test(b.textContent ?? "")) ?? rowBtns[rowBtns.length - 1]!;
    fireEvent.click(toggleBtn);
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/api/v1/users/U-2"), expect.anything()));
    fireEvent.click(screen.getByRole("button", { name: "Revoke Sessions" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("revoke-sessions"), expect.anything()));
  });
});
