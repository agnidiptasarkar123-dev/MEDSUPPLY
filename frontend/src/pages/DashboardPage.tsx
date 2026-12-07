import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  FileSearch,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
} from "lucide-react";
import { api } from "../api/endpoints";
import {
  NetworkTopologySvg,
  TimeSeriesSupplyChart,
} from "../components/Charts";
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
  Input,
  MetricDisplay,
  PageContainer,
  SectionHeader,
  Select,
  Skeleton,
  StatusBadge,
  Surface,
  Table,
  Tabs,
} from "../components/primitives";
import type {
  DashboardSummaryData,
  DashboardTimeSeriesData,
  DashboardTimeSeriesPoint,
  NetworkOverviewData,
  TimeSeriesRangeKey,
} from "../types/api";
import {
  DEFAULT_DISPLAY_TIMEZONE,
  formatDisplayDate,
  formatDisplayDateTime,
  formatRelativeAge,
} from "../utils/datetime";

const RANGE_TABS: Array<{ key: TimeSeriesRangeKey; label: string }> = [
  { key: "7D", label: "7D" },
  { key: "1M", label: "1M" },
  { key: "6M", label: "6M" },
  { key: "1Y", label: "1Y" },
  { key: "CUSTOM", label: "Custom" },
];

const POLL_INTERVAL_MS = 30_000;
const STALE_THRESHOLD_MS = 90_000;

function addDaysIso(isoDate: string, deltaDays: number): string {
  const base = new Date(`${isoDate}T12:00:00Z`);
  if (Number.isNaN(base.getTime())) return isoDate;
  base.setUTCDate(base.getUTCDate() + deltaDays);
  return base.toISOString().slice(0, 10);
}

function advanceSimulatedPoints(
  basePoints: DashboardTimeSeriesPoint[],
  simDayOffset: number,
): { points: DashboardTimeSeriesPoint[]; simDate: string } {
  if (basePoints.length === 0 || simDayOffset <= 0) {
    return {
      points: basePoints,
      simDate: basePoints.at(-1)?.end_date ?? "",
    };
  }
  const cloned = basePoints.map((p) => ({ ...p }));
  let lastPoint = cloned[cloned.length - 1]!;
  let runningStock = lastPoint.inventory_level_units;
  const avgDemand =
    cloned.reduce((acc, p) => acc + p.demand_units, 0) /
    Math.max(1, cloned.length);

  for (let step = 1; step <= simDayOffset; step++) {
    const nextDate = addDaysIso(lastPoint.end_date, 1);
    const waveFactor = 0.9 + (step % 5) * 0.05;
    const demand = Number((avgDemand * waveFactor).toFixed(2));
    const receipt = step % 6 === 0 ? Math.round(avgDemand * 4.5) : 0;
    runningStock = Math.max(
      0,
      Number((runningStock + receipt - demand).toFixed(1)),
    );

    const nextPt: DashboardTimeSeriesPoint = {
      bucket_key: `sim-${nextDate}`,
      label: nextDate,
      start_date: nextDate,
      end_date: nextDate,
      demand_units: demand,
      inventory_level_units: runningStock,
      lower_demand_bound: Number((demand * 0.82).toFixed(2)),
      upper_demand_bound: Number((demand * 1.18).toFixed(2)),
      series_kind: "FORECAST",
      receipts_units: receipt,
    };
    cloned.push(nextPt);
    if (cloned.length > Math.max(14, basePoints.length)) {
      cloned.shift();
    }
    lastPoint = nextPt;
  }

  return {
    points: cloned,
    simDate: lastPoint.end_date,
  };
}

