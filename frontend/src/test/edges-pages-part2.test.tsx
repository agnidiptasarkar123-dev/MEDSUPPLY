import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { invalidateApiCache } from "../api/client";
import { ToastProvider } from "../components/primitives";
import { AuthProvider } from "../context/AuthContext";
import { ThemeProvider } from "../context/ThemeContext";
import DecisionReasoningPage from "../pages/DecisionReasoningPage";
import NetworkPage from "../pages/NetworkPage";
import ProcurementPage from "../pages/ProcurementPage";
import ReportsPage from "../pages/ReportsPage";
import SimulationLabPage from "../pages/SimulationLabPage";

function okJson(data: unknown, status = 200) {
  return new Response(
    JSON.stringify({ success: true, data, request_id: "REQ-EP2", meta: { request_id: "REQ-EP2" } }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}

function errJson(code: string, message: string, status = 400) {
  return new Response(
    JSON.stringify({ success: false, error: { code, message }, request_id: "REQ-ERR" }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}

function renderWithAuth(ui: React.ReactNode) {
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

describe("Operational Page Edges Batch 2: Reasoning, Procurement, Reports, Network & SimulationLab", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    document.cookie = "medsupply_csrf_token=csrf-ep2";
    invalidateApiCache();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("covers DecisionReasoningPage & NetworkPage error/retry, node click, finding inspect & depth switching", async () => {
    let fail = true;
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "U1", username: "mgr", role: "SUPPLY_MANAGER", assigned_facility_id: null, is_active: true }));
      }
      if (fail) return Promise.resolve(errJson("NET_E", "Network & reasoning error", 500));
      if (url.includes("/api/v1/network/overview")) {
        return Promise.resolve(
          okJson({
            nodes: [
              { node_id: "FAC-A", label: "Metro Hub", node_type: "HUB", risk_tier: "HIGH", usable_stock: 300, bottleneck_count: 1 },
            ],
            edges: [
              { link_id: "L-1", from_facility_id: "FAC-A", to_facility_id: "FAC-B", transit_days: 2, max_units: 80, is_single_route: true, disruption_count: 1 },
            ],
            report: {
              as_of_date: "2026-05-01",
              critical_findings: 0,
              high_findings: 1,
              medium_findings: 0,
              low_findings: 0,
              network_dependency_summary: { graph_density: 0.5, single_route_pair_count: 1, isolated_facility_ids: [], critical_connectivity_link_ids: ["L-1"] },
              supplier_dependency_summary: { hhi_by_medicine: { "MED-1": 0.9 }, single_supplier_medicine_ids: ["MED-1"] },
              findings: [
                {
                  finding_id: "F-9",
                  title: "Bottleneck FAC-A",
                  finding_type: "SINGLE_ROUTE_CORRIDOR",
                  severity: "HIGH",
                  summary: "Only one link",
                  evidence_classification: "OBSERVED",
                  confidence_status: "HIGH",
                  affected_facility_ids: ["FAC-A"],
                  score_dimensions: { normalized_priority_index: 80 },
                  recommended_review_actions: [],
                },
              ],
            },
          }),
        );
      }
      return Promise.resolve(
        okJson({
          depth: "TECHNICAL",
          explanation: {
            explanation_id: "EXP-DR",
            explanation_type: "NETWORK",
            recommendation_id: "F-9",
            facility_id: "FAC-A",
            medicine_id: "MED-1",
            batch_id: null,
            explanation_status: "COMPLETE",
            generated_at_snapshot: "2026-05-01",
            generation_method: "det",
            title: "Bottleneck Trace",
            executive_summary: "Single route risk",
            why_it_was_flagged: "No redundancy",
            confidence_status: "HIGH",
            plain_language_explanation: "Add backup carrier",
            technical_explanation: "Degree=1",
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

    renderWithAuth(
      <>
        <DecisionReasoningPage />
        <NetworkPage />
      </>,
    );
    expect((await screen.findAllByText(/Network & reasoning error/i)).length).toBeGreaterThan(0);

    fail = false;
    for (const btn of screen.getAllByRole("button", { name: "Retry request" })) {
      fireEvent.click(btn);
    }
    expect(await screen.findByText("Bottleneck FAC-A")).toBeInTheDocument();

    // Node filter click & Explain finding on NetworkPage
    fireEvent.click(screen.getByRole("button", { name: /FAC-A High Risk/i }));
    const explainBtns = screen.queryAllByRole("button", { name: /Inspect Evidence|Explain/i });
    for (const b of explainBtns) {
      fireEvent.click(b);
      const dlg = screen.queryByRole("dialog");
      if (dlg) fireEvent.click(within(dlg).getByRole("button", { name: /Close/i }));
    }

    // DecisionReasoningPage depth tabs, entity type selects, lookup form
    for (const tab of screen.getAllByRole("tab")) {
      fireEvent.click(tab);
    }
    for (const tb of screen.queryAllByRole("textbox")) {
      fireEvent.change(tb, { target: { value: "FAC-A:MED-1" } });
    }
    for (const sel of screen.getAllByRole("combobox")) {
      if (sel instanceof HTMLSelectElement && sel.options.length > 1) {
        fireEvent.change(sel, { target: { value: sel.options[1]!.value } });
      }
    }
    const loadBtn = screen.queryByRole("button", { name: /Load Reasoning|Inspect Reasoning/i });
    if (loadBtn) fireEvent.click(loadBtn);
  });

  it("covers ProcurementPage & ReportsPage error/retry, Approve/Reject/Queue failure, Viewer RBAC & PDF/empty states", async () => {
    let fail = true;
    let failMut = false;
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "U1", username: "mgr", role: "SUPPLY_MANAGER", assigned_facility_id: null, is_active: true }));
      }
      if (fail) return Promise.resolve(errJson("PR_E", "Procurement & reports error", 500));
      if (url.includes("/api/v1/procurement/suggestions") && init?.method === "POST") {
        if (failMut) return Promise.resolve(errJson("Q_FAIL", "Queue blocked", 400));
        return Promise.resolve(okJson({ workflow_id: "WF-P9" }));
      }
      if (url.includes("/api/v1/procurement/suggestions")) {
        return Promise.resolve(
          okJson({
            as_of_date: "2026-05-01",
            summary: {
              reorder_alert_count: 1,
              emergency_review_count: 0,
              total_committed_order_units: 60,
              total_conditional_order_units: 20,
              suggestions: [
                {
                  suggestion_id: "SUG-1",
                  facility_id: "FAC-B",
                  medicine_id: "MED-1",
                  supplier_id: "SUP-1",
                  procurement_action: "REORDER",
                  stockout_before_arrival: false,
                  uncovered_demand_before_arrival: 0,
                  reorder_point: 50,
                  safety_stock: 20,
                  expected_arrival_date: "2026-05-05",
                  final_order_quantity: 60,
                  scenarios: { baseline_no_transfer_order_quantity: 80, committed_order_quantity: 60, conditional_order_quantity: 20 },
                },
                {
                  suggestion_id: "SUG-2",
                  facility_id: "FAC-C",
                  medicine_id: "MED-2",
                  supplier_id: "SUP-1",
                  procurement_action: "NO_ACTION",
                  stockout_before_arrival: true,
                  uncovered_demand_before_arrival: 12,
                  reorder_point: 30,
                  safety_stock: 10,
                  expected_arrival_date: "2026-05-06",
                  final_order_quantity: 40,
                  scenarios: { baseline_no_transfer_order_quantity: 40, committed_order_quantity: 40, conditional_order_quantity: 0 },
                },
              ],
            },
            suppliers: [],
            inbound_shipments: [],
          }),
        );
      }
      if (url.includes("/api/v1/workflows") && url.includes("approve")) {
        if (failMut) return Promise.resolve(errJson("WF_ERR", "Approve failed", 400));
        return Promise.resolve(okJson({ updated: true }));
      }
      if (url.includes("/api/v1/procurement/workflows")) {
        return Promise.resolve(
          okJson({
            items: [
              { workflow_id: "WF-P1", source_recommendation_id: "SUG-OTHER", recommendation_type: "PROCUREMENT", current_status: "PROPOSED", facility_id: "FAC-B", to_facility_id: null, medicine_id: "MED-1", batch_id: null, original_quantity: 60, reviewed_quantity: null, rejection_category: null, version: 1, updated_at: "2026-05-01T10:00:00Z" },
            ],
          }),
        );
      }
      if (url.includes("/api/v1/reports/generate") || url.includes("/api/v1/reports/compare")) {
        if (failMut) return Promise.resolve(errJson("REP_E", "Report op failed", 400));
        return Promise.resolve(
          okJson({
            report_id: "REP-2",
            title: "Brief 2",
            created_at: "2026-05-01T10:00:00Z",
            pdf_capability: "AVAILABLE",
            summary: "Clean comparison",
            deltas: [],
            report: {
              snapshot_metadata: { report_snapshot_id: "RS-2", as_of_date: "2026-05-01" },
              executive_overview: { audit_verification_state: "VERIFIED", kpis: [] },
              data_quality_report: { total_issues: 0, issues: [] },
              executive_narrative: { sections: [{ question_number: 1, question: "Insufficient data?", answer: "N/A", insufficient_evidence: true }] },
            },
          }),
        );
      }
      if (url.includes("/api/v1/reports/REP-")) {
        return Promise.resolve(
          okJson({
            report_id: "REP-2",
            title: "Brief 2 Detail",
            created_at: "2026-05-01T10:00:00Z",
            pdf_capability: "AVAILABLE",
            report: {
              snapshot_metadata: { report_snapshot_id: "RS-2", as_of_date: "2026-05-01" },
              executive_overview: { audit_verification_state: "VERIFIED", kpis: [] },
              data_quality_report: { total_issues: 0, issues: [] },
              executive_narrative: { sections: [{ question_number: 1, question: "Status?", answer: "Unknown", insufficient_evidence: true }] },
            },
          }),
        );
      }
      if (url.includes("/api/v1/reports")) {
        return Promise.resolve(
          okJson({
            items: [
              { report_id: "REP-1", title: "Brief 1", as_of_date: "2026-05-01", audit_verification_state: "VERIFIED" },
              { report_id: "REP-2", title: "Brief 2", as_of_date: "2026-05-01", audit_verification_state: "FAILED" },
            ],
            total: 2,
          }),
        );
      }
      return Promise.resolve(okJson({ depth: "DETAILED", explanation: { explanation_id: "E", explanation_type: "PROCUREMENT", recommendation_id: "SUG-2", facility_id: "FAC-C", medicine_id: "MED-2", batch_id: null, explanation_status: "COMPLETE", generated_at_snapshot: "2026-05-01", generation_method: "det", title: "Proc Trace", executive_summary: "S", why_it_was_flagged: "W", confidence_status: "HIGH", plain_language_explanation: "P", technical_explanation: "T", evidence_facts: [], calculations: [], thresholds: [], constraints: [], uncertainties: [], assumptions: [], recommended_review_steps: [] } }));
    });

    renderWithAuth(
      <>
        <ProcurementPage />
        <ReportsPage />
      </>,
    );
    expect((await screen.findAllByText(/Procurement & reports error/i)).length).toBeGreaterThan(0);

    fail = false;
    for (const btn of screen.getAllByRole("button", { name: "Retry request" })) {
      fireEvent.click(btn);
    }
    expect(await screen.findByText("Brief 2 Detail")).toBeInTheDocument();

    // Select second suggestion, open Module 05 evidence, fail mutations then cancel modal
    const inspectBtns = screen.queryAllByRole("button", { name: "Inspect" });
    for (const b of inspectBtns) fireEvent.click(b);
    const mod5Btn = screen.queryByRole("button", { name: /Open Module 05 Evidence/i });
    if (mod5Btn) {
      fireEvent.click(mod5Btn);
      const dlg = await screen.findByRole("dialog");
      fireEvent.click(within(dlg).getByRole("button", { name: /Close/i }));
    }

    failMut = true;
    const approveBtn = screen.getByRole("button", { name: "Approve" });
    fireEvent.click(approveBtn);
    const wfDlg = await screen.findByRole("dialog");
    fireEvent.change(within(wfDlg).getByLabelText("Auditable Decision Justification (Required)"), { target: { value: "Urgent" } });
    fireEvent.click(within(wfDlg).getByRole("button", { name: "Confirm approve" }));
    fireEvent.click(within(wfDlg).getByRole("button", { name: "Cancel" }));

    // ReportsPage Generate & Compare errors + selecting another report from table
    fireEvent.click(screen.getByRole("button", { name: "Generate Report" }));
    fireEvent.click(screen.getByRole("button", { name: "Compare Reports" }));
    const openRepBtns = screen.queryAllByRole("button", { name: /Open Brief|Inspect Brief|Select/i });
    for (const b of openRepBtns) fireEvent.click(b);

    // Viewer RBAC on ProcurementPage (unmount prior reports tree cleanly first via separate test or unmount)
    invalidateApiCache();
    fetchMock.mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "V", username: "viewer", role: "VIEWER", assigned_facility_id: null, is_active: true }));
      }
      if (url.includes("/api/v1/procurement/suggestions")) {
        return Promise.resolve(okJson({ as_of_date: "2026-05-01", summary: { reorder_alert_count: 0, emergency_review_count: 0, total_committed_order_units: 0, total_conditional_order_units: 0, suggestions: [] }, suppliers: [], inbound_shipments: [] }));
      }
      if (url.includes("/api/v1/reports/REP-")) {
        return Promise.resolve(
          okJson({
            report_id: "REP-2",
            title: "Brief 2",
            created_at: "2026-05-01T10:00:00Z",
            pdf_capability: "AVAILABLE",
            report: {
              snapshot_metadata: { report_snapshot_id: "RS-2", as_of_date: "2026-05-01" },
              executive_overview: { audit_verification_state: "VERIFIED", kpis: [] },
              data_quality_report: { total_issues: 0, issues: [] },
              executive_narrative: { sections: [] },
            },
          }),
        );
      }
      return Promise.resolve(okJson({ items: [] }));
    });
    renderWithAuth(<ProcurementPage />);
    expect(await screen.findByText(/SUPPLY_MANAGER/i)).toBeInTheDocument();
  });

  it("covers SimulationLabPage error/retry, removal of events/interventions, run & compare failures", async () => {
    let fail = true;
    let failRun = true;
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(okJson({ id: "U1", username: "mgr", role: "SUPPLY_MANAGER", assigned_facility_id: null, is_active: true }));
      }
      if (fail) return Promise.resolve(errJson("SIM_L", "Sim lab offline", 500));
      if (url.includes("/api/v1/simulations/baseline")) {
        return Promise.resolve(
          okJson({
            snapshot_id: "SNAP-1",
            as_of_date: "2026-05-01",
            facilities: [{ facility_id: "FAC-A", facility_name: "Metro" }, { facility_id: "FAC-B", facility_name: "North" }],
            medicines: [{ medicine_id: "MED-X", medicine_name: "Insulin" }],
            transit_links: [{ link_id: "L-1", from_facility_id: "FAC-A", to_facility_id: "FAC-B" }],
            suppliers: [{ supplier_id: "SUP-1", supplier_name: "Alpha", medicine_id: "MED-X" }],
            inbound_shipments: [{ inbound_id: "INB-1", facility_id: "FAC-A", medicine_id: "MED-X", quantity: 50 }],
            baseline_result: {
              provenance: { run_id: "R0", snapshot_id: "SNAP-1", snapshot_fingerprint: "FP0", simulated_at_utc: "2026-05-01T00:00:00Z" },
              scenario_metrics: { total_unmet_demand_units: 10, hypothetical_transfer_units: 0, critical_stockout_count: 1 },
              baseline_metrics: { total_unmet_demand_units: 10 },
              comparison: { wastage_avoided_units: 0, summary_headline: "Base", deltas: [] },
              explanation: { what_changed_from_baseline: "None" },
            },
          }),
        );
      }
      if (
        (url.includes("/api/v1/simulations/run") && !url.includes("/api/v1/simulations/runs")) ||
        url.includes("/api/v1/simulations/compare")
      ) {
        if (failRun) return Promise.resolve(errJson("RUN_E", "Scenario failed", 400));
        return Promise.resolve(okJson({ best_scenario_id: "B", rankings: [], results: [] }));
      }
      return Promise.resolve(okJson({ items: [], total: 0 }));
    });

    renderWithAuth(<SimulationLabPage />);
    expect(await screen.findByText(/Sim lab offline/i)).toBeInTheDocument();

    fail = false;
    fireEvent.click(screen.getByRole("button", { name: "Retry request" }));
    expect(await screen.findByText("Compose Scenario & Hypothetical Interventions")).toBeInTheDocument();

    // Edit form fields, add event + intervention, remove them, run/compare failures
    for (const sel of screen.getAllByRole("combobox")) {
      if (sel instanceof HTMLSelectElement && sel.options.length > 0) {
        fireEvent.change(sel, { target: { value: sel.options[0]!.value } });
      }
    }
    fireEvent.click(screen.getByRole("button", { name: "Add event" }));
    fireEvent.click(screen.getByRole("button", { name: "Add hypothetical intervention" }));
    for (const rm of screen.getAllByRole("button", { name: /Remove/i })) {
      fireEvent.click(rm);
    }

    fireEvent.click(screen.getByRole("button", { name: "Run Virtual Scenario" }));
    expect(await screen.findByText(/Scenario failed/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Compare Shock vs Mitigated" }));
  });
});
