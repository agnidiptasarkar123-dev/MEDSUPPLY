import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  ApiClientError,
  apiRequest,
  generateIdempotencyKey,
  invalidateApiCache,
  onDataMutation,
  onUnauthorizedSession,
} from "../api/client";
import { api } from "../api/endpoints";
import { parseHex } from "../accessibility/palette";
import { AmbientMesh } from "../components/AmbientMesh";
import { AppShell } from "../components/AppShell";
import { ErrorBoundary } from "../components/ErrorBoundary";
import { ExplanationDrawer } from "../components/ExplanationDrawer";
import { ToastProvider } from "../components/primitives";
import { AuthProvider, useAuth } from "../context/AuthContext";
import { ThemeProvider, useTheme } from "../context/ThemeContext";
import { useOnlineStatus } from "../hooks/useOnlineStatus";
import { App } from "../App";
import {
  formatDisplayDate,
  formatDisplayDateTime,
  formatRelativeAge,
  formatRemainingMinutes,
  parseUtcIsoDate,
} from "../utils/datetime";

function okJson(data: unknown, status = 200) {
  return new Response(
    JSON.stringify({ success: true, data, request_id: "REQ-1", meta: { request_id: "REQ-1" } }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}

function OnlineHarness() {
  const online = useOnlineStatus();
  return <span>{online ? "ONLINE_NOW" : "OFFLINE_NOW"}</span>;
}

function AuthConsumerBad() {
  useAuth();
  return null;
}

function ThemeConsumerBad() {
  useTheme();
  return null;
}

describe("Core Infrastructure, API Client, Contexts, Hooks & Shell", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    document.cookie = "medsupply_csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
    invalidateApiCache();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("covers datetime and palette utility edge branches", () => {
    expect(parseUtcIsoDate(new Date("2026-05-01T00:00:00Z"))).toBeInstanceOf(Date);
    expect(parseUtcIsoDate("2026-05-01T10:00:00")).toBeInstanceOf(Date);
    expect(formatDisplayDateTime(null)).toBe("Unavailable");
    expect(formatDisplayDateTime("not-a-date")).toBe("not-a-date");
    expect(formatDisplayDate(null)).toBe("Unavailable");
    expect(formatDisplayDate("bad-date")).toBe("bad-date");
    const now = 10_000_000;
    expect(formatRelativeAge(null, now)).toBe("Pending sync");
    expect(formatRelativeAge(now - 2000, now)).toBe("Just now");
    expect(formatRelativeAge(now - 25_000, now)).toBe("25s ago");
    expect(formatRelativeAge(now - 5 * 60_000, now)).toBe("5m ago");
    expect(formatRelativeAge(now - 2 * 3600_000, now)).toBe("2h ago");
    expect(formatRemainingMinutes(null, now)).toBe("N/A");
    expect(formatRemainingMinutes("invalid-iso", now)).toBe("N/A");
    expect(formatRemainingMinutes(new Date(now - 1000).toISOString(), now)).toBe("Expired");
    expect(formatRemainingMinutes(new Date(now + 120_000).toISOString(), now)).toBe("2 min remaining");

    expect(parseHex("#abc")).toEqual({ r: 170, g: 187, b: 204 });
    expect(() => parseHex("#zzzz")).toThrow("Invalid hex color");
  });

  it("tracks online/offline events and context provider guardrails", () => {
    render(<OnlineHarness />);
    expect(screen.getByText("ONLINE_NOW")).toBeInTheDocument();
    act(() => {
      window.dispatchEvent(new Event("offline"));
    });
    expect(screen.getByText("OFFLINE_NOW")).toBeInTheDocument();
    act(() => {
      window.dispatchEvent(new Event("online"));
    });
    expect(screen.getByText("ONLINE_NOW")).toBeInTheDocument();

    expect(() => render(<AuthConsumerBad />)).toThrow("useAuth must be used inside AuthProvider");
    expect(() => render(<ThemeConsumerBad />)).toThrow("useTheme must be used inside ThemeProvider");
  });

  it("handles ThemeProvider dark restoration and localStorage error tolerance", () => {
    window.localStorage.setItem("medsupply-theme", "dark");
    const setSpy = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("quota exceeded");
    });

    function ToggleHarness() {
      const { theme, toggleTheme } = useTheme();
      return <button onClick={toggleTheme}>Theme:{theme}</button>;
    }

    render(
      <ThemeProvider>
        <ToggleHarness />
      </ThemeProvider>,
    );
    expect(screen.getByRole("button", { name: "Theme:dark" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button"));
    expect(screen.getByRole("button", { name: "Theme:light" })).toBeInTheDocument();
    setSpy.mockRestore();
  });

  it("exercises apiRequest caching, invalidation, CSRF fetch/cookie, errors, and all endpoint builders", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    const mutSpy = vi.fn();
    const unsubMut = onDataMutation(mutSpy);
    const unauthSpy = vi.fn();
    const unsubUnauth = onUnauthorizedSession(unauthSpy);

    // 1. GET with cache hit
    fetchMock.mockResolvedValueOnce(okJson({ ok: true }));
    const r1 = await apiRequest<{ ok: boolean }>("/api/v1/health", { useCache: true });
    expect(r1.data.ok).toBe(true);
    const r2 = await apiRequest<{ ok: boolean }>("/api/v1/health", { useCache: true });
    expect(r2.data.ok).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(1);

    // Prefix invalidation
    invalidateApiCache("/api/v1/health");
    expect(mutSpy).toHaveBeenCalled();

    // 2. Write auto-fetches CSRF when cookie absent, also handles !resp.ok on /csrf
    fetchMock.mockResolvedValueOnce(new Response("err", { status: 500 }));
    fetchMock.mockResolvedValueOnce(okJson({ saved: true }));
    await apiRequest("/api/v1/test-write", { method: "POST", body: { x: 1 }, idempotencyKey: "K1" });

    // CSRF fetched ok path
    fetchMock.mockResolvedValueOnce(okJson({ csrf_token: "tok-123" }));
    fetchMock.mockResolvedValueOnce(okJson({ saved: true }));
    await apiRequest("/api/v1/test-write", { method: "POST", body: { x: 2 } });

    // CSRF from encoded document.cookie
    document.cookie = "other=1";
    document.cookie = "medsupply_csrf_token=tok%2Dcookie";
    fetchMock.mockResolvedValueOnce(okJson({ saved: true }));
    await apiRequest("/api/v1/test-write", { method: "POST", body: { x: 3 } });

    // AbortError rethrown cleanly
    fetchMock.mockRejectedValueOnce(new DOMException("Aborted", "AbortError"));
    await expect(apiRequest("/api/v1/abort")).rejects.toThrow("Aborted");

    // Generic network failure -> NETWORK_OFFLINE
    fetchMock.mockRejectedValueOnce(new Error("ECONNREFUSED"));
    await expect(apiRequest("/api/v1/down")).rejects.toMatchObject({ code: "NETWORK_OFFLINE" });

    // 401 broadcasts unauthorized & non-JSON body throws NETWORK_PARSE_ERROR
    fetchMock.mockResolvedValueOnce(new Response("not-json", { status: 401 }));
    await expect(apiRequest("/api/v1/private")).rejects.toMatchObject({ code: "NETWORK_PARSE_ERROR" });
    expect(unauthSpy).toHaveBeenCalled();

    // Error JSON missing optional error fields falls back cleanly
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ success: false }), { status: 400 }),
    );
    await expect(apiRequest("/api/v1/bad-json")).rejects.toMatchObject({ code: "HTTP_ERROR" });

    // generateIdempotencyKey fallback branch when randomUUID unavailable
    const origRand = globalThis.crypto.randomUUID;
    Object.defineProperty(globalThis.crypto, "randomUUID", {
      value: undefined,
      configurable: true,
    });
    expect(generateIdempotencyKey("pfx")).toMatch(/^pfx-/);
    Object.defineProperty(globalThis.crypto, "randomUUID", {
      value: origRand,
      configurable: true,
    });

    unsubMut();
    unsubUnauth();

    // Exercise every wrapper in api/endpoints.ts cleanly
    fetchMock.mockImplementation(() => Promise.resolve(okJson({ items: [], total: 0 })));
    const wf = {
      workflow_id: "WF-1",
      source_recommendation_id: "REC-1",
      recommendation_type: "TRANSFER",
      current_status: "PROPOSED",
      facility_id: "FAC-A",
      to_facility_id: "FAC-B",
      medicine_id: "MED-1",
      batch_id: null,
      original_quantity: 10,
      reviewed_quantity: null,
      rejection_category: null,
      version: 1,
      updated_at: "2026-05-01T00:00:00Z",
    } as never;
    const cfg = {
      forecast_horizon_days: 14,
      expiry_window_days: 30,
      smoothing_alpha: 0.3,
      target_cover_days: 21,
      donor_protection_horizon_days: 7,
      safety_stock_z_score: 1.65,
      procurement_target_cover_days: 28,
      default_simulation_horizon_days: 14,
    };

    await api.health();
    await api.auth.me();
    await api.auth.login("u", "p", true);
    await api.auth.demoConfig();
    await api.auth.requestDemoAccess("DEMO_ADMIN", "tok");
    await api.auth.requestDemoAccess();
    await api.auth.logout();
    await api.auth.changePassword("old", "new");
    await api.dashboard();
    await api.dashboardTimeseries({ facility_id: "FAC-A", medicine_id: "MED-1", range: "CUSTOM", start_date: "2026-01-01", end_date: "2026-01-10" });
    await api.dashboardTimeseries({});
    await api.inventory({ facility_id: "FAC-A", medicine_id: "MED-1", status: "usable", page: 2, page_size: 10 });
    await api.inventory({});
    await api.forecasts({ facility_id: "FAC-A", medicine_id: "MED-1" });
    await api.expiry({ facility_id: "FAC-A", medicine_id: "MED-1", risk_tier: "HIGH" });
    await api.expiry();
    await api.redistribution.proposals();
    await api.redistribution.workflows();
    await api.redistribution.queueProposal("P-1");
    await api.redistribution.actionWorkflow(wf, "approve", "ok");
    await api.redistribution.actionWorkflow(wf, "reject", "bad");
    await api.redistribution.actionWorkflow(wf, "dispatch", "ship");
    await api.procurement.suggestions();
    await api.procurement.workflows();
    await api.procurement.queueSuggestion("S-1");
    await api.procurement.actionWorkflow(wf, "approve", "ok");
    await api.procurement.actionWorkflow(wf, "reject", "bad");
    await api.procurement.actionWorkflow(wf, "mark-ordered", "po");
    await api.explanation("NETWORK", "regional-network", "DETAILED");
    await api.simulations.baseline();
    await api.simulations.runs();
    await api.simulations.run({});
    await api.simulations.compare([]);
    await api.network("HIGH");
    await api.network();
    await api.reports.list();
    await api.reports.detail("REP-1");
    await api.reports.generate({ title: "Rep" });
    await api.reports.compare("L", "R");
    await api.audit.list({ action: "LOGIN", page: 1, page_size: 10 });
    await api.audit.list();
    await api.audit.verify();
    await api.settings.get();
    await api.settings.update(cfg, 1);
    await api.settings.resetSimulator();
    await api.users.list();
    await api.users.create({ username: "u", password: "p", role: "VIEWER", assigned_facility_id: null });
    await api.users.toggleActive("U-1", false, 1);
    await api.users.updateRoleScope("U-1", { role: "VIEWER", expected_version: 1 });
    await api.users.revokeSessions("U-1", "Rotate");
    await api.users.revokeSessions("U-1");
    await api.permissions.matrix();
    await api.registrations.submit({
      full_name: "A",
      work_email: "a@b.org",
      password: "Password!234",
      job_title: "T",
      organization: "O",
      requested_role: "VIEWER",
      requested_facility_id: null,
      explanation: null,
    });
    await api.registrations.applicantAction("REG-1", { lookup_secret: "12345678", action: "RESPOND_INFO", followup_note: "note" });
    await api.registrations.list({ status: "PENDING", page: 1, page_size: 10 });
    await api.registrations.approve("REG-1", { confirm_authorized: true, assigned_role: "VIEWER", assigned_facility_id: null, reason: "ok", expected_version: 1 });
    await api.registrations.reject("REG-1", { reason: "no", expected_version: 1 });
    await api.registrations.requestInfo("REG-1", { prompt: "why", expected_version: 1 });
  });

  it("renders ExplanationDrawer with error retry, tabs switch, AbortError ignore, and coordinator/technical views", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ success: false, error: { code: "E500", message: "Boom" }, request_id: "R1" }), { status: 500 }),
    );
    const onClose = vi.fn();
    render(
      <ExplanationDrawer
        target={{ entityType: "STOCKOUT", entityId: "FAC-A:MED-1", label: "Stockout Trace" }}
        onClose={onClose}
      />,
    );

    expect(await screen.findByText(/Boom/i)).toBeInTheDocument();
    fetchMock.mockResolvedValueOnce(
      okJson({
        depth: "DETAILED",
        explanation: {
          explanation_id: "EXP-1",
          explanation_type: "STOCKOUT",
          recommendation_id: "FAC-A:MED-1",
          explanation_status: "COMPLETE",
          generated_at_snapshot: "2026-05-01",
          generation_method: "deterministic_rule_engine",
          title: "Critical insulin buffer below 2 days",
          executive_summary: "Critical insulin buffer below 2 days at FAC-A.",
          why_it_was_flagged: "Days of cover fell below 2.0 days.",
          confidence_status: "HIGH",
          plain_language_explanation: "Transfer insulin immediately.",
          technical_explanation: "Ewma trace: 10/day.",
          evidence_facts: [],
          calculations: [
            {
              name: "Days of cover",
              formula: "usable / demand",
              inputs: "20 / 10",
              output: "2.0",
              epistemic_category: "FORECASTED",
            },
          ],
          thresholds: [],
          constraints: [],
          uncertainties: [],
          assumptions: [],
          recommended_review_steps: [],
        },
      }),
    );

    fireEvent.click(screen.getByRole("button", { name: "Retry request" }));
    expect(await screen.findByText("Critical insulin buffer below 2 days")).toBeInTheDocument();

    fetchMock.mockRejectedValueOnce(new DOMException("Aborted", "AbortError"));
    fireEvent.click(screen.getByRole("tab", { name: "Technical" }));
    fireEvent.click(screen.getByRole("tab", { name: "Technical Trace" }));
  });

  it("renders AmbientMesh, ErrorBoundary crash recovery, AppShell shortcuts/mobile/offline/logout, and full App router", async () => {
    vi.useFakeTimers();
    const fetchMock = vi.spyOn(globalThis, "fetch");
    document.cookie = "medsupply_csrf_token=csrf-ok";

    // AuthProvider /auth/me returns demo admin -> App loads DashboardPage (mock minimal endpoints)
    fetchMock.mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(
          okJson({
            id: "U-1",
            username: "admin_demo",
            role: "DEMO_ADMIN",
            assigned_facility_id: null,
            is_active: true,
            sandbox_id: "SBX-99",
          }),
        );
      }
      if (url.includes("/api/v1/dashboard/summary")) {
        return Promise.resolve(
          okJson({
            as_of_date: "2026-05-01",
            counts_by_risk_tier: { CRITICAL: 0, HIGH: 0, MEDIUM: 0, LOW: 0, UNKNOWN: 0 },
            pending_workflows_count: 0,
            status_matrix: [],
            top_transfer_proposals: [],
            top_procurement_suggestions: [],
            total_projected_wastage_units: 0,
            total_at_risk_batches: 0,
            audit_integrity: { verified: true, checked_records: 1 },
          }),
        );
      }
      if (url.includes("/api/v1/dashboard/timeseries")) {
        return Promise.resolve(
          okJson({
            facility_id: "FAC-A",
            medicine_id: "MED-1",
            facility_name: "Metro",
            medicine_name: "Insulin",
            unit: "vials",
            points: [],
            as_of_date: "2026-05-01",
          }),
        );
      }
      return Promise.resolve(okJson({ logged_out: true, items: [], total: 0 }));
    });

    function AppHarness() {
      const { user, logout, login, consumePendingLandingRoute } = useAuth();
      return (
        <div>
          <AmbientMesh />
          <AppShell>
            <div>
              <span>User:{user?.username}</span>
              <button onClick={() => void login("u", "p", false, "/settings")}>SimLogin</button>
              <button onClick={() => consumePendingLandingRoute()}>ConsumeRoute</button>
              <button onClick={() => void logout()}>DoLogout</button>
            </div>
          </AppShell>
        </div>
      );
    }

    render(
      <ThemeProvider>
        <ToastProvider>
          <AuthProvider>
            <MemoryRouter initialEntries={["/"]}>
              <Routes>
                <Route path="*" element={<AppHarness />} />
              </Routes>
            </MemoryRouter>
          </AuthProvider>
        </ToastProvider>
      </ThemeProvider>,
    );

    vi.useRealTimers();
    await waitFor(() => expect(screen.getByText("User:admin_demo")).toBeInTheDocument());

    // Mobile menu open & close, shortcuts dialog via ?, Alt+D theme, Alt+G navigate, offline banner, logout
    fireEvent.click(screen.getByRole("button", { name: "Open navigation menu" }));
    fireEvent.click(screen.getByRole("button", { name: "Close navigation menu" }));
    fireEvent.click(screen.getByRole("button", { name: /More/i }));
    fireEvent.click(screen.getByRole("button", { name: "Close menu" }));

    fireEvent.keyDown(window, { key: "?" });
    expect(screen.getByText("Keyboard Navigation & Shortcuts")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });

    fireEvent.keyDown(window, { key: "d", altKey: true });
    fireEvent.keyDown(window, { key: "g", altKey: true });

    // Editable input ignores shortcuts
    const fakeInput = document.createElement("input");
    document.body.appendChild(fakeInput);
    fireEvent.keyDown(fakeInput, { key: "?" });
    fakeInput.remove();

    act(() => {
      window.dispatchEvent(new Event("offline"));
    });
    expect(screen.getByText(/Browser connection appears offline/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));

    // Test ErrorBoundary fallback
    const consoleErr = vi.spyOn(console, "error").mockImplementation(() => {});
    function Bomb(): never {
      throw new Error("Simulated crash");
    }
    render(
      <ErrorBoundary>
        <Bomb />
      </ErrorBoundary>,
    );
    expect(screen.getByText("Workspace recovery needed")).toBeInTheDocument();
    const reloadSpy = vi.fn();
    Object.defineProperty(window, "location", {
      value: { ...window.location, assign: reloadSpy },
      configurable: true,
    });
    fireEvent.click(screen.getByRole("button", { name: /Reload overview/i }));
    expect(reloadSpy).toHaveBeenCalledWith("/");
    consoleErr.mockRestore();

    // Render top-level App component unauthenticated
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ success: false, error: { code: "UNAUTH", message: "No" }, request_id: "R" }), { status: 401 }),
    );
    render(<App />);
    await waitFor(() => expect(screen.getAllByText(/MedSupply/i).length).toBeGreaterThan(0));
  });
});
