import { useEffect, useState } from "react";
import { FlaskConical, Play, Plus, Trash2 } from "lucide-react";
import { api } from "../api/endpoints";
import { UnauthorisedState } from "../components/UnauthorisedState";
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
  useToast,
} from "../components/primitives";
import { useAuth } from "../context/AuthContext";
import type {
  SimulationBaselineData,
  SimulationResult,
  SimulationRunSummaryItem,
} from "../types/api";

type BuilderEventKind =
  | "DEMAND_SHOCK"
  | "TRANSPORT_DISRUPTION"
  | "SUPPLIER_DELAY"
  | "FACILITY_DISRUPTION"
  | "INVENTORY_DISRUPTION";

type BuilderInterventionKind =
  "HYPOTHETICAL_TRANSFER" | "HYPOTHETICAL_PROCUREMENT";

interface DraftEvent {
  kind: BuilderEventKind;
  summary: string;
  payload: Record<string, unknown>;
}

interface DraftIntervention {
  kind: BuilderInterventionKind;
  summary: string;
  payload: Record<string, unknown>;
}

export default function SimulationLabPage() {
  const { user } = useAuth();
  const { pushToast } = useToast();

  const [baseline, setBaseline] = useState<SimulationBaselineData | null>(null);
  const [runs, setRuns] = useState<SimulationRunSummaryItem[]>([]);
  const [activeResult, setActiveResult] = useState<SimulationResult | null>(
    null,
  );
  const [compareResults, setCompareResults] = useState<{
    best_scenario_id: string | null;
    rankings: Array<{
      rank: number;
      scenario_id: string;
      scenario_name: string;
      run_id: string;
      unmet_demand_reduction_units: number;
      unresolved_shortage_reduction_units: number;
      wastage_avoided_units: number;
      total_unmet_demand_units: number;
      projected_expiry_wastage_units: number;
    }>;
  } | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [running, setRunning] = useState(false);

  const [scenarioName, setScenarioName] = useState(
    "Demand Surge + Preventive Transfer Evaluation",
  );
  const [horizonDays, setHorizonDays] = useState("14");

  // Single event composer covering all 5 Module 07 event kinds
  const [eventKind, setEventKind] = useState<BuilderEventKind>("DEMAND_SHOCK");
  const [eventFacility, setEventFacility] = useState("FAC-A");
  const [eventMedicine, setEventMedicine] = useState("MED-X");
  const [eventLink, setEventLink] = useState("LNK-A-D");
  const [eventInboundId, setEventInboundId] = useState("INB-CX-PO1");
  const [eventMultiplier, setEventMultiplier] = useState("1.6");
  const [eventDelayDays, setEventDelayDays] = useState("4");
  const [eventQtyRemoved, setEventQtyRemoved] = useState("10");

  // Single intervention composer covering both Module 07 intervention kinds
  const [interventionKind, setInterventionKind] =
    useState<BuilderInterventionKind>("HYPOTHETICAL_TRANSFER");
  const [intFromFac, setIntFromFac] = useState("FAC-B");
  const [intToFac, setIntToFac] = useState("FAC-A");
  const [intMedicine, setIntMedicine] = useState("MED-X");
  const [intQty, setIntQty] = useState("30");

  const [draftEvents, setDraftEvents] = useState<DraftEvent[]>([]);
  const [draftInterventions, setDraftInterventions] = useState<
    DraftIntervention[]
  >([]);

  const canRun =
    user?.role === "SUPPLY_MANAGER" ||
    user?.role === "DEMO_SUPPLY_MANAGER" ||
    user?.role === "PHARMACIST" ||
    user?.role === "DEMO_PHARMACIST" ||
    user?.role === "ADMIN" ||
    user?.role === "DEMO_ADMIN";

  const loadTwin = () => {
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    Promise.all([
      api.simulations.baseline(ctrl.signal),
      api.simulations.runs(ctrl.signal),
    ])
      .then(([baseRes, runRes]) => {
        setBaseline(baseRes.data);
        setRuns(runRes.data.items);
        setActiveResult((prev) => prev ?? baseRes.data.baseline_result);
        const asOf = baseRes.data.as_of_date;
        if (draftEvents.length === 0 && draftInterventions.length === 0) {
          setDraftEvents([
            {
              kind: "DEMAND_SHOCK",
              summary: `Demand Surge 1.6x at FAC-A / MED-X from ${asOf}`,
              payload: {
                event_kind: "DEMAND_SHOCK",
                event_id: "EV-DEM-1",
                facility_id: "FAC-A",
                medicine_id: "MED-X",
                start_date: asOf,
                end_date: asOf,
                demand_multiplier: 1.6,
              },
            },
          ]);
          setDraftInterventions([
            {
              kind: "HYPOTHETICAL_TRANSFER",
              summary: `Hypothetical Transfer 30 u FAC-B -> FAC-A (MED-X / B-BX-NEAR)`,
              payload: {
                intervention_kind: "HYPOTHETICAL_TRANSFER",
                intervention_id: "IV-TRF-1",
                from_facility_id: "FAC-B",
                to_facility_id: "FAC-A",
                medicine_id: "MED-X",
                batch_id: "B-BX-NEAR",
                link_id: "LNK-B-A",
                quantity: 30,
                scheduled_dispatch_date: asOf,
              },
            },
          ]);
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
    return loadTwin();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const addDraftEvent = () => {
    if (!baseline) return;
    const asOf = baseline.as_of_date;
    const id = `EV-${draftEvents.length + 1}-${Date.now().toString().slice(-4)}`;
    let payload: Record<string, unknown>;
    let summary: string;

    if (eventKind === "DEMAND_SHOCK") {
      const mult = Math.max(0.1, Number(eventMultiplier) || 1.5);
      payload = {
        event_kind: "DEMAND_SHOCK",
        event_id: id,
        facility_id: eventFacility,
        medicine_id: eventMedicine,
        start_date: asOf,
        end_date: asOf,
        demand_multiplier: mult,
      };
      summary = `Demand Shock ${mult}x at ${eventFacility} / ${eventMedicine}`;
    } else if (eventKind === "TRANSPORT_DISRUPTION") {
      const d = Math.max(0, Math.round(Number(eventDelayDays) || 2));
      payload = {
        event_kind: "TRANSPORT_DISRUPTION",
        event_id: id,
        transit_link_id: eventLink,
        start_date: asOf,
        end_date: asOf,
        route_blocked: d === 0,
        additional_transit_days: d,
        capacity_multiplier: d === 0 ? 0 : 0.6,
      };
      summary = `Transport Disruption on ${eventLink} (+${d}d / cap reduction)`;
    } else if (eventKind === "SUPPLIER_DELAY") {
      const d = Math.max(1, Math.round(Number(eventDelayDays) || 3));
      const inb =
        baseline.inbound_shipments.find(
          (i) => i.inbound_id === eventInboundId,
        ) ?? baseline.inbound_shipments[0];
      const sup = baseline.suppliers[0];
      payload = {
        event_kind: "SUPPLIER_DELAY",
        event_id: id,
        supplier_id: sup?.supplier_id ?? "SUP-BETA",
        inbound_shipment_id: inb?.inbound_id ?? eventInboundId,
        effective_date: asOf,
        additional_delay_days: d,
      };
      summary = `Supplier Delay +${d}d on ${inb?.inbound_id ?? eventInboundId}`;
    } else if (eventKind === "FACILITY_DISRUPTION") {
      payload = {
        event_kind: "FACILITY_DISRUPTION",
        event_id: id,
        facility_id: eventFacility,
        start_date: asOf,
        end_date: asOf,
        can_receive_shipments: false,
        can_dispatch_shipments: false,
        dispensing_available: true,
        demand_behavior: "CONTINUE",
      };
      summary = `Facility Outage (No dispatch/receive) at ${eventFacility}`;
    } else {
      const q = Math.max(1, Math.round(Number(eventQtyRemoved) || 5));
      payload = {
        event_kind: "INVENTORY_DISRUPTION",
        event_id: id,
        facility_id: eventFacility,
        medicine_id: eventMedicine,
        effective_date: asOf,
        quantity_removed: q,
        reason: "Simulated cold-chain spoilage event",
      };
      summary = `Inventory Loss (${q} u) at ${eventFacility} / ${eventMedicine}`;
    }

    setDraftEvents((prev) => [...prev, { kind: eventKind, summary, payload }]);
  };

  const addDraftIntervention = () => {
    if (!baseline) return;
    const asOf = baseline.as_of_date;
    const qty = Math.max(1, Math.round(Number(intQty) || 20));
    const id = `IV-${draftInterventions.length + 1}-${Date.now().toString().slice(-4)}`;

    if (interventionKind === "HYPOTHETICAL_TRANSFER") {
      const link = baseline.transit_links.find(
        (l) =>
          l.from_facility_id === intFromFac && l.to_facility_id === intToFac,
      );
      if (!link) {
        pushToast(
          `No direct transit link from ${intFromFac} to ${intToFac}. Pick a connected corridor.`,
          "warning",
        );
        return;
      }
      const batchId =
        intFromFac === "FAC-B" && intMedicine === "MED-X"
          ? "B-BX-NEAR"
          : intFromFac === "FAC-A" && intMedicine === "MED-Y"
            ? "B-AY-1"
            : intFromFac === "FAC-C" && intMedicine === "MED-Z"
              ? "B-CZ-NEAR"
              : "B-BX-LONG";
      setDraftInterventions((prev) => [
        ...prev,
        {
          kind: "HYPOTHETICAL_TRANSFER",
          summary: `Hypothetical Transfer ${qty} u ${intFromFac} -> ${intToFac} (${intMedicine})`,
          payload: {
            intervention_kind: "HYPOTHETICAL_TRANSFER",
            intervention_id: id,
            from_facility_id: intFromFac,
            to_facility_id: intToFac,
            medicine_id: intMedicine,
            batch_id: batchId,
            link_id: link.link_id,
            quantity: qty,
            scheduled_dispatch_date: asOf,
          },
        },
      ]);
    } else {
      const sup =
        baseline.suppliers.find((s) => s.medicine_id === intMedicine) ??
        baseline.suppliers[0];
      setDraftInterventions((prev) => [
        ...prev,
        {
          kind: "HYPOTHETICAL_PROCUREMENT",
          summary: `Hypothetical Emergency Order ${qty} u for ${intToFac} (${intMedicine})`,
          payload: {
            intervention_kind: "HYPOTHETICAL_PROCUREMENT",
            intervention_id: id,
            facility_id: intToFac,
            medicine_id: intMedicine,
            supplier_id: sup?.supplier_id ?? "SUP-BETA",
            quantity: qty,
            assumed_order_date: asOf,
          },
        },
      ]);
    }
  };

  const runSimulation = async () => {
    setRunning(true);
    setCompareResults(null);
    try {
      const horizon = Math.min(90, Math.max(1, Number(horizonDays) || 14));
      const res = await api.simulations.run({
        scenario_id: `SCN-${Date.now().toString().slice(-6)}`,
        scenario_name: scenarioName.trim() || "What-If Scenario",
        description: "Interactive coordinator what-if simulation scenario.",
        simulation_horizon_days: horizon,
        events: draftEvents.map((e) => e.payload),
        interventions: draftInterventions.map((i) => i.payload),
      });
      setActiveResult(res.data);
      pushToast(
        "Digital Twin simulation finished without altering live stock.",
        "success",
      );
      loadTwin();
    } catch (err) {
      pushToast(
        err instanceof Error ? err.message : "Simulation execution failed.",
        "error",
      );
    } finally {
      setRunning(false);
    }
  };

  const runComparison = async () => {
    setRunning(true);
    try {
      const horizon = Math.min(90, Math.max(1, Number(horizonDays) || 14));
      const res = await api.simulations.compare([
        {
          scenario_id: "SCN-STRESS-ONLY",
          scenario_name: "Stress Events Only (No Intervention)",
          description: "Evaluates unmitigated operational shock events.",
          simulation_horizon_days: horizon,
          events: draftEvents.map((e) => e.payload),
          interventions: [],
        },
        {
          scenario_id: "SCN-WITH-MITIGATION",
          scenario_name: scenarioName.trim() || "With Hypothetical Mitigation",
          description:
            "Evaluates the exact same shock events plus hypothetical interventions.",
          simulation_horizon_days: horizon,
          events: draftEvents.map((e) => e.payload),
          interventions: draftInterventions.map((i) => i.payload),
        },
      ]);
      setCompareResults({
        best_scenario_id: res.data.best_scenario_id,
        rankings: res.data.rankings,
      });
      if (res.data.results[1]) {
        setActiveResult(res.data.results[1]);
      }
      pushToast("Multi-scenario Digital Twin comparison completed.", "success");
    } catch (err) {
      pushToast(
        err instanceof Error ? err.message : "Scenario comparison failed.",
        "error",
      );
    } finally {
      setRunning(false);
    }
  };

  return (
    <PageContainer>
      <GlassSurface level="base" heroShape>
        <SectionHeader
          asPageHeading
          title="Digital Twin & What-If Simulation Lab"
          description="Module 07 discrete-event sandbox cloning the regional state strictly read-only. Test demand surges, route outages, supplier delays, and hypothetical transfers side by side without modifying production workflows."
          actions={
            <Chip tone="hypothetical">
              Read-Only Sandbox · No Real Stock Altered
            </Chip>
          }
        />
      </GlassSurface>

      {!canRun && (
        <UnauthorisedState
          feature="Execute Digital Twin Scenarios"
          requiredRoles={["PHARMACIST", "SUPPLY_MANAGER", "ADMIN"]}
          currentRole={user?.role ?? "VIEWER"}
        />
      )}

      {loading && (
        <Skeleton height={260} label="Loading Digital Twin baseline" />
      )}
      {Boolean(error) && <ErrorState error={error} onRetry={loadTwin} />}

      {!loading && !error && baseline && (
        <div className="stack-lg">
          <Surface variant="opaque" padding="md">
            <div className="stack-md">
              <SectionHeader
                title="Compose Scenario & Hypothetical Interventions"
                description={`Locked baseline snapshot ${baseline.snapshot_id} (As of ${baseline.as_of_date}).`}
              />

              <div className="form-grid">
                <Input
                  label="Scenario Name"
                  value={scenarioName}
                  onChange={(ev) => setScenarioName(ev.target.value)}
                />
                <Input
                  label="Horizon (Days, 1–90)"
                  type="number"
                  min={1}
                  max={90}
                  value={horizonDays}
                  onChange={(ev) => setHorizonDays(ev.target.value)}
                />
              </div>

              <div className="split-2">
                {/* Event Composer */}
                <Surface variant="subtle" padding="sm">
                  <div className="stack-sm">
                    <span className="eyebrow">
                      1. Operational Disruption / Stress Events (All 5 Types)
                    </span>
                    <div className="form-grid">
                      <Select
                        label="Event Kind"
                        value={eventKind}
                        onChange={(ev) =>
                          setEventKind(ev.target.value as BuilderEventKind)
                        }
                      >
                        <option value="DEMAND_SHOCK">Demand Shock</option>
                        <option value="TRANSPORT_DISRUPTION">
                          Transport Route Disruption
                        </option>
                        <option value="SUPPLIER_DELAY">Supplier Delay</option>
                        <option value="FACILITY_DISRUPTION">
                          Facility Outage
                        </option>
                        <option value="INVENTORY_DISRUPTION">
                          Simulated Stock Loss
                        </option>
                      </Select>

                      {(eventKind === "DEMAND_SHOCK" ||
                        eventKind === "FACILITY_DISRUPTION" ||
                        eventKind === "INVENTORY_DISRUPTION") && (
                        <Select
                          label="Facility"
                          value={eventFacility}
                          onChange={(ev) => setEventFacility(ev.target.value)}
                        >
                          {baseline.facilities.map((f) => (
                            <option key={f.facility_id} value={f.facility_id}>
                              {f.facility_id}
                            </option>
                          ))}
                        </Select>
                      )}

                      {(eventKind === "DEMAND_SHOCK" ||
                        eventKind === "INVENTORY_DISRUPTION") && (
                        <Select
                          label="Medicine"
                          value={eventMedicine}
                          onChange={(ev) => setEventMedicine(ev.target.value)}
                        >
                          {baseline.medicines.map((m) => (
                            <option key={m.medicine_id} value={m.medicine_id}>
                              {m.medicine_id}
                            </option>
                          ))}
                        </Select>
                      )}

                      {eventKind === "DEMAND_SHOCK" && (
                        <Input
                          label="Demand Multiplier"
                          type="number"
                          step="0.1"
                          value={eventMultiplier}
                          onChange={(ev) => setEventMultiplier(ev.target.value)}
                        />
                      )}

                      {eventKind === "TRANSPORT_DISRUPTION" && (
                        <Select
                          label="Transit Corridor"
                          value={eventLink}
                          onChange={(ev) => setEventLink(ev.target.value)}
                        >
                          {baseline.transit_links.map((l) => (
                            <option key={l.link_id} value={l.link_id}>
                              {l.link_id} ({l.from_facility_id}→
                              {l.to_facility_id})
                            </option>
                          ))}
                        </Select>
                      )}

                      {eventKind === "SUPPLIER_DELAY" && (
                        <Select
                          label="Inbound Shipment"
                          value={eventInboundId}
                          onChange={(ev) => setEventInboundId(ev.target.value)}
                        >
                          {baseline.inbound_shipments.map((i) => (
                            <option key={i.inbound_id} value={i.inbound_id}>
                              {i.inbound_id} ({i.facility_id}/{i.medicine_id})
                            </option>
                          ))}
                        </Select>
                      )}

                      {(eventKind === "TRANSPORT_DISRUPTION" ||
                        eventKind === "SUPPLIER_DELAY") && (
                        <Input
                          label="Extra Delay Days (0 = blocked)"
                          type="number"
                          value={eventDelayDays}
                          onChange={(ev) => setEventDelayDays(ev.target.value)}
                        />
                      )}

                      {eventKind === "INVENTORY_DISRUPTION" && (
                        <Input
                          label="Quantity Removed"
                          type="number"
                          value={eventQtyRemoved}
                          onChange={(ev) => setEventQtyRemoved(ev.target.value)}
                        />
                      )}
                    </div>

                    <div className="flex-row">
                      <Button size="sm" type="button" onClick={addDraftEvent}>
                        <Plus size={14} aria-hidden="true" />
                        <span>Add event</span>
                      </Button>
                    </div>

                    {draftEvents.map((ev, idx) => (
                      <div
                        key={idx}
                        className="flex-between surface-opaque card-inner"
                        style={{ padding: "8px 12px" }}
                      >
                        <span style={{ fontSize: "13px" }}>{ev.summary}</span>
                        <Button
                          size="sm"
                          onClick={() =>
                            setDraftEvents((prev) =>
                              prev.filter((_, i) => i !== idx),
                            )
                          }
                        >
                          <Trash2 size={14} aria-hidden="true" />
                          <span>Remove</span>
                        </Button>
                      </div>
                    ))}
                  </div>
                </Surface>

                {/* Hypothetical Interventions */}
                <Surface variant="subtle" padding="sm">
                  <div className="stack-sm">
                    <span className="eyebrow">
                      2. Hypothetical Interventions (No Module 06 Side-Effects)
                    </span>
                    <div className="form-grid">
                      <Select
                        label="Intervention Kind"
                        value={interventionKind}
                        onChange={(ev) =>
                          setInterventionKind(
                            ev.target.value as BuilderInterventionKind,
                          )
                        }
                      >
                        <option value="HYPOTHETICAL_TRANSFER">
                          Hypothetical Transfer
                        </option>
                        <option value="HYPOTHETICAL_PROCUREMENT">
                          Hypothetical Procurement Order
                        </option>
                      </Select>

                      {interventionKind === "HYPOTHETICAL_TRANSFER" && (
                        <Select
                          label="Donor Facility"
                          value={intFromFac}
                          onChange={(ev) => setIntFromFac(ev.target.value)}
                        >
                          {baseline.facilities.map((f) => (
                            <option key={f.facility_id} value={f.facility_id}>
                              {f.facility_id}
                            </option>
                          ))}
                        </Select>
                      )}

                      <Select
                        label="Receiving Facility"
                        value={intToFac}
                        onChange={(ev) => setIntToFac(ev.target.value)}
                      >
                        {baseline.facilities.map((f) => (
                          <option key={f.facility_id} value={f.facility_id}>
                            {f.facility_id}
                          </option>
                        ))}
                      </Select>

                      <Select
                        label="Medicine"
                        value={intMedicine}
                        onChange={(ev) => setIntMedicine(ev.target.value)}
                      >
                        {baseline.medicines.map((m) => (
                          <option key={m.medicine_id} value={m.medicine_id}>
                            {m.medicine_id}
                          </option>
                        ))}
                      </Select>

                      <Input
                        label="Quantity"
                        type="number"
                        min={1}
                        value={intQty}
                        onChange={(ev) => setIntQty(ev.target.value)}
                      />
                    </div>

                    <div className="flex-row">
                      <Button
                        size="sm"
                        type="button"
                        onClick={addDraftIntervention}
                      >
                        <Plus size={14} aria-hidden="true" />
                        <span>Add hypothetical intervention</span>
                      </Button>
                    </div>

                    {draftInterventions.map((iv, idx) => (
                      <div
                        key={idx}
                        className="flex-between surface-opaque card-inner"
                        style={{ padding: "8px 12px" }}
                      >
                        <span style={{ fontSize: "13px" }}>{iv.summary}</span>
                        <Button
                          size="sm"
                          onClick={() =>
                            setDraftInterventions((prev) =>
                              prev.filter((_, i) => i !== idx),
                            )
                          }
                        >
                          <Trash2 size={14} aria-hidden="true" />
                          <span>Remove</span>
                        </Button>
                      </div>
                    ))}
                  </div>
                </Surface>
              </div>

              {canRun && (
                <div
                  className="flex-row"
                  style={{ justifyContent: "flex-end" }}
                >
                  <Button
                    disabled={running}
                    onClick={() => void runComparison()}
                  >
                    <FlaskConical size={16} aria-hidden="true" />
                    <span>Compare Shock vs Mitigated</span>
                  </Button>
                  <Button
                    variant="primary"
                    disabled={running}
                    onClick={() => void runSimulation()}
                  >
                    <Play size={16} aria-hidden="true" />
                    <span>
                      {running ? "Simulating..." : "Run Virtual Scenario"}
                    </span>
                  </Button>
                </div>
              )}
            </div>
          </Surface>

          {compareResults && (
            <GlassSurface level="raised" heroShape>
              <div className="stack-sm">
                <SectionHeader
                  title="Side-by-Side Scenario Comparison Rankings"
                  description={`Highest-performing scenario under deterministic shortage/wastage criteria: ${compareResults.best_scenario_id ?? "Tie"}.`}
                />
                <Table label="Scenario comparison rankings">
                  <thead>
                    <tr>
                      <th scope="col">Rank</th>
                      <th scope="col">Scenario</th>
                      <th scope="col">Unmet Demand Reduced</th>
                      <th scope="col">Wastage Avoided</th>
                      <th scope="col">Remaining Unmet</th>
                      <th scope="col">Projected Wastage</th>
                    </tr>
                  </thead>
                  <tbody>
                    {compareResults.rankings.map((r) => (
                      <tr key={r.scenario_id}>
                        <td className="num-tabular">#{r.rank}</td>
                        <td>
                          <strong>{r.scenario_name}</strong>
                        </td>
                        <td className="num-tabular">
                          {r.unmet_demand_reduction_units.toFixed(1)}
                        </td>
                        <td className="num-tabular">
                          {r.wastage_avoided_units.toFixed(1)}
                        </td>
                        <td className="num-tabular">
                          {r.total_unmet_demand_units.toFixed(1)}
                        </td>
                        <td className="num-tabular">
                          {r.projected_expiry_wastage_units.toFixed(1)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              </div>
            </GlassSurface>
          )}

          {activeResult && (
            <div className="stack-md">
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
                  gap: "var(--space-4)",
                }}
              >
                <MetricDisplay
                  blobTone={1}
                  label="Scenario Unmet Demand"
                  value={activeResult.scenario_metrics.total_unmet_demand_units.toFixed(
                    1,
                  )}
                  sublabel={`vs baseline ${activeResult.baseline_metrics.total_unmet_demand_units.toFixed(1)}`}
                />
                <MetricDisplay
                  blobTone={2}
                  label="Wastage Avoided"
                  value={activeResult.comparison.wastage_avoided_units.toFixed(
                    1,
                  )}
                  sublabel="Hypothetical expiry units saved"
                />
                <MetricDisplay
                  blobTone={3}
                  label="Hypothetical Transfers"
                  value={
                    activeResult.scenario_metrics.hypothetical_transfer_units
                  }
                  sublabel={`Critical pairs: ${activeResult.scenario_metrics.critical_stockout_count}`}
                />
                <MetricDisplay
                  blobTone={4}
                  label="Snapshot Fingerprint"
                  value={activeResult.provenance.snapshot_fingerprint.slice(
                    0,
                    8,
                  )}
                  sublabel={`Run: ${activeResult.provenance.run_id}`}
                />
              </div>

              <Surface variant="opaque" padding="md">
                <div className="stack-sm">
                  <div className="flex-between">
                    <h2 className="type-section-title">
                      {activeResult.comparison.summary_headline}
                    </h2>
                    <Chip tone="hypothetical">Simulated Output</Chip>
                  </div>
                  <p className="editorial-measure" style={{ margin: 0 }}>
                    {activeResult.explanation.what_changed_from_baseline}
                  </p>
                  <Table label="Simulation metric deltas against baseline">
                    <thead>
                      <tr>
                        <th scope="col">Metric</th>
                        <th scope="col">Baseline</th>
                        <th scope="col">Simulated</th>
                        <th scope="col">Delta</th>
                        <th scope="col">Assessment</th>
                        <th scope="col">Interpretation</th>
                      </tr>
                    </thead>
                    <tbody>
                      {activeResult.comparison.deltas.map((d) => (
                        <tr key={d.metric_name}>
                          <td style={{ fontWeight: 600 }}>{d.metric_name}</td>
                          <td className="num-tabular">
                            {d.baseline_value.toFixed(1)}
                          </td>
                          <td className="num-tabular">
                            {d.scenario_value.toFixed(1)}
                          </td>
                          <td className="num-tabular">
                            {d.absolute_delta >= 0 ? "+" : ""}
                            {d.absolute_delta.toFixed(1)}
                          </td>
                          <td>
                            <StatusBadge status={d.assessment} />
                          </td>
                          <td className="type-body-sm">{d.interpretation}</td>
                        </tr>
                      ))}
                    </tbody>
                  </Table>
                </div>
              </Surface>
            </div>
          )}

          <Surface variant="opaque" padding="md">
            <div className="stack-sm">
              <SectionHeader title="Saved Digital Twin History" />
              {runs.length === 0 ? (
                <EmptyState
                  title="No saved runs yet"
                  description="Execute a simulation scenario above to store an immutable comparison artifact."
                />
              ) : (
                <Table label="Saved simulation runs">
                  <thead>
                    <tr>
                      <th scope="col">Run ID</th>
                      <th scope="col">Scenario</th>
                      <th scope="col">Shortage Delta</th>
                      <th scope="col">Wastage Delta</th>
                      <th scope="col">Incidents Delta</th>
                      <th scope="col">Timestamp</th>
                    </tr>
                  </thead>
                  <tbody>
                    {runs.map((r) => (
                      <tr key={r.run_id}>
                        <td className="mono">{r.run_id}</td>
                        <td>{r.scenario_name}</td>
                        <td className="num-tabular">{r.shortage_delta}</td>
                        <td className="num-tabular">
                          {r.wastage_delta.toFixed(1)}
                        </td>
                        <td className="num-tabular">
                          {r.stockout_incidents_delta}
                        </td>
                        <td className="type-body-sm">{r.created_at}</td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              )}
            </div>
          </Surface>
        </div>
      )}
    </PageContainer>
  );
}
