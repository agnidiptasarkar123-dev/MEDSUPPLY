import { useEffect, useState } from "react";
import { api } from "../api/endpoints";
import {
  ExplanationDrawer,
  type ExplanationTarget,
} from "../components/ExplanationDrawer";
import { UnauthorisedState } from "../components/UnauthorisedState";
import {
  Button,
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
  Textarea,
  useToast,
} from "../components/primitives";
import { useAuth } from "../context/AuthContext";
import type {
  RedistributionOverviewData,
  TransferProposal,
  WorkflowRecordView,
} from "../types/api";
import { DEFAULT_DISPLAY_TIMEZONE, formatDisplayDate } from "../utils/datetime";

interface PendingAction {
  workflow: WorkflowRecordView;
  action: "approve" | "reject" | "dispatch" | "complete";
}

export default function RedistributionPage() {
  const { user } = useAuth();
  const { pushToast } = useToast();

  const [overview, setOverview] = useState<RedistributionOverviewData | null>(
    null,
  );
  const [workflows, setWorkflows] = useState<WorkflowRecordView[]>([]);
  const [selectedProposal, setSelectedProposal] =
    useState<TransferProposal | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const [pendingAction, setPendingAction] = useState<PendingAction | null>(
    null,
  );
  const [reasonText, setReasonText] = useState("");
  const [rejectionCategory, setRejectionCategory] = useState("OTHER");
  const [submitting, setSubmitting] = useState(false);
  const [explainTarget, setExplainTarget] = useState<ExplanationTarget | null>(
    null,
  );

  const canManage =
    user?.role === "SUPPLY_MANAGER" ||
    user?.role === "DEMO_SUPPLY_MANAGER" ||
    user?.role === "ADMIN" ||
    user?.role === "DEMO_ADMIN";
  const canOperate =
    canManage ||
    user?.role === "PHARMACIST" ||
    user?.role === "DEMO_PHARMACIST";

  const loadData = () => {
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    Promise.all([
      api.redistribution.proposals(ctrl.signal),
      api.redistribution.workflows(ctrl.signal),
    ])
      .then(([propRes, wfRes]) => {
        setOverview(propRes.data);
        setWorkflows(wfRes.data.items);
        if (propRes.data.proposals.length > 0) {
          setSelectedProposal(
            (prev) =>
              (prev
                ? (propRes.data.proposals.find(
                    (p) => p.proposal_id === prev.proposal_id,
                  ) ?? propRes.data.proposals[0])
                : propRes.data.proposals[0]) ?? null,
          );
        } else {
          setSelectedProposal(null);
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
    return loadData();
  }, []);

  const handleQueueProposal = async (proposalId: string) => {
    setSubmitting(true);
    try {
      await api.redistribution.queueProposal(proposalId);
      pushToast(
        "Transfer proposal queued for Module 06 approval review.",
        "success",
      );
      loadData();
    } catch (err) {
      pushToast(
        err instanceof Error ? err.message : "Failed to queue proposal.",
        "error",
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirmAction = async () => {
    if (!pendingAction) return;
    if (!reasonText.trim()) {
      pushToast("Enter an auditable rationale before confirming.", "warning");
      return;
    }
    setSubmitting(true);
    try {
      await api.redistribution.actionWorkflow(
        pendingAction.workflow,
        pendingAction.action,
        reasonText.trim(),
        rejectionCategory,
      );
      pushToast(
        `Transfer workflow ${pendingAction.action} action recorded in hash-chained audit log.`,
        "success",
      );
      setPendingAction(null);
      setReasonText("");
      loadData();
    } catch (err) {
      pushToast(
        err instanceof Error ? err.message : "Action could not be completed.",
        "error",
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <PageContainer>
      <GlassSurface level="base" heroShape>
        <SectionHeader
          asPageHeading
          title="Redistribution Planner & Transfer Governance"
          description="Module 03 donor-protected rebalancing across regional clinics and hospitals paired with Module 06 concurrency-safe approval workflows."
          actions={
            overview && (
              <div className="flex-row" style={{ flexWrap: "wrap" }}>
                <Chip tone="neutral">
                  Snapshot Date:{" "}
                  {formatDisplayDate(
                    overview.as_of_date,
                    DEFAULT_DISPLAY_TIMEZONE,
                  )}
                </Chip>
                <Chip tone="hypothetical">Simulated Data</Chip>
              </div>
            )
          }
        />
      </GlassSurface>

      {overview && (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
            gap: "var(--space-4)",
          }}
        >
          <MetricDisplay
            blobTone={1}
            label="Proposed Transfer Units"
            value={overview.total_transfer_units}
            sublabel={`${overview.proposals.length} safe donor-recipient matches`}
          />
          <MetricDisplay
            blobTone={2}
            label="Shortage Addressed"
            value={overview.total_shortage_units_addressed}
            sublabel={`${overview.unresolved_shortage_units} unresolved units remain`}
          />
          <MetricDisplay
            blobTone={3}
            label="Wastage Avoided"
            value={overview.total_wastage_units_saved.toFixed(1)}
            sublabel="FEFO prioritized near-expiry stock"
          />
          <MetricDisplay
            blobTone={4}
            label="Active Workflows"
            value={workflows.length}
            sublabel="Human-gated transfer state machine"
          />
        </div>
      )}

      {!canManage && (
        <UnauthorisedState
          feature="Approve or Reject Transfer Workflows"
          requiredRoles={["SUPPLY_MANAGER", "ADMIN"]}
          currentRole={user?.role ?? "VIEWER"}
        />
      )}

      {loading && <Skeleton height={260} label="Loading redistribution plan" />}
      {Boolean(error) && <ErrorState error={error} onRetry={loadData} />}

      {!loading && !error && overview && (
        <div className="stack-lg">
          <div className="split-2" style={{ alignItems: "start" }}>
            <Surface variant="opaque" padding="md">
              <div className="stack-sm">
                <SectionHeader
                  title="Proposed Rebalancing Transfers"
                  description="Donor safety stock and protection horizon are subtracted before transfer allocation."
                />
                {overview.proposals.length === 0 ? (
                  <EmptyState
                    title="No redistribution transfers proposed"
                    description="No eligible surplus donors can safely reach at-risk receivers within corridor constraints."
                  />
                ) : (
                  <Table label="Redistribution transfer proposals">
                    <thead>
                      <tr>
                        <th scope="col">Corridor</th>
                        <th scope="col">Medicine / Batch</th>
                        <th scope="col">Qty</th>
                        <th scope="col">Receiver Impact</th>
                        <th scope="col">Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {overview.proposals.map((p) => {
                        const active =
                          selectedProposal?.proposal_id === p.proposal_id;
                        const queued = workflows.some(
                          (w) => w.source_recommendation_id === p.proposal_id,
                        );
                        return (
                          <tr key={p.proposal_id}>
                            <td>
                              <strong>
                                {p.from_facility_id} → {p.to_facility_id}
                              </strong>
                              <div
                                className="type-body-sm"
                                style={{ fontSize: "12px" }}
                              >
                                {p.link_id} · {p.transit_days}d transit
                              </div>
                            </td>
                            <td>
                              <strong>{p.medicine_id}</strong>
                              <div
                                className="mono type-body-sm"
                                style={{ fontSize: "12px" }}
                              >
                                {p.batch_id}
                              </div>
                            </td>
                            <td className="num-tabular">{p.quantity}</td>
                            <td>
                              <div className="flex-row">
                                <StatusBadge
                                  status={p.receiver_risk_before_transfer}
                                />
                                <span aria-hidden="true">→</span>
                                <StatusBadge
                                  status={
                                    p.receiver_risk_after_proposed_transfer
                                  }
                                />
                              </div>
                            </td>
                            <td>
                              <div className="flex-row">
                                <Button
                                  size="sm"
                                  variant={active ? "primary" : "secondary"}
                                  onClick={() => setSelectedProposal(p)}
                                >
                                  Inspect
                                </Button>
                                {canManage && !queued && (
                                  <Button
                                    size="sm"
                                    disabled={submitting}
                                    onClick={() =>
                                      void handleQueueProposal(p.proposal_id)
                                    }
                                  >
                                    Queue
                                  </Button>
                                )}
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </Table>
                )}
              </div>
            </Surface>

            <GlassSurface level="raised" heroShape>
              {selectedProposal ? (
                <div className="stack-md">
                  <div className="flex-between">
                    <div>
                      <span className="eyebrow">Transfer Protection Trace</span>
                      <h2 className="type-section-title">
                        {selectedProposal.from_facility_id} →{" "}
                        {selectedProposal.to_facility_id} (
                        {selectedProposal.medicine_id})
                      </h2>
                    </div>
                    <Button
                      size="sm"
                      onClick={() =>
                        setExplainTarget({
                          entityType: "REDISTRIBUTION",
                          entityId: selectedProposal.proposal_id,
                          label: `Transfer ${selectedProposal.from_facility_id} -> ${selectedProposal.to_facility_id}`,
                        })
                      }
                    >
                      Open Module 05 Evidence
                    </Button>
                  </div>

                  <div className="split-2">
                    <Surface variant="subtle" padding="sm">
                      <span className="eyebrow">Donor Safety Guardrail</span>
                      <p className="type-body-sm" style={{ margin: "6px 0 0" }}>
                        Before transfer:{" "}
                        <strong>
                          {
                            selectedProposal.donor_projected_stock_before_transfer
                          }
                        </strong>{" "}
                        units. Protected reserve:{" "}
                        <strong>
                          {selectedProposal.donor_protected_reserve.toFixed(1)}
                        </strong>
                        . Surplus remaining after move:{" "}
                        <strong>
                          {selectedProposal.donor_remaining_surplus}
                        </strong>
                        .
                      </p>
                    </Surface>
                    <Surface variant="subtle" padding="sm">
                      <span className="eyebrow">
                        Recipient & Transport Feasibility
                      </span>
                      <p className="type-body-sm" style={{ margin: "6px 0 0" }}>
                        Receiver stock at arrival (
                        {selectedProposal.expected_arrival_date}):{" "}
                        <strong>
                          {selectedProposal.receiver_projected_stock_at_arrival.toFixed(
                            1,
                          )}
                        </strong>{" "}
                        vs need{" "}
                        <strong>{selectedProposal.receiver_need}</strong>. Shelf
                        life at arrival:{" "}
                        <strong>
                          {selectedProposal.remaining_shelf_life_on_arrival}d
                        </strong>
                        .
                      </p>
                    </Surface>
                  </div>

                  <Surface variant="opaque" padding="sm">
                    <div className="flex-between">
                      <div>
                        <span className="eyebrow">Wastage Mitigation</span>
                        <p
                          className="type-body-sm"
                          style={{ margin: "4px 0 0" }}
                        >
                          Projected expiry wastage avoided by moving batch{" "}
                          <span className="mono">
                            {selectedProposal.batch_id}
                          </span>
                          :{" "}
                          <strong>
                            {selectedProposal.projected_wastage_avoided.toFixed(
                              1,
                            )}{" "}
                            units
                          </strong>
                          .
                        </p>
                      </div>
                      <StatusBadge
                        status={
                          selectedProposal.donor_risk_after_proposed_transfer
                        }
                      />
                    </div>
                  </Surface>
                </div>
              ) : (
                <EmptyState
                  title="Select a proposal"
                  description="Choose a proposed transfer from the table to examine donor safety, transport feasibility, and arrival shelf life."
                />
              )}
            </GlassSurface>
          </div>

          {/* Workflow Queue */}
          <Surface variant="opaque" padding="md">
            <div className="stack-sm">
              <SectionHeader
                title="Module 06 Transfer Workflow Queue"
                description="Live state transitions require server-side permission checks, expected version lock, and an auditable human rationale."
              />
              {workflows.length === 0 ? (
                <EmptyState
                  title="No queued transfer workflows"
                  description="Queue any proposed transfer above to move it through human approval and dispatch."
                />
              ) : (
                <Table label="Transfer approval workflows">
                  <thead>
                    <tr>
                      <th scope="col">Workflow ID</th>
                      <th scope="col">Corridor</th>
                      <th scope="col">Medicine / Batch</th>
                      <th scope="col">Qty</th>
                      <th scope="col">Status</th>
                      <th scope="col">Ver</th>
                      <th scope="col">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {workflows.map((wf) => (
                      <tr key={wf.workflow_id}>
                        <td className="mono" style={{ fontSize: "12px" }}>
                          {wf.workflow_id}
                        </td>
                        <td>
                          {wf.facility_id} → {wf.to_facility_id ?? "?"}
                        </td>
                        <td>
                          {wf.medicine_id}{" "}
                          <span className="mono text-muted">
                            ({wf.batch_id ?? "auto"})
                          </span>
                        </td>
                        <td className="num-tabular">{wf.original_quantity}</td>
                        <td>
                          <StatusBadge status={wf.current_status} />
                        </td>
                        <td className="num-tabular">v{wf.version}</td>
                        <td>
                          <div className="flex-row">
                            {(wf.current_status === "PROPOSED" ||
                              wf.current_status === "PENDING_APPROVAL") &&
                              canManage && (
                                <>
                                  <Button
                                    size="sm"
                                    variant="primary"
                                    onClick={() => {
                                      setPendingAction({
                                        workflow: wf,
                                        action: "approve",
                                      });
                                      setReasonText("");
                                    }}
                                  >
                                    Approve
                                  </Button>
                                  <Button
                                    size="sm"
                                    variant="danger"
                                    onClick={() => {
                                      setPendingAction({
                                        workflow: wf,
                                        action: "reject",
                                      });
                                      setReasonText("");
                                    }}
                                  >
                                    Reject
                                  </Button>
                                </>
                              )}
                            {wf.current_status === "APPROVED" && canOperate && (
                              <Button
                                size="sm"
                                variant="primary"
                                onClick={() => {
                                  setPendingAction({
                                    workflow: wf,
                                    action: "dispatch",
                                  });
                                  setReasonText("");
                                }}
                              >
                                Mark Dispatched
                              </Button>
                            )}
                            {wf.current_status === "IN_TRANSIT" &&
                              canOperate && (
                                <Button
                                  size="sm"
                                  variant="primary"
                                  onClick={() => {
                                    setPendingAction({
                                      workflow: wf,
                                      action: "complete",
                                    });
                                    setReasonText("");
                                  }}
                                >
                                  Complete Delivery
                                </Button>
                              )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              )}
            </div>
          </Surface>

          {/* Deterministic Rejected Candidates */}
          {overview.rejected_candidates.length > 0 && (
            <Surface variant="opaque" padding="md">
              <div className="stack-sm">
                <SectionHeader
                  title="Evaluated & Rejected Candidates"
                  description="Deterministic safety reasons explaining why alternate pairs or batches were excluded."
                />
                <Table label="Rejected redistribution candidates">
                  <thead>
                    <tr>
                      <th scope="col">Route / Facility</th>
                      <th scope="col">Medicine / Batch</th>
                      <th scope="col">Rejection Code</th>
                      <th scope="col">Detail</th>
                    </tr>
                  </thead>
                  <tbody>
                    {overview.rejected_candidates
                      .slice(0, 12)
                      .map((rej, idx) => (
                        <tr key={idx}>
                          <td>
                            {rej.from_facility_id ?? "—"} →{" "}
                            {rej.to_facility_id ?? "—"}
                          </td>
                          <td>
                            {rej.medicine_id}{" "}
                            {rej.batch_id && (
                              <span className="mono">({rej.batch_id})</span>
                            )}
                          </td>
                          <td>
                            <Chip tone="neutral">{rej.rejection_reason}</Chip>
                          </td>
                          <td className="type-body-sm">{rej.detail}</td>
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
        open={Boolean(pendingAction)}
        onClose={() => setPendingAction(null)}
        subtitle="Module 06 · Irreversible Governance Transition"
        title={
          pendingAction
            ? `Confirm ${pendingAction.action.toUpperCase()} for ${pendingAction.workflow.workflow_id}`
            : "Confirm Action"
        }
      >
        {pendingAction && (
          <div className="stack-md">
            <Surface variant="subtle" padding="sm">
              <p className="type-body-sm" style={{ margin: 0 }}>
                Transitioning transfer{" "}
                <strong>
                  {pendingAction.workflow.facility_id} →{" "}
                  {pendingAction.workflow.to_facility_id}
                </strong>{" "}
                ({pendingAction.workflow.original_quantity} units of{" "}
                {pendingAction.workflow.medicine_id}) from{" "}
                <strong>{pendingAction.workflow.current_status}</strong> using{" "}
                <span className="mono">
                  expected_version={pendingAction.workflow.version}
                </span>
                .
              </p>
            </Surface>

            {pendingAction.action === "reject" && (
              <Select
                label="Rejection Category (Required)"
                value={rejectionCategory}
                onChange={(ev) => setRejectionCategory(ev.target.value)}
              >
                <option value="TRANSIT_CONSTRAINT">Transit Constraint</option>
                <option value="STOCK_CHANGED">Stock Changed</option>
                <option value="DONOR_RESERVE_VIOLATION">
                  Donor Reserve Violation
                </option>
                <option value="RECIPIENT_NEED_CHANGED">
                  Recipient Need Changed
                </option>
                <option value="EXPIRED_BATCH">Expired Batch</option>
                <option value="INSUFFICIENT_SHELF_LIFE">
                  Insufficient Shelf Life
                </option>
                <option value="DATA_QUALITY_CONCERN">
                  Data Quality Concern
                </option>
                <option value="OTHER">Other Operational Reason</option>
              </Select>
            )}

            <Textarea
              label="Auditable Decision Reason (Required)"
              value={reasonText}
              onChange={(ev) => setReasonText(ev.target.value)}
              placeholder="Document clinical urgency, route readiness, or inspection notes..."
              rows={3}
              required
            />

            <div className="flex-row" style={{ justifyContent: "flex-end" }}>
              <Button onClick={() => setPendingAction(null)}>Cancel</Button>
              <Button
                variant={
                  pendingAction.action === "reject" ? "danger" : "primary"
                }
                disabled={submitting}
                onClick={() => void handleConfirmAction()}
              >
                {submitting
                  ? "Recording..."
                  : `Confirm ${pendingAction.action}`}
              </Button>
            </div>
          </div>
        )}
      </Dialog>

      <ExplanationDrawer
        target={explainTarget}
        onClose={() => setExplainTarget(null)}
      />
    </PageContainer>
  );
}
