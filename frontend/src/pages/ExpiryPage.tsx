import { useEffect, useState } from "react";
import { api } from "../api/endpoints";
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
  Select,
  Skeleton,
  StatusBadge,
  Surface,
  Table,
} from "../components/primitives";
import type { ExpiryOverviewData } from "../types/api";
import { DEFAULT_DISPLAY_TIMEZONE, formatDisplayDate } from "../utils/datetime";

export default function ExpiryPage() {
  const [data, setData] = useState<ExpiryOverviewData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const [facilityFilter, setFacilityFilter] = useState("");
  const [riskFilter, setRiskFilter] = useState("");
  const [explainTarget, setExplainTarget] = useState<ExplanationTarget | null>(
    null,
  );

  const loadExpiry = () => {
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    api
      .expiry(
        {
          facility_id: facilityFilter || undefined,
          risk_tier: riskFilter || undefined,
        },
        ctrl.signal,
      )
      .then((res) => setData(res.data))
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err);
      })
      .finally(() => setLoading(false));
    return () => ctrl.abort();
  };

  useEffect(() => {
    return loadExpiry();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [facilityFilter, riskFilter]);

  const facilities = Array.from(
    new Map(
      (data?.summaries ?? []).map((s) => [s.facility_id, s.facility_name]),
    ).entries(),
  );

  return (
    <PageContainer>
      <GlassSurface level="base" heroShape>
        <SectionHeader
          asPageHeading
          title="Expiry & Wastage Exposure"
          description="Module 02 FEFO batch consumption simulation comparing remaining shelf life against projected demand, including low/expected/high demand sensitivity scenarios."
          actions={
            data && (
              <div className="flex-row" style={{ flexWrap: "wrap" }}>
                <Chip tone="neutral">
                  Snapshot Date:{" "}
                  {formatDisplayDate(data.as_of_date, DEFAULT_DISPLAY_TIMEZONE)}{" "}
                  · Window {data.expiry_window_days}d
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
            gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
            gap: "var(--space-4)",
          }}
        >
          <MetricDisplay
            blobTone={1}
            label="Projected Wastage"
            value={data.total_projected_wastage_units.toFixed(1)}
            sublabel="Total units predicted to expire unused"
          />
          <MetricDisplay
            blobTone={2}
            label="At-Risk Batches"
            value={data.total_at_risk_batches}
            sublabel="Lots flagged within expiry window"
          />
          <MetricDisplay
            blobTone={3}
            label="Monitored Pairs"
            value={data.summaries.length}
            sublabel="Facility–medicine FEFO trajectories"
          />
        </div>
      )}

      <Surface variant="opaque" padding="md">
        <div className="form-grid" style={{ alignItems: "end" }}>
          <Select
            label="Filter Facility"
            value={facilityFilter}
            onChange={(ev) => setFacilityFilter(ev.target.value)}
          >
            <option value="">All facilities</option>
            {facilities.map(([id, name]) => (
              <option key={id} value={id}>
                {id} — {name}
              </option>
            ))}
          </Select>
          <Select
            label="Expiry Risk Tier"
            value={riskFilter}
            onChange={(ev) => setRiskFilter(ev.target.value)}
          >
            <option value="">All tiers</option>
            <option value="CRITICAL">Critical</option>
            <option value="HIGH">High Risk</option>
            <option value="MEDIUM">Medium</option>
            <option value="LOW">Low</option>
          </Select>
          <div style={{ display: "flex", justifyContent: "flex-end" }}>
            <Button onClick={loadExpiry}>Refresh expiry scan</Button>
          </div>
        </div>
      </Surface>

      {loading && <Skeleton height={240} label="Loading expiry analysis" />}
      {Boolean(error) && <ErrorState error={error} onRetry={loadExpiry} />}
      {!loading && !error && data && data.alerts.length === 0 && (
        <EmptyState
          title="No near-expiry wastage alerts in filtered view"
          description="No batches in this selection exceed wastage exposure thresholds."
        />
      )}

      {!loading && !error && data && data.alerts.length > 0 && (
        <div className="stack-lg">
          <Surface variant="opaque" padding="md">
            <div className="stack-sm">
              <SectionHeader
                title="Expiring Batch Intervention Alerts"
                description="Lots prioritized for early transfer-out or clinical utilization before expiration."
              />
              <Table label="Expiring batch alerts">
                <thead>
                  <tr>
                    <th scope="col">Batch</th>
                    <th scope="col">Facility / Medicine</th>
                    <th scope="col">Shelf Life</th>
                    <th scope="col">Qty</th>
                    <th scope="col">Projected Wastage</th>
                    <th scope="col">Risk</th>
                    <th scope="col">Recommendation</th>
                    <th scope="col">Evidence</th>
                  </tr>
                </thead>
                <tbody>
                  {data.alerts.map((al) => (
                    <tr key={`${al.facility_id}:${al.batch_id}`}>
                      <td className="mono" style={{ fontWeight: 700 }}>
                        {al.batch_id}
                      </td>
                      <td>
                        {al.facility_id} · {al.medicine_id}
                      </td>
                      <td className="num-tabular">
                        <div>{al.expiry_date}</div>
                        <div
                          className="type-body-sm"
                          style={{ fontSize: "12px" }}
                        >
                          {al.days_until_expiry}d left
                        </div>
                      </td>
                      <td className="num-tabular">{al.original_quantity}</td>
                      <td className="num-tabular">
                        {al.projected_wastage !== null
                          ? `${al.projected_wastage.toFixed(1)} (${(
                              al.projected_wastage_percentage ?? 0
                            ).toFixed(0)}%)`
                          : "N/A"}
                      </td>
                      <td>
                        <StatusBadge status={al.expiry_risk} />
                      </td>
                      <td>
                        <Chip tone="accent">{al.recommendation_type}</Chip>
                      </td>
                      <td>
                        <Button
                          size="sm"
                          onClick={() =>
                            setExplainTarget({
                              entityType: "EXPIRY",
                              entityId: `${al.facility_id}:${al.medicine_id}:${al.batch_id}`,
                              label: `Expiry Alert · ${al.batch_id} (${al.facility_id})`,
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

          <Surface variant="opaque" padding="md">
            <div className="stack-sm">
              <SectionHeader
                title="Demand Sensitivity Check (Low / Expected / High Demand)"
                description="Quantifies how projected wastage reacts under conservative vs higher consumption demand assumptions."
              />
              <Table label="Expiry demand sensitivity scenarios">
                <thead>
                  <tr>
                    <th scope="col">Facility / Medicine</th>
                    <th scope="col">Opening Usable</th>
                    <th scope="col">Low Demand Wastage</th>
                    <th scope="col">Expected Wastage</th>
                    <th scope="col">High Demand Wastage</th>
                    <th scope="col">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {data.summaries.map((sm) => (
                    <tr key={`${sm.facility_id}:${sm.medicine_id}`}>
                      <td>
                        <strong>
                          {sm.facility_id} / {sm.medicine_id}
                        </strong>
                        <div
                          className="type-body-sm"
                          style={{ fontSize: "12px" }}
                        >
                          {sm.medicine_name}
                        </div>
                      </td>
                      <td className="num-tabular">
                        {sm.opening_usable_inventory} {sm.unit}
                      </td>
                      <td className="num-tabular">
                        {sm.sensitivity_scenarios.available &&
                        sm.sensitivity_scenarios.low_demand_wastage !== null
                          ? sm.sensitivity_scenarios.low_demand_wastage.toFixed(
                              1,
                            )
                          : "N/A"}
                      </td>
                      <td className="num-tabular">
                        {sm.sensitivity_scenarios.available &&
                        sm.sensitivity_scenarios.expected_demand_wastage !==
                          null
                          ? sm.sensitivity_scenarios.expected_demand_wastage.toFixed(
                              1,
                            )
                          : "N/A"}
                      </td>
                      <td className="num-tabular">
                        {sm.sensitivity_scenarios.available &&
                        sm.sensitivity_scenarios.high_demand_wastage !== null
                          ? sm.sensitivity_scenarios.high_demand_wastage.toFixed(
                              1,
                            )
                          : "N/A"}
                      </td>
                      <td>
                        <StatusBadge status={sm.overall_expiry_status} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </Table>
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
