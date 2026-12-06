import type { DecisionExplanation } from "../types/api";
import {
  Chip,
  DataQualityNotice,
  EvidencePanel,
  StatusBadge,
  Surface,
  Table,
} from "./primitives";

export function DecisionReasoningContent({
  explanation,
  viewMode,
}: {
  explanation: DecisionExplanation;
  viewMode: "coordinator" | "technical";
}) {
  const isTech = viewMode === "technical";

  return (
    <div className="stack-md">
      {/* 1. Decision / Alert Summary */}
      <Surface variant="subtle" padding="sm">
        <div className="flex-between" style={{ marginBottom: "8px" }}>
          <span className="eyebrow">1. Decision & Alert Summary</span>
          <div className="flex-row">
            <StatusBadge status={explanation.explanation_type} />
            <Chip tone="accent">
              Confidence: {explanation.confidence_status}
            </Chip>
          </div>
        </div>
        <h3 className="h3-subhead" style={{ marginBottom: "6px" }}>
          {explanation.title}
        </h3>
        <p className="editorial-measure" style={{ margin: "0 0 8px" }}>
          {explanation.executive_summary}
        </p>
        <p className="type-body-sm editorial-measure" style={{ margin: 0 }}>
          <strong>Why flagged:</strong> {explanation.why_it_was_flagged}
        </p>
      </Surface>

      {/* 2. Plain-Language vs Technical Reasoning */}
      <Surface variant="opaque" padding="sm">
        <span className="eyebrow" style={{ marginBottom: "6px" }}>
          2.{" "}
          {isTech
            ? "Technical Analytical Reasoning"
            : "Plain-Language Reasoning"}
        </span>
        <p className="editorial-measure" style={{ margin: 0 }}>
          {isTech
            ? explanation.technical_explanation
            : explanation.plain_language_explanation}
        </p>
      </Surface>

      {/* 3. Grounded Evidence Facts */}
      <div className="stack-sm">
        <span className="eyebrow">3. Grounded Evidence Facts</span>
        <EvidencePanel facts={explanation.evidence_facts} />
      </div>

      {/* 4. Calculation Breakdown */}
      <div className="stack-sm">
        <span className="eyebrow">4. Calculation Breakdown</span>
        {explanation.calculations.length === 0 ? (
          <p className="type-body-sm" style={{ margin: 0 }}>
            No arithmetic steps registered for this narrative view.
          </p>
        ) : (
          <Table label="Step-by-step calculation breakdown">
            <thead>
              <tr>
                <th scope="col">Step</th>
                <th scope="col">Formula</th>
                <th scope="col">Inputs</th>
                <th scope="col">Output</th>
                <th scope="col">Category</th>
              </tr>
            </thead>
            <tbody>
              {explanation.calculations.map((c, idx) => (
                <tr key={idx}>
                  <td>{c.name}</td>
                  <td className="mono" style={{ fontSize: "var(--text-xs)" }}>
                    {c.formula}
                  </td>
                  <td className="mono" style={{ fontSize: "var(--text-xs)" }}>
                    {c.inputs}
                  </td>
                  <td className="num-tabular mono">{c.output}</td>
                  <td>
                    <StatusBadge status={c.epistemic_category} />
                  </td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </div>

      {/* 5 & 6. Thresholds & Operational Constraints */}
      <div className="split-2">
        <div className="stack-sm">
          <span className="eyebrow">5. Thresholds Checked</span>
          {explanation.thresholds.length === 0 ? (
            <p className="type-body-sm" style={{ margin: 0 }}>
              None evaluated directly on this node.
            </p>
          ) : (
            <Table label="Thresholds evaluated">
              <thead>
                <tr>
                  <th scope="col">Threshold</th>
                  <th scope="col">Observed</th>
                  <th scope="col">Outcome</th>
                </tr>
              </thead>
              <tbody>
                {explanation.thresholds.map((t, idx) => (
                  <tr key={idx}>
                    <td>
                      <div style={{ fontWeight: 600 }}>{t.threshold_name}</div>
                      {isTech && (
                        <div
                          className="mono text-muted"
                          style={{ fontSize: "var(--text-xs)" }}
                        >
                          {t.threshold_rule}
                        </div>
                      )}
                    </td>
                    <td className="num-tabular mono">
                      {t.observed_or_projected_value}
                    </td>
                    <td>
                      <StatusBadge status={t.outcome} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
        </div>

        <div className="stack-sm">
          <span className="eyebrow">6. Operational Constraints Checked</span>
          {explanation.constraints.length === 0 ? (
            <p className="type-body-sm" style={{ margin: 0 }}>
              No operational route constraints apply directly here.
            </p>
          ) : (
            <Table label="Operational constraints evaluated">
              <thead>
                <tr>
                  <th scope="col">Constraint</th>
                  <th scope="col">Status</th>
                  <th scope="col">Detail</th>
                </tr>
              </thead>
              <tbody>
                {explanation.constraints.map((ct, idx) => (
                  <tr key={idx}>
                    <td style={{ fontWeight: 600 }}>{ct.constraint_name}</td>
                    <td>
                      <StatusBadge status={ct.status} />
                    </td>
                    <td className="type-body-sm">{ct.detail}</td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
        </div>
      </div>

      {/* 7. Data Quality & Uncertainty Notes */}
      {explanation.uncertainties.length > 0 && (
        <DataQualityNotice
          warnings={Array.from(
            new Set(
              explanation.uncertainties.map(
                (u) => `${u.source_module}: ${u.summary}`,
              ),
            ),
          )}
        />
      )}

      {/* 8 & 9. Explicit Assumptions + Recommended Review Steps */}
      <div className="split-2">
        <Surface variant="subtle" padding="sm">
          <span className="eyebrow" style={{ marginBottom: "6px" }}>
            8. Explicit Assumptions
          </span>
          {explanation.assumptions.length === 0 ? (
            <p className="type-body-sm" style={{ margin: 0 }}>
              No external assumptions recorded beyond deterministic inputs.
            </p>
          ) : (
            <ul
              style={{
                margin: 0,
                paddingLeft: "18px",
                fontSize: "var(--text-sm)",
              }}
            >
              {explanation.assumptions.map((a, i) => (
                <li key={i}>{a}</li>
              ))}
            </ul>
          )}
        </Surface>

        <Surface variant="subtle" padding="sm">
          <span className="eyebrow" style={{ marginBottom: "6px" }}>
            9. Recommended Review Actions
          </span>
          {explanation.recommended_review_steps.length === 0 ? (
            <p className="type-body-sm" style={{ margin: 0 }}>
              Proceed with standard monitoring schedule.
            </p>
          ) : (
            <ol
              style={{
                margin: 0,
                paddingLeft: "18px",
                fontSize: "var(--text-sm)",
              }}
            >
              {explanation.recommended_review_steps.map((step, i) => (
                <li key={i}>{step}</li>
              ))}
            </ol>
          )}
        </Surface>
      </div>

      {/* 10 & 11. Human Approval Notice + Audit Traceability Metadata */}
      <Surface variant="opaque" padding="sm">
        <div className="flex-between">
          <div>
            <span className="eyebrow">10. Human Decision Governance</span>
            <p className="type-body-sm" style={{ margin: "4px 0 0" }}>
              Module 05 computes structured evidence explanations from
              deterministic records only. Operational transfers and orders still
              require explicit authorized human approval in Module 06.
            </p>
          </div>
          <Chip tone="neutral">{explanation.generation_method}</Chip>
        </div>
        <div
          className="mono text-muted"
          style={{
            marginTop: "10px",
            paddingTop: "10px",
            borderTop: "1px solid var(--border-hairline)",
            fontSize: "var(--text-xs)",
            display: "flex",
            gap: "16px",
            flexWrap: "wrap",
          }}
        >
          <span>11. Explanation ID: {explanation.explanation_id}</span>
          <span>Target: {explanation.recommendation_id}</span>
          <span>Status: {explanation.explanation_status}</span>
          <span>Snapshot: {explanation.generated_at_snapshot}</span>
        </div>
      </Surface>
    </div>
  );
}
