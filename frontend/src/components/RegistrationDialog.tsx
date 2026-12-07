import { useState, type FormEvent } from "react";
import { Check, Copy, Eye, EyeOff, UserPlus } from "lucide-react";
import { ApiClientError } from "../api/client";
import { api } from "../api/endpoints";
import {
  Button,
  Chip,
  Dialog,
  IconButton,
  Input,
  Select,
  StatusBadge,
  Surface,
  Tabs,
  Textarea,
} from "./primitives";
import type {
  RegistrationPublicView,
  RegistrationSubmissionReceipt,
  UserRole,
} from "../types/api";
import { formatDisplayDateTime } from "../utils/datetime";

export function RegistrationDialog({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const [activeTab, setActiveTab] = useState<"apply" | "status">("apply");

  // Application form state
  const [fullName, setFullName] = useState("");
  const [workEmail, setWorkEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPass, setShowPass] = useState(false);
  const [jobTitle, setJobTitle] = useState("");
  const [organization, setOrganization] = useState("");
  const [requestedRole, setRequestedRole] = useState<UserRole>("VIEWER");
  const [requestedFacility, setRequestedFacility] = useState("FAC-A");
  const [explanation, setExplanation] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [receipt, setReceipt] = useState<RegistrationSubmissionReceipt | null>(
    null,
  );
  const [copiedSecret, setCopiedSecret] = useState(false);

  // Applicant status lookup state
  const [lookupId, setLookupId] = useState("");
  const [lookupSecret, setLookupSecret] = useState("");
  const [followupNote, setFollowupNote] = useState("");
  const [lookupResult, setLookupResult] =
    useState<RegistrationPublicView | null>(null);
  const [lookupError, setLookupError] = useState<string | null>(null);
  const [lookupLoading, setLookupLoading] = useState(false);

  const handleSubmit = async (ev: FormEvent<HTMLFormElement>) => {
    ev.preventDefault();
    if (submitting) return;
    setFormError(null);
    setSubmitting(true);
    try {
      const res = await api.registrations.submit({
        full_name: fullName.trim(),
        work_email: workEmail.trim(),
        password,
        job_title: jobTitle.trim(),
        organization: organization.trim(),
        requested_role: requestedRole,
        requested_facility_id:
          requestedRole === "PHARMACIST" ? requestedFacility : null,
        explanation: explanation.trim() || null,
      });
      setReceipt(res.data);
      setLookupId(res.data.registration.id);
      setLookupSecret(res.data.lookup_secret);
    } catch (err) {
      setFormError(
        err instanceof ApiClientError
          ? `${err.message} (${err.code})`
          : "Unable to submit access request.",
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleApplicantAction = async (
    action: "STATUS" | "RESPOND_INFO" | "CANCEL",
  ) => {
    if (!lookupId.trim() || !lookupSecret.trim()) {
      setLookupError("Enter both Request ID and Lookup Secret.");
      return;
    }
    setLookupLoading(true);
    setLookupError(null);
    try {
      const res = await api.registrations.applicantAction(lookupId.trim(), {
        lookup_secret: lookupSecret.trim(),
        action,
        followup_note:
          action === "RESPOND_INFO" ? followupNote.trim() : undefined,
      });
      setLookupResult(res.data);
      if (action === "RESPOND_INFO") setFollowupNote("");
    } catch (err) {
      setLookupError(
        err instanceof ApiClientError
          ? `${err.message} (${err.code})`
          : "Failed to check registration status.",
      );
    } finally {
      setLookupLoading(false);
    }
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Request Coordinator Account"
      subtitle="Admin-Approved Access Provisioning"
    >
      <div className="stack-md">
        <Tabs
          label="Account request views"
          activeKey={activeTab}
          onChange={(k) => setActiveTab(k as "apply" | "status")}
          items={[
            { key: "apply", label: "Submit Request" },
            { key: "status", label: "Check Status / Reply" },
          ]}
        />

        {activeTab === "apply" && (
          <>
            {receipt ? (
              <Surface variant="subtle" padding="md">
                <div className="stack-sm">
                  <div className="flex-between">
                    <strong>Access Request Recorded</strong>
                    <StatusBadge status={receipt.registration.status} />
                  </div>
                  <p className="type-body-sm" style={{ margin: 0 }}>
                    {receipt.notice}
                  </p>
                  <div className="stack-sm">
                    <div className="flex-between card-inner surface-opaque">
                      <div>
                        <span className="eyebrow">Request ID</span>
                        <code className="mono">{receipt.registration.id}</code>
                      </div>
                      <Chip tone="neutral">
                        Requested: {receipt.registration.requested_role}
                      </Chip>
                    </div>
                    <div className="flex-between card-inner surface-opaque">
                      <div>
                        <span className="eyebrow">
                          Status Lookup Secret (Save Now)
                        </span>
                        <code className="mono">{receipt.lookup_secret}</code>
                      </div>
                      <IconButton
                        label="Copy lookup secret"
                        onClick={() => {
                          void navigator.clipboard?.writeText(
                            receipt.lookup_secret,
                          );
                          setCopiedSecret(true);
                          window.setTimeout(() => setCopiedSecret(false), 2000);
                        }}
                      >
                        {copiedSecret ? (
                          <Check size={14} aria-hidden="true" />
                        ) : (
                          <Copy size={14} aria-hidden="true" />
                        )}
                      </IconButton>
                    </div>
                  </div>
                  <div className="flex-row">
                    <Button size="sm" onClick={() => setActiveTab("status")}>
                      Check Request Status
                    </Button>
                    <Button
                      size="sm"
                      onClick={() => {
                        setReceipt(null);
                        setPassword("");
                      }}
                    >
                      Submit Another Request
                    </Button>
                  </div>
                </div>
              </Surface>
            ) : (
              <form
                onSubmit={(ev) => void handleSubmit(ev)}
                className="stack-md"
              >
                <p
                  className="type-body-sm"
                  style={{
                    margin: 0,
                    padding: "8px 12px",
                    borderRadius: "10px",
                    background: "var(--status-medium-bg)",
                    color: "var(--status-medium-fg)",
                  }}
                >
                  Your requested role is subject to administrator approval.
                  Selecting a role does not grant its permissions.
                </p>

                {formError && (
                  <div
                    role="alert"
                    className="card-inner"
                    style={{
                      background: "var(--status-critical-bg)",
                      color: "var(--status-critical-fg)",
                      border: "1px solid var(--status-critical-border)",
                    }}
                  >
                    {formError}
                  </div>
                )}

                <div className="form-grid">
                  <Input
                    label="Full name"
                    required
                    value={fullName}
                    onChange={(ev) => setFullName(ev.target.value)}
                    placeholder="Dr. Ananya Rao"
                  />
                  <Input
                    label="Work email"
                    type="email"
                    required
                    value={workEmail}
                    onChange={(ev) => setWorkEmail(ev.target.value)}
                    placeholder="coordinator@facility.org"
                  />
                </div>

                <div className="ms-field">
                  <label htmlFor="signup-password">
                    Password (min 12 chars)
                  </label>
                  <div style={{ position: "relative" }}>
                    <input
                      id="signup-password"
                      type={showPass ? "text" : "password"}
                      required
                      minLength={12}
                      className="ms-control"
                      style={{ paddingRight: "48px" }}
                      value={password}
                      onChange={(ev) => setPassword(ev.target.value)}
                    />
                    <button
                      type="button"
                      aria-label={
                        showPass
                          ? "Hide signup password"
                          : "Show signup password"
                      }
                      aria-pressed={showPass}
                      onClick={() => setShowPass((v) => !v)}
                      className="ms-btn ms-btn-sm"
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
                      {showPass ? (
                        <EyeOff size={14} aria-hidden="true" />
                      ) : (
                        <Eye size={14} aria-hidden="true" />
                      )}
                    </button>
                  </div>
                </div>

                <div className="form-grid">
                  <Input
                    label="Job title"
                    required
                    value={jobTitle}
                    onChange={(ev) => setJobTitle(ev.target.value)}
                    placeholder="Facility Pharmacist"
                  />
                  <Input
                    label="Organisation / healthcare facility"
                    required
                    value={organization}
                    onChange={(ev) => setOrganization(ev.target.value)}
                    placeholder="North Valley Clinic"
                  />
                </div>

                <div className="form-grid">
                  <Select
                    label="Requested role"
                    value={requestedRole}
                    onChange={(ev) =>
                      setRequestedRole(ev.target.value as UserRole)
                    }
                  >
                    <option value="VIEWER">Viewer (Read-only)</option>
                    <option value="PHARMACIST">Pharmacist (Scoped)</option>
                    <option value="SUPPLY_MANAGER">Supply Manager</option>
                    <option value="ADMIN">Administrator</option>
                  </Select>

                  {requestedRole === "PHARMACIST" && (
                    <Select
                      label="Requested facility scope"
                      value={requestedFacility}
                      onChange={(ev) => setRequestedFacility(ev.target.value)}
                    >
                      <option value="FAC-A">FAC-A — Metro General Depot</option>
                      <option value="FAC-B">FAC-B — North Valley Clinic</option>
                      <option value="FAC-C">FAC-C — East Ridge Hospital</option>
                      <option value="FAC-D">FAC-D — South River Outpost</option>
                    </Select>
                  )}
                </div>

                <Textarea
                  label="Explanation for access (optional)"
                  rows={2}
                  value={explanation}
                  onChange={(ev) => setExplanation(ev.target.value)}
                  placeholder="Describe your operational role and required regional modules..."
                />

                <div
                  style={{
                    display: "flex",
                    justifyContent: "flex-end",
                    gap: "8px",
                  }}
                >
                  <Button type="button" onClick={onClose}>
                    Cancel
                  </Button>
                  <Button type="submit" variant="primary" loading={submitting}>
                    <UserPlus size={15} aria-hidden="true" />
                    <span>
                      {submitting ? "Submitting..." : "Submit Access Request"}
                    </span>
                  </Button>
                </div>
              </form>
            )}
          </>
        )}

        {activeTab === "status" && (
          <div className="stack-md">
            <div className="form-grid">
              <Input
                label="Request ID"
                value={lookupId}
                onChange={(ev) => setLookupId(ev.target.value)}
                placeholder="REG-..."
              />
              <Input
                label="Lookup Secret"
                value={lookupSecret}
                onChange={(ev) => setLookupSecret(ev.target.value)}
                placeholder="Paste lookup secret"
              />
            </div>

            {lookupError && (
              <div
                role="alert"
                className="card-inner"
                style={{
                  background: "var(--status-critical-bg)",
                  color: "var(--status-critical-fg)",
                }}
              >
                {lookupError}
              </div>
            )}

            <div className="flex-row">
              <Button
                variant="primary"
                loading={lookupLoading}
                onClick={() => void handleApplicantAction("STATUS")}
              >
                Check Request Status
              </Button>
              {lookupResult &&
                lookupResult.status === "PENDING_ADMIN_APPROVAL" && (
                  <Button
                    disabled={lookupLoading}
                    onClick={() => void handleApplicantAction("CANCEL")}
                  >
                    Withdraw Request
                  </Button>
                )}
            </div>

            {lookupResult && (
              <Surface variant="subtle" padding="md">
                <div className="stack-sm">
                  <div className="flex-between">
                    <strong>{lookupResult.full_name}</strong>
                    <StatusBadge status={lookupResult.status} />
                  </div>
                  <div className="type-body-sm">
                    Requested Role:{" "}
                    <strong>{lookupResult.requested_role}</strong>
                    {lookupResult.approved_role && (
                      <>
                        {" "}
                        · Granted Role:{" "}
                        <strong>{lookupResult.approved_role}</strong>
                      </>
                    )}
                  </div>
                  <div className="type-body-sm">
                    Submitted: {formatDisplayDateTime(lookupResult.created_at)}
                  </div>
                  {lookupResult.decision_reason && (
                    <div className="type-body-sm">
                      Decision Rationale: {lookupResult.decision_reason}
                    </div>
                  )}
                  {lookupResult.more_info_prompt && (
                    <div className="stack-sm">
                      <div
                        className="card-inner"
                        style={{
                          background: "var(--status-high-bg)",
                          color: "var(--status-high-fg)",
                        }}
                      >
                        <strong>Administrator Clarification Needed:</strong>{" "}
                        {lookupResult.more_info_prompt}
                      </div>
                      {lookupResult.status === "PENDING_ADMIN_APPROVAL" && (
                        <>
                          <Textarea
                            label="Submit clarification note"
                            rows={2}
                            value={followupNote}
                            onChange={(ev) => setFollowupNote(ev.target.value)}
                          />
                          <Button
                            size="sm"
                            variant="primary"
                            disabled={lookupLoading}
                            onClick={() =>
                              void handleApplicantAction("RESPOND_INFO")
                            }
                          >
                            Send Reply to Administrator
                          </Button>
                        </>
                      )}
                    </div>
                  )}
                </div>
              </Surface>
            )}
          </div>
        )}
      </div>
    </Dialog>
  );
}
