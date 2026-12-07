import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiClientError, apiRequest } from "../api/client";
import {
  ForecastBandChart,
  NetworkTopologySvg,
  TimeSeriesSupplyChart,
} from "../components/Charts";
import {
  formatDisplayDate,
  formatDisplayDateTime,
  formatRelativeAge,
  formatRemainingMinutes,
} from "../utils/datetime";
import { DecisionReasoningContent } from "../components/DecisionReasoningContent";
import { ErrorBoundary } from "../components/ErrorBoundary";
import { UnauthorisedState } from "../components/UnauthorisedState";
import {
  Button,
  Chip,
  Dialog,
  EmptyState,
  ErrorState,
  GlassSurface,
  IconButton,
  Input,
  MetricDisplay,
  Select,
  Skeleton,
  StatusBadge,
  Surface,
  Table,
  Tabs,
  ToastProvider,
  useToast,
} from "../components/primitives";
import { AuthProvider } from "../context/AuthContext";
import { ThemeProvider } from "../context/ThemeContext";
import { LoginPage } from "../pages/LoginPage";
import { NotFoundPage } from "../pages/NotFoundPage";
import RedistributionPage from "../pages/RedistributionPage";

function ToastHarness() {
  const { pushToast } = useToast();
  return (
    <Button onClick={() => pushToast("Transfer committed cleanly.", "success")}>
      Trigger Toast
    </Button>
  );
}

