import { useEffect, useMemo, useState } from "react";
import { api } from "../api/endpoints";
import { NetworkTopologySvg } from "../components/Charts";
import {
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
} from "../components/primitives";
import type { NetworkOverviewData } from "../types/api";

export default function NetworkPage() {
  const [data, setData] = useState<NetworkOverviewData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const [severityFilter, setSeverityFilter] = useState("");
  const [selectedNode, setSelectedNode] = useState<string | null>(null);

  const loadNetwork = () => {
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    api
      .network(severityFilter || undefined, ctrl.signal)
      .then((res) => setData(res.data))
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err);
      })
      .finally(() => setLoading(false));
    return () => ctrl.abort();
  };

  useEffect(() => {
    return loadNetwork();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [severityFilter]);

  const visibleFindings = useMemo(() => {
    if (!data) return [];
    if (!selectedNode) return data.report.findings;
    return data.report.findings.filter((f) =>
      f.affected_facility_ids.includes(selectedNode),
    );
  }, [data, selectedNode]);

  return (
    <PageContainer>
      <GlassSurface level="base" heroShape>
        <SectionHeader
          asPageHeading
          title="Network Bottleneck Intelligence & Vulnerability"
          description="Module 08 structural graph diagnostics highlighting chronic corridor disruptions, isolated nodes, single-supplier concentration (HHI), and persistent shortage dependencies."
          actions={
            data && <Chip tone="neutral">As of {data.report.as_of_date}</Chip>
          }
        />
      </GlassSurface>

      {data && (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
            gap: "var(--space-4)",
          }}
        >
          <MetricDisplay
            blobTone={1}
            label="Critical Findings"
            value={data.report.critical_findings}
            sublabel={`${data.report.high_findings} high · ${data.report.medium_findings} medium`}
          />
          <MetricDisplay
            blobTone={2}
            label="Single-Route Corridors"
            value={
              data.report.network_dependency_summary.single_route_link_count
            }
            sublabel={`${data.report.network_dependency_summary.total_edges} total transit links`}
          />
          <MetricDisplay
            blobTone={3}
            label="Fragmentation"
            value={
              data.report.network_dependency_summary
                .network_fragmentation_components
            }
            sublabel="Connected regional sub-graphs"
          />
          <MetricDisplay
            blobTone={4}
            label="Single-Supplier Meds"
            value={
              data.report.supplier_dependency_summary.single_supplier_medicines
            }
            sublabel={`${data.report.supplier_dependency_summary.high_concentration_medicines} high-HHI medicines`}
          />
        </div>
      )}

      <Surface variant="opaque" padding="md">
        <div className="form-grid" style={{ alignItems: "end" }}>
          <Select
            label="Filter Finding Severity"
            value={severityFilter}
            onChange={(ev) => setSeverityFilter(ev.target.value)}
          >
            <option value="">All severities</option>
            <option value="CRITICAL">Critical</option>
            <option value="HIGH">High</option>
            <option value="MEDIUM">Medium</option>
            <option value="LOW">Low</option>
          </Select>
          {selectedNode && (
            <div className="flex-row">
              <Chip tone="accent">Filtered to node: {selectedNode}</Chip>
            </div>
          )}
        </div>
      </Surface>

      {loading && (
        <Skeleton height={260} label="Loading network intelligence" />
      )}
      {Boolean(error) && <ErrorState error={error} onRetry={loadNetwork} />}

      {!loading && !error && data && (
        <div className="stack-lg">
          <div className="split-2" style={{ alignItems: "start" }}>
            <Surface variant="opaque" padding="md">
              <div className="stack-sm">
                <SectionHeader
                  title="Regional Topology & Corridor Exposure"
                  description="Select any facility node below the diagram to filter findings for that facility."
                />
                <NetworkTopologySvg
                  nodes={data.nodes}
                  edges={data.edges}
                  selectedNodeId={selectedNode}
                  onSelectNode={setSelectedNode}
                />
              </div>
            </Surface>

            <Surface variant="opaque" padding="md">
              <div className="stack-sm">
                <SectionHeader
                  title="Transit Corridors & Concentration Metrics"
                  description={data.report.simulation_disclaimer}
                />
                <Table label="Directed transit links">
                  <thead>
                    <tr>
                      <th scope="col">Link</th>
                      <th scope="col">Route</th>
                      <th scope="col">Transit</th>
                      <th scope="col">Cap</th>
                      <th scope="col">Single Path</th>
                      <th scope="col">Disruptions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.edges.map((e) => (
                      <tr key={e.link_id}>
                        <td className="mono">{e.link_id}</td>
                        <td>
                          {e.from_facility_id} → {e.to_facility_id}
                        </td>
                        <td className="num-tabular">{e.transit_days}d</td>
                        <td className="num-tabular">{e.max_units}</td>
                        <td>{e.is_single_route ? "Yes" : "No"}</td>
                        <td className="num-tabular">{e.disruption_count}</td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              </div>
            </Surface>
          </div>

          <Surface variant="opaque" padding="md">
            <div className="stack-md">
              <SectionHeader
                title={`Structural Bottleneck Findings (${visibleFindings.length})`}
                description="Advisory network intelligence grounded in multi-observation history and topology rules."
              />
              {visibleFindings.length === 0 ? (
                <EmptyState
                  illustration="network"
                  title="No bottlenecks match active filters"
                  description="Clear the node or severity filter to view all detected regional structural vulnerabilities."
                />
              ) : (
                <div className="stack-sm">
                  {visibleFindings.map((finding) => (
                    <Surface
                      key={finding.finding_id}
                      variant="subtle"
                      padding="sm"
                    >
                      <div
                        className="flex-between"
                        style={{ marginBottom: "8px" }}
                      >
                        <div className="flex-row">
                          <strong>{finding.title}</strong>
                          <Chip tone="neutral">{finding.finding_type}</Chip>
                        </div>
                        <div className="flex-row">
                          <Chip tone="accent">
                            Priority:{" "}
                            {finding.score_dimensions.normalized_priority_index.toFixed(
                              0,
                            )}
                          </Chip>
                          <StatusBadge status={finding.severity} />
                        </div>
                      </div>
                      <p
                        className="editorial-measure"
                        style={{ margin: "0 0 8px" }}
                      >
                        {finding.summary}
                      </p>
                      <div className="flex-row" style={{ marginBottom: "8px" }}>
                        <Chip tone="neutral">
                          Evidence: {finding.evidence_classification}
                        </Chip>
                        <Chip tone="neutral">
                          Confidence: {finding.confidence_status}
                        </Chip>
                        {finding.affected_facility_ids.length > 0 && (
                          <Chip tone="neutral">
                            Nodes: {finding.affected_facility_ids.join(", ")}
                          </Chip>
                        )}
                      </div>
                      {finding.recommended_review_actions.length > 0 && (
                        <ul
                          style={{
                            margin: 0,
                            paddingLeft: "18px",
                            fontSize: "var(--text-sm)",
                          }}
                        >
                          {finding.recommended_review_actions.map((act, i) => (
                            <li key={i}>
                              <strong>{act.action_code}:</strong>{" "}
                              {act.description}{" "}
                              {act.advisory_only ? "(Advisory)" : ""}
                            </li>
                          ))}
                        </ul>
                      )}
                    </Surface>
                  ))}
                </div>
              )}
            </div>
          </Surface>
        </div>
      )}
    </PageContainer>
  );
}
