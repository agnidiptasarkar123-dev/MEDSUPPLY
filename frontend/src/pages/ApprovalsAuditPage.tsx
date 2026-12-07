import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { RotateCcw, ShieldCheck, UserCheck } from "lucide-react";
import { ApiClientError } from "../api/client";
import { api } from "../api/endpoints";
import { UnauthorisedState } from "../components/UnauthorisedState";
import {
  Button,
  Checkbox,
  Chip,
  Dialog,
  EmptyState,
  ErrorState,
  GlassSurface,
  MetricDisplay,
  PageContainer,
  SectionHeader,
  Select,
  Skeleton,
  StatusBadge,
  Surface,
  Table,
  TablePagination,
  Tabs,
  Textarea,
  useToast,
} from "../components/primitives";
import { useAuth } from "../context/AuthContext";
import type {
  AuditLogEntryView,
  AuditVerificationResult,
  PermissionMatrixRow,
  RegistrationPublicView,
  UserRole,
} from "../types/api";
import {
  DEFAULT_DISPLAY_TIMEZONE,
  formatDisplayDateTime,
} from "../utils/datetime";

export default function ApprovalsAuditPage() {
  const { user } = useAuth();
  const { pushToast } = useToast();

  const isAdmin = user?.role === "ADMIN" || user?.role === "DEMO_ADMIN";
  const isDemoAdmin = user?.role === "DEMO_ADMIN";

  const [entries, setEntries] = useState<AuditLogEntryView[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [actionFilter, setActionFilter] = useState("");
  const [verification, setVerification] =
    useState<AuditVerificationResult | null>(null);

  const [registrations, setRegistrations] = useState<RegistrationPublicView[]>(
    [],
  );
  const [regStatusFilter, setRegStatusFilter] = useState("");
  const [permRows, setPermRows] = useState<PermissionMatrixRow[]>([]);

  const [loading, setLoading] = useState(isAdmin);
  const [verifying, setVerifying] = useState(false);
  const [resettingSandbox, setResettingSandbox] = useState(false);
  const [error, setError] = useState<unknown>(null);

  // Registration review modal state
  const [reviewTarget, setReviewTarget] =
    useState<RegistrationPublicView | null>(null);
  const [decisionMode, setDecisionMode] = useState<
    "approve" | "reject" | "info"
  >("approve");
  const [confirmAuthorized, setConfirmAuthorized] = useState(false);
  const [grantedRole, setGrantedRole] = useState<UserRole>("VIEWER");
  const [grantedFacility, setGrantedFacility] = useState("FAC-A");
  const [decisionReason, setDecisionReason] = useState("");
  const [deciding, setDeciding] = useState(false);

  const loadAuditAndQueue = useCallback(() => {
    if (!isAdmin) {
      setLoading(false);
      return () => {};
    }
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    Promise.all([
      api.audit.list(
        { action: actionFilter || undefined, page, page_size: 25 },
        ctrl.signal,
      ),
      api.audit.verify(),
      api.registrations.list(
        { status: regStatusFilter || undefined, page: 1, page_size: 50 },
        ctrl.signal,
      ),
      api.permissions.matrix(ctrl.signal),
    ])
      .then(([logRes, verRes, regRes, permRes]) => {
        setEntries(logRes.data.items);
        setTotal(logRes.data.total);
        setVerification(verRes.data);
        setRegistrations(regRes.data.items);
        setPermRows(permRes.data.rows);
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err);
      })
      .finally(() => setLoading(false));
    return () => ctrl.abort();
  }, [actionFilter, page, regStatusFilter, isAdmin]);

  useEffect(() => {
    return loadAuditAndQueue();
  }, [loadAuditAndQueue]);

  const handleVerifyNow = async () => {
    if (!isAdmin) return;
    setVerifying(true);
    try {
      const res = await api.audit.verify();
      setVerification(res.data);
      pushToast(
        res.data.verified
          ? `SHA-256 hash chain verified across ${res.data.total_entries_checked} entries.`
          : "Hash chain tamper detection alert raised.",
        res.data.verified ? "success" : "error",
      );
    } catch (err) {
      pushToast(
        err instanceof Error ? err.message : "Verification call failed.",
        "error",
      );
    } finally {
      setVerifying(false);
    }
  };

  const handleResetDemoSandbox = async () => {
    if (!isDemoAdmin || resettingSandbox) return;
    setResettingSandbox(true);
    try {
      await api.settings.resetSimulator(
        "Demo Administrator reset isolated sandbox requests & users.",
        true,
      );
      pushToast(
        "Isolated Demo Admin sandbox reset to fresh synthetic baseline.",
        "success",
      );
      loadAuditAndQueue();
    } catch (err) {
      pushToast(
        err instanceof Error ? err.message : "Demo sandbox reset failed.",
        "error",
      );
    } finally {
      setResettingSandbox(false);
    }
  };

  const openReviewModal = (reg: RegistrationPublicView) => {
    setReviewTarget(reg);
    setDecisionMode("approve");
    setConfirmAuthorized(false);
    const reqRole = reg.requested_role as UserRole;
    const safeRole: UserRole =
      isDemoAdmin && reqRole === "ADMIN" ? "SUPPLY_MANAGER" : reqRole;
    setGrantedRole(safeRole);
    setGrantedFacility(reg.requested_facility_id || "FAC-A");
    setDecisionReason("");
  };

  const submitRegistrationDecision = async () => {
    if (!reviewTarget || deciding) return;
    if (decisionReason.trim().length < 5) {
      pushToast(
        "Enter an auditable rationale (minimum 5 characters).",
        "warning",
      );
      return;
    }
    if (decisionMode === "approve" && !confirmAuthorized) {
      pushToast(
        "Confirm applicant authorization checkbox before granting role.",
        "warning",
      );
      return;
    }

    setDeciding(true);
    try {
      if (decisionMode === "approve") {
        await api.registrations.approve(reviewTarget.id, {
          confirm_authorized: confirmAuthorized,
          assigned_role: grantedRole,
          assigned_facility_id:
            grantedRole === "PHARMACIST" ? grantedFacility : null,
          reason: decisionReason.trim(),
          expected_version: reviewTarget.version,
        });
        pushToast(
          `Approved ${reviewTarget.full_name} as ${grantedRole}.`,
          "success",
        );
      } else if (decisionMode === "reject") {
        await api.registrations.reject(reviewTarget.id, {
          reason: decisionReason.trim(),
          expected_version: reviewTarget.version,
        });
        pushToast(`Rejected request ${reviewTarget.id}.`, "info");
      } else {
        await api.registrations.requestInfo(reviewTarget.id, {
          prompt: decisionReason.trim(),
          expected_version: reviewTarget.version,
        });
        pushToast(
          `Requested clarification while keeping ${reviewTarget.id} pending.`,
          "info",
        );
      }
      setReviewTarget(null);
      loadAuditAndQueue();
    } catch (err) {
      pushToast(
        err instanceof ApiClientError
          ? `${err.message} (${err.code})`
          : "Decision could not be recorded.",
        "error",
      );
    } finally {
      setDeciding(false);
    }
  };

  const pendingRegCount = registrations.filter(
    (r) => r.status === "PENDING_ADMIN_APPROVAL",
  ).length;
  const totalPages = Math.max(1, Math.ceil(total / 25));

  return (
    <PageContainer>
      <GlassSurface level="base" heroShape>
        <SectionHeader
          asPageHeading
          title="Governance Approvals & Tamper-Evident Audit Trail"
          description="Module 06 administrator access governance, authoritative RBAC matrix, and append-only SHA-256 hash-chained audit verification."
          actions={
            <div className="flex-row" style={{ flexWrap: "wrap" }}>
              {isDemoAdmin && (
                <>
                  <Chip tone="hypothetical">
                    DEMO ADMIN SANDBOX · {user?.sandbox_id ?? "ISOLATED"}
                  </Chip>
                  <Button
                    size="sm"
                    disabled={resettingSandbox}
                    onClick={() => void handleResetDemoSandbox()}
                  >
                    <RotateCcw size={14} aria-hidden="true" />
                    <span>
                      {resettingSandbox ? "Resetting..." : "Reset Demo Sandbox"}
                    </span>
                  </Button>
                </>
              )}
              <Link to="/redistribution" className="ms-btn ms-btn-sm">
                Transfer Approvals
              </Link>
              <Link to="/procurement" className="ms-btn ms-btn-sm">
                Order Approvals
              </Link>
              {isAdmin && (
                <Button
                  size="sm"
                  variant="primary"
                  disabled={verifying}
                  onClick={() => void handleVerifyNow()}
                >
                  <ShieldCheck size={15} aria-hidden="true" />
                  <span>
                    {verifying ? "Verifying..." : "Verify Hash Chain"}
                  </span>
                </Button>
              )}
            </div>
          }
        />
      </GlassSurface>

      {!isAdmin && (
        <UnauthorisedState
          feature="Review User Access Requests & Verify Audit Ledger"
          requiredRoles={["ADMIN", "DEMO_ADMIN"]}
          currentRole={user?.role ?? "VIEWER"}
        />
      )}

      {isAdmin && verification && (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
            gap: "var(--space-4)",
          }}
        >
          <MetricDisplay
            blobTone={1}
            label="Chain Verification"
            value={verification.verified ? "VERIFIED" : "FAILED"}
            sublabel={`Checked ${verification.total_entries_checked} sequence entries`}
          />
          <MetricDisplay
            blobTone={2}
            label="Pending Access Requests"
            value={pendingRegCount}
            sublabel={`${registrations.length} total onboarding records`}
          />
          <MetricDisplay
            blobTone={3}
            label="Chain Head Hash"
            value={
              verification.chain_head_hash
                ? verification.chain_head_hash.slice(0, 12)
                : "EMPTY"
            }
            sublabel="Latest SHA-256 digest prefix"
          />
          <MetricDisplay
            blobTone={4}
            label="Total Events"
            value={total}
            sublabel={`Verified ${formatDisplayDateTime(verification.verification_timestamp, DEFAULT_DISPLAY_TIMEZONE)}`}
          />
        </div>
      )}

      {/* Phase 3 & 4: Admin User Access Requests Queue */}
      {isAdmin && (
        <Surface variant="opaque" padding="md">
          <div className="stack-md">
            <SectionHeader
              title={`User Access Requests (${registrations.length})`}
              description={
                isDemoAdmin
                  ? "Simulated registration queue scoped exclusively to your isolated demo sandbox. Approving activates sandbox-only accounts."
                  : "Public access requests stay pending with zero permissions until explicitly approved and confirmed by an existing Administrator."
              }
              actions={
                <Select
                  label="Request Status"
                  value={regStatusFilter}
                  onChange={(ev) => setRegStatusFilter(ev.target.value)}
                >
                  <option value="">All statuses</option>
                  <option value="PENDING_ADMIN_APPROVAL">
                    Pending Approval
                  </option>
                  <option value="APPROVED">Approved</option>
                  <option value="REJECTED">Rejected</option>
                </Select>
              }
            />

            {registrations.length === 0 ? (
              <EmptyState
                illustration="audit"
                title="No user access requests match filter"
                description="Submitted public signup requests will appear here awaiting explicit Administrator verification."
              />
            ) : (
              <Table label="User access requests queue">
                <thead>
                  <tr>
                    <th scope="col">Applicant</th>
                    <th scope="col">Job &amp; Organisation</th>
                    <th scope="col">Requested Role &amp; Scope</th>
                    <th scope="col">Submitted</th>
                    <th scope="col">Email Verification</th>
                    <th scope="col">Status</th>
                    <th scope="col">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {registrations.map((reg) => (
                    <tr key={reg.id}>
                      <td>
                        <div style={{ fontWeight: 600 }}>{reg.full_name}</div>
                        <div
                          className="mono type-body-sm"
                          style={{ fontSize: "12px" }}
                        >
                          {reg.work_email}
                        </div>
                      </td>
                      <td>
                        <div>{reg.job_title}</div>
                        <div
                          className="type-body-sm"
                          style={{ fontSize: "12px" }}
                        >
                          {reg.organization}
                        </div>
                      </td>
                      <td>
                        <Chip tone="accent">{reg.requested_role}</Chip>
                        {reg.requested_facility_id && (
                          <span
                            className="mono"
                            style={{ marginLeft: "6px", fontSize: "12px" }}
                          >
                            {reg.requested_facility_id}
                          </span>
                        )}
                      </td>
                      <td className="num-tabular" style={{ fontSize: "12px" }}>
                        {formatDisplayDateTime(
                          reg.created_at,
                          DEFAULT_DISPLAY_TIMEZONE,
                        )}
                      </td>
                      <td>
                        <Chip tone={reg.email_verified ? "accent" : "neutral"}>
                          {reg.email_verified
                            ? "Verified"
                            : reg.email_delivery_mode}
                        </Chip>
                      </td>
                      <td>
                        <StatusBadge status={reg.status} />
                      </td>
                      <td>
                        <Button
                          size="sm"
                          variant={
                            reg.status === "PENDING_ADMIN_APPROVAL"
                              ? "primary"
                              : "secondary"
                          }
                          onClick={() => openReviewModal(reg)}
                        >
                          <UserCheck size={14} aria-hidden="true" />
                          <span>
                            {reg.status === "PENDING_ADMIN_APPROVAL"
                              ? "Review Request"
                              : "View Detail"}
                          </span>
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            )}
          </div>
        </Surface>
      )}

      {/* Phase 4: Backend-Authoritative Role-Permission Matrix */}
      {isAdmin && permRows.length > 0 && (
        <Surface variant="opaque" padding="md">
          <div className="stack-md">
            <SectionHeader
              title="Authoritative Role-Permission Matrix"
              description="Sourced live from backend ROLE_PERMISSIONS in app/core/security/permissions.py. Public demo roles enforce identical permission bounds inside isolated sandboxes."
            />
            <Table label="Backend-enforced role permission matrix">
              <thead>
                <tr>
                  <th scope="col">Capability</th>
                  <th scope="col">Viewer</th>
                  <th scope="col">Pharmacist</th>
                  <th scope="col">Supply Manager</th>
                  <th scope="col">Administrator</th>
                  <th scope="col">Governance Note</th>
                </tr>
              </thead>
              <tbody>
                {permRows.map((row) => (
                  <tr key={row.permission_key}>
                    <td style={{ fontWeight: 600 }}>{row.capability}</td>
                    <td>{row.viewer ? "Yes" : "No"}</td>
                    <td>{row.pharmacist ? "Scoped / Yes" : "No"}</td>
                    <td>{row.supply_manager ? "Yes" : "No"}</td>
                    <td>{row.admin ? "Yes" : "No"}</td>
                    <td className="type-body-sm">{row.notes}</td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </div>
        </Surface>
      )}

      {isAdmin && (
        <Surface variant="opaque" padding="md">
          <div className="form-grid" style={{ marginBottom: "var(--space-4)" }}>
            <Select
              label="Filter Event Action"
              value={actionFilter}
              onChange={(ev) => {
                setActionFilter(ev.target.value);
                setPage(1);
              }}
            >
              <option value="">All recorded actions</option>
              <option value="REGISTRATION_SUBMITTED">
                REGISTRATION_SUBMITTED
              </option>
              <option value="REGISTRATION_APPROVED">
                REGISTRATION_APPROVED
              </option>
              <option value="REGISTRATION_REJECTED">
                REGISTRATION_REJECTED
              </option>
              <option value="USER_CREATED">USER_CREATED</option>
              <option value="USER_ROLE_CHANGED">USER_ROLE_CHANGED</option>
              <option value="USER_SESSIONS_REVOKED">
                USER_SESSIONS_REVOKED
              </option>
              <option value="TRANSFER_APPROVED">TRANSFER_APPROVED</option>
              <option value="PROCUREMENT_APPROVED">PROCUREMENT_APPROVED</option>
              <option value="SIMULATOR_RESET">SIMULATOR_RESET</option>
            </Select>
          </div>

          {loading && <Skeleton height={240} label="Loading audit log" />}
          {Boolean(error) && (
            <ErrorState error={error} onRetry={loadAuditAndQueue} />
          )}
          {!loading && !error && entries.length === 0 && (
            <EmptyState
              illustration="audit"
              title="No audit events match this filter"
              description="Select All recorded actions to view the complete immutable ledger."
            />
          )}

          {!loading && !error && entries.length > 0 && (
            <div className="stack-sm">
              <Table label="Tamper-evident hash-chained audit ledger">
                <thead>
                  <tr>
                    <th scope="col">Seq</th>
                    <th scope="col">Action</th>
                    <th scope="col">Actor / Role</th>
                    <th scope="col">Target Entity</th>
                    <th scope="col">Transition</th>
                    <th scope="col">Reason</th>
                    <th scope="col">Hash Link</th>
                  </tr>
                </thead>
                <tbody>
                  {entries.map((e) => (
                    <tr key={e.event_id}>
                      <td className="num-tabular mono">#{e.sequence_number}</td>
                      <td>
                        <Chip tone="accent">{e.action}</Chip>
                      </td>
                      <td>
                        <div>{e.actor_role}</div>
                        <div
                          className="mono type-body-sm"
                          style={{ fontSize: "11px" }}
                        >
                          {e.actor_user_id ?? "system"}
                        </div>
                      </td>
                      <td>
                        <div style={{ fontWeight: 600 }}>{e.entity_type}</div>
                        <div
                          className="mono type-body-sm"
                          style={{ fontSize: "11px" }}
                        >
                          {e.entity_id}
                        </div>
                      </td>
                      <td>
                        {e.previous_status || e.new_status ? (
                          <div className="flex-row">
                            {e.previous_status && (
                              <StatusBadge status={e.previous_status} />
                            )}
                            {e.new_status && (
                              <StatusBadge status={e.new_status} />
                            )}
                          </div>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="type-body-sm">{e.reason ?? "—"}</td>
                      <td className="mono" style={{ fontSize: "11px" }}>
                        {e.current_hash.slice(0, 10)}…
                      </td>
                    </tr>
                  ))}
                </tbody>
              </Table>

              <TablePagination
                page={page}
                totalPages={totalPages}
                totalItems={total}
                onPageChange={setPage}
              />
            </div>
          )}
        </Surface>
      )}

      {/* Admin Access Request Review & Decision Dialog */}
      <Dialog
        open={Boolean(reviewTarget)}
        onClose={() => setReviewTarget(null)}
        title={`Access Request Review · ${reviewTarget?.id ?? ""}`}
        subtitle={
          isDemoAdmin
            ? "Demo Admin Sandbox Review"
            : "Production Onboarding Governance"
        }
      >
        {reviewTarget && (
          <div className="stack-md">
            <Surface variant="subtle" padding="sm">
              <div className="stack-sm">
                <div className="flex-between">
                  <strong>{reviewTarget.full_name}</strong>
                  <StatusBadge status={reviewTarget.status} />
                </div>
                <div className="type-body-sm">
                  {reviewTarget.work_email} · {reviewTarget.job_title} at{" "}
                  {reviewTarget.organization}
                </div>
                <div className="type-body-sm">
                  Requested Role: <strong>{reviewTarget.requested_role}</strong>
                  {reviewTarget.requested_facility_id &&
                    ` (${reviewTarget.requested_facility_id})`}
                </div>
                {reviewTarget.explanation && (
                  <div className="type-body-sm">
                    Explanation: {reviewTarget.explanation}
                  </div>
                )}
                {reviewTarget.applicant_followup_note && (
                  <div className="type-body-sm">
                    Applicant Follow-up: {reviewTarget.applicant_followup_note}
                  </div>
                )}
              </div>
            </Surface>

            {reviewTarget.status === "PENDING_ADMIN_APPROVAL" ? (
              <>
                <Tabs
                  label="Review decision mode"
                  activeKey={decisionMode}
                  onChange={(k) =>
                    setDecisionMode(k as "approve" | "reject" | "info")
                  }
                  items={[
                    { key: "approve", label: "Approve & Grant Role" },
                    { key: "reject", label: "Reject Request" },
                    { key: "info", label: "Request More Info" },
                  ]}
                />

                {decisionMode === "approve" && (
                  <div className="stack-sm">
                    <div className="form-grid">
                      <Select
                        label="Final Granted Role"
                        value={grantedRole}
                        onChange={(ev) =>
                          setGrantedRole(ev.target.value as UserRole)
                        }
                      >
                        <option value="VIEWER">VIEWER</option>
                        <option value="PHARMACIST">PHARMACIST</option>
                        <option value="SUPPLY_MANAGER">SUPPLY_MANAGER</option>
                        {!isDemoAdmin && <option value="ADMIN">ADMIN</option>}
                      </Select>

                      {grantedRole === "PHARMACIST" && (
                        <Select
                          label="Assigned Facility Scope"
                          value={grantedFacility}
                          onChange={(ev) => setGrantedFacility(ev.target.value)}
                        >
                          <option value="FAC-A">FAC-A</option>
                          <option value="FAC-B">FAC-B</option>
                          <option value="FAC-C">FAC-C</option>
                          <option value="FAC-D">FAC-D</option>
                        </Select>
                      )}
                    </div>

                    <div
                      className="card-inner"
                      style={{
                        background: "var(--status-medium-bg)",
                        color: "var(--status-medium-fg)",
                        fontSize: "var(--text-sm)",
                      }}
                    >
                      Final Assignment Preview: <strong>{grantedRole}</strong> ·{" "}
                      {grantedRole === "PHARMACIST"
                        ? grantedFacility
                        : "Regional Network"}
                    </div>

                    <Checkbox
                      id="confirm-auth-reg"
                      label="Confirm applicant is verified and authorized for this final role assignment"
                      checked={confirmAuthorized}
                      onChange={setConfirmAuthorized}
                    />
                  </div>
                )}

                <Textarea
                  label={
                    decisionMode === "info"
                      ? "Clarification prompt for applicant"
                      : "Auditable decision reason"
                  }
                  required
                  rows={3}
                  value={decisionReason}
                  onChange={(ev) => setDecisionReason(ev.target.value)}
                  placeholder="Document identity verification, scope rationale, or rejection cause..."
                />

                <div
                  style={{
                    display: "flex",
                    justifyContent: "flex-end",
                    gap: "8px",
                  }}
                >
                  <Button onClick={() => setReviewTarget(null)}>Cancel</Button>
                  <Button
                    variant={decisionMode === "reject" ? "danger" : "primary"}
                    loading={deciding}
                    onClick={() => void submitRegistrationDecision()}
                  >
                    {decisionMode === "approve"
                      ? "Confirm Approval & Activate"
                      : decisionMode === "reject"
                        ? "Confirm Rejection"
                        : "Send Clarification Request"}
                  </Button>
                </div>
              </>
            ) : (
              <div className="type-body-sm">
                Final Decision: <strong>{reviewTarget.status}</strong> —{" "}
                {reviewTarget.decision_reason ?? "No recorded reason."}
              </div>
            )}
          </div>
        )}
      </Dialog>
    </PageContainer>
  );
}
