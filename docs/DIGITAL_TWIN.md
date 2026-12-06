# MedSupply Module 07 — Digital Twin & What-if Simulation Engine

> **Simulation & Advisory Disclaimer:** Module 07 (`app.engine.digital_twin`) runs isolated, deterministic, non-mutating what-if simulations over **synthetic / simulated healthcare inventory snapshots** only. It does **not** alter database records, Module 06 approval workflow states, tamper-evident audit logs, or live clinical/physical stock, and it never issues clinical treatment recommendations.

---

## 1. Module Purpose & Boundaries

Regional healthcare supply coordinators need to test operational shocks and proposed interventions *before* committing scarce stock or emergency funds. Module 07 answers counterfactual questions such as:

- *"What happens to unmet demand and expiry wastage if winter respiratory demand spikes 30% for 14 days while a supplier shipment is delayed by 5 days?"*
- *"Does dispatching 60 units along a degraded transit link resolve clinic shortages without breaching donor safety reserves?"*
- *"Which of several candidate transfer/procurement packages minimizes unresolved shortages most safely?"*

**Hard Design Constraints:**
1. **Virtual Copy-on-Run Execution:** Each simulation allocates a fresh in-memory `VirtualSupplyState`; the input `DigitalTwinSnapshot` and upstream ORM/database tables remain untouched.
2. **Strict Deterministic Reproducibility:** Equal canonical inputs (`snapshot_fingerprint`, `scenario_fingerprint`, `configuration_fingerprint`) produce byte-for-byte identical outputs and deterministic `SIMRUN-<16 hex>` IDs—no randomness, wall-clock dependence inside the kernel, or LLM freeform text.
3. **No Formula Duplication:** Demand baselines come from Module 01 (`ForecastResponse`), donor safety reserves reuse Module 03 `calculate_safety_stock`, risk tiers reuse Module 01 `classify_risk` / `calculate_days_of_cover`, and optional scenario re-planning calls Modules 03 and 04 directly.

---

## 2. Package Architecture (`app/engine/digital_twin/`)

```text
Modules 01–06 Read-Only State
        │
        ▼
[ snapshot.py + fingerprints.py ] ── Immutable DigitalTwinSnapshot + SHA-256 fingerprints
        │                              + SENSITIVE_KEY_MARKERS isolation check
        ▼
[ scenario.py + events.py + intervention.py + event_scheduler.py ]
        │  Validates bounds & orders events/interventions deterministically
        ▼
[ demand_overlay.py + disruption.py ]
        │  Resolves multi-shock demand schedule, route states, & delayed inbounds
        ▼
[ engine.py + virtual_state.py ]  ── 8-step daily discrete-event kernel & conservation
        │
        ├──► Optional M03/M04 scenario re-evaluation
        ▼
[ metrics.py + comparison.py + explanations.py ]
        │  KPI deltas, polarity classification, deterministic narrative, multi-scenario rank
        ▼
[ service.py ] ── Public entry points: create_digital_twin_snapshot,
                  run_baseline_simulation, run_scenario_simulation, compare_scenarios
```

