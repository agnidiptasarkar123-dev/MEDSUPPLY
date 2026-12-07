import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

function okJson(data: unknown) {
  return new Response(
    JSON.stringify({ success: true, data, request_id: "REQ-LM" }),
    { status: 200, headers: { "Content-Type": "application/json" } },
  );
}

describe("LoginPage mocked AuthContext & slow submit edges", () => {
  beforeEach(() => {
    vi.resetModules();
    vi.restoreAllMocks();
  });

  it("covers LoginPage non-ApiClientError catches, double-submit guards, sessionExpiredMessage banner, copy success, and undefined landing_route", async () => {
    let loginResolver: (() => void) | null = null;
    const loginMock = vi.fn();
    const clearExpiredMock = vi.fn();

    vi.doMock("../context/AuthContext", () => ({
      useAuth: () => ({
        user: null,
        loading: false,
        sessionExpiredMessage: "Your clinical session timed out. Sign in again.",
        clearSessionExpiredMessage: clearExpiredMock,
        login: loginMock,
        logout: vi.fn(),
        refreshSession: vi.fn(),
        consumePendingLandingRoute: vi.fn(),
      }),
    }));

    Object.assign(navigator, {
      clipboard: { writeText: vi.fn().mockResolvedValue(undefined) },
    });

    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/auth/demo-config")) {
        return Promise.resolve(
          okJson({
            demo_mode: true,
            environment_badge: "DEMO",
            portals: [
              {
                role: "DEMO_VIEWER",
                title: "Viewer / Auditor",
                job_title: "Clinical Reviewer",
                description: "Read only",
                landing_route: null,
              },
            ],
          }),
        );
      }
      if (url.includes("/api/v1/auth/demo-access")) {
        return Promise.resolve(
          okJson({
            username: "demo_v1",
            password: "DemoPass!1",
            role: "DEMO_VIEWER",
            display_name: "Demo Viewer",
            assigned_facility_id: null,
            environment_badge: "DEMO",
            expires_at: new Date(Date.now() + 600_000).toISOString(),
            regeneration_token: "REG-V1",
            landing_route: null,
          }),
        );
      }
      return Promise.resolve(okJson({}));
    });

    const { ApiClientError } = await import("../api/client");
    const { LoginPage } = await import("../pages/LoginPage");
    render(
      <MemoryRouter>
        <LoginPage />
      </MemoryRouter>,
    );

    expect(screen.getByText(/Your clinical session timed out/i)).toBeInTheDocument();

    // Non-ApiClientError on form submit
    loginMock.mockRejectedValueOnce(new Error("Unexpected crash"));
    fireEvent.change(screen.getByLabelText("Work email or username"), { target: { value: "admin" } });
    fireEvent.change(document.getElementById("login-password")!, { target: { value: "SecretPass!" } });
    const form = screen.getByRole("button", { name: "Continue" }).closest("form")!;
    fireEvent.submit(form);
    expect(await screen.findByText(/Unable to authenticate\. Verify API connectivity/i)).toBeInTheDocument();

    // Double submit while pending (line 91)
    loginMock.mockImplementationOnce(
      () =>
        new Promise<void>((res) => {
          loginResolver = res;
        }),
    );
    fireEvent.submit(form);
    fireEvent.submit(form);
    expect(loginMock).toHaveBeenCalledTimes(2);
    loginResolver!();
    await waitFor(() => expect(screen.getByRole("button", { name: "Continue" })).not.toBeDisabled());

    // Quick demo panel: copy success, ApiClientError & non-ApiClientError on enterDemoWorkspace, undefined landing_route, double-click guard (line 151)
    fireEvent.click(await screen.findByRole("button", { name: /View demo access/i }));
    expect(await screen.findByText("demo_v1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Copy demo username" }));
    fireEvent.click(screen.getByRole("button", { name: "Copy demo password" }));

    loginMock.mockRejectedValueOnce(new ApiClientError(401, "DEMO_EXPIRED", "Expired", "REQ-1"));
    fireEvent.click(screen.getByRole("button", { name: "Enter demo workspace" }));
    expect(await screen.findByText(/Demo sign-in failed \(DEMO_EXPIRED\)/i)).toBeInTheDocument();

    loginMock.mockRejectedValueOnce(new Error("Offline"));
    fireEvent.click(screen.getByRole("button", { name: "Enter demo workspace" }));
    expect(await screen.findByText(/Unable to sign into demo workspace/i)).toBeInTheDocument();

    loginMock.mockImplementationOnce(
      () =>
        new Promise<void>((res) => {
          loginResolver = res;
        }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Enter demo workspace" }));
    fireEvent.click(screen.getByRole("button", { name: "Enter demo workspace" }));
    loginResolver!();
    await waitFor(() => expect(screen.getByRole("button", { name: "Enter demo workspace" })).not.toBeDisabled());

    // Portal card: copy success, non-ApiClientError & undefined landing_route + double-click guard (203)
    fireEvent.click(screen.getByRole("button", { name: "Generate demo credentials for Viewer / Auditor" }));
    const portalCopyUser = await screen.findByRole("button", { name: "Copy username for Viewer / Auditor" });
    fireEvent.click(portalCopyUser);

    loginMock.mockRejectedValueOnce(new Error("Portal down"));
    fireEvent.click(screen.getByRole("button", { name: "Enter this portal" }));
    expect(await screen.findByText(/Unable to enter role portal/i)).toBeInTheDocument();

    loginMock.mockImplementationOnce(
      () =>
        new Promise<void>((res) => {
          loginResolver = res;
        }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Enter this portal" }));
    fireEvent.click(screen.getByRole("button", { name: "Enter this portal" }));
    loginResolver!();

    vi.doUnmock("../context/AuthContext");
  });
});
