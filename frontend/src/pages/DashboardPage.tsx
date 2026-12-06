import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, FileSearch, ShieldCheck } from "lucide-react";
import { api } from "../api/endpoints";
import { ForecastBandChart, NetworkTopologySvg } from "../components/Charts";
import {
  ExplanationDrawer,
  type ExplanationTarget,
} from "../components/ExplanationDrawer";
import {
  Button,
  Chip,
  EmptyState,
  ErrorState,
  GlassSurface,
  MetricDisplay,
  PageContainer,
  SectionHeader,
  Skeleton,
  StatusBadge,
  Surface,
  Table,
} from "../components/primitives";
import type {
  DashboardSummaryData,
  ForecastResponse,
  NetworkOverviewData,
} from "../types/api";

export default function DashboardPage() {
  const [dash, setDash] = useState<DashboardSummaryData | null>(null);
  const [heroForecast, setHeroForecast] = useState<ForecastResponse | null>(
    null,
  );
  const [network, setNetwork] = useState<NetworkOverviewData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [explainTarget, setExplainTarget] = useState<ExplanationTarget | null>(
    null,
  );

  const loadAll = () => {
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);

    Promise.all([
      api.dashboard(ctrl.signal),
      api.forecasts({}, ctrl.signal),
      api.network(undefined, ctrl.signal),
    ])
      .then(([dashRes, fcRes, netRes]) => {
        setDash(dashRes.data);
        setNetwork(netRes.data);

        const urgentRow =
          dashRes.data.status_matrix.find(
            (r) => r.stockout_risk_tier === "CRITICAL",
          ) ??
          dashRes.data.status_matrix.find(
            (r) => r.stockout_risk_tier === "HIGH",
          ) ??
          dashRes.data.status_matrix[0];

        const matchedFc = urgentRow
          ? fcRes.data.items.find(
              (f) =>
                f.facility_id === urgentRow.facility_id &&
                f.medicine_id === urgentRow.medicine_id,
            )
          : fcRes.data.items[0];
        setHeroForecast(matchedFc ?? fcRes.data.items[0] ?? null);
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err);
      })
      .finally(() => setLoading(false));

    return () => ctrl.abort();
  };

  useEffect(() => {
    return loadAll();
  }, []);

  const urgentRow = useMemo(() => {
    if (!dash) return null;
    return (
      dash.status_matrix.find((r) => r.stockout_risk_tier === "CRITICAL") ??
      dash.status_matrix.find((r) => r.stockout_risk_tier === "HIGH") ??
      dash.status_matrix[0] ??
      null
    );
  }, [dash]);

  return (
    <PageContainer>
      <GlassSurface level="base" heroShape>
        <SectionHeader
          asPageHeading
          title="Regional Supply Overview"
          description="Live coordinator command canvas synthesizing stockout forecasts, expiry exposure, redistribution proposals, procurement orders, and network bottlenecks."
          actions={
            dash && (
              <div className="flex-row">
                <Chip tone="neutral">As of {dash.as_of_date}</Chip>
                <Chip tone="accent">Seed #{dash.simulator_seed}</Chip>
                <Chip tone="hypothetical">Simulated Data</Chip>
              </div>
            )
          }
        />
      </GlassSurface>

      {loading && (
        <div className="bento-grid">
          <div className="bento-hero">
            <Skeleton height={280} label="Loading priority forecast hero" />
          </div>
          <div className="bento-tall">
            <Skeleton
              height={280}
              label="Loading priority recommendation rail"
            />
          </div>
          <div className="bento-kpis">
            <Skeleton height={150} label="Loading KPI cards" />
          </div>
        </div>
      )}

      {Boolean(error) && <ErrorState error={error} onRetry={loadAll} />}

      {!loading && !error && !dash && (
        <EmptyState
          title="No regional snapshot available"
          description="Seed the demonstration regional network in Settings to generate facility inventory and forecast data."
        />
      )}

      {!loading && !error && dash && (
        <div className="bento-grid">
          <div className="bento-left-stack">
            {/* Asymmetric Hero Forecast Card */}
            <GlassSurface level="raised" heroShape className="bento-hero">
              <div className="stack-md">
                <div className="flex-between">
                  <div>
                    <span className="eyebrow">Signature Priority Watch</span>
                    <h2
                      className="type-section-title"
                      style={{ marginTop: "4px" }}
                    >
                      {urgentRow
                        ? `${urgentRow.facility_name} — ${urgentRow.medicine_name}`
                        : "Facility Demand & Cover Outlook"}
                    </h2>
                  </div>
                  {urgentRow && (
                    <StatusBadge status={urgentRow.stockout_risk_tier} />
                  )}
                </div>

                {urgentRow && (
                  <div className="flex-between">
                    <div>
                      <div className="type-hero-display num-tabular">
                        {urgentRow.usable_stock} {urgentRow.unit}
                      </div>
                      <p className="type-body-sm" style={{ margin: "4px 0 0" }}>
                        {urgentRow.days_of_cover !== null
                          ? `${urgentRow.days_of_cover.toFixed(1)} days of projected cover at ${urgentRow.forecast_daily_demand?.toFixed(1) ?? "N/A"} ${urgentRow.unit}/day`
                          : "Forecast demand rate pending calibration"}
                      </p>
                    </div>
                    <div className="flex-row">
                      <Button
                        size="sm"
                        onClick={() =>
                          setExplainTarget({
                            entityType: "STOCKOUT",
                            entityId: `${urgentRow.facility_id}:${urgentRow.medicine_id}`,
                            label: `Stockout Alert · ${urgentRow.facility_id} / ${urgentRow.medicine_id}`,
                          })
                        }
                      >
                        <FileSearch size={15} aria-hidden="true" />
                        <span>Inspect reasoning</span>
                      </Button>
                      <Link
                        to="/redistribution"
                        className="ms-btn ms-btn-primary ms-btn-sm"
                      >
                        <span>Review transfers</span>
                        <ArrowRight size={15} aria-hidden="true" />
                      </Link>
                    </div>
                  </div>
                )}

                {heroForecast && (
                  <ForecastBandChart
                    points={heroForecast.daily_forecasts.slice(0, 14)}
                    unit={heroForecast.unit}
                    title={`14-Day Demand Horizon · ${heroForecast.facility_id} (${heroForecast.medicine_id})`}
                    stockoutLabel={
                      heroForecast.predicted_stockout_date
                        ? `Stockout projected ${heroForecast.predicted_stockout_date}`
                        : null
                    }
                  />
                )}
              </div>
            </GlassSurface>

            {/* 4 Reconciled Organic-Blob KPI Cards */}
            <div className="bento-kpis">
              <Link
                to="/inventory"
                style={{ textDecoration: "none", color: "inherit" }}
              >
                <MetricDisplay
                  blobTone={1}
                  label="Usable Stock"
                  value={dash.total_usable_units.toLocaleString()}
                  sublabel={`${dash.total_expired_units} expired units excluded · Inspect batches`}
                />
              </Link>

              <Link
                to="/predictions"
                style={{ textDecoration: "none", color: "inherit" }}
              >
                <MetricDisplay
                  blobTone={2}
                  label="At-Risk Pairs"
                  value={
                    dash.critical_stockout_pairs + dash.high_stockout_pairs
                  }
                  sublabel={`${dash.critical_stockout_pairs} critical · ${dash.expiring_batches_count} expiring batches`}
                />
              </Link>

              <Link
                to="/redistribution"
                style={{ textDecoration: "none", color: "inherit" }}
              >
                <MetricDisplay
                  blobTone={3}
                  label="Open Decisions"
                  value={dash.pending_workflow_approvals}
                  sublabel={`${dash.transfer_proposals_count} transfers · ${dash.procurement_orders_recommended} orders`}
                />
              </Link>

              <Link
                to="/approvals-audit"
                style={{ textDecoration: "none", color: "inherit" }}
              >
                <MetricDisplay
                  blobTone={4}
                  label="Audit Chain"
                  value={
                    dash.audit_verification_state === "VERIFIED"
                      ? "Verified"
                      : dash.audit_verification_state === "FAILED"
                        ? "Alert"
                        : "Pending"
                  }
                  sublabel="Hash chain integrity · Open governance log"
                />
              </Link>
            </div>
          </div>

          {/* Tall Priority Recommendations Rail */}
          <Surface variant="opaque" padding="md" className="bento-tall">
            <div className="stack-md">
              <div className="flex-between">
                <div>
                  <span className="eyebrow">Actionable Queue</span>
                  <h2 className="type-section-title">Priority Interventions</h2>
                </div>
                <Chip tone="accent">
                  {dash.pending_workflow_approvals} pending
                </Chip>
              </div>

              {dash.top_transfer_proposals.length === 0 ? (
                <p className="type-body-sm" style={{ margin: 0 }}>
                  No urgent transfer proposals right now.
                </p>
              ) : (
                <div className="stack-sm">
                  {dash.top_transfer_proposals.slice(0, 3).map((trf) => (
                    <Surface
                      key={trf.proposal_id}
                      variant="subtle"
                      padding="sm"
                    >
                      <div
                        className="flex-between"
                        style={{ marginBottom: "6px" }}
                      >
                        <strong style={{ fontSize: "var(--text-sm)" }}>
                          {trf.from_facility_id} → {trf.to_facility_id} ·{" "}
                          {trf.medicine_id}
                        </strong>
                        <StatusBadge
                          status={trf.receiver_risk_before_transfer}
                        />
                      </div>
                      <p
                        className="type-body-sm"
                        style={{
                          margin: "0 0 10px",
                          fontSize: "var(--text-xs)",
                        }}
                      >
                        Move {trf.quantity} units from batch{" "}
                        <span className="mono">{trf.batch_id}</span> (arrives{" "}
                        {trf.expected_arrival_date}; avoids{" "}
                        {trf.projected_wastage_avoided.toFixed(1)} u wastage).
                      </p>
                      <div className="flex-row">
                        <Button
                          size="sm"
                          onClick={() =>
                            setExplainTarget({
                              entityType: "REDISTRIBUTION",
                              entityId: trf.proposal_id,
                              label: `Transfer ${trf.from_facility_id} -> ${trf.to_facility_id} (${trf.medicine_id})`,
                            })
                          }
                        >
                          View reasoning
                        </Button>
                        <Link
                          to="/redistribution"
                          className="ms-btn ms-btn-sm ms-btn-primary"
                        >
                          Review plan
                        </Link>
                      </div>
                    </Surface>
                  ))}
                </div>
              )}

              <div
                style={{
                  borderTop: "1px solid var(--border-hairline)",
                  paddingTop: "12px",
                }}
              >
                <span className="eyebrow" style={{ marginBottom: "8px" }}>
                  Network Bottleneck Watch ({dash.top_bottlenecks.length})
                </span>
                <div className="stack-sm">
                  {dash.top_bottlenecks.slice(0, 2).map((b) => (
                    <div
                      key={b.finding_id}
                      className="card-inner surface-subtle"
                      style={{ padding: "10px 12px" }}
                    >
                      <div
                        className="flex-between"
                        style={{ marginBottom: "4px" }}
                      >
                        <span style={{ fontSize: "13px", fontWeight: 700 }}>
                          {b.title}
                        </span>
                        <StatusBadge status={b.severity} />
                      </div>
                      <p
                        className="type-body-sm"
                        style={{ margin: 0, fontSize: "12px" }}
                      >
                        {b.summary}
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </Surface>

          {/* Wide Regional Status Matrix */}
          <Surface variant="opaque" padding="md" className="bento-wide">
            <div className="stack-md">
              <SectionHeader
                title="Facility & Medicine Status Matrix"
                description="Live reconciliation of usable inventory, forecast cover, stockout tier, and expiry exposure across every active node."
                actions={
                  <Link to="/predictions" className="ms-btn ms-btn-sm">
                    Open Forecasts
                  </Link>
                }
              />

              <Table label="Facility and medicine risk status matrix">
                <thead>
                  <tr>
                    <th scope="col">Facility</th>
                    <th scope="col">Medicine</th>
                    <th scope="col">Usable</th>
                    <th scope="col">Cover</th>
                    <th scope="col">Stockout</th>
                    <th scope="col">Expiry</th>
                    <th scope="col">Trace</th>
                  </tr>
                </thead>
                <tbody>
                  {dash.status_matrix.map((row) => (
                    <tr key={`${row.facility_id}:${row.medicine_id}`}>
                      <td>
                        <div style={{ fontWeight: 600 }}>{row.facility_id}</div>
                        <div
                          className="type-body-sm"
                          style={{ fontSize: "12px" }}
                        >
                          {row.facility_name}
                        </div>
                      </td>
                      <td>
                        <div style={{ fontWeight: 600 }}>{row.medicine_id}</div>
                        <div
                          className="type-body-sm"
                          style={{ fontSize: "12px" }}
                        >
                          {row.medicine_name}
                        </div>
                      </td>
                      <td className="num-tabular">
                        {row.usable_stock} {row.unit}
                      </td>
                      <td className="num-tabular">
                        {row.days_of_cover !== null
                          ? `${row.days_of_cover.toFixed(1)}d`
                          : "N/A"}
                      </td>
                      <td>
                        <StatusBadge status={row.stockout_risk_tier} />
                      </td>
                      <td>
                        <StatusBadge status={row.expiry_risk_tier} />
                      </td>
                      <td>
                        <Button
                          size="sm"
                          onClick={() =>
                            setExplainTarget({
                              entityType: "STOCKOUT",
                              entityId: `${row.facility_id}:${row.medicine_id}`,
                              label: `Stockout Analysis · ${row.facility_id} / ${row.medicine_id}`,
                            })
                          }
                        >
                          Explain
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </div>
          </Surface>

          {/* Network Topology & Regional Narrative */}
          <Surface variant="opaque" padding="md" className="bento-side">
            <div className="stack-md">
              <SectionHeader
                title="Regional Schematic & Reasoning"
                description="Structural corridor map and executive summary from Module 05 & Module 08."
              />

              {network && (
                <NetworkTopologySvg
                  nodes={network.nodes}
                  edges={network.edges}
                />
              )}

              <Surface variant="subtle" padding="sm">
                <div className="flex-between" style={{ marginBottom: "6px" }}>
                  <div className="flex-row">
                    <ShieldCheck size={16} aria-hidden="true" />
                    <span className="eyebrow">Module 05 Network Narrative</span>
                  </div>
                  <Link to="/reasoning" className="ms-btn ms-btn-sm">
                    Full Reasoning View
                  </Link>
                </div>
                <p className="type-body-sm" style={{ margin: 0 }}>
                  {dash.network_explanation.executive_summary}
                </p>
              </Surface>
            </div>
          </Surface>
        </div>
      )}

      <ExplanationDrawer
        target={explainTarget}
        onClose={() => setExplainTarget(null)}
      />
    </PageContainer>
  );
}
