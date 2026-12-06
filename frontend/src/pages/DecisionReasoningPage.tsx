import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api/endpoints";
import { DecisionReasoningContent } from "../components/DecisionReasoningContent";
import {
  Button,
  EmptyState,
  ErrorState,
  GlassSurface,
  PageContainer,
  SectionHeader,
  Select,
  Skeleton,
  Surface,
  Tabs,
} from "../components/primitives";
import type {
  DashboardSummaryData,
  DecisionExplanation,
  ExplanationDepth,
  ExplanationType,
} from "../types/api";

interface ReasoningPreset {
  key: string;
  label: string;
  entityType: ExplanationType;
  entityId: string;
}

export default function DecisionReasoningPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [presets, setPresets] = useState<ReasoningPreset[]>([
    {
      key: "NETWORK:regional-network",
      label: "Regional Network Overview",
      entityType: "NETWORK",
      entityId: "regional-network",
    },
  ]);

  const initialType =
    (searchParams.get("type") as ExplanationType | null) ?? "NETWORK";
  const initialId = searchParams.get("id") ?? "regional-network";

  const [selectedKey, setSelectedKey] = useState(`${initialType}:${initialId}`);
  const [depth, setDepth] = useState<ExplanationDepth>("DETAILED");
  const [viewMode, setViewMode] = useState<"coordinator" | "technical">(
    "coordinator",
  );
  const [explanation, setExplanation] = useState<DecisionExplanation | null>(
    null,
  );
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    api
      .dashboard(ctrl.signal)
      .then((res) => {
        const dash: DashboardSummaryData = res.data;
        const next: ReasoningPreset[] = [
          {
            key: "NETWORK:regional-network",
            label: "Regional Network Summary",
            entityType: "NETWORK",
            entityId: "regional-network",
          },
          ...dash.top_transfer_proposals.map((p) => ({
            key: `REDISTRIBUTION:${p.proposal_id}`,
            label: `Transfer ${p.from_facility_id} -> ${p.to_facility_id} (${p.medicine_id}, ${p.quantity} u)`,
            entityType: "REDISTRIBUTION" as ExplanationType,
            entityId: p.proposal_id,
          })),
          ...dash.top_procurement_suggestions.map((s) => ({
            key: `PROCUREMENT:${s.suggestion_id}`,
            label: `Procurement ${s.facility_id} / ${s.medicine_id} (${s.final_order_quantity ?? 0} u)`,
            entityType: "PROCUREMENT" as ExplanationType,
            entityId: s.suggestion_id,
          })),
          ...dash.status_matrix
            .filter(
              (r) =>
                r.stockout_risk_tier === "CRITICAL" ||
                r.stockout_risk_tier === "HIGH",
            )
            .map((r) => ({
              key: `STOCKOUT:${r.facility_id}:${r.medicine_id}`,
              label: `Stockout Risk ${r.facility_id} / ${r.medicine_id} (${r.stockout_risk_tier})`,
              entityType: "STOCKOUT" as ExplanationType,
              entityId: `${r.facility_id}:${r.medicine_id}`,
            })),
        ];
        setPresets(next);
      })
      .catch(() => {
        // Keep default network preset if dashboard lookup is unavailable
      });
    return () => ctrl.abort();
  }, []);

  const [entityType, ...rest] = selectedKey.split(":");
  const entityId = rest.join(":");

  const loadExplanation = () => {
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    api
      .explanation(entityType as ExplanationType, entityId, depth, ctrl.signal)
      .then((res) => setExplanation(res.data.explanation))
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err);
      })
      .finally(() => setLoading(false));
    return () => ctrl.abort();
  };

  useEffect(() => {
    return loadExplanation();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [entityType, entityId, depth]);

  return (
    <PageContainer>
      <GlassSurface level="base" heroShape>
        <SectionHeader
          asPageHeading
          title="Decision Reasoning & Provenance"
          description="Calm, evidence-grounded Module 05 explanations tying every stockout alert, transfer, procurement suggestion, and expiry warning back to verifiable formulas and source records."
        />
      </GlassSurface>

      <Surface variant="opaque" padding="md">
        <div className="form-grid" style={{ alignItems: "end" }}>
          <Select
            label="Select decision or alert target"
            value={selectedKey}
            onChange={(ev) => {
              const val = ev.target.value;
              setSelectedKey(val);
              const [t, ...r] = val.split(":");
              setSearchParams({ type: t ?? "NETWORK", id: r.join(":") });
            }}
          >
            {!presets.some((p) => p.key === selectedKey) && (
              <option value={selectedKey}>{selectedKey}</option>
            )}
            {presets.map((p) => (
              <option key={p.key} value={p.key}>
                {p.label}
              </option>
            ))}
          </Select>

          <div className="stack-sm">
            <span className="eyebrow">Explanation Depth</span>
            <Tabs
              label="Explanation depth"
              activeKey={depth}
              onChange={(k) => {
                const d = k as ExplanationDepth;
                setDepth(d);
                setViewMode(d === "TECHNICAL" ? "technical" : "coordinator");
              }}
              items={[
                { key: "STANDARD", label: "Standard" },
                { key: "DETAILED", label: "Detailed" },
                { key: "TECHNICAL", label: "Technical" },
              ]}
            />
          </div>

          <div className="stack-sm">
            <span className="eyebrow">Reader Perspective</span>
            <Tabs
              label="Coordinator vs Technical"
              activeKey={viewMode}
              onChange={(k) => setViewMode(k as "coordinator" | "technical")}
              items={[
                { key: "coordinator", label: "Coordinator" },
                { key: "technical", label: "Technical" },
              ]}
            />
          </div>

          <div style={{ display: "flex", justifyContent: "flex-end" }}>
            <Button onClick={loadExplanation}>Refresh trace</Button>
          </div>
        </div>
      </Surface>

      {loading && <Skeleton height={280} label="Loading decision reasoning" />}
      {Boolean(error) && <ErrorState error={error} onRetry={loadExplanation} />}
      {!loading && !error && !explanation && (
        <EmptyState
          title="No reasoning record selected"
          description="Choose a transfer, procurement plan, stockout risk, or network overview above to inspect its full evidence chain."
        />
      )}
      {!loading && !error && explanation && (
        <DecisionReasoningContent
          explanation={explanation}
          viewMode={viewMode}
        />
      )}
    </PageContainer>
  );
}
