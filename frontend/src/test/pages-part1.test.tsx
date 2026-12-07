import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiClientError, invalidateApiCache } from "../api/client";
import { NetworkTopologySvg } from "../components/Charts";
import { RegistrationDialog } from "../components/RegistrationDialog";
import { ToastProvider } from "../components/primitives";
import { AuthProvider } from "../context/AuthContext";
import { ThemeProvider } from "../context/ThemeContext";
import DashboardPage from "../pages/DashboardPage";
import DecisionReasoningPage from "../pages/DecisionReasoningPage";
import ExpiryPage from "../pages/ExpiryPage";
import InventoryPage from "../pages/InventoryPage";
import { LoginPage } from "../pages/LoginPage";
import PredictionsPage from "../pages/PredictionsPage";

function okJson(data: unknown, status = 200) {
  return new Response(
    JSON.stringify({ success: true, data, request_id: "REQ-P1", meta: { request_id: "REQ-P1" } }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}

function makeDashboardPayload(overrides: Record<string, unknown> = {}) {
  return {
    as_of_date: "2026-05-01",
    snapshot_generated_at_utc: "2026-05-01T10:00:00Z",
    display_timezone: "Asia/Kolkata",
    total_usable_units: 1200,
    total_expired_units: 40,
    critical_stockout_pairs: 1,
    high_stockout_pairs: 1,
    expiring_batches_count: 2,
    pending_workflow_approvals: 3,
    transfer_proposals_count: 2,
    procurement_orders_recommended: 1,
    audit_verification_state: "VERIFIED",
    status_matrix: [
      {
        facility_id: "FAC-B",
        facility_name: "North Valley Clinic",
        medicine_id: "MED-INS",
        medicine_name: "Insulin Vial",
        unit: "vials",
        usable_stock: 40,
        days_of_cover: 1.8,
        stockout_risk_tier: "CRITICAL",
        expiry_risk_tier: "LOW",
      },
      {
        facility_id: "FAC-A",
        facility_name: "Metro General Depot",
        medicine_id: "MED-AMX",
        medicine_name: "Amoxicillin",
        unit: "tablets",
        usable_stock: 800,
        days_of_cover: null,
        stockout_risk_tier: "LOW",
        expiry_risk_tier: "HIGH",
      },
    ],
    top_transfer_proposals: [
      {
        proposal_id: "PROP-1",
        from_facility_id: "FAC-A",
        to_facility_id: "FAC-B",
        medicine_id: "MED-INS",
        batch_id: "BAT-1",
        quantity: 60,
        expected_arrival_date: "2026-05-03",
        projected_wastage_avoided: 12.5,
        receiver_risk_before_transfer: "CRITICAL",
      },
    ],
    top_procurement_suggestions: [
      {
        suggestion_id: "SUG-1",
        facility_id: "FAC-B",
        medicine_id: "MED-INS",
        final_order_quantity: 120,
      },
    ],
    top_bottlenecks: [
      {
        finding_id: "BN-1",
        title: "Corridor LNK-A-B Saturated",
        summary: "Peak utilization observed",
        severity: "HIGH",
      },
    ],
    network_explanation: {
      executive_summary: "Regional continuity maintained via targeted FAC-A transfers.",
    },
    ...overrides,
  };
}

function makeTimeseriesPayload(range: string = "1M") {
  const pts = [
    {
      bucket_key: "2026-04-28",
      label: "2026-04-28",
      start_date: "2026-04-28",
      end_date: "2026-04-28",
      demand_units: 20,
      inventory_level_units: 80,
      lower_demand_bound: 15,
      upper_demand_bound: 25,
      series_kind: "HISTORICAL",
      receipts_units: 0,
    },
    {
      bucket_key: "2026-05-01",
      label: "2026-05-01",
      start_date: "2026-05-01",
      end_date: "2026-05-01",
      demand_units: 22,
      inventory_level_units: 40,
      lower_demand_bound: 17,
      upper_demand_bound: 27,
      series_kind: "FORECAST",
      receipts_units: 10,
    },
  ];
  return {
    facility_id: "FAC-B",
    facility_name: "North Valley Clinic",
    medicine_id: "MED-INS",
    medicine_name: "Insulin Vial",
    unit: "vials",
    range_key: range,
    granularity: "DAILY",
    range_start_date: "2026-04-28",
    range_end_date: "2026-05-15",
    total_demand_units: 42,
    total_receipts_units: 10,
    net_stock_change_units: -32,
    predicted_stockout_date: "2026-05-04",
    monthly_strip: [
      { month_key: "2026-04", label: "Apr 2026", total_demand_units: 320 },
    ],
    points: pts,
  };
}

describe("Operational Screens Part 1 — Login, Registration, Dashboard, Inventory, Predictions, Expiry & Reasoning", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    document.cookie = "medsupply_csrf_token=csrf-p1";
    invalidateApiCache();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("handles LoginPage failure, visibility toggle, disabled demo mode, and RegistrationDialog full flow", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    fetchMock.mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(
          new Response(JSON.stringify({ success: false, error: { code: "UNAUTH", message: "No session" }, request_id: "R1" }), { status: 401 }),
        );
      }
      if (url.includes("/api/v1/auth/demo-config")) {
        return Promise.resolve(okJson({ demo_mode: false, portals: [] }));
      }
      if (url.includes("/api/v1/auth/login")) {
        return Promise.resolve(
          new Response(JSON.stringify({ success: false, error: { code: "BAD_CREDS", message: "Invalid password" }, request_id: "R2" }), { status: 401 }),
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

    await waitFor(() => expect(screen.getByRole("button", { name: "Continue" })).toBeInTheDocument());
    expect(screen.queryByText(/Explore MedSupply Demo/i)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show password" }));
    fireEvent.change(screen.getByLabelText("Work email or username"), { target: { value: "admin" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "WrongPassword123!" } });
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByText(/Invalid password/i)).toBeInTheDocument();

    // RegistrationDialog standalone tests: validation, submit failure, submit success, copy secret, lookup/cancel/reply
    const onClose = vi.fn();
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: vi.fn().mockResolvedValue(undefined) },
      configurable: true,
    });
    render(<RegistrationDialog open onClose={onClose} />);

    // Submit error path
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ success: false, error: { code: "DUP", message: "Duplicate request" }, request_id: "R3" }), { status: 409 }),
    );
    fireEvent.change(screen.getByLabelText("Full name"), { target: { value: "Dr. Ananya Rao" } });
    fireEvent.change(screen.getByLabelText("Work email"), { target: { value: "ananya@hospital.org" } });
    fireEvent.change(screen.getByLabelText(/Password \(min 12 chars\)/i), { target: { value: "StrongPassword2026!" } });
    fireEvent.change(screen.getByLabelText("Job title"), { target: { value: "Pharmacist" } });
    fireEvent.change(screen.getByLabelText(/Organisation \/ healthcare facility/i), { target: { value: "Clinic B" } });
    fireEvent.click(screen.getByRole("button", { name: "Show signup password" }));
    fireEvent.change(screen.getByLabelText("Requested role"), { target: { value: "PHARMACIST" } });
    fireEvent.change(screen.getByLabelText("Requested facility scope"), { target: { value: "FAC-B" } });
    fireEvent.click(screen.getByRole("button", { name: "Submit Access Request" }));
    expect(await screen.findByText(/Duplicate request/i)).toBeInTheDocument();

    // Submit success path
    fetchMock.mockResolvedValueOnce(
      okJson({
        registration: {
          id: "REG-99",
          full_name: "Dr. Ananya Rao",
          requested_role: "PHARMACIST",
          status: "PENDING_ADMIN_APPROVAL",
          created_at: "2026-05-01T10:00:00Z",
        },
        lookup_secret: "SEC-ABC",
        notice: "Recorded cleanly.",
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Submit Access Request" }));
    expect(await screen.findByText("REG-99")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Copy lookup secret" }));

    // Check Status tab: error & empty guard & STATUS + more_info RESPOND_INFO + CANCEL
    fireEvent.click(screen.getByRole("button", { name: "Check Request Status" }));
    fetchMock.mockResolvedValueOnce(
      okJson({
        id: "REG-99",
        full_name: "Dr. Ananya Rao",
        requested_role: "PHARMACIST",
        approved_role: "PHARMACIST",
        status: "PENDING_ADMIN_APPROVAL",
        created_at: "2026-05-01T10:00:00Z",
        decision_reason: null,
        more_info_prompt: "Confirm ward ID",
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Check Request Status" }));
    expect(await screen.findByText(/Confirm ward ID/i)).toBeInTheDocument();

    fetchMock.mockResolvedValueOnce(
      okJson({
        id: "REG-99",
        full_name: "Dr. Ananya Rao",
        requested_role: "PHARMACIST",
        status: "PENDING_ADMIN_APPROVAL",
        created_at: "2026-05-01T10:00:00Z",
        more_info_prompt: "Confirm ward ID",
      }),
    );
    fireEvent.change(screen.getByLabelText("Submit clarification note"), { target: { value: "Ward 4B" } });
    fireEvent.click(screen.getByRole("button", { name: "Send Reply to Administrator" }));
    await waitFor(() =>
      expect(screen.getByLabelText("Submit clarification note")).toHaveValue(""),
    );

    fetchMock.mockResolvedValueOnce(
      okJson({
        id: "REG-99",
        full_name: "Dr. Ananya Rao",
        requested_role: "PHARMACIST",
        status: "CANCELLED",
        created_at: "2026-05-01T10:00:00Z",
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Withdraw Request" }));
    expect(await screen.findByText("Cancelled")).toBeInTheDocument();
  });

  it("renders DashboardPage across ranges, simulation playback, network map, and error retry", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ success: false, error: { code: "FAIL", message: "Dashboard unavailable" }, request_id: "R1" }), { status: 500 }),
    );
    fetchMock.mockResolvedValueOnce(okJson({ report: {}, nodes: [], edges: [] }));

    render(
      <MemoryRouter>
        <DashboardPage />
      </MemoryRouter>,
    );
    expect(await screen.findByText(/Dashboard unavailable/i)).toBeInTheDocument();

    fetchMock.mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/dashboard/summary")) {
        return Promise.resolve(okJson(makeDashboardPayload()));
      }
      if (url.includes("/api/v1/network/overview")) {
        return Promise.resolve(
          okJson({
            report: { findings: [] },
            nodes: [
              { node_id: "FAC-A", label: "Metro", node_type: "HUB", risk_tier: "LOW", usable_stock: 800, bottleneck_count: 0 },
              { node_id: "FAC-B", label: "North", node_type: "CLINIC", risk_tier: "CRITICAL", usable_stock: 40, bottleneck_count: 1 },
            ],
            edges: [
              { link_id: "LNK-1", from_facility_id: "FAC-A", to_facility_id: "FAC-B", transit_days: 2, max_units: 100, is_single_route: false, disruption_count: 0 },
              { link_id: "LNK-2", from_facility_id: "FAC-B", to_facility_id: "FAC-Z", transit_days: 3, max_units: 50, is_single_route: true, disruption_count: 2 },
            ],
          }),
        );
      }
      if (url.includes("/api/v1/dashboard/timeseries")) {
        const range = url.includes("range=6M") ? "6M" : url.includes("range=CUSTOM") ? "CUSTOM" : "1M";
        return Promise.resolve(okJson(makeTimeseriesPayload(range)));
      }
      return Promise.resolve(okJson({ depth: "DETAILED", explanation: { explanation_id: "E1", explanation_type: "STOCKOUT", recommendation_id: "R1", explanation_status: "COMPLETE", generated_at_snapshot: "2026-05-01", generation_method: "det", title: "T", executive_summary: "S", why_it_was_flagged: "W", confidence_status: "HIGH", plain_language_explanation: "P", technical_explanation: "Tech", evidence_facts: [], calculations: [], thresholds: [], constraints: [], uncertainties: [], assumptions: [], recommended_review_steps: [] } }));
    });

    fireEvent.click(screen.getByRole("button", { name: "Retry request" }));
    expect(await screen.findByText(/1,200/)).toBeInTheDocument();

    // Switch range tabs to 6M -> click monthly strip -> switches to CUSTOM with start/end inputs
    fireEvent.click(screen.getByRole("tab", { name: "6M" }));
    await waitFor(() => expect(screen.getByRole("button", { name: /Apr 2026/i })).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: /Apr 2026/i }));
    fireEvent.change(screen.getByLabelText("Range start date"), { target: { value: "2026-04-01" } });
    fireEvent.change(screen.getByLabelText("Range end date"), { target: { value: "2026-04-30" } });

    // Facility & Medicine selects + simulation playback step
    fireEvent.change(screen.getByLabelText("Facility"), { target: { value: "FAC-A" } });
    fireEvent.change(screen.getByLabelText("Medicine"), { target: { value: "MED-AMX" } });
    fireEvent.click(screen.getByRole("button", { name: /1x speed/i }));
    fireEvent.click(screen.getByRole("button", { name: /Play simulation/i }));
    await waitFor(() => expect(screen.getByRole("button", { name: /Pause simulation/i })).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: /Pause simulation/i }));

    // View reasoning & Explain triggers
    fireEvent.click(screen.getByRole("button", { name: "View reasoning" }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });

    // Standalone NetworkTopologySvg node selection
    const onSelect = vi.fn();
    render(
      <NetworkTopologySvg
        nodes={[
          { node_id: "FAC-A", label: "Metro", node_type: "HUB", risk_tier: "MEDIUM", usable_stock: 500, bottleneck_count: 0 },
          { node_id: "FAC-UNKNOWN", label: "Custom", node_type: "DEPOT", risk_tier: "HIGH", usable_stock: 100, bottleneck_count: 1 },
        ]}
        edges={[]}
        selectedNodeId="FAC-A"
        onSelectNode={onSelect}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: /All nodes/i }));
    expect(onSelect).toHaveBeenCalledWith(null);
  });

  it("renders InventoryPage, PredictionsPage, ExpiryPage, and DecisionReasoningPage interactions", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    fetchMock.mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/inventory/batches")) {
        return Promise.resolve(
          okJson({
            items: [
              {
                batch_id: "BAT-EXP",
                facility_id: "FAC-A",
                facility_name: "Metro Depot",
                medicine_id: "MED-INS",
                medicine_name: "Insulin",
                unit: "vials",
                quantity: 50,
                reserved_quantity: 5,
                available_quantity: 45,
                expiry_date: "2026-04-15",
                days_until_expiry: -16,
                is_expired: true,
                within_expiry_window: false,
                projected_wastage_units: 50,
              },
              {
                batch_id: "BAT-OK",
                facility_id: "FAC-B",
                facility_name: "North Clinic",
                medicine_id: "MED-AMX",
                medicine_name: "Amoxicillin",
                unit: "tablets",
                quantity: 200,
                reserved_quantity: 0,
                available_quantity: 200,
                expiry_date: "2026-09-01",
                days_until_expiry: 120,
                is_expired: false,
                within_expiry_window: false,
                projected_wastage_units: null,
              },
            ],
            facilities: [{ facility_id: "FAC-A", facility_name: "Metro Depot" }],
            medicines: [{ medicine_id: "MED-INS", medicine_name: "Insulin" }],
            as_of_date: "2026-05-01",
            total_usable_units: 200,
            total_expired_units: 50,
            total_reserved_units: 5,
            total: 2,
            page: 1,
            page_size: 20,
          }),
        );
      }
      if (url.includes("/api/v1/forecasts")) {
        return Promise.resolve(
          okJson({
            items: [
              {
                facility_id: "FAC-B",
                facility_name: "North Clinic",
                medicine_id: "MED-INS",
                medicine_name: "Insulin",
                unit: "vials",
                as_of_date: "2026-05-01",
                usable_stock: 40,
                expired_stock_excluded: 0,
                forecast_daily_demand: 20,
                demand_lower_bound: 15,
                demand_upper_bound: 25,
                days_of_cover: 2.0,
                risk_tier: "CRITICAL",
                confidence_status: "HIGH",
                observation_coverage: 0.95,
                observation_count: 28,
                predicted_stockout_date: "2026-05-03",
                data_quality_warnings: ["Sparse weekend logging"],
                daily_forecasts: [
                  { forecast_date: "2026-05-01", predicted_units: 20, lower_bound: 15, upper_bound: 25 },
                ],
              },
            ],
            total: 1,
          }),
        );
      }
      if (url.includes("/api/v1/expiry")) {
        return Promise.resolve(
          okJson({
            as_of_date: "2026-05-01",
            expiry_window_days: 30,
            total_projected_wastage_units: 30,
            total_at_risk_batches: 1,
            summaries: [
              {
                facility_id: "FAC-A",
                facility_name: "Metro Depot",
                medicine_id: "MED-INS",
                medicine_name: "Insulin",
                unit: "vials",
                opening_usable_inventory: 100,
                overall_expiry_status: "HIGH",
                total_usable_units: 100,
                total_projected_wastage: 30,
                sensitivity_scenarios: {
                  available: true,
                  low_demand_wastage: 10,
                  expected_demand_wastage: 30,
                  high_demand_wastage: 50,
                },
                batch_results: [],
              },
            ],
            alerts: [
              {
                batch_id: "BAT-NEAR",
                facility_id: "FAC-A",
                medicine_id: "MED-INS",
                expiry_date: "2026-05-09",
                days_until_expiry: 8,
                original_quantity: 100,
                projected_wastage: 30,
                projected_wastage_percentage: 30,
                expiry_risk: "HIGH",
                recommendation_type: "PRIORITISE_REDISTRIBUTION",
              },
            ],
          }),
        );
      }
      if (url.includes("/api/v1/dashboard/summary")) {
        return Promise.resolve(okJson(makeDashboardPayload()));
      }
      return Promise.resolve(
        okJson({
          depth: "DETAILED",
          explanation: {
            explanation_id: "E1",
            explanation_type: "NETWORK",
            recommendation_id: "regional-network",
            explanation_status: "COMPLETE",
            generated_at_snapshot: "2026-05-01",
            generation_method: "deterministic",
            title: "Network Overview",
            executive_summary: "Summary",
            why_it_was_flagged: "Reason",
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
          },
        }),
      );
    });

    // InventoryPage
    render(<InventoryPage />);
    expect(await screen.findByText("BAT-EXP")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Total" }));
    fireEvent.click(screen.getByRole("button", { name: "Total" }));
    fireEvent.change(screen.getByLabelText("Search batch or medicine"), { target: { value: "BAT-OK" } });
    expect(screen.queryByText("BAT-EXP")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));

    // PredictionsPage
    render(<PredictionsPage />);
    expect(await screen.findByText("Demand Predictions & Stockout Risk")).toBeInTheDocument();
    expect(screen.getByText(/Sparse weekend logging/i)).toBeInTheDocument();

    // ExpiryPage
    render(<ExpiryPage />);
    expect(await screen.findByText("BAT-NEAR")).toBeInTheDocument();

    // DecisionReasoningPage
    render(
      <MemoryRouter initialEntries={["/reasoning?type=NETWORK&id=regional-network"]}>
        <Routes>
          <Route path="/reasoning" element={<DecisionReasoningPage />} />
        </Routes>
      </MemoryRouter>,
    );
    expect(await screen.findByText("Network Overview")).toBeInTheDocument();
    const techTabs = screen.getAllByRole("tab", { name: "Technical" });
    fireEvent.click(techTabs[0]);
    fireEvent.click(techTabs[1]);
  });
});
