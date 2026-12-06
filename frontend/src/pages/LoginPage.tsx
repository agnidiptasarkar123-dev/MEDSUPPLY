import { useState, type FormEvent } from "react";
import { Moon, ShieldCheck, Sun } from "lucide-react";
import { ApiClientError } from "../api/client";
import { BrandEmblem } from "../components/illustrations/EmptyIllustrations";
import {
  Button,
  Chip,
  GlassSurface,
  Input,
  Surface,
} from "../components/primitives";
import { useAuth } from "../context/AuthContext";
import { useTheme } from "../context/ThemeContext";

export function LoginPage() {
  const { login, sessionExpiredMessage, clearSessionExpiredMessage } =
    useAuth();
  const { theme, toggleTheme } = useTheme();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setErrorMsg(null);
    clearSessionExpiredMessage();
    setSubmitting(true);
    try {
      await login(username.trim(), password);
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.message} (${err.code})`);
      } else {
        setErrorMsg("Unable to sign in cleanly. Verify API connectivity.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="login-stage">
      <GlassSurface level="raised" heroShape className="login-panel">
        <div className="stack-md">
          <div className="flex-between">
            <div className="flex-row" style={{ gap: "12px" }}>
              <BrandEmblem />
              <div>
                <span className="eyebrow">Calm Clinical Instrument</span>
                <h1 className="type-page-title">MedSupply</h1>
              </div>
            </div>
            <Button
              size="sm"
              type="button"
              onClick={toggleTheme}
              aria-pressed={theme === "dark"}
            >
              {theme === "light" ? (
                <>
                  <Moon size={15} aria-hidden="true" />
                  <span>Dusk</span>
                </>
              ) : (
                <>
                  <Sun size={15} aria-hidden="true" />
                  <span>Dawn</span>
                </>
              )}
            </Button>
          </div>

          <p className="type-body-sm" style={{ margin: 0 }}>
            Explainable Regional Medicine Supply Intelligence. Authenticate to
            inspect deterministic stockout forecasts, expiry alerts, transfer
            proposals, and audit-backed approval queues.
          </p>

          {sessionExpiredMessage && (
            <div
              role="alert"
              className="card-inner"
              style={{
                background: "var(--status-high-bg)",
                color: "var(--status-high-fg)",
                border: "1px solid var(--status-high-border)",
              }}
            >
              {sessionExpiredMessage}
            </div>
          )}

          {errorMsg && (
            <div
              role="alert"
              className="card-inner"
              style={{
                background: "var(--status-critical-bg)",
                color: "var(--status-critical-fg)",
                border: "1px solid var(--status-critical-border)",
              }}
            >
              {errorMsg}
            </div>
          )}

          <form onSubmit={(ev) => void handleSubmit(ev)} className="stack-md">
            <Input
              id="login-username"
              name="username"
              label="Coordinator or Staff Username"
              type="text"
              autoComplete="username"
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="e.g. supply_manager"
            />

            <Input
              id="login-password"
              name="password"
              label="Password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />

            <Button
              type="submit"
              variant="primary"
              disabled={submitting}
              style={{ width: "100%" }}
            >
              {submitting ? "Verifying credentials..." : "Sign in to Workspace"}
            </Button>
          </form>

          <Surface variant="subtle" padding="sm">
            <div
              className="flex-row"
              style={{ gap: "8px", marginBottom: "6px" }}
            >
              <ShieldCheck size={15} aria-hidden="true" />
              <span className="eyebrow">Server-Enforced Session Security</span>
            </div>
            <p className="type-body-sm" style={{ margin: 0, fontSize: "12px" }}>
              HttpOnly JWT cookies, CSRF double-submit verification, role-based
              facility scoping, and tamper-evident audit logging active. All
              operational figures reflect simulated demo data.
            </p>
            <div className="flex-row" style={{ marginTop: "8px" }}>
              <Chip tone="neutral">Simulated Demo Dataset</Chip>
              <Chip tone="accent">WCAG 2.2 AA Verified</Chip>
            </div>
          </Surface>
        </div>
      </GlassSurface>
    </main>
  );
}