export default function DashboardPage() {
  const [dash, setDash] = useState<DashboardSummaryData | null>(null);
  const [network, setNetwork] = useState<NetworkOverviewData | null>(null);
  const [series, setSeries] = useState<DashboardTimeSeriesData | null>(null);
  const [loading, setLoading] = useState(true);
  const [seriesLoading, setSeriesLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [explainTarget, setExplainTarget] = useState<ExplanationTarget | null>(
    null,
  );

  // Pair & Range controls
  const [selectedFacility, setSelectedFacility] = useState<string>("");
  const [selectedMedicine, setSelectedMedicine] = useState<string>("");
  const [rangeKey, setRangeKey] = useState<TimeSeriesRangeKey>("1M");
  const [customStart, setCustomStart] = useState<string>("");
  const [customEnd, setCustomEnd] = useState<string>("");

  // Time & Polling state
  const [lastRefreshedMs, setLastRefreshedMs] = useState<number | null>(null);
  const [clockNowMs, setClockNowMs] = useState<number>(() => Date.now());

  // UI-only Demo Simulation playback state
  const [isPlayingSim, setIsPlayingSim] = useState(false);
  const [simSpeed, setSimSpeed] = useState<1 | 5>(1);
  const [simDayOffset, setSimDayOffset] = useState(0);

  const pollInFlight = useRef(false);

  useEffect(() => {
    const id = window.setInterval(() => setClockNowMs(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, []);

  const loadCore = useCallback((silent = false) => {
    const ctrl = new AbortController();
    if (!silent) {
      setLoading(true);
      setError(null);
    }

    Promise.all([
      api.dashboard(ctrl.signal),
      api.network(undefined, ctrl.signal),
    ])
      .then(([dashRes, netRes]) => {
        setDash(dashRes.data);
        setNetwork(netRes.data);
        setLastRefreshedMs(Date.now());

        const urgentRow =
          dashRes.data.status_matrix.find(
            (r) => r.stockout_risk_tier === "CRITICAL",
          ) ??
          dashRes.data.status_matrix.find(
            (r) => r.stockout_risk_tier === "HIGH",
          ) ??
          dashRes.data.status_matrix[0];

        if (urgentRow) {
          setSelectedFacility((prev) => prev || urgentRow.facility_id);
          setSelectedMedicine((prev) => prev || urgentRow.medicine_id);
        }
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        if (!silent) setError(err);
      })
      .finally(() => {
        if (!silent) setLoading(false);
        pollInFlight.current = false;
      });

    return () => ctrl.abort();
  }, []);

  useEffect(() => {
    return loadCore(false);
  }, [loadCore]);

  useEffect(() => {
    if (!dash) return;
    const ctrl = new AbortController();
    setSeriesLoading(true);

    api
      .dashboardTimeseries(
        {
          facility_id: selectedFacility || undefined,
          medicine_id: selectedMedicine || undefined,
          range: rangeKey,
          start_date:
            rangeKey === "CUSTOM" && customStart ? customStart : undefined,
          end_date: rangeKey === "CUSTOM" && customEnd ? customEnd : undefined,
        },
        ctrl.signal,
      )
      .then((res) => {
        setSeries(res.data);
        setLastRefreshedMs(Date.now());
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err);
      })
      .finally(() => setSeriesLoading(false));

    return () => ctrl.abort();
  }, [
    dash,
    selectedFacility,
    selectedMedicine,
    rangeKey,
    customStart,
    customEnd,
  ]);

  // Controlled 30s live polling when simulation playback is paused
  useEffect(() => {
    if (isPlayingSim) return;
    const id = window.setInterval(() => {
      if (pollInFlight.current) return;
      pollInFlight.current = true;
      loadCore(true);
    }, POLL_INTERVAL_MS);
    return () => window.clearInterval(id);
  }, [isPlayingSim, loadCore]);

  // UI-only deterministic simulation ticker (never mutates backend DB)
  useEffect(() => {
    if (!isPlayingSim) return;
    const stepMs = simSpeed === 5 ? 360 : 1200;
    const id = window.setInterval(() => {
      setSimDayOffset((prev) => (prev >= 30 ? 1 : prev + 1));
    }, stepMs);
    return () => window.clearInterval(id);
  }, [isPlayingSim, simSpeed]);

  const urgentRow = useMemo(() => {
    if (!dash) return null;
    if (selectedFacility && selectedMedicine) {
      const matched = dash.status_matrix.find(
        (r) =>
          r.facility_id === selectedFacility &&
          r.medicine_id === selectedMedicine,
      );
      if (matched) return matched;
    }
    return (
      dash.status_matrix.find((r) => r.stockout_risk_tier === "CRITICAL") ??
      dash.status_matrix.find((r) => r.stockout_risk_tier === "HIGH") ??
      dash.status_matrix[0] ??
      null
    );
  }, [dash, selectedFacility, selectedMedicine]);

  const facilityOptions = useMemo(() => {
    if (!dash) return [];
    const seen = new Map<string, string>();
    for (const r of dash.status_matrix) {
      if (!seen.has(r.facility_id)) seen.set(r.facility_id, r.facility_name);
    }
    return Array.from(seen.entries()).map(([id, name]) => ({ id, name }));
  }, [dash]);

  const medicineOptions = useMemo(() => {
    if (!dash) return [];
    const seen = new Map<string, string>();
    for (const r of dash.status_matrix) {
      if (!seen.has(r.medicine_id)) seen.set(r.medicine_id, r.medicine_name);
    }
    return Array.from(seen.entries()).map(([id, name]) => ({ id, name }));
  }, [dash]);

  const displaySeries = useMemo(() => {
    if (!series) return null;
    if (simDayOffset === 0) {
      return {
        points: series.points,
        simDate: null as string | null,
      };
    }
    return advanceSimulatedPoints(series.points, simDayOffset);
  }, [series, simDayOffset]);

  const displayTz = dash?.display_timezone ?? DEFAULT_DISPLAY_TIMEZONE;
  const isDataStale =
    lastRefreshedMs !== null &&
    clockNowMs - lastRefreshedMs > STALE_THRESHOLD_MS;

  const currentClockText = formatDisplayDateTime(
    new Date(clockNowMs),
    displayTz,
  );
  const snapshotTimeText = dash
    ? formatDisplayDateTime(dash.snapshot_generated_at_utc, displayTz)
    : "Loading...";

  return (
    <PageContainer>
      <GlassSurface level="base" heroShape>
        <SectionHeader
          asPageHeading
          title="Regional Supply Overview"
          description="Live coordinator command canvas synthesizing stockout forecasts, expiry exposure, redistribution proposals, procurement orders, and network bottlenecks."
          actions={
            dash && (
              <div className="flex-row" style={{ flexWrap: "wrap" }}>
                <Chip tone="neutral">
                  App Time ({displayTz}): {currentClockText}
                </Chip>
                <Chip tone="neutral">
                  Snapshot Date: {formatDisplayDate(dash.as_of_date, displayTz)}
                </Chip>
                <Chip tone="neutral">Snapshot Sync: {snapshotTimeText}</Chip>
                <Chip tone={isDataStale ? "hypothetical" : "neutral"}>
                  Last Updated: {formatRelativeAge(lastRefreshedMs, clockNowMs)}
                  {isDataStale ? " · Stale" : ""}
                </Chip>
                <Chip tone="hypothetical">
                  Simulated Data · Seed #{dash.simulator_seed}
                </Chip>
                <Button
                  size="sm"
                  aria-label="Refresh dashboard data now"
                  onClick={() => loadCore(false)}
                >
                  <RefreshCw size={14} aria-hidden="true" />
                  <span>Refresh</span>
                </Button>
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

      {Boolean(error) && (
        <ErrorState error={error} onRetry={() => loadCore(false)} />
      )}

      {!loading && !error && !dash && (
        <EmptyState
          title="No regional snapshot available"
          description="Seed the demonstration regional network in Settings to generate facility inventory and forecast data."
        />
      )}

      {!loading && !error && dash && (
        <div className="bento-grid">
          <div className="bento-left-stack">
            {/* Asymmetric Hero Time-Series Card */}
            <GlassSurface level="raised" heroShape className="bento-hero">
              <div className="stack-md">
                <div
                  className="flex-between"
                  style={{ gap: "12px", flexWrap: "wrap" }}
                >
                  <div>
                    <span className="eyebrow">Signature Priority Watch</span>
                    <h2
                      className="type-section-title"
                      style={{ marginTop: "4px" }}
                    >
                      {urgentRow
                        ? `${urgentRow.facility_name} — ${urgentRow.medicine_name}`
                        : "Facility Demand & Inventory Trajectory"}
                    </h2>
                  </div>
                  <div className="flex-row">
                    {isPlayingSim && displaySeries?.simDate && (
                      <Chip tone="hypothetical">
                        Simulation Clock: {displaySeries.simDate} ({simSpeed}x)
                      </Chip>
                    )}
                    {urgentRow && (
                      <StatusBadge status={urgentRow.stockout_risk_tier} />
                    )}
                  </div>
                </div>

                {urgentRow && (
                  <div
                    className="flex-between"
                    style={{ flexWrap: "wrap", gap: "12px" }}
                  >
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
                    <div className="flex-row" style={{ flexWrap: "wrap" }}>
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

                {/* Pair Selection, Time Range & UI-Only Simulation Controls */}
                <Surface variant="subtle" padding="sm">
                  <div className="stack-sm">
                    <div className="form-grid">
                      <Select
                        label="Facility"
                        value={selectedFacility}
                        onChange={(ev) => {
                          setSelectedFacility(ev.target.value);
                          setSimDayOffset(0);
                        }}
                      >
                        {facilityOptions.map((fac) => (
                          <option key={fac.id} value={fac.id}>
                            {fac.id} — {fac.name}
                          </option>
                        ))}
                      </Select>
                      <Select
                        label="Medicine"
                        value={selectedMedicine}
                        onChange={(ev) => {
                          setSelectedMedicine(ev.target.value);
                          setSimDayOffset(0);
                        }}
                      >
                        {medicineOptions.map((med) => (
                          <option key={med.id} value={med.id}>
                            {med.id} — {med.name}
                          </option>
                        ))}
                      </Select>
                    </div>

                    <div
                      className="flex-between"
                      style={{ gap: "10px", flexWrap: "wrap" }}
                    >
                      <Tabs
                        label="Time series range selector"
                        items={RANGE_TABS}
                        activeKey={rangeKey}
                        onChange={(k) => {
                          setRangeKey(k as TimeSeriesRangeKey);
                          setSimDayOffset(0);
                        }}
                      />

                      <div className="flex-row" style={{ flexWrap: "wrap" }}>
                        <Button
                          size="sm"
                          variant={isPlayingSim ? "primary" : "secondary"}
                          onClick={() => setIsPlayingSim((v) => !v)}
                        >
                          {isPlayingSim ? (
                            <Pause size={14} aria-hidden="true" />
                          ) : (
                            <Play size={14} aria-hidden="true" />
                          )}
                          <span>
                            {isPlayingSim
                              ? "Pause simulation"
                              : "Play simulation"}
                          </span>
                        </Button>
                        <Button
                          size="sm"
                          aria-pressed={simSpeed === 5}
                          onClick={() => setSimSpeed((s) => (s === 1 ? 5 : 1))}
                        >
                          {simSpeed}x speed
                        </Button>
                        {simDayOffset > 0 && (
                          <Button
                            size="sm"
                            onClick={() => {
                              setIsPlayingSim(false);
                              setSimDayOffset(0);
                            }}
                          >
                            <RotateCcw size={14} aria-hidden="true" />
                            <span>Reset playback</span>
                          </Button>
                        )}
                      </div>
                    </div>

                    {rangeKey === "CUSTOM" && (
                      <div className="form-grid">
                        <Input
                          type="date"
                          label="Range start date"
                          value={customStart || series?.range_start_date || ""}
                          onChange={(ev) => setCustomStart(ev.target.value)}
                        />
                        <Input
                          type="date"
                          label="Range end date"
                          value={customEnd || series?.range_end_date || ""}
                          onChange={(ev) => setCustomEnd(ev.target.value)}
                        />
                      </div>
                    )}

                    {/* Month-by-month quick navigation strip for long ranges */}
                    {series &&
                      (rangeKey === "6M" || rangeKey === "1Y") &&
                      series.monthly_strip.length > 0 && (
                        <div
                          className="flex-row"
                          role="group"
                          aria-label="Month navigation strip"
                          style={{ flexWrap: "wrap" }}
                        >
                          {series.monthly_strip.map((m) => (
                            <button
                              key={m.month_key}
                              type="button"
                              className="ms-btn ms-btn-sm"
                              onClick={() => {
                                const firstDay = `${m.month_key}-01`;
                                const monthDate = new Date(
                                  `${firstDay}T12:00:00Z`,
                                );
                                monthDate.setUTCMonth(
                                  monthDate.getUTCMonth() + 1,
                                );
                                monthDate.setUTCDate(0);
                                const lastDay = monthDate
                                  .toISOString()
                                  .slice(0, 10);
                                setRangeKey("CUSTOM");
                                setCustomStart(firstDay);
                                setCustomEnd(lastDay);
                              }}
                              title={`Inspect ${m.label} daily view`}
                            >
                              {m.label} ({Math.round(m.total_demand_units)}u)
                            </button>
                          ))}
                        </div>
                      )}
                  </div>
                </Surface>

                {seriesLoading && !series && (
                  <Skeleton height={220} label="Loading time series chart" />
                )}

                {series && displaySeries && (
                  <>
                    <div
                      className="flex-row num-tabular"
                      style={{
                        gap: "14px",
                        flexWrap: "wrap",
                        fontSize: "var(--text-xs)",
                        color: "var(--ink-muted)",
                      }}
                    >
                      <span>
                        Window:{" "}
                        <strong>
                          {series.range_start_date} → {series.range_end_date}
                        </strong>
                      </span>
                      <span>
                        Demand:{" "}
                        <strong>
                          {Math.round(
                            series.total_demand_units,
                          ).toLocaleString()}{" "}
                          {series.unit}
                        </strong>
                      </span>
                      <span>
                        Receipts:{" "}
                        <strong>
                          {Math.round(
                            series.total_receipts_units,
                          ).toLocaleString()}{" "}
                          {series.unit}
                        </strong>
                      </span>
                      <span>
                        Net Stock Change:{" "}
                        <strong>
                          {series.net_stock_change_units >= 0 ? "+" : ""}
                          {Math.round(
                            series.net_stock_change_units,
                          ).toLocaleString()}{" "}
                          {series.unit}
                        </strong>
                      </span>
                    </div>

                    <TimeSeriesSupplyChart
                      points={displaySeries.points}
                      unit={series.unit}
                      granularity={series.granularity}
                      isSimulatedLive={simDayOffset > 0 || isPlayingSim}
                      title={`${series.range_key} Demand & Inventory · ${series.facility_id} (${series.medicine_id})`}
                      stockoutLabel={
                        series.predicted_stockout_date
                          ? `Stockout projected ${series.predicted_stockout_date}`
                          : null
                      }
                    />
                  </>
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