describe("Dawn & Dusk Primitives, Accessibility & Application Contracts", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders all semantic StatusBadges and Chips with icon + readable label", () => {
    render(
      <div>
        <StatusBadge status="CRITICAL" />
        <StatusBadge status="HIGH" />
        <StatusBadge status="MEDIUM" />
        <StatusBadge status="LOW" />
        <StatusBadge status="HEALTHY" />
        <StatusBadge status="PROPOSED" />
        <StatusBadge status="APPROVED" />
        <StatusBadge status="REJECTED" />
        <Chip tone="hypothetical">Simulated Output</Chip>
      </div>,
    );
    expect(screen.getByText("Critical")).toBeInTheDocument();
    expect(screen.getByText("High Risk")).toBeInTheDocument();
    expect(screen.getByText("Low Risk")).toBeInTheDocument();
    expect(screen.getByText("Healthy")).toBeInTheDocument();
    expect(screen.getByText("Simulated Output")).toBeInTheDocument();
  });

  it("renders Surface, GlassSurface, Button, IconButton, MetricDisplay, Skeleton, EmptyState, Select, Input, Tabs, Table", () => {
    const onTab = vi.fn();
    render(
      <ToastProvider>
        <GlassSurface level="raised" heroShape>
          <Surface variant="opaque">
            <MetricDisplay
              blobTone={2}
              label="Usable Inventory"
              value={125}
              sublabel="Region total"
            />
            <Input label="Scenario Name" value="Outbreak" onChange={() => {}} />
            <Select label="Facility" value="FAC-A" onChange={() => {}}>
              <option value="FAC-A">FAC-A</option>
            </Select>
            <Tabs
              label="Depth"
              activeKey="STANDARD"
              onChange={onTab}
              items={[
                { key: "STANDARD", label: "Standard" },
                { key: "TECHNICAL", label: "Technical" },
              ]}
            />
            <IconButton label="Inspect evidence" onClick={() => {}}>
              <span>?</span>
            </IconButton>
            <Skeleton height={40} label="Loading panel" />
            <EmptyState
              title="No pending alerts"
              description="All facilities remain above safety cover."
            />
            <Table label="Batch sample">
              <thead>
                <tr>
                  <th scope="col">Batch</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>B-BX-NEAR</td>
                </tr>
              </tbody>
            </Table>
            <ToastHarness />
          </Surface>
        </GlassSurface>
      </ToastProvider>,
    );

    expect(screen.getByLabelText("Loading panel")).toBeInTheDocument();
    expect(screen.getByText("No pending alerts")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Technical" }));
    expect(onTab).toHaveBeenCalledWith("TECHNICAL");

    fireEvent.click(screen.getByRole("button", { name: "Trigger Toast" }));
    expect(screen.getByText("Transfer committed cleanly.")).toBeInTheDocument();
  });

  it("traps accessible dialog dismissal via button or Escape", () => {
    const onClose = vi.fn();
    render(
      <Dialog open title="Confirm Transfer" onClose={onClose}>
        <p>Irreversible transfer step.</p>
      </Dialog>,
    );
    expect(screen.getByRole("dialog")).toHaveAttribute("aria-modal", "true");
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalled();
  });

  it("renders ForecastBandChart with smooth curve and accessible data table toggle", () => {
    render(
      <ForecastBandChart
        title="Amoxicillin 500mg Forecast"
        unit="capsules"
        stockoutLabel="Stockout projected 2026-04-18"
        points={[
          {
            forecast_date: "2026-04-15",
            weekday_name: "Wednesday",
            weekday_factor: 1.1,
            predicted_units: 2.4,
            lower_prediction_bound: 1.8,
            upper_prediction_bound: 3.1,
          },
          {
            forecast_date: "2026-04-16",
            weekday_name: "Thursday",
            weekday_factor: 1.0,
            predicted_units: 2.2,
            lower_prediction_bound: 1.6,
            upper_prediction_bound: 2.9,
          },
        ]}
      />,
    );
    expect(
      screen.getByRole("img", { name: /Amoxicillin 500mg Forecast/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Stockout projected 2026-04-18/i),
    ).toBeInTheDocument();
    const toggle = screen.getByRole("button", { name: /View Data Table/i });
    fireEvent.click(toggle);
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByText("2026-04-15")).toBeInTheDocument();
  });

  it("renders all 11 sections of Module 05 DecisionReasoningContent cleanly", () => {
    render(
      <DecisionReasoningContent
        viewMode="coordinator"
        explanation={{
          explanation_id: "EXP-1",
          explanation_type: "REDISTRIBUTION",
          recommendation_id: "TRF-1",
          facility_id: "FAC-A",
          medicine_id: "MED-X",
          batch_id: "B-BX-NEAR",
          title: "FAC-B -> FAC-A Transfer Recommendation",
          executive_summary:
            "Transfer prevents FAC-A stockout and FAC-B wastage.",
          plain_language_explanation: "Facility A has 5 capsules left.",
          technical_explanation: "Z = 1.65 safety floor retained.",
          why_it_was_flagged: "FAC-A risk tier CRITICAL.",
          evidence_facts: [
            {
              fact_id: "F1",
              source_module: "MODULE_01",
              metric_name: "usable_stock",
              display_label: "Usable Stock",
              typed_value: 5,
              unit: "capsules",
              epistemic_category: "OBSERVED",
              confidence_status: "high",
              provenance: {
                formula_or_rule: "sum(batches)",
                source_path: "inventory",
                as_of_date: "2026-04-15",
              },
            },
          ],
          calculations: [
            {
              name: "Donor Safe Surplus",
              formula: "usable - protected",
              inputs: "100 - 27.3",
              output: "72",
              epistemic_category: "CALCULATED",
            },
          ],
          thresholds: [
            {
              threshold_name: "Min Arrival Shelf Life",
              threshold_rule: ">= 14d",
              observed_or_projected_value: "21d",
              outcome: "PASS",
            },
          ],
          constraints: [
            {
              constraint_name: "Donor Safety Guardrail",
              status: "PASS",
              detail: "Retains protection horizon demand.",
            },
          ],
          uncertainties: [],
          assumptions: ["Daily consumption follows 90-day weighted mean."],
          recommended_review_steps: [
            "Confirm courier capacity before dispatch.",
          ],
          confidence_status: "high",
          explanation_status: "READY",
          generation_method: "DETERMINISTIC_EVIDENCE_COMPILER",
          generated_at_snapshot: "SNAP-1",
          depth: "DETAILED",
        }}
      />,
    );

    expect(
      screen.getByText(/1\. Decision & Alert Summary/i),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/10\. Human Decision Governance/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/11\. Explanation ID: EXP-1/i)).toBeInTheDocument();
  });

  it("displays explicit 403 restricted access state, NotFoundPage, UnauthorisedState & ErrorBoundary recovery", () => {
    const err = new ApiClientError(
      403,
      "INSUFFICIENT_PERMISSION",
      "Permission audit.read required.",
      "REQ-9",
    );
    render(
      <MemoryRouter>
        <ErrorBoundary>
          <ErrorState error={err} />
          <UnauthorisedState
            feature="Approve Workflows"
            requiredRoles={["SUPPLY_MANAGER", "ADMIN"]}
            currentRole="VIEWER"
          />
          <NotFoundPage />
        </ErrorBoundary>
      </MemoryRouter>,
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      /Restricted Access \(403\)/,
    );
    expect(screen.getByText(/Route not found/i)).toBeInTheDocument();
    expect(
      screen.getByText(/Restricted action — Approve Workflows/i),
    ).toBeInTheDocument();
  });

  it("submits login without writing JWTs to localStorage", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url === "/api/v1/auth/me") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              success: false,
              error: { code: "UNAUTHORIZED", message: "No session" },
              request_id: "R1",
            }),
            { status: 401 },
          ),
        );
      }
      if (url === "/api/v1/auth/login") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              success: true,
              data: {
                id: "USR-1",
                username: "manager_demo",
                role: "SUPPLY_MANAGER",
                assigned_facility_id: null,
                is_active: true,
                token_version: 1,
                version: 1,
              },
              request_id: "R2",
            }),
            { status: 200 },
          ),
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <ThemeProvider>
        <ToastProvider>
          <AuthProvider>
            <LoginPage />
          </AuthProvider>
        </ToastProvider>
      </ThemeProvider>,
    );

    fireEvent.change(screen.getByLabelText(/Work email or username/i), {
      target: { value: "manager_demo" },
    });
    fireEvent.change(screen.getByLabelText(/^Password$/i), {
      target: { value: "CorrectHorseBatteryStaple2026!" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^Continue$/i }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/v1/auth/login",
        expect.objectContaining({ method: "POST", credentials: "include" }),
      );
    });
    expect(window.localStorage.getItem("token")).toBeNull();
  });

  it("attaches X-CSRF-Token cookie header on authenticated POST mutations", async () => {
    Object.defineProperty(document, "cookie", {
      writable: true,
      value: "medsupply_csrf_token=csrf.signed.tok",
    });
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          success: true,
          data: { ok: true },
          request_id: "R3",
        }),
        { status: 200 },
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    await apiRequest<{ ok: boolean }>("/api/v1/simulations/run", {
      method: "POST",
      body: { scenario_id: "S1" },
      idempotencyKey: "IDEM-1",
    });

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/simulations/run",
      expect.objectContaining({
        method: "POST",
        credentials: "include",
        headers: expect.objectContaining({
          "X-CSRF-Token": "csrf.signed.tok",
          "Idempotency-Key": "IDEM-1",
        }),
      }),
    );
  });

  it("requires non-blank rejection reason before confirming transfer workflow rejection", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url === "/api/v1/auth/me") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              success: true,
              data: {
                id: "U-MGR",
                username: "manager_demo",
                role: "SUPPLY_MANAGER",
                assigned_facility_id: null,
                is_active: true,
                token_version: 1,
                version: 1,
              },
              request_id: "R4",
            }),
            { status: 200 },
          ),
        );
      }
      if (url === "/api/v1/redistribution/proposals") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              success: true,
              data: {
                as_of_date: "2026-04-15",
                proposals: [],
                rejected_candidates: [],
                transit_links: [],
                total_transfer_units: 0,
                total_shortage_units_addressed: 0,
                total_wastage_units_saved: 0,
                unresolved_shortage_units: 0,
              },
              request_id: "R5",
            }),
            { status: 200 },
          ),
        );
      }
      if (url.startsWith("/api/v1/redistribution/workflows")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              success: true,
              data: {
                items: [
                  {
                    workflow_id: "WF-TRF-1",
                    source_recommendation_id: "PROP-1",
                    recommendation_type: "TRANSFER",
                    source_module: "MODULE_03",
                    facility_id: "FAC-B",
                    to_facility_id: "FAC-A",
                    medicine_id: "MED-X",
                    batch_id: "B-BX-NEAR",
                    original_quantity: 33,
                    current_status: "PENDING_APPROVAL",
                    version: 1,
                    created_at: "2026-04-15T00:00:00Z",
                    updated_at: "2026-04-15T00:00:00Z",
                  },
                ],
              },
              request_id: "R6",
            }),
            { status: 200 },
          ),
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <ThemeProvider>
          <ToastProvider>
            <AuthProvider>
              <RedistributionPage />
            </AuthProvider>
          </ToastProvider>
        </ThemeProvider>
      </MemoryRouter>,
    );

    const rejectBtn = await screen.findByRole("button", { name: /^Reject$/i });
    fireEvent.click(rejectBtn);

    const confirmBtn = screen.getByRole("button", {
      name: /^Confirm reject$/i,
    });
    fireEvent.click(confirmBtn);
    expect(
      screen.getByText(/Enter an auditable rationale before confirming/i),
    ).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Auditable Decision Reason/i), {
      target: { value: "Transit link undergoing scheduled maintenance." },
    });
    expect(
      screen.getByDisplayValue(/Transit link undergoing/i),
    ).toBeInTheDocument();
  });

  it("supports password toggle, forgot password guidance, and demo-access disclosure on LoginPage", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url === "/api/v1/auth/me") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              success: false,
              error: { code: "UNAUTHORIZED", message: "No session" },
              request_id: "R10",
            }),
            { status: 401 },
          ),
        );
      }
      if (url === "/api/v1/auth/demo-config") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              success: true,
              data: {
                demo_mode: true,
                environment_badge: "PUBLIC DEMO — SYNTHETIC DATA",
                ttl_minutes: 30,
                role_label: "DEMO_REVIEWER (Read-Only + Simulation)",
              },
              request_id: "R11",
            }),
            { status: 200 },
          ),
        );
      }
      if (url === "/api/v1/auth/demo-access") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              success: true,
              data: {
                display_name: "Demo Reviewer 01",
                job_title: "External Clinical Evaluator",
                username: "demo_rev_abc123",
                password: "TmpDemoPass#2026!XYZ",
                role: "DEMO_REVIEWER",
                environment_badge: "PUBLIC DEMO — SYNTHETIC DATA",
                expires_at: "2026-12-07T02:00:00Z",
                ttl_seconds: 1800,
              },
              request_id: "R12",
            }),
            { status: 200 },
          ),
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <ThemeProvider>
        <ToastProvider>
          <AuthProvider>
            <LoginPage />
          </AuthProvider>
        </ToastProvider>
      </ThemeProvider>,
    );

    expect(
      screen.getByRole("heading", { name: /Coordinator access/i }),
    ).toBeInTheDocument();

    const passInput = screen.getByLabelText(/^Password$/i);
    expect(passInput).toHaveAttribute("type", "password");
    fireEvent.click(screen.getByRole("button", { name: /Show password/i }));
    expect(passInput).toHaveAttribute("type", "text");

    fireEvent.click(screen.getByRole("button", { name: /Forgot password\?/i }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });

    const demoBtn = await screen.findByRole("button", {
      name: /View demo access/i,
    });
    fireEvent.click(demoBtn);

    expect(await screen.findByText("demo_rev_abc123")).toBeInTheDocument();
    expect(screen.getByText(/DEMO_REVIEWER/i)).toBeInTheDocument();
    // Never reveal admin/manager credentials
    expect(screen.queryByText(/admin_demo/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/manager_demo/i)).not.toBeInTheDocument();
  });

  it("formats UTC ISO timestamps consistently into Asia/Kolkata display strings", () => {
    // 2026-06-15T18:45:00Z = 2026-06-16 00:15 IST (+05:30)
    const istFormatted = formatDisplayDateTime(
      "2026-06-15T18:45:00Z",
      "Asia/Kolkata",
    );
    expect(istFormatted).toMatch(/16 Jun 2026/);
    expect(istFormatted).toMatch(/00:15/);
    expect(formatDisplayDate("2026-06-15", "Asia/Kolkata")).toMatch(
      /15 Jun 2026/,
    );
    expect(formatRelativeAge(100_000, 112_000)).toBe("12s ago");
    expect(
      formatRemainingMinutes(
        "2026-06-15T18:45:00Z",
        Date.parse("2026-06-15T18:30:00Z"),
      ),
    ).toBe("15 min remaining");
  });

  it("renders TimeSeriesSupplyChart with both Demand & Inventory curves and NetworkTopologySvg keyboard selection", () => {
    const onSelectNode = vi.fn();
    render(
      <>
        <TimeSeriesSupplyChart
          title="1M Demand & Inventory · FAC-A (MED-X)"
          unit="vials"
          granularity="DAILY"
          isSimulatedLive={true}
          stockoutLabel="Stockout projected 2026-05-01"
          points={[
            {
              bucket_key: "2026-04-01",
              label: "2026-04-01",
              start_date: "2026-04-01",
              end_date: "2026-04-01",
              demand_units: 24,
              inventory_level_units: 220,
              lower_demand_bound: null,
              upper_demand_bound: null,
              series_kind: "OBSERVED",
              receipts_units: 0,
            },
            {
              bucket_key: "2026-04-02",
              label: "2026-04-02",
              start_date: "2026-04-02",
              end_date: "2026-04-02",
              demand_units: 28,
              inventory_level_units: 192,
              lower_demand_bound: 21,
              upper_demand_bound: 35,
              series_kind: "FORECAST",
              receipts_units: 0,
            },
          ]}
        />
        <NetworkTopologySvg
          nodes={[
            {
              node_id: "FAC-B",
              label: "Hub B",
              node_type: "HUB",
              risk_tier: "MEDIUM",
              usable_stock: 1500,
              bottleneck_count: 1,
            },
            {
              node_id: "FAC-C",
              label: "Hospital C",
              node_type: "HOSPITAL",
              risk_tier: "LOW",
              usable_stock: 900,
              bottleneck_count: 0,
            },
          ]}
          edges={[
            {
              link_id: "LNK-B-C",
              from_facility_id: "FAC-B",
              to_facility_id: "FAC-C",
              transit_days: 1,
              max_units: 400,
              is_single_route: false,
              disruption_count: 0,
            },
            {
              link_id: "LNK-C-B",
              from_facility_id: "FAC-C",
              to_facility_id: "FAC-B",
              transit_days: 1,
              max_units: 300,
              is_single_route: false,
              disruption_count: 1,
            },
          ]}
          selectedNodeId={null}
          onSelectNode={onSelectNode}
        />
      </>,
    );

    expect(screen.getByText(/SIMULATED LIVE/i)).toBeInTheDocument();
    expect(screen.getByText(/Inventory Level \(vials\)/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /View Data Table/i }));
    expect(screen.getByText("2026-04-01")).toBeInTheDocument();

    const nodeButtons = screen.getAllByRole("button", { name: /FAC-B/i });
    fireEvent.click(nodeButtons[0]!);
    expect(onSelectNode).toHaveBeenCalledWith("FAC-B");
  });

  it("renders unified 4-portal demo cards, regenerates atomically, and submits registration request safely", async () => {
    let portalGenCount = 0;
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url === "/api/v1/auth/me" || url === "/api/v1/auth/csrf") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              success: true,
              data: { csrf_token: "csrf.tok" },
              request_id: "C1",
            }),
            { status: url === "/api/v1/auth/me" ? 401 : 200 },
          ),
        );
      }
      if (url === "/api/v1/auth/demo-config") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              success: true,
              data: {
                demo_mode: true,
                environment_badge: "Synthetic Demo Sandbox",
                ttl_minutes: 30,
                role_label: "DEMO_VIEWER",
                portals: [
                  {
                    role: "DEMO_ADMIN",
                    title: "Administrator / Auditor",
                    job_title: "Regional System Administrator — Demo",
                    description: "Manage users and audit logs.",
                    landing_route: "/approvals-audit",
                  },
                  {
                    role: "DEMO_PHARMACIST",
                    title: "Pharmacist",
                    job_title: "Facility Pharmacist",
                    description: "Inspect batches and FEFO.",
                    landing_route: "/inventory",
                  },
                ],
              },
              request_id: "DC2",
            }),
            { status: 200 },
          ),
        );
      }
      if (url === "/api/v1/auth/demo-access") {
        portalGenCount += 1;
        return Promise.resolve(
          new Response(
            JSON.stringify({
              success: true,
              data: {
                display_name: "MedSupply Demo Pharmacist",
                job_title: "Facility Pharmacist",
                username: `demo_phm_${portalGenCount}`,
                password: `Secret-${portalGenCount}`,
                role: "DEMO_PHARMACIST",
                assigned_facility_id: "FAC-B",
                sandbox_id: "SBX-TEST",
                landing_route: "/inventory",
                environment_badge: "Synthetic Demo Sandbox",
                expires_at: "2026-12-07T12:00:00Z",
                ttl_seconds: 1800,
                regeneration_token: `tok-${portalGenCount}`,
              },
              request_id: "DA2",
            }),
            { status: 200 },
          ),
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <ThemeProvider>
        <ToastProvider>
          <AuthProvider>
            <LoginPage />
          </AuthProvider>
        </ToastProvider>
      </ThemeProvider>,
    );

    expect(
      await screen.findByRole("heading", { name: /Explore MedSupply Demo/i }),
    ).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", {
        name: /Generate demo credentials for Pharmacist/i,
      }),
    );
    expect(await screen.findByText("demo_phm_1")).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: /Regenerate credentials/i }),
    );
    expect(await screen.findByText("demo_phm_2")).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: /Request an account/i }),
    );
    expect(
      screen.getByText(
        /Your requested role is subject to administrator approval/i,
      ),
    ).toBeInTheDocument();
  });
});