| File | Responsibility |
| --- | --- |
| `constants.py` | Version constants (`ENGINE_VERSION="0.7.0"`, `SCENARIO_CONTRACT_VERSION="1.0.0"`), operational bounds (`MAX_SIMULATION_HORIZON_DAYS=90`, `MAX_FACILITIES=250`, `MAX_MEDICINES=500`, `MAX_EVENTS_PER_SCENARIO=200`, `MAX_INTERVENTIONS_PER_SCENARIO=200`, `MAX_SCENARIO_COMBINATIONS=20`), `CONSERVATION_TOLERANCE=1e-6`, `EVENT_TYPE_PRIORITY`, `INTERVENTION_TYPE_PRIORITY`, `SENSITIVE_KEY_MARKERS` |
| `validation.py` | Bounded numeric/date/identifier validators, `DigitalTwinValidationError`, `DigitalTwinInvariantError`, `DigitalTwinIsolationError` |
| `fingerprints.py` | Deterministic JSON canonicalizer (`round(x, 6)` + sorted keys/mappings), SHA-256 snapshot/scenario/config fingerprints, and sensitive-field privacy scanner (`verify_no_sensitive_fields_in_payload`) |
| `snapshot.py` | Immutable `DigitalTwinSnapshot`, `SnapshotMetadata`, `WorkflowStateSnapshot`, cross-reference & privacy validation |
| `events.py` | 5 frozen event models: `FacilityDisruptionEvent`, `TransportDisruptionEvent`, `SupplierDelayEvent`, `DemandShockEvent`, `InventoryDisruptionEvent` |
| `intervention.py` | `HypotheticalTransferIntervention`, `HypotheticalProcurementIntervention`, `transfer_proposal_to_intervention` adapter |
| `scenario.py` | `SimulationConfiguration`, `DemandOverlayConflictPolicy` (`MAXIMUM`, `MULTIPLICATIVE_CAPPED`, `LATEST_EVENT_WINS`), `ScenarioDefinition` |
| `event_scheduler.py` | Deterministic tie-breaking keys (`event_ordering_key`, `intervention_ordering_key`) and horizon validation (`validate_and_schedule_scenario`) |
| `virtual_state.py` | Ephemeral FEFO batch state (`VirtualSupplyState`, `VirtualBatch`), arrival queue (`PendingVirtualArrival`), conservation accounting |
| `demand_overlay.py` | Daily scenario demand schedule & scenario-adjusted `ForecastResponse` synthesis |
| `disruption.py` | Day-level facility/link status resolution and eligible `SupplierDelayEvent` handling |
| `engine.py` | `execute_simulation_kernel`: baseline and scenario simulation kernel + donor reserve/shelf-life gates |
| `domain.py` | Immutable output models (`DigitalTwinSimulationResult`, `ScenarioMetrics`, `ScenarioComparison`, `MultiScenarioComparisonResult`, timelines, activity ledgers) |
| `metrics.py` | `aggregate_scenario_metrics` deriving KPIs purely from simulation outputs |
| `comparison.py` | `compute_safe_percentage_delta`, `assess_metric_delta`, `build_scenario_comparison`, `rank_scenario_results` |
| `explanations.py` | Provenance-backed `ScenarioExplanation` and `ScenarioConfidenceAndAssumptions` builders |
| `service.py` | High-level API orchestration + `generate_candidate_transfer_interventions` helper |

---

## 3. Upstream Module Contracts & Isolation Guarantees

- **Module 01 (Forecasting):** Consumes `ForecastResponse`, `DailyForecastPoint`, `ConfidenceStatus`, `RiskTier`, plus `calculate_days_of_cover` and `classify_risk`.
- **Module 02 (Expiry & FEFO):** Consumes `ExpiryBatch`, `ExpiryMedicineInfo`, `FacilityMedicineExpirySummary`; respects FEFO (`(expiry_date, batch_id)`) batch ordering inside `VirtualSupplyState`.
- **Module 03 (Redistribution):** Consumes `RedistributionFacility`, `TransitLink`, `HistoricalConsumptionSeries`, `SafetyStockOverride`, `SafetyStockResult`, `TransferProposal`, `RedistributionConfig`; enforces donor safety reserve via `calculate_safety_stock`.
- **Module 04 (Procurement):** Consumes `SupplierOption`, `InboundShipment`, `InboundStatus`, `ProcurementConfig`.
- **Module 06 (Workflow & Security):** Consumes *sanitized read-only* `WorkflowStateSnapshot` metadata (`workflow_id`, `proposal_or_suggestion_id`, `current_status`, `as_of_date`)—never `User`, `AuditLogEntry`, passwords, CSRF secrets, or session tokens. Tests assert zero DB mutations (`AuditLogEntry`, `ApprovalDecision`, `WorkflowRecord`) across failing and succeeding runs.

---

## 4. Event Catalog & Ordering Semantics

Every event and intervention is validated and canonically sorted *before* execution so list input order never affects outcomes:

