import { useCallback, useEffect, useMemo, useState } from "react";
import { Info } from "lucide-react";
import { api } from "../api/endpoints";
import { NetworkTopologySvg } from "../components/Charts";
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
  Tooltip,
} from "../components/primitives";
import type { NetworkOverviewData } from "../types/api";
import { DEFAULT_DISPLAY_TIMEZONE, formatDisplayDate } from "../utils/datetime";

const EDGE_PAGE_SIZE = 5;

export default function NetworkPage() {
  const [data, setData] = useState<NetworkOverviewData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const [severityFilter, setSeverityFilter] = useState("");
  const [selectedNode, setSelectedNode] = useState<string | null>(null);
  const [edgePage, setEdgePage] = useState(1);
  const [showNodeTable, setShowNodeTable] = useState(false);

  const loadNetwork = useCallback(() => {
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
  }, [severityFilter]);

  useEffect(() => {
    return loadNetwork();
  }, [loadNetwork]);

  useEffect(() => {
    setEdgePage(1);
  }, [selectedNode, severityFilter]);

  const visibleFindings = useMemo(() => {
    if (!data) return [];
    if (!selectedNode) return data.report.findings;
    return data.report.findings.filter((f) =>
      f.affected_facility_ids.includes(selectedNode),
    );
  }, [data, selectedNode]);

  const visibleEdges = useMemo(() => {
    if (!data) return [];
    if (!selectedNode) return data.edges;
    return data.edges.filter(
      (e) =>
        e.from_facility_id === selectedNode ||
        e.to_facility_id === selectedNode,
    );
  }, [data, selectedNode]);

  const edgeTotalPages = Math.max(
    1,
    Math.ceil(visibleEdges.length / EDGE_PAGE_SIZE),
  );
  const clampedEdgePage = Math.min(edgePage, edgeTotalPages);
  const pagedEdges = visibleEdges.slice(
    (clampedEdgePage - 1) * EDGE_PAGE_SIZE,
    clampedEdgePage * EDGE_PAGE_SIZE,
  );
  const edgeStartIdx =
    visibleEdges.length === 0 ? 0 : (clampedEdgePage - 1) * EDGE_PAGE_SIZE + 1;
  const edgeEndIdx = Math.min(
    clampedEdgePage * EDGE_PAGE_SIZE,
    visibleEdges.length,
  );

  const hhiEntries = useMemo(() => {
    if (!data) return [];
    return Object.entries(
      data.report.supplier_dependency_summary.hhi_by_medicine,
    );
  }, [data]);

  return (
    <PageContainer>
      <GlassSurface level="base" heroShape>
        <SectionHeader
          asPageHeading
          title="Network Bottleneck Intelligence & Vulnerability"
          description="Module 08 structural graph diagnostics highlighting chronic corridor disruptions, isolated nodes, single-supplier concentration (HHI), and persistent shortage dependencies."
          actions={
            data && (
              <div className="flex-row" style={{ flexWrap: "wrap" }}>
                <Chip tone="neutral">
                  Snapshot Date:{" "}
                  {formatDisplayDate(
                    data.report.as_of_date,
                    DEFAULT_DISPLAY_TIMEZONE,
                  )}
                </Chip>
                <Chip tone="hypothetical">Simulated Data</Chip>
              </div>
            )
          }
        />
      </GlassSurface>

      {data && (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
            gap: "var(--space-4)",
          }}
        >
          <MetricDisplay
            blobTone={1}
            label="Critical Findings"
            value={data.report.critical_findings}
            sublabel={`${data.report.high_findings} high · ${data.report.medium_findings} medium · ${data.report.low_findings} low`}
          />
          <MetricDisplay
            blobTone={2}
            label="Directed Transit Links"
            value={
              data.report.network_dependency_summary.directed_transit_links
            }
            sublabel={
              <Tooltip text="Directed corridors handle single-way inter-facility transfers; structural dependency graph edges also include facility-medicine and supplier relationships.">
                <span>
                  {
                    data.report.network_dependency_summary
                      .single_route_link_count
                  }{" "}
                  single-path ·{" "}
                  {data.report.network_dependency_summary.total_edges}{" "}
                  structural graph edges{" "}
                  <Info
                    size={12}
                    aria-hidden="true"
                    style={{ display: "inline", verticalAlign: "middle" }}
                  />
                </span>
              </Tooltip>
            }
          />
          <MetricDisplay
            blobTone={3}
            label="Graph Connectivity"
            value={`${data.report.network_dependency_summary.weakly_connected_components} weak`}
            sublabel={
              <Tooltip text="Weakly connected components ignore edge direction; strongly connected components require two-way transfer paths; disconnected components mark isolated islands.">
                <span>
                  {
                    data.report.network_dependency_summary
                      .strongly_connected_components
                  }{" "}
                  strong ·{" "}
                  {
                    data.report.network_dependency_summary
                      .disconnected_components
                  }{" "}
                  disconnected{" "}
                  <Info
                    size={12}
                    aria-hidden="true"
                    style={{ display: "inline", verticalAlign: "middle" }}
                  />
                </span>
              </Tooltip>
            }
          />
          <MetricDisplay
            blobTone={4}
            label="Single-Supplier / High HHI"
            value={`${data.report.supplier_dependency_summary.single_supplier_medicines} / ${data.report.supplier_dependency_summary.high_concentration_medicines}`}
            sublabel={
              <Tooltip text="Herfindahl-Hirschman Index (HHI = sum of squared supplier share). Single-supplier medicines automatically have HHI = 1.00 (maximum concentration).">
                <span>
                  {
                    data.report.supplier_dependency_summary
                      .medicines_with_suppliers
                  }{" "}
                  medicines sourced · HHI{" "}
                  {hhiEntries
                    .slice(0, 3)
                    .map(
                      ([m, v]) => `${m}: ${v !== null ? v.toFixed(2) : "N/A"}`,
                    )
                    .join(" · ")}{" "}
                  <Info
                    size={12}
                    aria-hidden="true"
                    style={{ display: "inline", verticalAlign: "middle" }}
                  />
                </span>
              </Tooltip>
            }
          />
        </div>
      )}

      <Surface variant="opaque" padding="md">
        <div
          className="form-grid"
          style={{ alignItems: "end", justifyContent: "space-between" }}
        >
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

          <div className="flex-row" style={{ flexWrap: "wrap" }}>
            {selectedNode && (
              <>
                <Chip tone="accent">Filtered to node: {selectedNode}</Chip>
                <Button size="sm" onClick={() => setSelectedNode(null)}>
                  Clear node filter
                </Button>
              </>
            )}
            {severityFilter && (
              <Button size="sm" onClick={() => setSeverityFilter("")}>
                Reset severity
              </Button>
            )}
          </div>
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
                  description="Select any facility node (click or press Enter) to filter findings and transit links for that facility."
                  actions={
                    <Button
                      size="sm"
                      aria-pressed={showNodeTable}
                      onClick={() => setShowNodeTable((v) => !v)}
                    >
                      {showNodeTable ? "View Schematic" : "View Node Table"}
                    </Button>
                  }
                />
                {!showNodeTable ? (
                  <NetworkTopologySvg
                    nodes={data.nodes}
                    edges={data.edges}
                    selectedNodeId={selectedNode}
                    onSelectNode={setSelectedNode}
                  />
                ) : (
                  <Table label="Regional facility node summary">
                    <thead>
                      <tr>
                        <th scope="col">Node</th>
                        <th scope="col">Type</th>
                        <th scope="col">Usable Stock</th>
                        <th scope="col">Risk Tier</th>
                        <th scope="col">Bottlenecks</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.nodes.map((node) => (
                        <tr key={node.node_id}>
                          <td className="mono">{node.node_id}</td>
                          <td>{node.node_type}</td>
                          <td className="num-tabular">{node.usable_stock}</td>
                          <td>
                            <StatusBadge status={node.risk_tier} />
                          </td>
                          <td className="num-tabular">
                            {node.bottleneck_count}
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
                <SectionHeader
                  title="Transit Corridors & Concentration Metrics"
                  description={`Showing ${edgeStartIdx}–${edgeEndIdx} of ${visibleEdges.length} directed transit links. ${data.report.simulation_disclaimer}`}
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
                    {pagedEdges.map((e) => (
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
                {visibleEdges.length > EDGE_PAGE_SIZE && (
                  <TablePagination
                    page={clampedEdgePage}
                    totalPages={edgeTotalPages}
                    totalItems={visibleEdges.length}
                    onPageChange={setEdgePage}
                  />
                )}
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
                  action={
                    (selectedNode || severityFilter) && (
                      <Button
                        size="sm"
                        onClick={() => {
                          setSelectedNode(null);
                          setSeverityFilter("");
                        }}
                      >
                        Reset all filters
                      </Button>
                    )
                  }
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
                        style={{
                          marginBottom: "8px",
                          flexWrap: "wrap",
                          gap: "8px",
                        }}
                      >
                        <div className="flex-row" style={{ flexWrap: "wrap" }}>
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
                      <div
                        className="flex-row"
                        style={{ marginBottom: "8px", flexWrap: "wrap" }}
                      >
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
