import { useEffect, useState, type FormEvent } from "react";
import { KeyRound, RotateCcw, Save, UserPlus } from "lucide-react";
import { api } from "../api/endpoints";
import { UnauthorisedState } from "../components/UnauthorisedState";
import {
  Button,
  Chip,
  Dialog,
  ErrorState,
  GlassSurface,
  Input,
  PageContainer,
  SectionHeader,
  Select,
  Skeleton,
  StatusBadge,
  Surface,
  Table,
  useToast,
} from "../components/primitives";
import { useAuth } from "../context/AuthContext";
import { useTheme } from "../context/ThemeContext";
import type {
  PlatformSettingsConfig,
  PlatformSettingsView,
  UserPublicView,
  UserRole,
} from "../types/api";

export default function SettingsPage() {
  const { user, refreshSession } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const { pushToast } = useToast();

  const [settingsView, setSettingsView] = useState<PlatformSettingsView | null>(
    null,
  );
  const [formCfg, setFormCfg] = useState<PlatformSettingsConfig | null>(null);
  const [usersList, setUsersList] = useState<UserPublicView[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [saving, setSaving] = useState(false);

  const [resetConfirmOpen, setResetConfirmOpen] = useState(false);

  // Change own password
  const [currPass, setCurrPass] = useState("");
  const [newPass, setNewPass] = useState("");

  // Create new staff user (Admin only)
  const [newUsername, setNewUsername] = useState("");
  const [newUserPass, setNewUserPass] = useState("");
  const [newUserRole, setNewUserRole] = useState<UserRole>("PHARMACIST");
  const [newUserFac, setNewUserFac] = useState("FAC-A");

  const isDemoAdmin = user?.role === "DEMO_ADMIN";
  const isAdmin = user?.role === "ADMIN" || isDemoAdmin;
  const canEditSettings = user?.role === "ADMIN";

  const loadSettings = () => {
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);

    const calls: [
      ReturnType<typeof api.settings.get>,
      Promise<{ data: { items: UserPublicView[]; total: number } }> | null,
    ] = [
      api.settings.get(ctrl.signal),
      isAdmin ? api.users.list(ctrl.signal) : null,
    ];

    Promise.all([calls[0], calls[1] ?? Promise.resolve(null)])
      .then(([setRes, usrRes]) => {
        setSettingsView(setRes.data);
        setFormCfg(setRes.data.settings);
        if (usrRes) {
          setUsersList(usrRes.data.items);
        }
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err);
      })
      .finally(() => setLoading(false));

    return () => ctrl.abort();
  };

  useEffect(() => {
    return loadSettings();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAdmin]);

  const handleSaveSettings = async (ev: FormEvent) => {
    ev.preventDefault();
    if (!formCfg || !settingsView) return;
    setSaving(true);
    try {
      const res = await api.settings.update(formCfg, settingsView.version);
      setSettingsView(res.data);
      setFormCfg(res.data.settings);
      pushToast(
        "Platform engine configuration saved and version incremented.",
        "success",
      );
    } catch (err) {
      pushToast(
        err instanceof Error ? err.message : "Failed to save configuration.",
        "error",
      );
    } finally {
      setSaving(false);
    }
  };

  const handleResetSeed = async () => {
    setSaving(true);
    try {
      await api.settings.resetSimulator();
      setResetConfirmOpen(false);
      pushToast(
        "Regional demonstration state reset to authoritative baseline seed.",
        "success",
      );
      loadSettings();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Reset failed.", "error");
    } finally {
      setSaving(false);
    }
  };

  const handlePasswordChange = async (ev: FormEvent) => {
    ev.preventDefault();
    try {
      await api.auth.changePassword(currPass, newPass);
      setCurrPass("");
      setNewPass("");
      pushToast(
        "Password updated and session token version rotated.",
        "success",
      );
      await refreshSession();
    } catch (err) {
      pushToast(
        err instanceof Error ? err.message : "Password change rejected.",
        "error",
      );
    }
  };

  const handleCreateUser = async (ev: FormEvent) => {
    ev.preventDefault();
    try {
      await api.users.create({
        username: newUsername.trim(),
        password: newUserPass,
        role: newUserRole,
        assigned_facility_id:
          newUserRole === "PHARMACIST" ? newUserFac || "FAC-A" : null,
      });
      setNewUsername("");
      setNewUserPass("");
      pushToast("User account provisioned securely.", "success");
      loadSettings();
    } catch (err) {
      pushToast(
        err instanceof Error ? err.message : "Unable to provision user.",
        "error",
      );
    }
  };

  return (
    <PageContainer>
      <GlassSurface level="base" heroShape>
        <SectionHeader
          asPageHeading
          title="Settings, Governance Parameters & Access"
          description="Tune deterministic forecasting/expiry/procurement horizons, switch Dawn/Dusk surface mode, update personal credentials, and administer RBAC facility accounts."
          actions={
            settingsView && (
              <div className="flex-row">
                <Chip tone="neutral">Config v{settingsView.version}</Chip>
                <Chip tone="accent">Seed #{settingsView.seed}</Chip>
              </div>
            )
          }
        />
      </GlassSurface>

      {loading && <Skeleton height={260} label="Loading configuration" />}
      {Boolean(error) && <ErrorState error={error} onRetry={loadSettings} />}

      {!loading && !error && settingsView && formCfg && (
        <div className="stack-lg">
          {/* Appearance & Preferences */}
          <Surface variant="opaque" padding="md">
            <div className="flex-between">
              <div>
                <h2 className="type-section-title">Interface Surface Theme</h2>
                <p className="type-body-sm" style={{ margin: "4px 0 0" }}>
                  Dawn Light uses alabaster stone surfaces with subtle warm
                  gradients; Dusk Dark uses mulberry & raised plum surfaces
                  calibrated for low-light clinical shifts.
                </p>
              </div>
              <Button
                variant="primary"
                onClick={toggleTheme}
                aria-pressed={theme === "dark"}
              >
                {theme === "light"
                  ? "Switch to Dusk Dark"
                  : "Switch to Dawn Light"}
              </Button>
            </div>
          </Surface>

          {/* Engine Configuration Parameters */}
          <Surface variant="opaque" padding="md">
            <form
              onSubmit={(ev) => void handleSaveSettings(ev)}
              className="stack-md"
            >
              <SectionHeader
                title="Deterministic Intelligence Parameters"
                description="Changes recompute forecasts, safety stocks, and order targets deterministically on next request."
              />

              {!canEditSettings && (
                <UnauthorisedState
                  feature="Modify Global Regional Configuration Parameters"
                  requiredRoles={["ADMIN"]}
                  currentRole={user?.role ?? "VIEWER"}
                />
              )}
              {isDemoAdmin && (
                <div
                  className="card-inner"
                  style={{
                    background: "var(--status-hypothetical-bg)",
                    color: "var(--status-hypothetical-fg)",
                    border: "1px dashed var(--status-hypothetical-border)",
                  }}
                >
                  <strong>Demo Admin Sandbox Mode:</strong> Production engine
                  parameters are locked. Use the User Directory below or reset
                  your isolated sandbox workspace.
                </div>
              )}

              <div className="form-grid">
                <Input
                  label="Forecast Horizon (Days)"
                  type="number"
                  min={7}
                  max={90}
                  disabled={!canEditSettings}
                  value={formCfg.forecast_horizon_days}
                  onChange={(ev) =>
                    setFormCfg({
                      ...formCfg,
                      forecast_horizon_days: Number(ev.target.value),
                    })
                  }
                />
                <Input
                  label="Smoothing Alpha"
                  type="number"
                  step="0.05"
                  min={0.05}
                  max={0.95}
                  disabled={!canEditSettings}
                  value={formCfg.smoothing_alpha}
                  onChange={(ev) =>
                    setFormCfg({
                      ...formCfg,
                      smoothing_alpha: Number(ev.target.value),
                    })
                  }
                />
                <Input
                  label="Expiry Watch Window (Days)"
                  type="number"
                  min={7}
                  max={180}
                  disabled={!canEditSettings}
                  value={formCfg.expiry_window_days}
                  onChange={(ev) =>
                    setFormCfg({
                      ...formCfg,
                      expiry_window_days: Number(ev.target.value),
                    })
                  }
                />
                <Input
                  label="Donor Protection Horizon (Days)"
                  type="number"
                  min={3}
                  max={60}
                  disabled={!canEditSettings}
                  value={formCfg.donor_protection_horizon_days}
                  onChange={(ev) =>
                    setFormCfg({
                      ...formCfg,
                      donor_protection_horizon_days: Number(ev.target.value),
                    })
                  }
                />
                <Input
                  label="Transfer Target Cover (Days)"
                  type="number"
                  min={3}
                  max={60}
                  disabled={!canEditSettings}
                  value={formCfg.target_cover_days}
                  onChange={(ev) =>
                    setFormCfg({
                      ...formCfg,
                      target_cover_days: Number(ev.target.value),
                    })
                  }
                />
                <Input
                  label="Safety Stock Z-Score"
                  type="number"
                  step="0.05"
                  min={0.5}
                  max={3.5}
                  disabled={!canEditSettings}
                  value={formCfg.safety_stock_z_score}
                  onChange={(ev) =>
                    setFormCfg({
                      ...formCfg,
                      safety_stock_z_score: Number(ev.target.value),
                    })
                  }
                />
              </div>

              {(canEditSettings || isDemoAdmin) && (
                <div className="flex-between">
                  {isAdmin ? (
                    <Button
                      type="button"
                      variant="danger"
                      onClick={() => setResetConfirmOpen(true)}
                    >
                      <RotateCcw size={15} aria-hidden="true" />
                      <span>
                        {isDemoAdmin
                          ? "Reset Isolated Demo Sandbox"
                          : "Reset Simulated Regional Baseline"}
                      </span>
                    </Button>
                  ) : (
                    <span />
                  )}
                  {canEditSettings && (
                    <Button type="submit" variant="primary" disabled={saving}>
                      <Save size={15} aria-hidden="true" />
                      <span>{saving ? "Saving..." : "Save Configuration"}</span>
                    </Button>
                  )}
                </div>
              )}
            </form>
          </Surface>

          {/* Personal Password Rotation */}
          <Surface variant="opaque" padding="md">
            <form
              onSubmit={(ev) => void handlePasswordChange(ev)}
              className="stack-md"
            >
              <SectionHeader
                title="Rotate Personal Password"
                description="Updating your password rotates your server-side token version across active sessions."
              />
              <div className="form-grid" style={{ alignItems: "end" }}>
                <Input
                  label="Current Password"
                  type="password"
                  required
                  value={currPass}
                  onChange={(ev) => setCurrPass(ev.target.value)}
                />
                <Input
                  label="New Password (Min 12 chars)"
                  type="password"
                  required
                  minLength={12}
                  value={newPass}
                  onChange={(ev) => setNewPass(ev.target.value)}
                />
                <div style={{ display: "flex", justifyContent: "flex-end" }}>
                  <Button type="submit">
                    <KeyRound size={15} aria-hidden="true" />
                    <span>Update Password</span>
                  </Button>
                </div>
              </div>
            </form>
          </Surface>

          {/* Admin RBAC Directory */}
          {isAdmin && (
            <Surface variant="opaque" padding="md">
              <div className="stack-md">
                <SectionHeader
                  title="User Provisioning & Facility Scoping (Admin)"
                  description="Manage least-privilege platform roles without exposing credential hashes."
                />
                <form
                  onSubmit={(ev) => void handleCreateUser(ev)}
                  className="form-grid"
                  style={{ alignItems: "end" }}
                >
                  <Input
                    label="New Username"
                    required
                    value={newUsername}
                    onChange={(ev) => setNewUsername(ev.target.value)}
                  />
                  <Input
                    label="Initial Password"
                    type="password"
                    required
                    minLength={12}
                    value={newUserPass}
                    onChange={(ev) => setNewUserPass(ev.target.value)}
                  />
                  <Select
                    label="Role"
                    value={newUserRole}
                    onChange={(ev) =>
                      setNewUserRole(ev.target.value as UserRole)
                    }
                  >
                    <option value="VIEWER">VIEWER</option>
                    <option value="PHARMACIST">PHARMACIST</option>
                    <option value="SUPPLY_MANAGER">SUPPLY_MANAGER</option>
                    {!isDemoAdmin && <option value="ADMIN">ADMIN</option>}
                  </Select>
                  {newUserRole === "PHARMACIST" && (
                    <Select
                      label="Assigned Facility"
                      value={newUserFac}
                      onChange={(ev) => setNewUserFac(ev.target.value)}
                    >
                      <option value="FAC-A">FAC-A</option>
                      <option value="FAC-B">FAC-B</option>
                      <option value="FAC-C">FAC-C</option>
                      <option value="FAC-D">FAC-D</option>
                    </Select>
                  )}
                  <Button type="submit" variant="primary">
                    <UserPlus size={15} aria-hidden="true" />
                    <span>Create Account</span>
                  </Button>
                </form>

                <Table label="Registered platform accounts">
                  <thead>
                    <tr>
                      <th scope="col">Username</th>
                      <th scope="col">Role</th>
                      <th scope="col">Facility Scope</th>
                      <th scope="col">Status</th>
                      <th scope="col">Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {usersList.map((u) => (
                      <tr key={u.id}>
                        <td>
                          <strong>{u.username}</strong>
                        </td>
                        <td>
                          <Chip tone="accent">{u.role}</Chip>
                        </td>
                        <td className="mono">
                          {u.assigned_facility_id ?? "ALL_FACILITIES"}
                        </td>
                        <td>
                          <StatusBadge
                            status={u.is_active ? "HEALTHY" : "REJECTED"}
                          />
                        </td>
                        <td>
                          <div
                            className="flex-row"
                            style={{ flexWrap: "wrap" }}
                          >
                            {u.id !== user?.id && u.role === "VIEWER" && (
                              <Button
                                size="sm"
                                onClick={() =>
                                  void api.users
                                    .updateRoleScope(u.id, {
                                      role: "PHARMACIST",
                                      assigned_facility_id: "FAC-B",
                                      expected_version: u.version,
                                    })
                                    .then(() => {
                                      pushToast(
                                        `Updated ${u.username} role to PHARMACIST (FAC-B).`,
                                        "success",
                                      );
                                      loadSettings();
                                    })
                                }
                              >
                                Assign Pharmacist (FAC-B)
                              </Button>
                            )}
                            <Button
                              size="sm"
                              disabled={u.id === user?.id}
                              onClick={() =>
                                void api.users
                                  .revokeSessions(
                                    u.id,
                                    "Admin initiated session revocation",
                                  )
                                  .then((res) => {
                                    pushToast(
                                      `Revoked ${res.data.sessions_revoked} active session(s) for ${u.username}.`,
                                      "info",
                                    );
                                    loadSettings();
                                  })
                              }
                            >
                              Revoke Sessions
                            </Button>
                            {u.is_active && (
                              <Button
                                size="sm"
                                disabled={u.id === user?.id}
                                onClick={() =>
                                  void api.users
                                    .toggleActive(u.id, false, u.version)
                                    .then(() => {
                                      pushToast(
                                        `Deactivated ${u.username}.`,
                                        "info",
                                      );
                                      loadSettings();
                                    })
                                }
                              >
                                Deactivate
                              </Button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              </div>
            </Surface>
          )}
        </div>
      )}

      <Dialog
        open={resetConfirmOpen}
        onClose={() => setResetConfirmOpen(false)}
        subtitle="Administrative Baseline Reset"
        title="Confirm Regional Simulation Reset"
      >
        <div className="stack-md">
          <p className="type-body-sm" style={{ margin: 0 }}>
            Resetting the simulated regional state restores canonical seeded
            inventories (`FAC-A` through `FAC-D`), re-synchronizes Module 01–09
            calculations, and preserves the immutable audit trail log.
          </p>
          <div className="flex-row" style={{ justifyContent: "flex-end" }}>
            <Button onClick={() => setResetConfirmOpen(false)}>Cancel</Button>
            <Button
              variant="danger"
              disabled={saving}
              onClick={() => void handleResetSeed()}
            >
              {saving ? "Resetting..." : "Confirm Baseline Reset"}
            </Button>
          </div>
        </div>
      </Dialog>
    </PageContainer>
  );
}