| Order | Event Kind | Key Effects |
| --- | --- | --- |
| `10` | `FACILITY_DISRUPTION` | Controls `can_receive_shipments`, `can_dispatch_shipments`, `dispensing_available`, and `FacilityDemandBehavior` (`CONTINUE`, `ZERO_DISPENSING`, `ACCUMULATE_UNMET`) |
| `20` | `TRANSPORT_DISRUPTION` | Blocks links (`route_blocked`), adds transit days (`additional_transit_days`), scales capacity (`capacity_multiplier`); optionally delays in-transit shipments dispatched before the disruption |
| `30` | `SUPPLIER_DELAY` | Delays eligible unreceived committed/in-transit `SUPPLIER_PO` shipments (`COMPLETED`, `CANCELLED`, `REJECTED` are ignored) and/or marks a supplier unavailable (`supplier_unavailable`) |
| `40` | `INVENTORY_DISRUPTION` | Removes virtual stock via FEFO or targeted `batch_id` (errors cleanly if removal exceeds available batch/pair usable stock) |
| `50` | `DEMAND_SHOCK` | Multiplies baseline daily demand over `[start_date, end_date]` resolved by `DemandOverlayConflictPolicy` capped by `max_demand_multiplier` |

Hypothetical interventions execute after facility/route disruptions on each day (`HYPOTHETICAL_TRANSFER` priority `10`, `HYPOTHETICAL_PROCUREMENT` priority `20`), sorted by `(date, priority, intervention_id)`.

---

## 5. Daily Discrete-Event Kernel & Conservation Laws

For each day $d \in [\text{start}, \text{end}]$ in the simulation horizon:
1. **Resolve facility and route states** for date $d$ from scheduled disruptions.
2. **Process pending arrivals** due on or before $d$: if facility `can_receive_shipments=False`, arrival defers (`delayed_arrival`); if batch expiry $< d$, arrival is recorded as `expired_on_arrival`.
3. **Apply `InventoryDisruptionEvent`s** scheduled on $d$.
4. **Evaluate & dispatch `HypotheticalTransferIntervention`s** due on $d$:
   - Rejects if origin `can_dispatch_shipments=False` (`ORIGIN_DISPATCH_UNAVAILABLE`), link blocked (`ROUTE_BLOCKED`), quantity $>$ effective link capacity (`ROUTE_CAPACITY_EXCEEDED`), remaining usable stock $<$ quantity (`INSUFFICIENT_DONOR_STOCK`), forecast insufficient (`DONOR_FORECAST_INSUFFICIENT`), safety stock unknown (`DONOR_SAFETY_STOCK_UNKNOWN`), donor reserve breached (`DONOR_SAFETY_RESERVE_VIOLATED`), post-transfer risk reaches `HIGH`/`CRITICAL` (`DONOR_POST_TRANSFER_AT_RISK`), batch missing/insufficient (`DONOR_BATCH_UNAVAILABLE`), or remaining shelf life at arrival $<$ `minimum_remaining_shelf_life_for_transfer` (`INSUFFICIENT_SHELF_LIFE_ON_ARRIVAL`).
5. **Evaluate `HypotheticalProcurementIntervention`s** due on $d$ (respecting supplier unavailability delays and guaranteed minimum shelf life).
6. **Resolve demand & FEFO dispensing** using `FacilityDemandBehavior`:
   - `CONTINUE`: fulfill up to usable stock via FEFO (`consumed`), record shortfall (`unmet_demand`).
   - `ZERO_DISPENSING`: effective demand set to `0.0` (no consumption or unmet spike).
   - `ACCUMULATE_UNMET`: zero dispensing on disrupted day while full expected demand records as `unmet_demand`.
7. **Expire batches** with `expiry_date == d` at end of day (`wasted`).
8. **Assert Daily Conservation Invariants** (failing with `DigitalTwinInvariantError` if violated by $> 10^{-4}$):
   $$\text{Closing}_d = \text{Opening}_d + \text{Arrivals}_d - \text{ExpiredOnArrival}_d - \text{Consumed}_d - \text{Wasted}_d - \text{Outbound}_d - \text{Removed}_d$$

Optional post-simulation recalculation (`recalculate_network_intelligence=True`) runs Module 03 and Module 04 over the scenario-adjusted forecasts and disrupted links/inbounds, gracefully setting the summary to `None` if scenario inputs intentionally trigger upstream `ValueError` validation constraints (e.g., duplicate directed links under single-link config).

---

## 6. Metrics, Comparison & Multi-Scenario Ranking

