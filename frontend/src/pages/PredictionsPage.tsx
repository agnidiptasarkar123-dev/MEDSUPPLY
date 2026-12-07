import { useEffect, useState } from "react";
import { api } from "../api/endpoints";
import { ForecastBandChart } from "../components/Charts";
import {
  ExplanationDrawer,
  type ExplanationTarget,
} from "../components/ExplanationDrawer";
import {
  Button,
  Chip,
  DataQualityNotice,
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
import type { ForecastResponse } from "../types/api";
import { DEFAULT_DISPLAY_TIMEZONE, formatDisplayDate } from "../utils/datetime";

export default function PredictionsPage() {
  const [forecasts, setForecasts] = useState<ForecastResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const [facilityFilter, setFacilityFilter] = useState("");
  const [medicineFilter, setMedicineFilter] = useState("");
  const [selectedKey, setSelectedKey] = useState("");
  const [explainTarget, setExplainTarget] = useState<ExplanationTarget | null>(
    null,
  );

  const loadForecasts = () => {
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    api
      .forecasts(
        {
          facility_id: facilityFilter || undefined,
          medicine_id: medicineFilter || undefined,
        },
        ctrl.signal,
      )
      .then((res) => {
        setForecasts(res.data.items);
        if (res.data.items.length > 0) {
          const defaultItem =
            res.data.items.find((i) => i.risk_tier === "CRITICAL") ??
            res.data.items[0];
          if (defaultItem) {
            setSelectedKey(
              `${defaultItem.facility_id}:${defaultItem.medicine_id}`,
            );
          }
        } else {
          setSelectedKey("");
        }
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err);
      })
      .finally(() => setLoading(false));
    return () => ctrl.abort();
  };

  useEffect(() => {
    return loadForecasts();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [facilityFilter, medicineFilter]);

  const activeForecast =
    forecasts.find(
      (f) => `${f.facility_id}:${f.medicine_id}` === selectedKey,
    ) ??
    forecasts[0] ??
    null;

  const facilities = Array.from(
    new Map(forecasts.map((f) => [f.facility_id, f.facility_name])).entries(),
  );
  const medicines = Array.from(
    new Map(forecasts.map((f) => [f.medicine_id, f.medicine_name])).entries(),
  );

  return (
    <PageContainer>
      <GlassSurface level="base" heroShape>
        <SectionHeader
          asPageHeading
          title="Demand Predictions & Stockout Risk"
          description="Module 01 Holt-style weekday-adjusted exponential smoothing forecasts with explicit prediction bounds, observation coverage, and deterministic days-of-cover alerts."
          actions={
            activeForecast && (
              <div className="flex-row" style={{ flexWrap: "wrap" }}>
                <Chip tone="neutral">
                  Snapshot Date:{" "}
                  {formatDisplayDate(
                    activeForecast.as_of_date,
                    DEFAULT_DISPLAY_TIMEZONE,
                  )}
                </Chip>
                <Chip tone="hypothetical">Simulated Data</Chip>
              </div>
            )
          }
        />
      </GlassSurface>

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
            label="Filter Medicine"
            value={medicineFilter}
            onChange={(ev) => setMedicineFilter(ev.target.value)}
          >
            <option value="">All medicines</option>
            {medicines.map(([id, name]) => (
              <option key={id} value={id}>
                {id} — {name}
              </option>
            ))}
          </Select>
          <div style={{ display: "flex", justifyContent: "flex-end" }}>
            <Button onClick={loadForecasts}>Recalculate view</Button>
          </div>
        </div>
      </Surface>

      {loading && <Skeleton height={280} label="Loading forecasts" />}
      {Boolean(error) && <ErrorState error={error} onRetry={loadForecasts} />}
      {!loading && !error && forecasts.length === 0 && (
        <EmptyState
          title="No forecast pairs returned"
          description="Clear facility or medicine filters to inspect regional demand predictions."
        />
      )}

      {!loading && !error && activeForecast && (
        <div className="stack-lg">
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
              gap: "var(--space-4)",
            }}
          >
            <MetricDisplay
              blobTone={1}
              label="Usable Stock"
              value={`${activeForecast.usable_stock} ${activeForecast.unit}`}
              sublabel={`${activeForecast.expired_stock} expired excluded`}
            />
            <MetricDisplay
              blobTone={2}
              label="Expected Daily Demand"
              value={
                activeForecast.forecast_daily_demand !== null
                  ? activeForecast.forecast_daily_demand.toFixed(1)
                  : "N/A"
              }
              sublabel={
                activeForecast.demand_lower_bound !== null &&
                activeForecast.demand_upper_bound !== null
                  ? `Range ${activeForecast.demand_lower_bound.toFixed(1)} – ${activeForecast.demand_upper_bound.toFixed(1)}`
                  : "Interval unavailable"
              }
            />
            <MetricDisplay
              blobTone={3}
              label="Days of Cover"
              value={
                activeForecast.days_of_cover !== null
                  ? `${activeForecast.days_of_cover.toFixed(1)}d`
                  : "N/A"
              }
              sublabel={
                activeForecast.predicted_stockout_date
                  ? `Stockout ${activeForecast.predicted_stockout_date}`
                  : "Covered beyond horizon"
              }
            />
            <MetricDisplay
              blobTone={4}
              label="Observation Coverage"
              value={`${Math.round(activeForecast.observation_coverage * 100)}%`}
              sublabel={`${activeForecast.observation_count} history points · ${activeForecast.confidence_status}`}
            />
          </div>

          <GlassSurface level="raised" heroShape>
            <div className="stack-md">
              <div className="flex-between">
                <div>
                  <span className="eyebrow">Selected Pair Trajectory</span>
                  <h2 className="type-section-title">
                    {activeForecast.facility_name} —{" "}
                    {activeForecast.medicine_name}
                  </h2>
                </div>
                <div className="flex-row">
                  <StatusBadge status={activeForecast.risk_tier} />
                  <Button
                    size="sm"
                    variant="primary"
                    onClick={() =>
                      setExplainTarget({
                        entityType: "STOCKOUT",
                        entityId: `${activeForecast.facility_id}:${activeForecast.medicine_id}`,
                        label: `Stockout Forecast · ${activeForecast.facility_id} / ${activeForecast.medicine_id}`,
                      })
                    }
                  >
                    Inspect Evidence
                  </Button>
                </div>
              </div>

              <DataQualityNotice
                warnings={activeForecast.data_quality_warnings}
              />

              <ForecastBandChart
                points={activeForecast.daily_forecasts}
                unit={activeForecast.unit}
                title={`30-Day Predicted Daily Demand · ${activeForecast.facility_id} / ${activeForecast.medicine_id}`}
                stockoutLabel={
                  activeForecast.predicted_stockout_date
                    ? `Stockout: ${activeForecast.predicted_stockout_date}`
                    : null
                }
              />
            </div>
          </GlassSurface>

          <Surface variant="opaque" padding="md">
            <div className="stack-sm">
              <SectionHeader
                title="All Evaluated Facility–Medicine Forecasts"
                description="Select any pair below to inspect its trajectory ribbon, prediction bounds, and uncertainty warnings."
              />
              <Table label="All facility medicine demand predictions">
                <thead>
                  <tr>
                    <th scope="col">Pair</th>
                    <th scope="col">Usable Stock</th>
                    <th scope="col">Daily Rate</th>
                    <th scope="col">Cover</th>
                    <th scope="col">Risk Tier</th>
                    <th scope="col">Confidence</th>
                    <th scope="col">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {forecasts.map((fc) => {
                    const key = `${fc.facility_id}:${fc.medicine_id}`;
                    const selected =
                      key ===
                      `${activeForecast.facility_id}:${activeForecast.medicine_id}`;
                    return (
                      <tr key={key}>
                        <td>
                          <strong>
                            {fc.facility_id} / {fc.medicine_id}
                          </strong>
                          <div
                            className="type-body-sm"
                            style={{ fontSize: "12px" }}
                          >
                            {fc.medicine_name}
                          </div>
                        </td>
                        <td className="num-tabular">
                          {fc.usable_stock} {fc.unit}
                        </td>
                        <td className="num-tabular">
                          {fc.forecast_daily_demand !== null
                            ? `${fc.forecast_daily_demand.toFixed(1)}/d`
                            : "N/A"}
                        </td>
                        <td className="num-tabular">
                          {fc.days_of_cover !== null
                            ? `${fc.days_of_cover.toFixed(1)}d`
                            : "N/A"}
                        </td>
                        <td>
                          <StatusBadge status={fc.risk_tier} />
                        </td>
                        <td>
                          <Chip tone="neutral">{fc.confidence_status}</Chip>
                        </td>
                        <td>
                          <div className="flex-row">
                            <Button
                              size="sm"
                              variant={selected ? "primary" : "secondary"}
                              onClick={() => setSelectedKey(key)}
                            >
                              {selected ? "Selected" : "Inspect"}
                            </Button>
                            <Button
                              size="sm"
                              onClick={() =>
                                setExplainTarget({
                                  entityType: "STOCKOUT",
                                  entityId: key,
                                  label: `Stockout Forecast · ${key}`,
                                })
                              }
                            >
                              Explain
                            </Button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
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
