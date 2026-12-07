import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiClientError, invalidateApiCache } from "../api/client";
import { api } from "../api/endpoints";
import { ToastProvider } from "../components/primitives";
import { AuthProvider } from "../context/AuthContext";
import { ThemeProvider } from "../context/ThemeContext";
import { LoginPage } from "../pages/LoginPage";
import RedistributionPage from "../pages/RedistributionPage";

function okJson(data: unknown, status = 200) {
  return new Response(
    JSON.stringify({
      success: true,
      data,
      request_id: "REQ-RL",
      meta: { request_id: "REQ-RL" },
    }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}

function errJson(code: string, message: string, status = 400) {
  return new Response(
    JSON.stringify({
      success: false,
      error: { code, message },
      request_id: "REQ-ERR",
    }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}

function renderRedistribution(role: string) {
  return render(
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
}

function renderLogin(onAuthMe?: () => Promise<Response>) {
  return render(
    <ThemeProvider>
      <ToastProvider>
        <AuthProvider>
          <MemoryRouter initialEntries={["/login"]}>
            <Routes>
              <Route path="/login" element={<LoginPage />} />
              <Route path="/" element={<div>HOME_DASHBOARD</div>} />
              <Route path="/approvals" element={<div>APPROVALS_LANDING</div>} />
            </Routes>
          </MemoryRouter>
        </AuthProvider>
      </ToastProvider>
    </ThemeProvider>,
  );
}

const sampleProposals = [
  {
    proposal_id: "PROP-1",
    from_facility_id: "FAC-A",
    to_facility_id: "FAC-B",
    link_id: "LNK-AB",
    transit_days: 2,
    medicine_id: "MED-INS",
    batch_id: "BAT-1",
    quantity: 60,
    expected_arrival_date: "2026-05-03",
    receiver_risk_before_transfer: "CRITICAL",
    receiver_risk_after_proposed_transfer: "LOW",
    donor_risk_after_proposed_transfer: "HEALTHY",
    donor_projected_stock_before_transfer: 500,
    donor_protected_reserve: 200,
    donor_remaining_surplus: 240,
    receiver_projected_stock_at_arrival: 95,
    receiver_need: 90,
    remaining_shelf_life_on_arrival: 42,
    projected_wastage_avoided: 12.5,
  },
  {
    proposal_id: "PROP-2",
    from_facility_id: "FAC-A",
    to_facility_id: "FAC-C",
    link_id: "LNK-AC",
    transit_days: 3,
    medicine_id: "MED-AMX",
    batch_id: "BAT-2",
    quantity: 40,
    expected_arrival_date: "2026-05-04",
    receiver_risk_before_transfer: "HIGH",
    receiver_risk_after_proposed_transfer: "MODERATE",
    donor_risk_after_proposed_transfer: "HEALTHY",
    donor_projected_stock_before_transfer: 400,
    donor_protected_reserve: 150,
    donor_remaining_surplus: 210,
    receiver_projected_stock_at_arrival: 70,
    receiver_need: 80,
    remaining_shelf_life_on_arrival: 30,
    projected_wastage_avoided: 5.0,
  },
];

const sampleWorkflows = [
  {
    workflow_id: "WF-1",
    workflow_type: "TRANSFER",
    facility_id: "FAC-A",
    to_facility_id: "FAC-B",
    medicine_id: "MED-INS",
    batch_id: "BAT-1",
    original_quantity: 60,
    current_status: "PROPOSED",
    version: 1,
    source_recommendation_id: "PROP-1",
  },
  {
    workflow_id: "WF-2",
    workflow_type: "TRANSFER",
    facility_id: "FAC-A",
    to_facility_id: null,
    medicine_id: "MED-AMX",
    batch_id: null,
    original_quantity: 30,
    current_status: "APPROVED",
    version: 2,
    source_recommendation_id: null,
  },
  {
    workflow_id: "WF-3",
    workflow_type: "TRANSFER",
    facility_id: "FAC-C",
    to_facility_id: "FAC-B",
    medicine_id: "MED-PAR",
    batch_id: "BAT-3",
    original_quantity: 20,
    current_status: "IN_TRANSIT",
    version: 3,
    source_recommendation_id: null,
  },
];

describe("RedistributionPage & LoginPage comprehensive coverage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    document.cookie = "medsupply_csrf_token=csrf-rl";
    invalidateApiCache();
    Object.assign(navigator, {
      clipboard: {
        writeText: vi.fn().mockResolvedValue(undefined),
      },
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("covers RedistributionPage proposals, queue, approve/reject/dispatch/complete, evidence drawer, error retry & Viewer RBAC", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    let failInitial = true;
    let proposalSet = [...sampleProposals];
    let wfSet = [...sampleWorkflows];
    let failQueue = false;
    let failAction = false;

    fetchMock.mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(
          okJson({
            id: "U-MGR",
            username: "mgr_user",
            role: "SUPPLY_MANAGER",
            assigned_facility_id: null,
            is_active: true,
          }),
        );
      }
      if (url.includes("from-proposal") || url.includes("/queue") || (url.includes("/api/v1/redistribution/proposals") && init?.method === "POST")) {
        if (failQueue) {
          return Promise.resolve(errJson("Q_ERR", "Queue failed", 400));
        }
        return Promise.resolve(okJson({ workflow_id: "WF-NEW" }));
      }
      if (url.includes("/api/v1/redistribution/proposals")) {
        if (failInitial) {
          return Promise.resolve(errJson("REDIST_FAIL", "Engine busy", 503));
        }
        return Promise.resolve(
          okJson({
            as_of_date: "2026-05-01",
            total_transfer_units: 100,
            total_shortage_units_addressed: 90,
            unresolved_shortage_units: 10,
            total_wastage_units_saved: 17.5,
            proposals: proposalSet,
            rejected_candidates: [
              {
                from_facility_id: null,
                to_facility_id: "FAC-D",
                medicine_id: "MED-INS",
                batch_id: null,
                rejection_reason: "DONOR_RESERVE",
                detail: "Donor below reserve horizon",
              },
              {
                from_facility_id: "FAC-B",
                to_facility_id: "FAC-A",
                medicine_id: "MED-AMX",
                batch_id: "BAT-9",
                rejection_reason: "INSUFFICIENT_SHELF_LIFE",
                detail: "Less than 7d left on arrival",
              },
            ],
          }),
        );
      }
      if (url.includes("/api/v1/redistribution/workflows") || url.includes("/api/v1/workflows")) {
        if (url.includes("/WF-")) {
          if (failAction) {
            return Promise.reject("string-error");
          }
          return Promise.resolve(okJson({ updated: true }));
        }
        return Promise.resolve(okJson({ items: wfSet, total: wfSet.length }));
      }
      if (url.includes("/explanations") || url.includes("/explain") || url.includes("/reasoning")) {
        return Promise.resolve(
          okJson({
            depth: "DETAILED",
            explanation: {
              explanation_id: "EXP-1",
              explanation_type: "REDISTRIBUTION",
              recommendation_id: "PROP-2",
              explanation_status: "COMPLETE",
              generated_at_snapshot: "2026-05-01",
              generation_method: "deterministic",
              title: "Donor Protection Rationale",
              executive_summary: "Safe donor reserve maintained",
              why_it_was_flagged: "Donor buffer remains healthy.",
              confidence_status: "HIGH",
              plain_language_explanation: "Transfer meets guardrails.",
              technical_explanation: "Reserve check passed.",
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
      }
      console.warn("UNMATCHED_URL:", url);
      return Promise.resolve(okJson({}));
    });

    renderRedistribution("SUPPLY_MANAGER");
    expect(await screen.findByText(/Engine busy/i)).toBeInTheDocument();

    failInitial = false;
    fireEvent.click(screen.getByRole("button", { name: /Retry/i }));
    expect(await screen.findByText(/Donor Safety Guardrail/i)).toBeInTheDocument();
    expect(screen.getByText(/Evaluated & Rejected Candidates/i)).toBeInTheDocument();

    // Inspect second proposal + open Module 05 evidence drawer + close
    const inspectBtns = screen.getAllByRole("button", { name: "Inspect" });
    fireEvent.click(inspectBtns[1]);
    expect(await screen.findByText(/FAC-A → FAC-C \(MED-AMX\)/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Open Module 05 Evidence" }));
    expect(await screen.findByText("Donor Protection Rationale")).toBeInTheDocument();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: /Close/i }));

    // Queue failure (ApiClientError) then success -> reload shrinks proposals so selectedProposal fallback triggers
    failQueue = true;
    fireEvent.click(screen.getByRole("button", { name: "Queue" }));
    expect(await screen.findByText(/Queue failed/i)).toBeInTheDocument();

    failQueue = false;
    proposalSet = [sampleProposals[0]];
    fireEvent.click(screen.getByRole("button", { name: "Queue" }));
    expect(await screen.findByText(/queued for Module 06 approval review/i)).toBeInTheDocument();

    // Reject flow: open, try empty reason warning, change category, cancel, reopen, fail string error, then succeed
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm reject" }));
    expect(screen.getByText(/Enter an auditable rationale/i)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Rejection Category (Required)"), {
      target: { value: "EXPIRED_BATCH" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));

    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    fireEvent.change(screen.getByLabelText("Auditable Decision Reason (Required)"), {
      target: { value: "Cold chain alert" },
    });
    const actionSpy = vi
      .spyOn(api.redistribution, "actionWorkflow")
      .mockRejectedValueOnce("string-error");
    fireEvent.click(screen.getByRole("button", { name: "Confirm reject" }));
    expect(await screen.findByText(/Action could not be completed/i)).toBeInTheDocument();
    actionSpy.mockRestore();

    fireEvent.click(screen.getByRole("button", { name: "Confirm reject" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    // Approve + Dispatch + Complete Delivery
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    fireEvent.change(screen.getByLabelText("Auditable Decision Reason (Required)"), {
      target: { value: "Approved urgent need" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm approve" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: "Mark Dispatched" }));
    fireEvent.change(screen.getByLabelText("Auditable Decision Reason (Required)"), {
      target: { value: "Truck departed" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm dispatch" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: "Complete Delivery" }));
    fireEvent.change(screen.getByLabelText("Auditable Decision Reason (Required)"), {
      target: { value: "Signed by clinic" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm complete" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    // Viewer RBAC sees UnauthorisedState banner + AbortError on unmount
    vi.restoreAllMocks();
    invalidateApiCache();
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(
          okJson({ id: "U-V", username: "viewer", role: "VIEWER", assigned_facility_id: null, is_active: true }),
        );
      }
      return Promise.reject(new DOMException("aborted", "AbortError"));
    });
    const { unmount } = renderRedistribution("VIEWER");
    expect(await screen.findByText(/Approve or Reject Transfer Workflows/i)).toBeInTheDocument();
    unmount();
  });

  it("covers LoginPage validation, errors, dialogs, and Explore MedSupply Demo multi-role portals", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    let portalMode: "ok" | "api_err" | "net_err" = "ok";
    let loginMode: "ok" | "api_err" | "net_err" = "ok";

    fetchMock.mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve(errJson("UNAUTHORIZED", "Not signed in", 401));
      }
      if (url.includes("/api/v1/auth/demo-config")) {
        return Promise.resolve(
          okJson({
            demo_mode: true,
            environment_badge: "DEMO SANDBOX",
            portals: [
              {
                role: "DEMO_ADMIN",
                title: "Administrator / Auditor",
                job_title: "Regional System Administrator — Demo",
                description: "Manage users and inspect audit records",
                landing_route: "/approvals",
              },
              {
                role: "DEMO_SUPPLY_MANAGER",
                title: "Supply Manager",
                job_title: "Network Coordinator — Demo",
                description: "Orchestrate redistribution",
                landing_route: "/",
              },
            ],
          }),
        );
      }
      if (url.includes("/api/v1/auth/demo-access")) {
        if (portalMode === "api_err") {
          return Promise.resolve(errJson("DEMO_LIMIT", "Rate limited", 429));
        }
        if (portalMode === "net_err") {
          return Promise.reject(new TypeError("Network offline"));
        }
        return Promise.resolve(
          okJson({
            username: "demo_admin_ephem",
            password: "TempPass!99",
            role: "DEMO_ADMIN",
            display_name: "Demo Admin",
            assigned_facility_id: "FAC-A",
            environment_badge: "SANDBOX",
            expires_at: new Date(Date.now() + 900_000).toISOString(),
            regeneration_token: "REGEN-1",
            landing_route: "/approvals",
          }),
        );
      }
      if (url.includes("/api/v1/auth/login")) {
        if (loginMode === "api_err") {
          return Promise.resolve(errJson("INVALID_CREDS", "Bad credentials", 401));
        }
        if (loginMode === "net_err") {
          return Promise.reject(new TypeError("Network down"));
        }
        return Promise.resolve(
          okJson({
            user: {
              id: "U-DEMO",
              username: "demo_admin_ephem",
              role: "DEMO_ADMIN",
              assigned_facility_id: null,
              is_active: true,
            },
          }),
        );
      }
      console.warn("UNMATCHED_URL:", url);
      return Promise.resolve(okJson({}));
    });

    renderLogin();
    expect(await screen.findByText(/Explore MedSupply Demo/i)).toBeInTheDocument();

    // Form client validation: empty user -> clear error -> empty pass -> clear error
    const form = screen.getByRole("button", { name: "Continue" }).closest("form")!;
    fireEvent.submit(form);
    expect(screen.getByText("Enter your work email or username.")).toBeInTheDocument();

    const userInput = screen.getByLabelText("Work email or username");
    fireEvent.change(userInput, { target: { value: "admin" } });
    fireEvent.submit(form);
    expect(screen.getByText("Enter your password.")).toBeInTheDocument();

    const passInput = document.getElementById("login-password") as HTMLInputElement;
    fireEvent.change(passInput, { target: { value: "secret" } });
    fireEvent.click(screen.getByRole("button", { name: "Show password" }));
    expect(passInput.type).toBe("text");
    fireEvent.click(screen.getByRole("button", { name: "Hide password" }));
    fireEvent.click(screen.getByLabelText("Remember me"));

    // Login ApiClientError (via BAD_CREDS and network reject wrapped by client)
    loginMode = "api_err";
    fireEvent.submit(form);
    expect(await screen.findByText(/Bad credentials \(INVALID_CREDS\)/i)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Continue" })).not.toBeDisabled());

    loginMode = "net_err";
    fireEvent.submit(form);
    await waitFor(() =>
      expect(screen.getAllByRole("alert").map((e) => e.textContent).join("|")).toMatch(/NETWORK|Unable|connectivity/i),
    );
    await waitFor(() => expect(screen.getByRole("button", { name: "Continue" })).not.toBeDisabled());

    // Quick View demo access toggle inside card
    fireEvent.click(screen.getByRole("button", { name: /View demo access/i }));
    expect(await screen.findByRole("button", { name: /Hide demo access/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Hide demo access/i }));

    // Forgot password dialog open & close
    fireEvent.click(screen.getByRole("button", { name: /Forgot password/i }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    const forgotDialog = screen.getByRole("dialog");
    fireEvent.click(within(forgotDialog).getByRole("button", { name: /Close/i }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    // Portal generation errors (ApiClientError & non-ApiClientError)
    portalMode = "api_err";
    fireEvent.click(
      screen.getByRole("button", { name: "Generate demo credentials for Administrator / Auditor" }),
    );
    expect(await screen.findByText(/Rate limited/i)).toBeInTheDocument();

    const demoSpy = vi.spyOn(api.auth, "requestDemoAccess").mockRejectedValueOnce(new Error("Down"));
    fireEvent.click(
      screen.getByRole("button", { name: "Generate demo credentials for Supply Manager" }),
    );
    expect(
      await screen.findByText(/Temporary portal credentials could not be provisioned/i),
    ).toBeInTheDocument();
    demoSpy.mockRestore();

    // Portal generate success -> show/hide pass, copy user/pass, regenerate
    portalMode = "ok";
    fireEvent.click(
      screen.getByRole("button", { name: "Generate demo credentials for Administrator / Auditor" }),
    );
    expect(await screen.findByText("demo_admin_ephem")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Show password for Administrator / Auditor" }));
    expect(screen.getByText("TempPass!99")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Hide password for Administrator / Auditor" }));
    fireEvent.click(screen.getByRole("button", { name: "Copy username for Administrator / Auditor" }));
    fireEvent.click(screen.getByRole("button", { name: "Copy password for Administrator / Auditor" }));
    fireEvent.click(screen.getByRole("button", { name: "Regenerate credentials" }));
    await waitFor(() => expect(screen.getByText("demo_admin_ephem")).toBeInTheDocument());

    // Portal login failure branches then success
    loginMode = "api_err";
    fireEvent.click(screen.getByRole("button", { name: "Enter this portal" }));
    expect(await screen.findByText(/Portal login rejected \(INVALID_CREDS\)/i)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Enter this portal" })).not.toBeDisabled());

    loginMode = "net_err";
    fireEvent.click(screen.getByRole("button", { name: "Enter this portal" }));
    expect(await screen.findByText(/Portal login rejected/i)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Enter this portal" })).not.toBeDisabled());

    loginMode = "ok";
    fireEvent.click(screen.getByRole("button", { name: "Enter this portal" }));
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining("/api/v1/auth/login"),
        expect.objectContaining({ method: "POST" }),
      ),
    );
  });
});
