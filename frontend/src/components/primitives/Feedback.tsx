import { AlertCircle, ShieldAlert } from "lucide-react";
import type { ReactNode } from "react";
import { ApiClientError } from "../../api/client";
import type { EvidenceFact } from "../../types/api";
import {
  EmptyIllustration,
  KpiOrganicBlob,
} from "../illustrations/EmptyIllustrations";
import { Button } from "./Button";
import { StatusBadge } from "./Chip";
import { Surface } from "./Surface";
import { Table } from "./Table";

export function Skeleton({
  height = 110,
  label = "Loading content",
}: {
  height?: number;
  label?: string;
}) {
  return (
    <div role="status" aria-live="polite" aria-label={label}>
      <div
        className="skeleton-block"
        style={{ height: `${height}px`, width: "100%" }}
      />
    </div>
  );
}

export function EmptyState({
  title,
  description,
  illustration = "calm",
  action,
}: {
  title: string;
  description: string;
  illustration?: "calm" | "network" | "audit";
  action?: ReactNode;
}) {
  return (
    <Surface>
      <EmptyIllustration variant={illustration} />
      <h3 className="type-section-title" style={{ marginBottom: "6px" }}>
        {title}
      </h3>
      <p className="type-body-sm editorial-measure" style={{ margin: 0 }}>
        {description}
      </p>
      {action && <div style={{ marginTop: "var(--space-4)" }}>{action}</div>}
    </Surface>
  );
}

export function ErrorState({
  error,
  onRetry,
}: {
  error: unknown;
  onRetry?: () => void;
}) {
  const isApi = error instanceof ApiClientError;
  const isForbidden = isApi && error.status === 403;
  const msg = isApi
    ? error.message
    : error instanceof Error
      ? error.message
      : "Request could not be completed.";

  return (
    <div
      role="alert"
      className="card-inner"
      style={{
        background: isForbidden
          ? "var(--status-high-bg)"
          : "var(--status-critical-bg)",
        color: isForbidden
          ? "var(--status-high-fg)"
          : "var(--status-critical-fg)",
        border: `1px solid ${isForbidden ? "var(--status-high-border)" : "var(--status-critical-border)"}`,
        display: "flex",
        justifyContent: "space-between",
        alignItems: "flex-start",
        gap: "var(--space-4)",
        flexWrap: "wrap",
      }}
    >
      <div
        style={{
          display: "flex",
          gap: "var(--space-3)",
          alignItems: "flex-start",
        }}
      >
        {isForbidden ? (
          <ShieldAlert
            size={20}
            strokeWidth={1.85}
            aria-hidden="true"
            style={{ flexShrink: 0, marginTop: "2px" }}
          />
        ) : (
          <AlertCircle
            size={20}
            strokeWidth={1.85}
            aria-hidden="true"
            style={{ flexShrink: 0, marginTop: "2px" }}
          />
        )}
        <div>
          <strong>
            {isForbidden
              ? "Restricted Access (403)"
              : "Unable to load operational data"}
          </strong>
          <p style={{ margin: "4px 0 0", fontSize: "var(--text-sm)" }}>{msg}</p>
          {isApi && (
            <p
              className="mono"
              style={{ margin: "4px 0 0", fontSize: "var(--text-xs)" }}
            >
              Code: {error.code} · Request: {error.requestId}
            </p>
          )}
        </div>
      </div>
      {onRetry && !isForbidden && (
        <Button size="sm" onClick={onRetry}>
          Retry request
        </Button>
      )}
    </div>
  );
}

export function DataQualityNotice({ warnings }: { warnings: string[] }) {
  if (warnings.length === 0) return null;
  return (
    <div
      role="status"
      className="card-inner"
      style={{
        background: "var(--status-high-bg)",
        color: "var(--status-high-fg)",
        border: "1px solid var(--status-high-border)",
      }}
    >
      <strong style={{ fontSize: "var(--text-sm)" }}>
        Data quality & uncertainty notices
      </strong>
      <ul
        style={{
          margin: "6px 0 0",
          paddingLeft: "18px",
          fontSize: "var(--text-sm)",
        }}
      >
        {warnings.map((w, idx) => (
          <li key={idx}>{w}</li>
        ))}
      </ul>
    </div>
  );
}

export function SectionHeader({
  title,
  description,
  actions,
  asPageHeading = false,
}: {
  title: string;
  description?: string;
  actions?: ReactNode;
  asPageHeading?: boolean;
}) {
  return (
    <div
      style={{
        display: "flex",
        justifyContent: "space-between",
        alignItems: "flex-start",
        gap: "var(--space-4)",
        flexWrap: "wrap",
      }}
    >
      <div>
        {asPageHeading ? (
          <h1 className="type-page-title">{title}</h1>
        ) : (
          <h2 className="type-section-title">{title}</h2>
        )}
        {description && (
          <p
            className="type-body-sm editorial-measure"
            style={{ margin: "4px 0 0" }}
          >
            {description}
          </p>
        )}
      </div>
      {actions && (
        <div
          style={{ display: "flex", gap: "var(--space-2)", flexWrap: "wrap" }}
        >
          {actions}
        </div>
      )}
    </div>
  );
}

export function MetricDisplay({
  label,
  value,
  sublabel,
  blobTone = 1,
}: {
  label: string;
  value: string | number;
  sublabel: ReactNode;
  blobTone?: 1 | 2 | 3 | 4;
}) {
  return (
    <div className="surface-opaque kpi-blob-card">
      <KpiOrganicBlob tone={blobTone} />
      <span className="type-caption" style={{ position: "relative" }}>
        {label}
      </span>
      <div
        className="type-kpi-value"
        style={{ position: "relative", margin: "8px 0 4px" }}
      >
        {value}
      </div>
      <span
        className="type-body-sm"
        style={{ position: "relative", fontSize: "var(--text-xs)" }}
      >
        {sublabel}
      </span>
    </div>
  );
}

export function EvidencePanel({ facts }: { facts: EvidenceFact[] }) {
  if (facts.length === 0) {
    return (
      <p className="type-body-sm" style={{ margin: 0 }}>
        No registered evidence facts available.
      </p>
    );
  }
  return (
    <Table label="Grounded module evidence facts">
      <thead>
        <tr>
          <th scope="col">Evidence Metric</th>
          <th scope="col">Value</th>
          <th scope="col">Category</th>
          <th scope="col">Source Module</th>
        </tr>
      </thead>
      <tbody>
        {facts.map((f) => (
          <tr key={f.fact_id}>
            <td>{f.display_label}</td>
            <td className="num-tabular mono">
              {typeof f.typed_value === "number" &&
              !Number.isInteger(f.typed_value)
                ? f.typed_value.toFixed(2)
                : String(f.typed_value ?? "N/A")}
              {f.unit && f.unit !== "none" ? ` ${f.unit}` : ""}
            </td>
            <td>
              <StatusBadge status={f.epistemic_category} />
            </td>
            <td className="mono" style={{ fontSize: "var(--text-xs)" }}>
              {f.source_module}
            </td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}
