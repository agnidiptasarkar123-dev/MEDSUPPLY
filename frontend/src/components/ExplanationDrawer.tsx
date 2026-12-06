import { useEffect, useState } from "react";
import { api } from "../api/endpoints";
import type {
  DecisionExplanation,
  ExplanationDepth,
  ExplanationType,
} from "../types/api";
import { DecisionReasoningContent } from "./DecisionReasoningContent";
import { Dialog, ErrorState, Skeleton, Tabs } from "./primitives";

export interface ExplanationTarget {
  entityType: ExplanationType;
  entityId: string;
  label: string;
}

export function ExplanationDrawer({
  target,
  onClose,
}: {
  target: ExplanationTarget | null;
  onClose: () => void;
}) {
  const [depth, setDepth] = useState<ExplanationDepth>("DETAILED");
  const [viewMode, setViewMode] = useState<"coordinator" | "technical">(
    "coordinator",
  );
  const [data, setData] = useState<DecisionExplanation | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [retryCount, setRetryCount] = useState(0);

  useEffect(() => {
    if (!target) return;
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    api
      .explanation(target.entityType, target.entityId, depth, ctrl.signal)
      .then((res) => {
        setData(res.data.explanation);
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err);
      })
      .finally(() => {
        setLoading(false);
      });
    return () => ctrl.abort();
  }, [target, depth, retryCount]);

  return (
    <Dialog
      open={Boolean(target)}
      onClose={onClose}
      variant="drawer"
      subtitle="Module 05 · Explainable Decision Evidence"
      title={target?.label ?? "Decision Reasoning"}
    >
      <div className="stack-md">
        <div className="flex-between">
          <Tabs
            label="Explanation depth"
            activeKey={depth}
            onChange={(key) => {
              const d = key as ExplanationDepth;
              setDepth(d);
              setViewMode(d === "TECHNICAL" ? "technical" : "coordinator");
            }}
            items={[
              { key: "STANDARD", label: "Standard" },
              { key: "DETAILED", label: "Detailed" },
              { key: "TECHNICAL", label: "Technical" },
            ]}
          />

          <Tabs
            label="View mode"
            activeKey={viewMode}
            onChange={(k) => setViewMode(k as "coordinator" | "technical")}
            items={[
              { key: "coordinator", label: "Coordinator" },
              { key: "technical", label: "Technical Trace" },
            ]}
          />
        </div>

        {loading && (
          <Skeleton height={220} label="Loading Module 05 evidence..." />
        )}
        {Boolean(error) && (
          <ErrorState
            error={error}
            onRetry={() => setRetryCount((c) => c + 1)}
          />
        )}
        {!loading && !error && data && (
          <DecisionReasoningContent explanation={data} viewMode={viewMode} />
        )}
      </div>
    </Dialog>
  );
}