`build_scenario_comparison` evaluates deltas between identical-snapshot Baseline and Scenario metrics using explicit `MetricPolarity`:
- `LOWER_IS_BETTER`: `total_unmet_demand_units`, `unmet_demand_days`, `projected_expiry_wastage_units`, `stockout_risk_pair_count`, `unresolved_shortage_units`, `infeasible_transfer_count`, `blocked_route_count`, `delayed_delivery_count`, `donor_safety_violation_count`.
- `HIGHER_IS_BETTER`: `total_consumed_units`, `service_level_pct`, `average_days_of_cover`.
- `CONTEXTUAL`: procurement order totals and feasible proposal counts.

Zero-denominator baseline deltas return `percentage_delta=None` instead of dividing by zero. `compare_scenarios` ranks up to `20` scenarios sharing one `snapshot_fingerprint` by:
1. Largest `unmet_demand_reduction_units` (descending)
2. Largest `unresolved_shortage_reduction_units` (descending)
3. Largest `wastage_avoided_units` (descending)
4. Lexicographic `scenario_id` tie-break (ascending)

---

## 7. Performance Benchmark (`6 facilities x 24 medicines x 30 days`)

Measured on `backend/scripts/benchmark_digital_twin.py` (`144` facility-medicine pairs, `30`-day horizon, full Modules 01+02 upstream snapshot synthesis):

| Benchmark Step | Measured Time |
| --- | --- |
| Full M01+M02 snapshot synthesis + creation | `152.67 ms` |
| Precomputed snapshot wrap + validation | `73.39 ms` |
| Canonical SHA-256 snapshot fingerprinting | `73.59 ms` |
| Baseline simulation (`30d`) | Cold `245.91 ms` / 1w+5r median `266.59 ms` (`min=233.77`, `mean=261.83`, `max=272.75`) |
| Demand shock simulation (`10` events) | `412.42 ms` |
| Supplier delay simulation (`4` events) | `406.98 ms` |
| Transport disruption simulation (`2` events) | `429.52 ms` |
| Combined 16-event + 2-intervention + full comparison | Cold `407.60 ms` / 1w+5r median `429.34 ms` (`min=423.04`, `mean=437.39`, `max=471.81`) |
| Multi-scenario compare (`4` scenarios ranked) | Cold `1716.51 ms` / 1w+5r median `1837.53 ms` (~`459 ms`/scenario) |

Single-scenario execution (`~429 ms` median) meets the `< 1,000 ms` interactive target with `> 2x` headroom.

---

## 8. Worked Synthetic Example

In a simulated two-facility network (`FAC-DONOR` holding `400` tablets expiring at `+120d`; `FAC-RECV` holding `20` tablets with `10 tablets/day` baseline demand and confirmed `INB-CON-1` of `+50` tablets due Day `+3`):
1. **Winter Surge Only (`+30%` demand for 14d, `INB-CON-1` delayed `+5d`, `LNK-D-TO-R` slowed `+2d`):** Clinic stock depletes cleanly after Day `1`, raising cumulative unmet demand over Baseline.
2. **Winter Surge + `HypotheticalTransferIntervention` (`60` tablets dispatched Day `0`, delayed to Day `+4` arrival):** Donor reserve checks confirm safe surplus above `14`-day protection demand, arrival restores clinic cover mid-horizon, and expiry wastage remains bounded.
3. **Winter Surge + Transfer + `HypotheticalProcurementIntervention` (`120` tablets ordered Day `0`):** Eliminates remaining tail shortage and ranks #1 cleanly in `compare_scenarios`.

---

## 9. Limitations & Module 08 Contract

**Synthetic Data Limitations:**
- Demand forecasts and shock multipliers are piecewise-deterministic; intra-day stochastic arrivals and patient-level acuity routing are out of scope.
- Route links model point-to-point daily capacities and transit durations without multi-hop transshipment routing.
- `WorkflowStateSnapshot` reflects read-only advisory approval status at snapshot capture time; live workflow mutations require Module 06 endpoints.

**Module 08 (UI / API / Reporting) Handoff:**
- Serialize `DigitalTwinSimulationResult` / `MultiScenarioComparisonResult` directly over read-only REST endpoints; never expose raw credentials or allow client code to bypass `create_digital_twin_snapshot`.
- Display `confidence_and_assumptions.limiting_assumptions` alongside KPI cards (`ScenarioComparison.metric_deltas`) and rank badges (`ScenarioRankingEntry`) so coordinators always inspect assumptions next to deltas.
