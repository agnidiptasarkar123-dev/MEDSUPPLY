import { useEffect, useState, type FormEvent } from "react";
import {
  Check,
  Copy,
  Eye,
  EyeOff,
  KeyRound,
  RefreshCw,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { ApiClientError } from "../api/client";
import { api } from "../api/endpoints";
import { MedSupplyLogo } from "../components/brand/MedSupplyBrand";
import { LoginHeroIllustration } from "../components/illustrations/LoginHeroIllustration";
import { RegistrationDialog } from "../components/RegistrationDialog";
import {
  Button,
  Checkbox,
  Chip,
  Dialog,
  IconButton,
  Input,
} from "../components/primitives";
import { useAuth } from "../context/AuthContext";
import type {
  DemoAccessCredentialsData,
  DemoConfigData,
  UserRole,
} from "../types/api";
import {
  formatDisplayDateTime,
  formatRemainingMinutes,
} from "../utils/datetime";

export function LoginPage() {
  const { login, sessionExpiredMessage, clearSessionExpiredMessage } =
    useAuth();

  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [rememberMe, setRememberMe] = useState(false);
  const [fieldErrorUser, setFieldErrorUser] = useState<string | undefined>();
  const [fieldErrorPass, setFieldErrorPass] = useState<string | undefined>();
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const [forgotOpen, setForgotOpen] = useState(false);
  const [requestAccessOpen, setRequestAccessOpen] = useState(false);

  // Quick demo preview inside card (kept intact alongside 4 unified role portals)
  const [demoConfig, setDemoConfig] = useState<DemoConfigData | null>(null);
  const [demoExpanded, setDemoExpanded] = useState(false);
  const [demoLoading, setDemoLoading] = useState(false);
  const [demoCreds, setDemoCreds] = useState<DemoAccessCredentialsData | null>(
    null,
  );
  const [showDemoPass, setShowDemoPass] = useState(false);
  const [demoError, setDemoError] = useState<string | null>(null);
  const [copiedField, setCopiedField] = useState<string | null>(null);

  // Unified multi-portal demo state (independent ephemeral sandbox per role card)
  const [portalCreds, setPortalCreds] = useState<
    Partial<Record<UserRole, DemoAccessCredentialsData>>
  >({});
  const [portalLoading, setPortalLoading] = useState<
    Partial<Record<UserRole, boolean>>
  >({});
  const [portalShowPass, setPortalShowPass] = useState<
    Partial<Record<UserRole, boolean>>
  >({});
  const [portalErrors, setPortalErrors] = useState<
    Partial<Record<UserRole, string | null>>
  >({});
  const [activePortalRole, setActivePortalRole] = useState<UserRole | null>(
    null,
  );

  useEffect(() => {
    const ctrl = new AbortController();
    api.auth
      .demoConfig(ctrl.signal)
      .then((res) => setDemoConfig(res.data))
      .catch(() => setDemoConfig(null));
    return () => ctrl.abort();
  }, []);

  const handleSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (submitting) return;
    setErrorMsg(null);
    setFieldErrorUser(undefined);
    setFieldErrorPass(undefined);
    clearSessionExpiredMessage();

    const trimmedUser = username.trim();
    if (!trimmedUser) {
      setFieldErrorUser("Enter your work email or username.");
      return;
    }
    if (!password) {
      setFieldErrorPass("Enter your password.");
      return;
    }

    setSubmitting(true);
    try {
      await login(trimmedUser, password, rememberMe);
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.message} (${err.code})`);
      } else {
        setErrorMsg("Unable to authenticate. Verify API connectivity.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  const fetchDemoCredentials = async () => {
    setDemoLoading(true);
    setDemoError(null);
    try {
      const res = await api.auth.requestDemoAccess(
        "DEMO_REVIEWER",
        demoCreds?.regeneration_token ?? null,
      );
      setDemoCreds(res.data);
      setShowDemoPass(false);
    } catch (err) {
      setDemoError(
        err instanceof ApiClientError
          ? err.message
          : "Public demo credentials are temporarily unavailable.",
      );
    } finally {
      setDemoLoading(false);
    }
  };

  const handleToggleDemoPanel = () => {
    const next = !demoExpanded;
    setDemoExpanded(next);
    if (next && !demoCreds && !demoLoading) {
      void fetchDemoCredentials();
    }
  };

  const handleEnterDemoWorkspace = async () => {
    if (!demoCreds || submitting) return;
    setSubmitting(true);
    setErrorMsg(null);
    clearSessionExpiredMessage();
    try {
      await login(
        demoCreds.username,
        demoCreds.password,
        false,
        demoCreds.landing_route ?? "/",
      );
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(
          `Demo sign-in failed (${err.code}). Regenerate temporary credentials below.`,
        );
      } else {
        setErrorMsg("Unable to sign into demo workspace.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  const generatePortalCredentials = async (
    role: UserRole,
    regenerate = false,
  ) => {
    setPortalLoading((prev) => ({ ...prev, [role]: true }));
    setPortalErrors((prev) => ({ ...prev, [role]: null }));
    try {
      const prevRegenToken = regenerate
        ? (portalCreds[role]?.regeneration_token ?? null)
        : null;
      const res = await api.auth.requestDemoAccess(role, prevRegenToken);
      setPortalCreds((prev) => ({ ...prev, [role]: res.data }));
      setPortalShowPass((prev) => ({ ...prev, [role]: false }));
      setActivePortalRole(role);
    } catch (err) {
      setPortalErrors((prev) => ({
        ...prev,
        [role]:
          err instanceof ApiClientError
            ? err.message
            : "Temporary portal credentials could not be provisioned.",
      }));
    } finally {
      setPortalLoading((prev) => ({ ...prev, [role]: false }));
    }
  };

  const enterRolePortal = async (cred: DemoAccessCredentialsData) => {
    if (submitting) return;
    setSubmitting(true);
    setErrorMsg(null);
    clearSessionExpiredMessage();
    try {
      await login(
        cred.username,
        cred.password,
        false,
        cred.landing_route ?? "/",
      );
    } catch (err) {
      setPortalErrors((prev) => ({
        ...prev,
        [cred.role]:
          err instanceof ApiClientError
            ? `Portal login rejected (${err.code}). Click Regenerate credentials.`
            : "Unable to enter role portal.",
      }));
    } finally {
      setSubmitting(false);
    }
  };

  const copyText = async (val: string, kind: string) => {
    try {
      await navigator.clipboard.writeText(val);
      setCopiedField(kind);
      window.setTimeout(() => setCopiedField(null), 2000);
    } catch {
      // Fallback: no clipboard access cleanly ignored
    }
  };

  return (
    <main className="login-split-stage">
      <div className="login-split-shell">
        {/* Left Atmospheric Brand & Editorial Clinical Supply Illustration */}
        <section
          aria-label="MedSupply platform overview"
          className="login-left-panel"
        >
          <MedSupplyLogo tone="on-dark" markSize={46} />

          <div className="stack-sm">
            <h1
              style={{
                fontFamily: "var(--font-display)",
                fontSize: "clamp(1.75rem, 3vw, 2.55rem)",
                fontWeight: 600,
                lineHeight: 1.15,
                margin: 0,
                color: "var(--login-ink)",
                maxWidth: "18ch",
              }}
            >
              Resilient availability across every clinical node.
            </h1>
            <p
              style={{
                margin: 0,
                color: "var(--login-ink-muted)",
                maxWidth: "46ch",
                fontSize: "var(--text-base)",
                lineHeight: 1.55,
              }}
            >
              Deterministic stockout forecasting, FEFO expiry protection,
              donor-safe redistribution, and audit-backed operational planning
              for healthcare networks.
            </p>
          </div>

          <div className="login-hero-media">
            <LoginHeroIllustration />
          </div>
        </section>

        {/* Right Translucent Glass Coordinator Login Panel */}
        <section aria-label="Coordinator sign in" className="login-right-col">
          <div className="login-glass-panel stack-md">
            <div className="flex-between">
              <MedSupplyLogo tone="on-dark" markSize={34} />
              <Chip tone="accent">Protected Session</Chip>
            </div>

            <div>
              <h2
                style={{
                  fontFamily: "var(--font-display)",
                  fontSize: "var(--text-xl)",
                  fontWeight: 600,
                  margin: 0,
                  color: "var(--login-ink)",
                }}
              >
                Coordinator access
              </h2>
              <p
                style={{
                  margin: "4px 0 0",
                  color: "var(--login-ink-muted)",
                  fontSize: "var(--text-sm)",
                }}
              >
                Sign in to manage medicine availability
              </p>
            </div>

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
                label="Work email or username"
                type="text"
                autoComplete="username"
                required
                value={username}
                errorText={fieldErrorUser}
                onChange={(e) => {
                  setUsername(e.target.value);
                  if (fieldErrorUser) setFieldErrorUser(undefined);
                }}
                placeholder="coordinator@facility.org or username"
              />

              <div className="ms-field">
                <label htmlFor="login-password">Password</label>
                <div style={{ position: "relative" }}>
                  <input
                    id="login-password"
                    name="password"
                    type={showPassword ? "text" : "password"}
                    autoComplete="current-password"
                    required
                    className="ms-control"
                    style={{ paddingRight: "48px" }}
                    aria-invalid={Boolean(fieldErrorPass)}
                    value={password}
                    onChange={(e) => {
                      setPassword(e.target.value);
                      if (fieldErrorPass) setFieldErrorPass(undefined);
                    }}
                  />
                  <button
                    type="button"
                    aria-label={
                      showPassword ? "Hide password" : "Show password"
                    }
                    aria-pressed={showPassword}
                    onClick={() => setShowPassword((v) => !v)}
                    className="ms-btn ms-btn-sm login-ghost-btn"
                    style={{
                      position: "absolute",
                      right: "6px",
                      top: "50%",
                      transform: "translateY(-50%)",
                      minHeight: "30px",
                      minWidth: "34px",
                      padding: "0 8px",
                    }}
                  >
                    {showPassword ? (
                      <EyeOff size={15} aria-hidden="true" />
                    ) : (
                      <Eye size={15} aria-hidden="true" />
                    )}
                  </button>
                </div>
                {fieldErrorPass && (
                  <span
                    role="alert"
                    style={{
                      fontSize: "var(--text-xs)",
                      color: "var(--status-critical-fg)",
                    }}
                  >
                    {fieldErrorPass}
                  </span>
                )}
              </div>

              <div className="flex-between">
                <Checkbox
                  id="login-remember"
                  label="Remember me"
                  checked={rememberMe}
                  onChange={setRememberMe}
                />
                <Button
                  size="sm"
                  type="button"
                  className="login-ghost-btn"
                  onClick={() => setForgotOpen(true)}
                >
                  Forgot password?
                </Button>
              </div>

              <Button
                type="submit"
                variant="primary"
                disabled={submitting}
                loading={submitting}
                style={{ width: "100%" }}
              >
                {submitting ? "Verifying session..." : "Continue"}
              </Button>
            </form>

            <div className="flex-between">
              <Button
                size="sm"
                type="button"
                className="login-ghost-btn"
                onClick={() => setRequestAccessOpen(true)}
              >
                Request an account
              </Button>

              {demoConfig?.demo_mode && (
                <Button
                  size="sm"
                  type="button"
                  className="login-ghost-btn"
                  aria-expanded={demoExpanded}
                  onClick={handleToggleDemoPanel}
                >
                  <Sparkles size={14} aria-hidden="true" />
                  <span>
                    {demoExpanded ? "Hide demo access" : "View demo access"}
                  </span>
                </Button>
              )}
            </div>

            {demoConfig?.demo_mode && demoExpanded && (
              <div
                className="card-inner stack-sm"
                style={{
                  background: "var(--surface-opaque)",
                  color: "var(--ink)",
                  border: "1px solid var(--border-control)",
                }}
              >
                <div className="flex-between">
                  <Chip tone="hypothetical">
                    {demoConfig.environment_badge}
                  </Chip>
                  <Button
                    size="sm"
                    type="button"
                    disabled={demoLoading}
                    onClick={() => void fetchDemoCredentials()}
                  >
                    <RefreshCw size={13} aria-hidden="true" />
                    <span>Regenerate</span>
                  </Button>
                </div>

                {demoLoading && (
                  <p className="type-body-sm" style={{ margin: 0 }}>
                    Provisioning short-lived isolated demo account...
                  </p>
                )}

                {demoError && (
                  <div
                    role="alert"
                    style={{ color: "var(--status-critical-fg)" }}
                  >
                    {demoError}
                  </div>
                )}

                {demoCreds && !demoLoading && (
                  <div className="stack-sm">
                    <div style={{ fontSize: "var(--text-sm)" }}>
                      <strong>{demoCreds.display_name}</strong>
                      <div
                        className="type-body-sm"
                        style={{ fontSize: "12px" }}
                      >
                        {demoCreds.job_title} · Role:{" "}
                        <span className="mono">{demoCreds.role}</span>
                      </div>
                    </div>

                    <div
                      className="flex-between card-inner surface-subtle"
                      style={{ padding: "8px 12px" }}
                    >
                      <div>
                        <span className="eyebrow">Temporary Username</span>
                        <code className="mono">{demoCreds.username}</code>
                      </div>
                      <IconButton
                        label="Copy demo username"
                        onClick={() =>
                          void copyText(demoCreds.username, "user")
                        }
                      >
                        {copiedField === "user" ? (
                          <Check size={14} aria-hidden="true" />
                        ) : (
                          <Copy size={14} aria-hidden="true" />
                        )}
                      </IconButton>
                    </div>

                    <div
                      className="flex-between card-inner surface-subtle"
                      style={{ padding: "8px 12px" }}
                    >
                      <div>
                        <span className="eyebrow">Temporary Password</span>
                        <code className="mono">
                          {showDemoPass
                            ? demoCreds.password
                            : "••••••••••••••••"}
                        </code>
                      </div>
                      <div className="flex-row">
                        <IconButton
                          label={
                            showDemoPass
                              ? "Hide demo password"
                              : "Show demo password"
                          }
                          aria-pressed={showDemoPass}
                          onClick={() => setShowDemoPass((v) => !v)}
                        >
                          {showDemoPass ? (
                            <EyeOff size={14} aria-hidden="true" />
                          ) : (
                            <Eye size={14} aria-hidden="true" />
                          )}
                        </IconButton>
                        <IconButton
                          label="Copy demo password"
                          onClick={() =>
                            void copyText(demoCreds.password, "pass")
                          }
                        >
                          {copiedField === "pass" ? (
                            <Check size={14} aria-hidden="true" />
                          ) : (
                            <Copy size={14} aria-hidden="true" />
                          )}
                        </IconButton>
                      </div>
                    </div>

                    <div className="flex-between" style={{ fontSize: "12px" }}>
                      <span className="type-body-sm">
                        Expires: {formatDisplayDateTime(demoCreds.expires_at)} (
                        {formatRemainingMinutes(demoCreds.expires_at)})
                      </span>
                    </div>

                    <Button
                      variant="primary"
                      type="button"
                      disabled={submitting}
                      onClick={() => void handleEnterDemoWorkspace()}
                      style={{ width: "100%" }}
                    >
                      Enter demo workspace
                    </Button>
                  </div>
                )}
              </div>
            )}

            <div
              className="flex-row"
              style={{
                borderTop: "1px solid var(--login-glass-border)",
                paddingTop: "12px",
                fontSize: "12px",
                color: "var(--login-ink-muted)",
              }}
            >
              <ShieldCheck size={14} aria-hidden="true" />
              <span>
                HttpOnly JWT cookies · Server-enforced CSRF &amp; facility RBAC
              </span>
            </div>
          </div>
        </section>
      </div>

      {demoConfig?.demo_mode &&
        demoConfig.portals &&
        demoConfig.portals.length > 0 && (
          <section
            aria-label="Explore MedSupply Demo"
            className="login-demo-section stack-md"
          >
            <div className="flex-between">
              <div>
                <span
                  className="eyebrow"
                  style={{ color: "var(--login-accent)" }}
                >
                  Unified Multi-Role Sandbox Portals
                </span>
                <h2
                  style={{
                    fontFamily: "var(--font-display)",
                    fontSize: "var(--text-xl)",
                    fontWeight: 600,
                    margin: "4px 0 0",
                    color: "var(--login-ink)",
                  }}
                >
                  Explore MedSupply Demo
                </h2>
                <p
                  style={{
                    margin: "4px 0 0",
                    color: "var(--login-ink-muted)",
                    fontSize: "var(--text-sm)",
                  }}
                >
                  Explore the platform using a temporary demo identity. Choose a
                  role to see how MedSupply works from that perspective.
                </p>
              </div>
              <Chip tone="hypothetical">{demoConfig.environment_badge}</Chip>
            </div>

            <div className="login-demo-grid">
              {demoConfig.portals.map((portal) => {
                const cred = portalCreds[portal.role];
                const isBusy = Boolean(portalLoading[portal.role]);
                const passVisible = Boolean(portalShowPass[portal.role]);
                const err = portalErrors[portal.role];
                const isActiveCard = activePortalRole === portal.role && cred;

                return (
                  <article
                    key={portal.role}
                    className="login-portal-card"
                    aria-label={`${portal.title} demo portal`}
                  >
                    <div className="flex-between">
                      <div>
                        <strong
                          style={{
                            fontSize: "var(--text-base)",
                            color: "var(--login-ink)",
                          }}
                        >
                          {portal.title}
                        </strong>
                        <div
                          style={{
                            fontSize: "var(--text-xs)",
                            color: "var(--login-accent)",
                            marginTop: "2px",
                          }}
                        >
                          {portal.job_title}
                        </div>
                      </div>
                      <Chip tone={isActiveCard ? "accent" : "neutral"}>
                        {isActiveCard ? "Active Ready" : portal.role}
                      </Chip>
                    </div>

                    <p
                      style={{
                        margin: 0,
                        fontSize: "var(--text-sm)",
                        color: "var(--login-ink-muted)",
                        lineHeight: 1.5,
                      }}
                    >
                      {portal.description}
                    </p>

                    {!cred ? (
                      <Button
                        type="button"
                        size="sm"
                        className="login-ghost-btn"
                        disabled={isBusy}
                        loading={isBusy}
                        aria-label={`Generate demo credentials for ${portal.title}`}
                        onClick={() =>
                          void generatePortalCredentials(portal.role, false)
                        }
                      >
                        <Sparkles size={14} aria-hidden="true" />
                        <span>
                          {isBusy
                            ? "Provisioning sandbox..."
                            : "Generate demo credentials"}
                        </span>
                      </Button>
                    ) : (
                      <div
                        className="card-inner stack-sm"
                        style={{
                          background: "var(--surface-opaque)",
                          color: "var(--ink)",
                          border: "1px solid var(--border-control)",
                        }}
                      >
                        <div className="flex-between">
                          <Chip tone="hypothetical">
                            {cred.environment_badge}
                          </Chip>
                          <Button
                            type="button"
                            size="sm"
                            disabled={isBusy}
                            onClick={() =>
                              void generatePortalCredentials(portal.role, true)
                            }
                          >
                            <RefreshCw size={13} aria-hidden="true" />
                            <span>Regenerate credentials</span>
                          </Button>
                        </div>

                        <div style={{ fontSize: "var(--text-xs)" }}>
                          <strong>{cred.display_name}</strong> · Role:{" "}
                          <span className="mono">{cred.role}</span>
                          {cred.assigned_facility_id && (
                            <> · Facility: {cred.assigned_facility_id}</>
                          )}
                        </div>

                        <div
                          className="flex-between card-inner surface-subtle"
                          style={{ padding: "6px 10px" }}
                        >
                          <div>
                            <span className="eyebrow">Username</span>
                            <code className="mono">{cred.username}</code>
                          </div>
                          <IconButton
                            label={`Copy username for ${portal.title}`}
                            onClick={() =>
                              void copyText(
                                cred.username,
                                `${portal.role}-user`,
                              )
                            }
                          >
                            {copiedField === `${portal.role}-user` ? (
                              <Check size={14} aria-hidden="true" />
                            ) : (
                              <Copy size={14} aria-hidden="true" />
                            )}
                          </IconButton>
                        </div>

                        <div
                          className="flex-between card-inner surface-subtle"
                          style={{ padding: "6px 10px" }}
                        >
                          <div>
                            <span className="eyebrow">Temporary Password</span>
                            <code className="mono">
                              {passVisible ? cred.password : "••••••••••••••••"}
                            </code>
                          </div>
                          <div className="flex-row">
                            <IconButton
                              label={
                                passVisible
                                  ? `Hide password for ${portal.title}`
                                  : `Show password for ${portal.title}`
                              }
                              aria-pressed={passVisible}
                              onClick={() =>
                                setPortalShowPass((p) => ({
                                  ...p,
                                  [portal.role]: !passVisible,
                                }))
                              }
                            >
                              {passVisible ? (
                                <EyeOff size={14} aria-hidden="true" />
                              ) : (
                                <Eye size={14} aria-hidden="true" />
                              )}
                            </IconButton>
                            <IconButton
                              label={`Copy password for ${portal.title}`}
                              onClick={() =>
                                void copyText(
                                  cred.password,
                                  `${portal.role}-pass`,
                                )
                              }
                            >
                              {copiedField === `${portal.role}-pass` ? (
                                <Check size={14} aria-hidden="true" />
                              ) : (
                                <Copy size={14} aria-hidden="true" />
                              )}
                            </IconButton>
                          </div>
                        </div>

                        <div
                          className="type-body-sm"
                          style={{ fontSize: "12px" }}
                        >
                          Expires: {formatDisplayDateTime(cred.expires_at)} (
                          {formatRemainingMinutes(cred.expires_at)})
                        </div>

                        <Button
                          type="button"
                          variant="primary"
                          disabled={submitting}
                          onClick={() => void enterRolePortal(cred)}
                          style={{ width: "100%" }}
                        >
                          Enter this portal
                        </Button>
                      </div>
                    )}

                    {err && (
                      <div
                        role="alert"
                        className="card-inner"
                        style={{
                          background: "var(--status-critical-bg)",
                          color: "var(--status-critical-fg)",
                        }}
                      >
                        {err}
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
          </section>
        )}

      <Dialog
        open={forgotOpen}
        onClose={() => setForgotOpen(false)}
        title="Password Assistance"
        subtitle="Account Recovery Protocol"
      >
        <div className="stack-sm">
          <div className="flex-row">
            <KeyRound size={16} aria-hidden="true" />
            <strong>Administrator-verified rotation required</strong>
          </div>
          <p className="type-body-sm" style={{ margin: 0 }}>
            For supply-chain governance security, passwords cannot be self-reset
            unauthenticated. Contact your regional MedSupply Administrator to
            issue a rotated Argon2id credential and invalidate prior tokens.
          </p>
        </div>
      </Dialog>

      <RegistrationDialog
        open={requestAccessOpen}
        onClose={() => setRequestAccessOpen(false)}
      />
    </main>
  );
}
