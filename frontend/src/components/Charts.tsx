import { useId, useState } from "react";
import type {
  DailyForecastPoint,
  DashboardTimeSeriesPoint,
  GraphEdgeView,
  GraphNodeView,
  RiskTier,
} from "../types/api";
import { Button, StatusBadge, Table } from "./primitives";

interface PointXY {
  x: number;
  y: number;
}

function buildSmoothCurvePath(pts: PointXY[]): string {
  const first = pts[0];
  if (!first) return "";
  if (pts.length === 1) return `M${first.x.toFixed(1)},${first.y.toFixed(1)}`;
  let d = `M${first.x.toFixed(1)},${first.y.toFixed(1)}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[Math.max(0, i - 1)] ?? first;
    const p1 = pts[i] ?? first;
    const p2 = pts[i + 1] ?? p1;
    const p3 = pts[Math.min(pts.length - 1, i + 2)] ?? p2;
    const cp1x = p1.x + (p2.x - p0.x) / 6;
    const cp1y = p1.y + (p2.y - p0.y) / 6;
    const cp2x = p2.x - (p3.x - p1.x) / 6;
    const cp2y = p2.y - (p3.y - p1.y) / 6;
    d += ` C${cp1x.toFixed(1)},${cp1y.toFixed(1)} ${cp2x.toFixed(1)},${cp2y.toFixed(1)} ${p2.x.toFixed(1)},${p2.y.toFixed(1)}`;
  }
  return d;
}

export function TimeSeriesSupplyChart({
  points,
  unit,
  title,
  granularity,
  stockoutLabel,
  isSimulatedLive = false,
}: {
  points: DashboardTimeSeriesPoint[];
  unit: string;
  title: string;
  granularity: "DAILY" | "MONTHLY";
  stockoutLabel?: string | null;
  isSimulatedLive?: boolean;
}) {
  const [showTable, setShowTable] = useState(false);
  const [activeIndex, setActiveIndex] = useState<number | null>(null);
  const gradId = useId().replace(/:/g, "");

  if (points.length === 0) {
    return (
      <p className="type-body-sm" style={{ margin: 0 }}>
        No historical or forecast time-series points available for this
        selection.
      </p>
    );
  }

  const width = 760;
  const height = 268;
  const pad = { top: 30, right: 56, bottom: 42, left: 54 };
  const innerW = width - pad.left - pad.right;
  const innerH = height - pad.top - pad.bottom;

  const demandVals = points.flatMap((p) => [
    p.demand_units,
    p.lower_demand_bound ?? p.demand_units,
    p.upper_demand_bound ?? p.demand_units,
  ]);
  const stockVals = points.map((p) => p.inventory_level_units);

  const maxDemand = Math.max(10, ...demandVals) * 1.2;
  const maxStock = Math.max(20, ...stockVals) * 1.15;

  const xFor = (i: number) =>
    pad.left +
    (points.length === 1 ? innerW / 2 : (i / (points.length - 1)) * innerW);
  const yDemand = (v: number) =>
    pad.top + innerH - (Math.max(0, v) / maxDemand) * innerH;
  const yStock = (v: number) =>
    pad.top + innerH - (Math.max(0, v) / maxStock) * innerH;

  const demandPointsXY: PointXY[] = points.map((p, i) => ({
    x: xFor(i),
    y: yDemand(p.demand_units),
  }));
  const stockPointsXY: PointXY[] = points.map((p, i) => ({
    x: xFor(i),
    y: yStock(p.inventory_level_units),
  }));

  const firstForecastIdx = points.findIndex(
    (p) => p.series_kind === "FORECAST",
  );
  const splitIdx =
    firstForecastIdx === -1
      ? points.length - 1
      : Math.max(0, firstForecastIdx - 1);

  const observedDemandXY =
    firstForecastIdx === 0 ? [] : demandPointsXY.slice(0, splitIdx + 1);
  const forecastDemandXY =
    firstForecastIdx === -1
      ? []
      : demandPointsXY.slice(Math.max(0, firstForecastIdx - 1));

  const observedDemandPath = buildSmoothCurvePath(observedDemandXY);
  const forecastDemandPath = buildSmoothCurvePath(forecastDemandXY);
  const stockCurvePath = buildSmoothCurvePath(stockPointsXY);

  const forecastBandIndices = points
    .map((p, i) => ({ p, i }))
    .filter(
      ({ p }) => p.lower_demand_bound !== null && p.upper_demand_bound !== null,
    );

  const bandPath =
    forecastBandIndices.length >= 2
      ? `M${forecastBandIndices
          .map(
            ({ p, i }) =>
              `${xFor(i).toFixed(1)},${yDemand(p.upper_demand_bound ?? 0).toFixed(1)}`,
          )
          .join(" L")} L${[...forecastBandIndices]
          .reverse()
          .map(
            ({ p, i }) =>
              `${xFor(i).toFixed(1)},${yDemand(p.lower_demand_bound ?? 0).toFixed(1)}`,
          )
          .join(" L")} Z`
      : null;

  const demandGridTicks = [0, maxDemand * 0.5, maxDemand];
  const stockGridTicks = [0, maxStock * 0.5, maxStock];
  const lastIdx = points.length - 1;
  const midIdx = Math.floor(lastIdx / 2);
  const hoveredPoint =
    activeIndex !== null && points[activeIndex]
      ? points[activeIndex]
      : points[lastIdx];

  return (
    <div className="stack-sm">
      <div className="flex-between" style={{ gap: "10px", flexWrap: "wrap" }}>
        <div className="flex-row" style={{ gap: "8px", flexWrap: "wrap" }}>
          <span style={{ fontSize: "var(--text-sm)", fontWeight: 700 }}>
            {title}
          </span>
          {isSimulatedLive && (
            <span
              className="ms-chip"
              style={{
                background: "var(--status-hypothetical-bg)",
                color: "var(--status-hypothetical-fg)",
                borderColor: "var(--status-hypothetical-border)",
              }}
            >
              SIMULATED LIVE
            </span>
          )}
          {stockoutLabel && (
            <span
              className="ms-chip"
              style={{
                background: "var(--status-critical-bg)",
                color: "var(--status-critical-fg)",
                borderColor: "var(--status-critical-border)",
              }}
            >
              {stockoutLabel}
            </span>
          )}
        </div>
        <Button
          size="sm"
          aria-pressed={showTable}
          onClick={() => setShowTable((v) => !v)}
        >
          {showTable ? "View Chart" : "View Data Table"}
        </Button>
      </div>

      {!showTable ? (
        <div
          className="surface-subtle card-inner"
          style={{ padding: "var(--space-3)" }}
        >
          {/* Non-color-only legend distinguishing both series & forecast boundary */}
          <div
            className="flex-between"
            style={{
              marginBottom: "8px",
              fontSize: "var(--text-xs)",
              flexWrap: "wrap",
              gap: "8px",
            }}
          >
            <div className="flex-row" style={{ gap: "14px", flexWrap: "wrap" }}>
              <span className="flex-row" style={{ gap: "6px" }}>
                <svg width="24" height="10" aria-hidden="true">
                  <line
                    x1="0"
                    y1="5"
                    x2="24"
                    y2="5"
                    stroke="var(--accent)"
                    strokeWidth="2.5"
                  />
                </svg>
                <span>Observed Demand ({unit})</span>
              </span>
              <span className="flex-row" style={{ gap: "6px" }}>
                <svg width="24" height="10" aria-hidden="true">
                  <line
                    x1="0"
                    y1="5"
                    x2="24"
                    y2="5"
                    stroke="var(--accent)"
                    strokeWidth="2.5"
                    strokeDasharray="5 3"
                  />
                </svg>
                <span>Forecast Demand &amp; Bounds</span>
              </span>
              <span className="flex-row" style={{ gap: "6px" }}>
                <svg width="24" height="10" aria-hidden="true">
                  <line
                    x1="0"
                    y1="5"
                    x2="24"
                    y2="5"
                    stroke="var(--status-healthy-border)"
                    strokeWidth="2.5"
                  />
                  <circle
                    cx="12"
                    cy="5"
                    r="3"
                    fill="var(--status-healthy-border)"
                  />
                </svg>
                <span>Inventory Level ({unit})</span>
              </span>
            </div>

            {hoveredPoint && (
              <div
                className="num-tabular"
                aria-live="polite"
                style={{ color: "var(--ink-muted)", fontWeight: 600 }}
              >
                {hoveredPoint.label} ({hoveredPoint.series_kind}): Demand{" "}
                {hoveredPoint.demand_units.toFixed(1)} · Stock{" "}
                {Math.round(
                  hoveredPoint.inventory_level_units,
                ).toLocaleString()}{" "}
                {unit}
              </div>
            )}
          </div>

          <svg
            viewBox={`0 0 ${width} ${height}`}
            role="img"
            aria-label={`${title}: ${granularity.toLowerCase()} dual-series chart of demand and inventory levels across ${points.length} buckets`}
            style={{
              width: "100%",
              height: "auto",
              maxHeight: "280px",
              display: "block",
            }}
          >
            <title>{title}</title>
            <defs>
              <linearGradient
                id={`tsDemandFill-${gradId}`}
                x1="0"
                y1="0"
                x2="0"
                y2="1"
              >
                <stop
                  offset="0%"
                  stopColor="var(--accent)"
                  stopOpacity="0.18"
                />
                <stop
                  offset="100%"
                  stopColor="var(--accent-warm)"
                  stopOpacity="0.02"
                />
              </linearGradient>
            </defs>

            {/* Axis captions */}
            <text
              x={pad.left - 8}
              y={14}
              textAnchor="end"
              fontSize="10"
              fontWeight="600"
              fill="var(--accent)"
            >
              Demand
            </text>
            <text
              x={pad.left + innerW + 8}
              y={14}
              textAnchor="start"
              fontSize="10"
              fontWeight="600"
              fill="var(--status-healthy-border)"
            >
              Stock
            </text>

            {demandGridTicks.map((tick, idx) => {
              const y = yDemand(tick);
              const stockTick = stockGridTicks[idx] ?? 0;
              return (
                <g key={idx}>
                  <line
                    x1={pad.left}
                    y1={y}
                    x2={pad.left + innerW}
                    y2={y}
                    stroke="var(--border-hairline)"
                    strokeDasharray="4 4"
                  />
                  <text
                    x={pad.left - 8}
                    y={y + 4}
                    textAnchor="end"
                    fontSize="11"
                    fill="var(--ink-muted)"
                  >
                    {Math.round(tick)}
                  </text>
                  <text
                    x={pad.left + innerW + 8}
                    y={y + 4}
                    textAnchor="start"
                    fontSize="11"
                    fill="var(--status-healthy-fg)"
                  >
                    {Math.round(stockTick).toLocaleString()}
                  </text>
                </g>
              );
            })}

            {/* Forecast boundary vertical rule */}
            {firstForecastIdx > 0 && firstForecastIdx < points.length && (
              <g>
                <line
                  x1={xFor(splitIdx)}
                  y1={pad.top}
                  x2={xFor(splitIdx)}
                  y2={pad.top + innerH}
                  stroke="var(--accent-warm)"
                  strokeDasharray="3 3"
                  strokeWidth="1.5"
                />
                <text
                  x={xFor(splitIdx)}
                  y={pad.top - 8}
                  textAnchor="middle"
                  fontSize="10"
                  fontWeight="700"
                  fill="var(--accent)"
                >
                  Forecast Horizon →
                </text>
              </g>
            )}

            {bandPath && (
              <path d={bandPath} fill="var(--accent-soft)" fillOpacity="0.6" />
            )}

            {observedDemandPath && (
              <path
                d={observedDemandPath}
                fill="none"
                stroke="var(--accent)"
                strokeWidth="2.5"
                strokeLinecap="round"
              />
            )}

            {forecastDemandPath && (
              <path
                d={forecastDemandPath}
                fill="none"
                stroke="var(--accent)"
                strokeWidth="2.5"
                strokeDasharray="6 4"
                strokeLinecap="round"
              />
            )}

            {stockCurvePath && (
              <path
                d={stockCurvePath}
                fill="none"
                stroke="var(--status-healthy-border)"
                strokeWidth="2.4"
                strokeLinecap="round"
              />
            )}

            {/* Interactive focus targets */}
            {points.map((pt, i) => {
              const cx = xFor(i);
              const dy = yDemand(pt.demand_units);
              const sy = yStock(pt.inventory_level_units);
              const isSelected = activeIndex === i;
              return (
                <g
                  key={pt.bucket_key}
                  style={{ cursor: "pointer" }}
                  onMouseEnter={() => setActiveIndex(i)}
                  onClick={() => setActiveIndex(i)}
                >
                  <circle
                    cx={cx}
                    cy={sy}
                    r={isSelected ? 5 : 2.8}
                    fill="var(--status-healthy-border)"
                    stroke="var(--surface-opaque)"
                    strokeWidth="1.5"
                  />
                  <circle
                    cx={cx}
                    cy={dy}
                    r={isSelected ? 4.5 : 2.2}
                    fill="var(--accent)"
                    stroke="var(--surface-opaque)"
                    strokeWidth="1.2"
                  />
                </g>
              );
            })}

            <text
              x={pad.left}
              y={height - 12}
              fontSize="11"
              fill="var(--ink-muted)"
            >
              {points[0]?.label}
            </text>
            {midIdx > 0 && midIdx < lastIdx && (
              <text
                x={xFor(midIdx)}
                y={height - 12}
                textAnchor="middle"
                fontSize="11"
                fill="var(--ink-muted)"
              >
                {points[midIdx]?.label}
              </text>
            )}
            <text
              x={pad.left + innerW}
              y={height - 12}
              textAnchor="end"
              fontSize="11"
              fill="var(--ink-muted)"
            >
              {points[lastIdx]?.label}
            </text>
          </svg>
        </div>
      ) : (
        <Table label={`${title} numerical demand and inventory series`}>
          <thead>
            <tr>
              <th scope="col">Bucket</th>
              <th scope="col">Type</th>
              <th scope="col">Demand ({unit})</th>
              <th scope="col">Inventory Level ({unit})</th>
              <th scope="col">Receipts</th>
              <th scope="col">Forecast Bounds</th>
            </tr>
          </thead>
          <tbody>
            {points.slice(0, 31).map((pt) => (
              <tr key={pt.bucket_key}>
                <td className="num-tabular">{pt.label}</td>
                <td>{pt.series_kind}</td>
                <td className="num-tabular">{pt.demand_units.toFixed(1)}</td>
                <td className="num-tabular">
                  {Math.round(pt.inventory_level_units).toLocaleString()}
                </td>
                <td className="num-tabular">{Math.round(pt.receipts_units)}</td>
                <td className="num-tabular">
                  {pt.lower_demand_bound !== null &&
                  pt.upper_demand_bound !== null
                    ? `${pt.lower_demand_bound.toFixed(1)} – ${pt.upper_demand_bound.toFixed(1)}`
                    : "Observed"}
                </td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </div>
  );
}

export function ForecastBandChart({
  points,
  unit,
  title,
  stockoutLabel,
}: {
  points: DailyForecastPoint[];
  unit: string;
  title: string;
  stockoutLabel?: string | null;
}) {
  const [showTable, setShowTable] = useState(false);
  const gradId = useId().replace(/:/g, "");

  if (points.length === 0) {
    return (
      <p className="type-body-sm" style={{ margin: 0 }}>
        No forecast horizon points available for this selection.
      </p>
    );
  }

  const width = 720;
  const height = 240;
  const pad = { top: 28, right: 24, bottom: 36, left: 48 };
  const innerW = width - pad.left - pad.right;
  const innerH = height - pad.top - pad.bottom;

  const vals = points.flatMap((p) => [
    p.lower_prediction_bound ?? 0,
    p.predicted_units ?? 0,
    p.upper_prediction_bound ?? 0,
  ]);
  const maxVal = Math.max(1, ...vals) * 1.15;
  const xFor = (i: number) =>
    pad.left +
    (points.length === 1 ? innerW / 2 : (i / (points.length - 1)) * innerW);
  const yFor = (v: number) =>
    pad.top + innerH - (Math.max(0, v) / maxVal) * innerH;

  const expectedXY: PointXY[] = points.map((p, i) => ({
    x: xFor(i),
    y: yFor(p.predicted_units ?? 0),
  }));
  const upperXY: PointXY[] = points.map((p, i) => ({
    x: xFor(i),
    y: yFor(p.upper_prediction_bound ?? 0),
  }));
  const lowerXY: PointXY[] = points.map((p, i) => ({
    x: xFor(i),
    y: yFor(p.lower_prediction_bound ?? 0),
  }));

  const expectedCurve = buildSmoothCurvePath(expectedXY);
  const areaBottom = `${xFor(points.length - 1).toFixed(1)},${(pad.top + innerH).toFixed(1)} L${xFor(0).toFixed(1)},${(pad.top + innerH).toFixed(1)} Z`;
  const areaCurve = `${expectedCurve} L${areaBottom}`;
  const bandPath = `M${upperXY.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" L")} L${[
    ...lowerXY,
  ]
    .reverse()
    .map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`)
    .join(" L")} Z`;

  const gridTicks = [0, maxVal * 0.5, maxVal];
  const lastIdx = points.length - 1;
  const midIdx = Math.floor(lastIdx / 2);

  return (
    <div className="stack-sm">
      <div className="flex-between">
        <div>
          <span style={{ fontSize: "var(--text-sm)", fontWeight: 700 }}>
            {title}
          </span>
          {stockoutLabel && (
            <span
              className="ms-chip"
              style={{
                marginLeft: "10px",
                background: "var(--status-critical-bg)",
                color: "var(--status-critical-fg)",
                borderColor: "var(--status-critical-border)",
              }}
            >
              {stockoutLabel}
            </span>
          )}
        </div>
        <Button
          size="sm"
          aria-pressed={showTable}
          onClick={() => setShowTable((v) => !v)}
        >
          {showTable ? "View Chart" : "View Data Table"}
        </Button>
      </div>

      {!showTable ? (
        <div
          className="surface-subtle card-inner"
          style={{ padding: "var(--space-3)" }}
        >
          <svg
            viewBox={`0 0 ${width} ${height}`}
            role="img"
            aria-label={`${title}: smooth daily demand forecast and uncertainty interval across ${points.length} days`}
            style={{
              width: "100%",
              height: "auto",
              maxHeight: "260px",
              display: "block",
            }}
          >
            <title>{title}</title>
            <defs>
              <linearGradient
                id={`forecastFill-${gradId}`}
                x1="0"
                y1="0"
                x2="0"
                y2="1"
              >
                <stop
                  offset="0%"
                  stopColor="var(--accent)"
                  stopOpacity="0.24"
                />
                <stop
                  offset="100%"
                  stopColor="var(--accent-warm)"
                  stopOpacity="0.03"
                />
              </linearGradient>
            </defs>

            {gridTicks.map((tick, idx) => {
              const y = yFor(tick);
              return (
                <g key={idx}>
                  <line
                    x1={pad.left}
                    y1={y}
                    x2={pad.left + innerW}
                    y2={y}
                    stroke="var(--border-hairline)"
                    strokeDasharray="4 4"
                  />
                  <text
                    x={pad.left - 8}
                    y={y + 4}
                    textAnchor="end"
                    fontSize="11"
                    fill="var(--ink-muted)"
                  >
                    {Math.round(tick)}
                  </text>
                </g>
              );
            })}

            <path d={bandPath} fill="var(--accent-soft)" fillOpacity="0.55" />
            <path d={areaCurve} fill={`url(#forecastFill-${gradId})`} />
            <path
              d={expectedCurve}
              fill="none"
              stroke="var(--accent)"
              strokeWidth="2.75"
              strokeLinecap="round"
            />

            {expectedXY.at(-1) && (
              <circle
                cx={expectedXY.at(-1)!.x}
                cy={expectedXY.at(-1)!.y}
                r="4.5"
                fill="var(--accent-warm)"
                stroke="var(--surface-opaque)"
                strokeWidth="2"
              />
            )}

            <text
              x={pad.left}
              y={height - 10}
              fontSize="11"
              fill="var(--ink-muted)"
            >
              {points[0]?.forecast_date}
            </text>
            {midIdx > 0 && midIdx < lastIdx && (
              <text
                x={xFor(midIdx)}
                y={height - 10}
                textAnchor="middle"
                fontSize="11"
                fill="var(--ink-muted)"
              >
                {points[midIdx]?.forecast_date}
              </text>
            )}
            <text
              x={pad.left + innerW}
              y={height - 10}
              textAnchor="end"
              fontSize="11"
              fill="var(--ink-muted)"
            >
              {points[lastIdx]?.forecast_date}
            </text>
          </svg>
          <p
            className="type-body-sm"
            style={{ margin: "6px 0 0", fontSize: "var(--text-xs)" }}
          >
            Unit: {unit}. Primary curve shows expected daily demand; translucent
            ribbon indicates predicted upper and lower bounds.
          </p>
        </div>
      ) : (
        <Table label={`${title} numerical forecast horizon`}>
          <thead>
            <tr>
              <th scope="col">Date</th>
              <th scope="col">Day</th>
              <th scope="col">Expected ({unit})</th>
              <th scope="col">Lower Bound</th>
              <th scope="col">Upper Bound</th>
            </tr>
          </thead>
          <tbody>
            {points.slice(0, 14).map((pt) => (
              <tr key={pt.forecast_date}>
                <td className="num-tabular">{pt.forecast_date}</td>
                <td>{pt.weekday_name}</td>
                <td className="num-tabular">
                  {pt.predicted_units !== null
                    ? pt.predicted_units.toFixed(1)
                    : "N/A"}
                </td>
                <td className="num-tabular">
                  {pt.lower_prediction_bound !== null
                    ? pt.lower_prediction_bound.toFixed(1)
                    : "N/A"}
                </td>
                <td className="num-tabular">
                  {pt.upper_prediction_bound !== null
                    ? pt.upper_prediction_bound.toFixed(1)
                    : "N/A"}
                </td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </div>
  );
}

const NODE_COORDS: Record<string, { x: number; y: number }> = {
  "FAC-A": { x: 150, y: 108 },
  "FAC-B": { x: 490, y: 68 },
  "FAC-C": { x: 490, y: 226 },
  "FAC-D": { x: 150, y: 252 },
};

function nodeTone(tier: string): { fill: string; stroke: string } {
  const key = tier.toUpperCase() as RiskTier;
  if (key === "CRITICAL") {
    return {
      fill: "var(--status-critical-bg)",
      stroke: "var(--status-critical-border)",
    };
  }
  if (key === "HIGH") {
    return {
      fill: "var(--status-high-bg)",
      stroke: "var(--status-high-border)",
    };
  }
  if (key === "MEDIUM") {
    return {
      fill: "var(--status-medium-bg)",
      stroke: "var(--status-medium-border)",
    };
  }
  return {
    fill: "var(--status-low-bg)",
    stroke: "var(--status-low-border)",
  };
}

export function NetworkTopologySvg({
  nodes,
  edges,
  selectedNodeId,
  onSelectNode,
}: {
  nodes: GraphNodeView[];
  edges: GraphEdgeView[];
  selectedNodeId?: string | null;
  onSelectNode?: (nodeId: string | null) => void;
}) {
  const markerId = useId().replace(/:/g, "");

  return (
    <div className="stack-sm">
      <div
        className="surface-subtle card-inner"
        style={{ padding: "var(--space-3)" }}
      >
        <svg
          viewBox="0 0 640 316"
          role="img"
          aria-label="Regional supply network schematic showing facility nodes and directed transit corridors"
          style={{ width: "100%", height: "auto", display: "block" }}
        >
          <title>Regional Healthcare Supply Network</title>
          <defs>
            <marker
              id={`arrow-${markerId}`}
              markerWidth="8"
              markerHeight="8"
              refX="7"
              refY="3.5"
              orient="auto"
            >
              <polygon points="0 0, 8 3.5, 0 7" fill="var(--accent)" />
            </marker>
            <marker
              id={`arrow-warn-${markerId}`}
              markerWidth="8"
              markerHeight="8"
              refX="7"
              refY="3.5"
              orient="auto"
            >
              <polygon
                points="0 0, 8 3.5, 0 7"
                fill="var(--status-critical-border)"
              />
            </marker>
          </defs>

          {edges.map((edge) => {
            const from = NODE_COORDS[edge.from_facility_id] ?? {
              x: 120,
              y: 120,
            };
            const to = NODE_COORDS[edge.to_facility_id] ?? {
              x: 420,
              y: 120,
            };
            const dx = to.x - from.x;
            const dy = to.y - from.y;
            const len = Math.hypot(dx, dy) || 1;
            const nx = -dy / len;
            const ny = dx / len;
            // Fixed directional left-normal separates opposite links (A->B vs B->A)
            const curveOffset = 34;
            const cx = (from.x + to.x) / 2 + nx * curveOffset;
            const cy = (from.y + to.y) / 2 + ny * curveOffset;
            // Anchor near actual quadratic midpoint (0.25*P0 + 0.5*C + 0.25*P1)
            const startX = from.x + (dx / len) * 58 + nx * 7;
            const startY = from.y + (dy / len) * 30 + ny * 7;
            const endX = to.x - (dx / len) * 58 + nx * 7;
            const endY = to.y - (dy / len) * 30 + ny * 7;
            const labelX = 0.25 * startX + 0.5 * cx + 0.25 * endX + nx * 14;
            const labelY = 0.25 * startY + 0.5 * cy + 0.25 * endY + ny * 14;
            const warn = edge.disruption_count > 0 || edge.is_single_route;
            const relatedToSelected =
              !selectedNodeId ||
              edge.from_facility_id === selectedNodeId ||
              edge.to_facility_id === selectedNodeId;

            return (
              <g key={edge.link_id} opacity={relatedToSelected ? 1 : 0.28}>
                <path
                  d={`M${startX.toFixed(1)},${startY.toFixed(1)} Q${cx.toFixed(1)},${cy.toFixed(1)} ${endX.toFixed(1)},${endY.toFixed(1)}`}
                  fill="none"
                  stroke={
                    warn ? "var(--status-critical-border)" : "var(--accent)"
                  }
                  strokeWidth={warn ? 2.2 : 1.75}
                  strokeDasharray={
                    edge.disruption_count > 0 ? "5 4" : undefined
                  }
                  markerEnd={`url(#${warn ? `arrow-warn-${markerId}` : `arrow-${markerId}`})`}
                />
                <rect
                  x={labelX - 42}
                  y={labelY - 10}
                  width="84"
                  height="14"
                  rx="4"
                  fill="var(--surface-opaque)"
                  fillOpacity="0.92"
                />
                <text
                  x={labelX}
                  y={labelY}
                  textAnchor="middle"
                  fontSize="9.5"
                  fontWeight="600"
                  fill={
                    edge.disruption_count > 0
                      ? "var(--status-critical-fg)"
                      : "var(--ink-muted)"
                  }
                >
                  {edge.transit_days}d · max {edge.max_units}
                  {edge.disruption_count > 0
                    ? ` · ${edge.disruption_count}d`
                    : ""}
                </text>
              </g>
            );
          })}

          {nodes.map((node, index) => {
            const pos = NODE_COORDS[node.node_id] ?? {
              x: 150 + index * 110,
              y: 140,
            };
            const tone = nodeTone(node.risk_tier);
            const selected = selectedNodeId === node.node_id;

            return (
              <g
                key={node.node_id}
                style={onSelectNode ? { cursor: "pointer" } : undefined}
                onClick={() => onSelectNode?.(selected ? null : node.node_id)}
              >
                <rect
                  x={pos.x - 68}
                  y={pos.y - 30}
                  width="136"
                  height="60"
                  rx="20"
                  fill={tone.fill}
                  stroke={selected ? "var(--accent)" : tone.stroke}
                  strokeWidth={selected ? 3 : 1.75}
                />
                <text
                  x={pos.x}
                  y={pos.y - 6}
                  textAnchor="middle"
                  fontSize="12"
                  fontWeight="700"
                  fill="var(--ink)"
                >
                  {node.node_id}
                </text>
                <text
                  x={pos.x}
                  y={pos.y + 13}
                  textAnchor="middle"
                  fontSize="11"
                  fill="var(--ink-muted)"
                >
                  {node.usable_stock} units · {node.risk_tier}
                </text>
              </g>
            );
          })}
        </svg>
      </div>

      {onSelectNode && (
        <div
          role="group"
          aria-label="Inspect facility node"
          className="flex-row"
        >
          <Button
            size="sm"
            variant={!selectedNodeId ? "primary" : "secondary"}
            aria-pressed={!selectedNodeId}
            onClick={() => onSelectNode(null)}
          >
            All nodes ({nodes.length})
          </Button>
          {nodes.map((node) => {
            const active = selectedNodeId === node.node_id;
            return (
              <Button
                key={node.node_id}
                size="sm"
                variant={active ? "primary" : "secondary"}
                aria-pressed={active}
                onClick={() => onSelectNode(active ? null : node.node_id)}
              >
                <span>{node.node_id}</span>
                <StatusBadge status={node.risk_tier} />
              </Button>
            );
          })}
        </div>
      )}
    </div>
  );
}
