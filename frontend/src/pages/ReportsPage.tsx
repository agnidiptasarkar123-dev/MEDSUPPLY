import { useEffect, useState } from "react";
import { Download, FileSpreadsheet, FileText, GitCompare } from "lucide-react";
import { api } from "../api/endpoints";
import { UnauthorisedState } from "../components/UnauthorisedState";
import {
  Button,
  Chip,
  DataQualityNotice,
  EmptyState,
  ErrorState,
  GlassSurface,
  Input,
  MetricDisplay,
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
import type {
  GeneratedReportDetail,
  ReportSummaryListItem,
} from "../types/api";

export default function ReportsPage() {
  const { user } = useAuth();
  const { pushToast } = useToast();

  const [reports, setReports] = useState<ReportSummaryListItem[]>([]);
  const [selected, setSelected] = useState<GeneratedReportDetail | null>(null);
  const [compareLeft, setCompareLeft] = useState("");
  const [compareRight, setCompareRight] = useState("");
  const [comparison, setComparison] = useState<{
    summary: string;
    deltas: Array<{
      metric_id: string;
      metric_name: string;
      baseline_value: number | null;
      candidate_value: number | null;
      absolute_delta: number | null;
      interpretation: string;
    }>;
  } | null>(null);

  const [title, setTitle] = useState(
    "Q2 Regional Operational Intelligence Brief",
  );
  const [category, setCategory] = useState("EXECUTIVE_SUMMARY");
  const [facilityFilter, setFacilityFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const canGenerate =
    user?.role === "SUPPLY_MANAGER" ||
    user?.role === "DEMO_SUPPLY_MANAGER" ||
    user?.role === "PHARMACIST" ||
    user?.role === "DEMO_PHARMACIST" ||
    user?.role === "ADMIN" ||
    user?.role === "DEMO_ADMIN";

  const loadReports = (openId?: string) => {
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    api.reports
      .list(ctrl.signal)
      .then(async (res) => {
        setReports(res.data.items);
        const targetId = openId ?? res.data.items[0]?.report_id;
        if (targetId) {
          const detail = await api.reports.detail(targetId, ctrl.signal);
          setSelected(detail.data);
          const firstRep = res.data.items[0];
          const secondRep = res.data.items[1];
          if (firstRep && secondRep) {
            setCompareLeft(secondRep.report_id);
            setCompareRight(firstRep.report_id);
          }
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
    return loadReports();
  }, []);

  const handleGenerate = async () => {
    setGenerating(true);
    try {
      const res = await api.reports.generate({
        title: title.trim() || "Regional Supply Report",
        facility_ids: facilityFilter ? [facilityFilter] : [],
        medicine_ids: [],
        page: 1,
        page_size: 25,
      });
      setSelected(res.data);
      pushToast("Module 09 operational report snapshot created.", "success");
      loadReports(res.data.report_id);
    } catch (err) {
      pushToast(
        err instanceof Error ? err.message : "Unable to generate report.",
        "error",
      );
    } finally {
      setGenerating(false);
    }
  };

  const handleCompare = async () => {
    if (!compareLeft || !compareRight) return;
    try {
      const res = await api.reports.compare(compareLeft, compareRight);
      setComparison({ summary: res.data.summary, deltas: res.data.deltas });
      pushToast("Report delta comparison calculated.", "success");
    } catch (err) {
      pushToast(
        err instanceof Error ? err.message : "Comparison failed.",
        "error",
      );
    }
  };

  return (
    <PageContainer>
      <GlassSurface level="base" heroShape>
        <SectionHeader
          asPageHeading
          title="Reports, Exports & Operational Intelligence"
          description="Module 09 reconciled executive briefs preserving strict epistemic classifications (Observed, Calculated, Projected, Proposed, Simulated), report snapshot comparison, and audited JSON/CSV export."
          actions={
            selected && (
              <Chip tone="neutral">
                Audit State:{" "}
                {selected.report.executive_overview.audit_verification_state}
              </Chip>
            )
          }
        />
      </GlassSurface>

      {!canGenerate && (
        <UnauthorisedState
          feature="Generate New Reports"
          requiredRoles={["PHARMACIST", "SUPPLY_MANAGER", "ADMIN"]}
          currentRole={user?.role ?? "VIEWER"}
        />
      )}

      {canGenerate && (
        <Surface variant="opaque" padding="md">
          <div className="form-grid" style={{ alignItems: "end" }}>
            <Input
              label="Report Title"
              value={title}
              onChange={(ev) => setTitle(ev.target.value)}
            />
            <Select
              label="Report Category Scope"
              value={category}
              onChange={(ev) => setCategory(ev.target.value)}
            >
              <option value="EXECUTIVE_SUMMARY">Executive Summary</option>
              <option value="SHORTAGE_STOCKOUT">Stockout Risk</option>
              <option value="EXPIRY_WASTAGE">Expiry & Wastage</option>
              <option value="REDISTRIBUTION_BALANCING">Redistribution</option>
              <option value="PROCUREMENT_REPLENISHMENT">Procurement</option>
              <option value="BOTTLENECK_VULNERABILITY">Bottlenecks</option>
              <option value="GOVERNANCE_AUDIT">Governance & Audit</option>
              <option value="DATA_QUALITY">Data Quality</option>
            </Select>
            <Select
              label="Facility Filter"
              value={facilityFilter}
              onChange={(ev) => setFacilityFilter(ev.target.value)}
            >
              <option value="">All facilities</option>
              <option value="FAC-A">FAC-A — Metro General</option>
              <option value="FAC-B">FAC-B — North Valley</option>
              <option value="FAC-C">FAC-C — East Ridge</option>
              <option value="FAC-D">FAC-D — South River</option>
            </Select>
            <div style={{ display: "flex", justifyContent: "flex-end" }}>
              <Button
                variant="primary"
                disabled={generating}
                onClick={() => void handleGenerate()}
              >
                <FileText size={16} aria-hidden="true" />
                <span>{generating ? "Compiling..." : "Generate Report"}</span>
              </Button>
            </div>
          </div>
        </Surface>
      )}

      {loading && <Skeleton height={260} label="Loading reports" />}
      {Boolean(error) && (
        <ErrorState error={error} onRetry={() => loadReports()} />
      )}

      {!loading && !error && (
        <div className="stack-lg">
          {selected && (
            <div className="stack-md">
              <GlassSurface level="raised" heroShape>
                <div className="stack-md">
                  <div className="flex-between">
                    <div>
                      <span className="eyebrow">
                        Snapshot{" "}
                        {selected.report.snapshot_metadata.report_snapshot_id} ·{" "}
                        {selected.report.snapshot_metadata.as_of_date}
                      </span>
                      <h2 className="type-section-title">{selected.title}</h2>
                    </div>
                    <div className="flex-row">
                      <a
                        className="ms-btn ms-btn-sm"
                        href={`/api/v1/reports/${selected.report_id}/export/json`}
                        download
                      >
                        <Download size={14} aria-hidden="true" />
                        <span>Export JSON</span>
                      </a>
                      <a
                        className="ms-btn ms-btn-sm ms-btn-primary"
                        href={`/api/v1/reports/${selected.report_id}/export/csv`}
                        download
                      >
                        <FileSpreadsheet size={14} aria-hidden="true" />
                        <span>Export CSV</span>
                      </a>
                      <Button
                        size="sm"
                        disabled={selected.pdf_capability !== "AVAILABLE"}
                        title="Server-side PDF binary export capability status"
                      >
                        PDF:{" "}
                        {selected.pdf_capability === "AVAILABLE"
                          ? "Ready"
                          : "Unavailable (Use Print)"}
                      </Button>
                    </div>
                  </div>

                  {selected.pdf_capability !== "AVAILABLE" && (
                    <Chip tone="neutral">
                      PDF Capability ({selected.pdf_capability}): Honest
                      JSON/CSV exports and browser Print remain available.
                    </Chip>
                  )}

                  <div
                    style={{
                      display: "grid",
                      gridTemplateColumns:
                        "repeat(auto-fit, minmax(210px, 1fr))",
                      gap: "var(--space-4)",
                    }}
                  >
                    {selected.report.executive_overview.kpis
                      .slice(0, 4)
                      .map((k, idx) => (
                        <MetricDisplay
                          key={k.metric_id}
                          blobTone={((idx % 4) + 1) as 1 | 2 | 3 | 4}
                          label={k.metric_name}
                          value={`${String(k.value ?? "N/A")} ${k.unit}`}
                          sublabel={`${k.evidence_classification} · ${k.source_module}`}
                        />
                      ))}
                  </div>

                  {selected.report.data_quality_report.total_issues > 0 && (
                    <DataQualityNotice
                      warnings={selected.report.data_quality_report.issues.map(
                        (i) =>
                          `${i.affected_entity} (${i.severity}): ${i.impact_on_report_interpretation}`,
                      )}
                    />
                  )}
                </div>
              </GlassSurface>

              <Surface variant="opaque" padding="md">
                <div className="stack-sm">
                  <SectionHeader title="Executive Operational Narrative (Module 09)" />
                  {selected.report.executive_narrative.sections.map((sec) => (
                    <Surface
                      key={sec.question_number}
                      variant="subtle"
                      padding="sm"
                    >
                      <div
                        className="flex-between"
                        style={{ marginBottom: "4px" }}
                      >
                        <strong>
                          Q{sec.question_number}: {sec.question}
                        </strong>
                        {sec.insufficient_evidence && (
                          <Chip tone="neutral">Insufficient Evidence</Chip>
                        )}
                      </div>
                      <p
                        className="editorial-measure type-body-sm"
                        style={{ margin: 0 }}
                      >
                        {sec.answer}
                      </p>
                    </Surface>
                  ))}
                </div>
              </Surface>

              <Surface variant="opaque" padding="md">
                <div className="stack-sm">
                  <SectionHeader title="All Authoritative KPI Figures" />
                  <Table label="Report KPIs and provenance">
                    <thead>
                      <tr>
                        <th scope="col">Metric</th>
                        <th scope="col">Value</th>
                        <th scope="col">Epistemic Class</th>
                        <th scope="col">Source</th>
                      </tr>
                    </thead>
                    <tbody>
                      {selected.report.executive_overview.kpis.map((k) => (
                        <tr key={k.metric_id}>
                          <td>{k.metric_name}</td>
                          <td className="num-tabular mono">
                            {String(k.value ?? "N/A")} {k.unit}
                          </td>
                          <td>
                            <StatusBadge status={k.evidence_classification} />
                          </td>
                          <td className="mono type-body-sm">
                            {k.source_module}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </Table>
                </div>
              </Surface>
            </div>
          )}

          {reports.length >= 2 && (
            <Surface variant="opaque" padding="md">
              <div className="stack-md">
                <SectionHeader title="Compare Historical Report Snapshots" />
                <div className="form-grid" style={{ alignItems: "end" }}>
                  <Select
                    label="Baseline Snapshot"
                    value={compareLeft}
                    onChange={(ev) => setCompareLeft(ev.target.value)}
                  >
                    {reports.map((r) => (
                      <option key={r.report_id} value={r.report_id}>
                        {r.title} ({r.report_id})
                      </option>
                    ))}
                  </Select>
                  <Select
                    label="Candidate Snapshot"
                    value={compareRight}
                    onChange={(ev) => setCompareRight(ev.target.value)}
                  >
                    {reports.map((r) => (
                      <option key={r.report_id} value={r.report_id}>
                        {r.title} ({r.report_id})
                      </option>
                    ))}
                  </Select>
                  <div style={{ display: "flex", justifyContent: "flex-end" }}>
                    <Button onClick={() => void handleCompare()}>
                      <GitCompare size={16} aria-hidden="true" />
                      <span>Compare Reports</span>
                    </Button>
                  </div>
                </div>

                {comparison && (
                  <div className="stack-sm">
                    <p className="type-body-sm" style={{ margin: 0 }}>
                      {comparison.summary}
                    </p>
                    <Table label="Report comparison deltas">
                      <thead>
                        <tr>
                          <th scope="col">Metric</th>
                          <th scope="col">Baseline</th>
                          <th scope="col">Candidate</th>
                          <th scope="col">Delta</th>
                          <th scope="col">Interpretation</th>
                        </tr>
                      </thead>
                      <tbody>
                        {comparison.deltas.map((d) => (
                          <tr key={d.metric_id}>
                            <td>{d.metric_name}</td>
                            <td className="num-tabular">
                              {d.baseline_value ?? "N/A"}
                            </td>
                            <td className="num-tabular">
                              {d.candidate_value ?? "N/A"}
                            </td>
                            <td className="num-tabular">
                              {d.absolute_delta ?? "N/A"}
                            </td>
                            <td className="type-body-sm">{d.interpretation}</td>
                          </tr>
                        ))}
                      </tbody>
                    </Table>
                  </div>
                )}
              </div>
            </Surface>
          )}

          <Surface variant="opaque" padding="md">
            <div className="stack-sm">
              <SectionHeader title="Saved Operational Reports Archive" />
              {reports.length === 0 ? (
                <EmptyState
                  title="No saved reports"
                  description="Generate an operational report above to freeze an audit-backed regional brief."
                />
              ) : (
                <Table label="Saved report archive">
                  <thead>
                    <tr>
                      <th scope="col">Title</th>
                      <th scope="col">Report ID</th>
                      <th scope="col">As Of</th>
                      <th scope="col">Audit State</th>
                      <th scope="col">Inspect</th>
                    </tr>
                  </thead>
                  <tbody>
                    {reports.map((r) => (
                      <tr key={r.report_id}>
                        <td style={{ fontWeight: 600 }}>{r.title}</td>
                        <td className="mono">{r.report_id}</td>
                        <td className="num-tabular">{r.as_of_date}</td>
                        <td>
                          <StatusBadge status={r.audit_verification_state} />
                        </td>
                        <td>
                          <Button
                            size="sm"
                            variant={
                              selected?.report_id === r.report_id
                                ? "primary"
                                : "secondary"
                            }
                            onClick={() => loadReports(r.report_id)}
                          >
                            Open Brief
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              )}
            </div>
          </Surface>
        </div>
      )}
    </PageContainer>
  );
}
