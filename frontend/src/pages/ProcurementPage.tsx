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
import type { ProcurementOverviewData, WorkflowRecordView } from "../types/api";
import { DEFAULT_DISPLAY_TIMEZONE, formatDisplayDate } from "../utils/datetime";

interface PendingProcurementAction {
  workflow: WorkflowRecordView;
  action: "approve" | "reject" | "mark-ordered" | "mark-received";
}

export default function ProcurementPage() {
  const { user } = useAuth();
  const { pushToast } = useToast();

  const [overview, setOverview] = useState<ProcurementOverviewData | null>(
    null,
  );
  const [workflows, setWorkflows] = useState<WorkflowRecordView[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const [pendingAction, setPendingAction] =
    useState<PendingProcurementAction | null>(null);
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
      api.procurement.suggestions(ctrl.signal),
      api.procurement.workflows(ctrl.signal),
    ])
      .then(([sugRes, wfRes]) => {
        setOverview(sugRes.data);
        setWorkflows(wfRes.data.items);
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

  const handleQueueSuggestion = async (suggestionId: string) => {
    setSubmitting(true);
    try {
      await api.procurement.queueSuggestion(suggestionId);
      pushToast(
        "Procurement order queued into Module 06 approval queue.",
        "success",
      );
      loadData();
    } catch (err) {
      pushToast(
        err instanceof Error ? err.message : "Unable to queue order.",
        "error",
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirmAction = async () => {
    if (!pendingAction) return;
    if (!reasonText.trim()) {
      pushToast("Provide an audit justification before proceeding.", "warning");
      return;
    }
    setSubmitting(true);
    try {
      await api.procurement.actionWorkflow(
        pendingAction.workflow,
        pendingAction.action,
        reasonText.trim(),
        rejectionCategory,
      );
      pushToast(
        `Procurement workflow ${pendingAction.action} persisted to ledger.`,
        "success",
      );
      setPendingAction(null);
      setReasonText("");
      loadData();
    } catch (err) {
      pushToast(
        err instanceof Error ? err.message : "Failed to update workflow.",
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
          title="Procurement Planning & Replenishment"
          description="Module 04 lead-time reorder optimization separating Baseline (No Transfer), Committed (Approved Inbound), and Conditional (With Pending Proposals) to prevent duplicate orders."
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
            label="Reorder Alerts"
            value={overview.summary.reorder_alert_count}
            sublabel={`${overview.summary.emergency_review_count} emergency reviews`}
          />
          <MetricDisplay
            blobTone={2}
            label="Committed Plan Qty"
            value={overview.summary.total_committed_order_units}
            sublabel="Assumes only approved transfers"
          />
          <MetricDisplay
            blobTone={3}
            label="Conditional Plan Qty"
            value={overview.summary.total_conditional_order_units}
            sublabel="If proposed transfers complete"
          />
          <MetricDisplay
            blobTone={4}
            label="Inbound POs"
            value={overview.inbound_shipments.length}
            sublabel="Scheduled supplier deliveries"
          />
        </div>
      )}

      {!canManage && (
        <UnauthorisedState
          feature="Approve Procurement Orders"
          requiredRoles={["SUPPLY_MANAGER", "ADMIN"]}
          currentRole={user?.role ?? "VIEWER"}
        />
      )}

      {loading && <Skeleton height={260} label="Loading procurement plan" />}
      {Boolean(error) && <ErrorState error={error} onRetry={loadData} />}

      {!loading && !error && overview && (
        <div className="stack-lg">
          <Surface variant="opaque" padding="md">
            <div className="stack-sm">
              <SectionHeader
                title="Replenishment Recommendations (3 Scenario Separation)"
                description="Inspect safety stock, reorder point, lead-time uncovered gap, and transfer-adjusted order quantities."
              />
              {overview.summary.suggestions.length === 0 ? (
                <EmptyState
                  title="No procurement orders suggested"
                  description="All facility–medicine positions currently exceed reorder thresholds."
                />
              ) : (
                <Table label="Procurement order suggestions">
                  <thead>
                    <tr>
                      <th scope="col">Facility / Medicine</th>
                      <th scope="col">Action</th>
                      <th scope="col">Baseline</th>
                      <th scope="col">Committed</th>
                      <th scope="col">Conditional</th>
                      <th scope="col">ROP / Safety</th>
                      <th scope="col">Lead Arrival</th>
                      <th scope="col">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {overview.summary.suggestions.map((sug) => {
                      const queued = workflows.some(
                        (w) => w.source_recommendation_id === sug.suggestion_id,
                      );
                      return (
                        <tr key={sug.suggestion_id}>
                          <td>
                            <strong>
                              {sug.facility_id} / {sug.medicine_id}
                            </strong>
                            <div
                              className="type-body-sm"
                              style={{ fontSize: "12px" }}
                            >
                              {sug.supplier_id ?? "No supplier"}
                            </div>
                          </td>
                          <td>
                            <StatusBadge
                              status={
                                sug.stockout_before_arrival
                                  ? "CRITICAL"
                                  : sug.procurement_action
                              }
                            />
                          </td>
                          <td className="num-tabular">
                            {sug.scenarios
                              .baseline_no_transfer_order_quantity ?? "N/A"}
                          </td>
                          <td
                            className="num-tabular"
                            style={{ fontWeight: 700 }}
                          >
                            {sug.scenarios.committed_order_quantity ?? "N/A"}
                          </td>
                          <td className="num-tabular">
                            {sug.scenarios.conditional_order_quantity ?? "N/A"}
                          </td>
                          <td className="num-tabular">
                            {sug.reorder_point !== null
                              ? sug.reorder_point.toFixed(0)
                              : "N/A"}{" "}
                            /{" "}
                            {sug.safety_stock !== null
                              ? sug.safety_stock.toFixed(0)
                              : "N/A"}
                          </td>
                          <td className="num-tabular">
                            {sug.expected_arrival_date ?? "N/A"}
                            {sug.stockout_before_arrival && (
                              <div
                                className="type-body-sm"
                                style={{
                                  fontSize: "11px",
                                  color: "var(--status-critical-fg)",
                                }}
                              >
                                Uncovered:{" "}
                                {sug.uncovered_demand_before_arrival.toFixed(1)}
                              </div>
                            )}
                          </td>
                          <td>
                            <div className="flex-row">
                              <Button
                                size="sm"
                                onClick={() =>
                                  setExplainTarget({
                                    entityType: "PROCUREMENT",
                                    entityId: sug.suggestion_id,
                                    label: `Procurement · ${sug.facility_id} / ${sug.medicine_id}`,
                                  })
                                }
                              >
                                Explain
                              </Button>
                              {canManage &&
                                !queued &&
                                (sug.final_order_quantity ?? 0) > 0 && (
                                  <Button
                                    size="sm"
                                    variant="primary"
                                    disabled={submitting}
                                    onClick={() =>
                                      void handleQueueSuggestion(
                                        sug.suggestion_id,
                                      )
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

          <div className="split-2">
            <Surface variant="opaque" padding="md">
              <div className="stack-sm">
                <SectionHeader title="Module 06 Order Approval Queue" />
                {workflows.length === 0 ? (
                  <EmptyState
                    title="No queued orders"
                    description="Queue an actionable procurement recommendation above to start human sign-off."
                  />
                ) : (
                  <Table label="Procurement approval workflows">
                    <thead>
                      <tr>
                        <th scope="col">Target</th>
                        <th scope="col">Qty</th>
                        <th scope="col">Status</th>
                        <th scope="col">Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {workflows.map((wf) => (
                        <tr key={wf.workflow_id}>
                          <td>
                            <strong>
                              {wf.facility_id} / {wf.medicine_id}
                            </strong>
                            <div
                              className="mono type-body-sm"
                              style={{ fontSize: "11px" }}
                            >
                              {wf.workflow_id} · v{wf.version}
                            </div>
                          </td>
                          <td className="num-tabular">
                            {wf.original_quantity}
                          </td>
                          <td>
                            <StatusBadge status={wf.current_status} />
                          </td>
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
                              {wf.current_status === "APPROVED" &&
                                canOperate && (
                                  <Button
                                    size="sm"
                                    variant="primary"
                                    onClick={() => {
                                      setPendingAction({
                                        workflow: wf,
                                        action: "mark-ordered",
                                      });
                                      setReasonText("");
                                    }}
                                  >
                                    Mark Ordered
                                  </Button>
                                )}
                              {wf.current_status === "ORDERED" &&
                                canOperate && (
                                  <Button
                                    size="sm"
                                    variant="primary"
                                    onClick={() => {
                                      setPendingAction({
                                        workflow: wf,
                                        action: "mark-received",
                                      });
                                      setReasonText("");
                                    }}
                                  >
                                    Mark Received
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

            <Surface variant="opaque" padding="md">
              <div className="stack-sm">
                <SectionHeader title="Suppliers & Scheduled Inbound POs" />
                <Table label="Registered suppliers and MOQ rules">
                  <thead>
                    <tr>
                      <th scope="col">Supplier</th>
                      <th scope="col">Medicine</th>
                      <th scope="col">Lead Time</th>
                      <th scope="col">MOQ / Multiple</th>
                    </tr>
                  </thead>
                  <tbody>
                    {overview.suppliers.map((sup) => (
                      <tr key={sup.supplier_id}>
                        <td>
                          <strong>{sup.supplier_name}</strong>
                          <div
                            className="mono type-body-sm"
                            style={{ fontSize: "11px" }}
                          >
                            {sup.supplier_id}
                          </div>
                        </td>
                        <td>{sup.medicine_id}</td>
                        <td className="num-tabular">{sup.lead_time_days}d</td>
                        <td className="num-tabular">
                          {sup.minimum_order_quantity} / x{sup.order_multiple}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </Table>

                <Table label="Confirmed inbound shipments">
                  <thead>
                    <tr>
                      <th scope="col">Inbound ID</th>
                      <th scope="col">Target</th>
                      <th scope="col">Qty</th>
                      <th scope="col">ETA</th>
                      <th scope="col">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {overview.inbound_shipments.map((inb) => (
                      <tr key={inb.inbound_id}>
                        <td className="mono">{inb.inbound_id}</td>
                        <td>
                          {inb.facility_id} / {inb.medicine_id}
                        </td>
                        <td className="num-tabular">{inb.quantity}</td>
                        <td className="num-tabular">
                          {inb.expected_arrival_date}
                        </td>
                        <td>
                          <StatusBadge status={inb.status} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              </div>
            </Surface>
          </div>
        </div>
      )}

      <Dialog
        open={Boolean(pendingAction)}
        onClose={() => setPendingAction(null)}
        subtitle="Module 06 · Order Governance Confirmation"
        title={
          pendingAction
            ? `Confirm ${pendingAction.action.toUpperCase()} for ${pendingAction.workflow.workflow_id}`
            : "Confirm Order Action"
        }
      >
        {pendingAction && (
          <div className="stack-md">
            <Surface variant="subtle" padding="sm">
              <p className="type-body-sm" style={{ margin: 0 }}>
                Transitioning procurement order at{" "}
                <strong>{pendingAction.workflow.facility_id}</strong> for{" "}
                <strong>
                  {pendingAction.workflow.original_quantity} units of{" "}
                  {pendingAction.workflow.medicine_id}
                </strong>{" "}
                from <strong>{pendingAction.workflow.current_status}</strong>.
              </p>
            </Surface>

            {pendingAction.action === "reject" && (
              <Select
                label="Rejection Category (Required)"
                value={rejectionCategory}
                onChange={(ev) => setRejectionCategory(ev.target.value)}
              >
                <option value="PROCUREMENT_NOT_REQUIRED">
                  Procurement Not Required
                </option>
                <option value="DUPLICATE_RECOMMENDATION">
                  Duplicate Recommendation
                </option>
                <option value="STOCK_CHANGED">Stock Changed</option>
                <option value="DATA_QUALITY_CONCERN">
                  Data Quality Concern
                </option>
                <option value="OTHER">Other Operational Reason</option>
              </Select>
            )}

            <Textarea
              label="Auditable Decision Justification (Required)"
              value={reasonText}
              onChange={(ev) => setReasonText(ev.target.value)}
              placeholder="Note supplier SLA verification, PO budget authorization, or delivery confirmation..."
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
                  ? "Persisting..."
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
