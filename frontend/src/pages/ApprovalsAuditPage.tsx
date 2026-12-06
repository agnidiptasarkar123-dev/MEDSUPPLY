import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ShieldCheck } from "lucide-react";
import { api } from "../api/endpoints";
import { UnauthorisedState } from "../components/UnauthorisedState";
import {
  Button,
  Chip,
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
  useToast,
} from "../components/primitives";
import { useAuth } from "../context/AuthContext";
import type { AuditLogEntryView, AuditVerificationResult } from "../types/api";

export default function ApprovalsAuditPage() {
  const { user } = useAuth();
  const { pushToast } = useToast();

  const isAdmin = user?.role === "ADMIN";

  const [entries, setEntries] = useState<AuditLogEntryView[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [actionFilter, setActionFilter] = useState("");
  const [verification, setVerification] =
    useState<AuditVerificationResult | null>(null);
  const [loading, setLoading] = useState(isAdmin);
  const [verifying, setVerifying] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const loadAudit = () => {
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
    ])
      .then(([logRes, verRes]) => {
        setEntries(logRes.data.items);
        setTotal(logRes.data.total);
        setVerification(verRes.data);
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err);
      })
      .finally(() => setLoading(false));
    return () => ctrl.abort();
  };

  useEffect(() => {
    return loadAudit();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [page, actionFilter, isAdmin]);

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

  const totalPages = Math.max(1, Math.ceil(total / 25));

  return (
    <PageContainer>
      <GlassSurface level="base" heroShape>
        <SectionHeader
          asPageHeading
          title="Governance Approvals & Tamper-Evident Audit Trail"
          description="Module 06 append-only SHA-256 hash-chained record tracking every human approval, rejection, dispatch, receipt, login, and simulation reset."
          actions={
            <div className="flex-row">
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
          feature="Inspect Raw Audit Ledger & Run Hash Verification"
          requiredRoles={["ADMIN"]}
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
            label="Chain Head Hash"
            value={
              verification.chain_head_hash
                ? verification.chain_head_hash.slice(0, 12)
                : "EMPTY"
            }
            sublabel="Latest SHA-256 digest prefix"
          />
          <MetricDisplay
            blobTone={3}
            label="Total Events"
            value={total}
            sublabel={`Last verified ${verification.verification_timestamp}`}
          />
        </div>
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
              <option value="WORKFLOW_CREATED">WORKFLOW_CREATED</option>
              <option value="WORKFLOW_APPROVED">WORKFLOW_APPROVED</option>
              <option value="WORKFLOW_REJECTED">WORKFLOW_REJECTED</option>
              <option value="WORKFLOW_DISPATCHED">WORKFLOW_DISPATCHED</option>
              <option value="WORKFLOW_COMPLETED">WORKFLOW_COMPLETED</option>
              <option value="USER_LOGIN_SUCCESS">USER_LOGIN_SUCCESS</option>
            </Select>
          </div>

          {loading && <Skeleton height={240} label="Loading audit log" />}
          {Boolean(error) && <ErrorState error={error} onRetry={loadAudit} />}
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
    </PageContainer>
  );
}
