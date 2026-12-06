# MedSupply Module 08 — Network Bottleneck Intelligence & Supply-Chain Vulnerability Analysis

> **Simulated Data & Advisory Disclaimer:** Module 08 (`app.engine.network_intelligence`) analyzes simulated operational healthcare supply-chain snapshots deterministically. All detected patterns, structural dependencies, HHI concentrations, dependency chains, and review recommendations are computed solely from synthetic/simulated inputs—never live clinical operations—and every recommended action is strictly advisory and requires authorised human coordinator review.

---

## 1. Module Purpose & Design Principles

Regional healthcare supply coordinators must diagnose systemic weaknesses across facilities, medicines, suppliers, and transportation routes without confusing isolated anomalies, missing history, structural concentration, or what-if counterfactuals. Module 08 provides a deterministic, provenance-backed network analytics engine enforcing strict epistemic separation:

- **Current operational problems** (`CURRENT_PROBLEM`)
- **Recurring observed patterns** (`RECURRING_OBSERVED_PATTERN`)
- **Structural network vulnerabilities** (`STRUCTURAL_VULNERABILITY`)
- **Hypothetical Digital Twin scenario risks** (`HYPOTHETICAL_SCENARIO_RISK`)
- **Insufficient historical evidence** (`INSUFFICIENT_EVIDENCE`)

---

## 2. Package Architecture (`app/engine/network_intelligence/`)

```text
Modules 01–07 Immutable Contracts + Sanitised M06 Workflow Events
        │
        ▼
[ domain.py + validation.py + observations.py ]
        │  Cross-reference validation, SHA-256 fingerprint, window slicing
        ▼
[ aggregation.py ]  ── O(1) sorted per-entity index over [start, end]
        │
        ├──► [ facility_analysis.py ]        (Recurring shortages vs missing data)
        ├──► [ supplier_analysis.py ]        (Single-source, HHI, lead time, delays)
        ├──► [ graph.py + route_analysis.py ] (Directed paths, Dijkstra, bridge removal)
        ├──► [ redistribution_analysis.py ]  (Deduplicated rejections, link capacity)
        ├──► [ expiry_analysis.py ]          (Observed vs projected wastage share)
        ├──► [ demand_supply_analysis.py ]   (Trends, volatility CV, replenishment gap)
        └──► [ dependency_analysis.py ]      (Digital Twin hypothetical scenario risk)
        │
        ▼
[ systemic_risk.py + scoring.py + explanations.py ]
        │  Complete chain discovery, confidence-gated severity, FACT/BNF IDs
        ▼
[ service.py + comparison.py ] ── NetworkIntelligenceReport & NetworkComparisonResult
```

---

## 3. Input Snapshot Contract (`NetworkAnalysisSnapshot`)

`NetworkAnalysisSnapshot` binds all upstream layers under `NetworkSnapshotMetadata` (`snapshot_id`, `as_of_date`, `observation_start_date`, `observation_end_date`, `source_fingerprints`, `source_contract_versions`, canonical SHA-256 `NETSNAP-...` fingerprint):
- **Modules 01–04:** `FacilityInfo` / `RedistributionFacility`, `MedicineInfo` / `ExpiryMedicineInfo`, `HistoricalConsumptionSeries`, `ForecastResponse`, `ExpiryBatch`, `FacilityMedicineExpirySummary`, `TransitLink`, `RedistributionSummary`, `SupplierOption`, `InboundShipment`, `ProcurementNetworkSummary`.
- **Explicit Historical / Periodic Records:** `HistoricalInventoryObservation`, `SupplierDeliveryObservation`, `SupplierSupplyShareRecord`, `RouteDisruptionObservation`, `ExpiryObservationRecord`.
- **Module 06 Sanitised Workflow Events:** `SanitisedWorkflowEvent` (excludes actor IDs, password hashes, JWTs, secrets, CSRF tokens; rejects credential-like markers via `NetworkIntelligenceIsolationError`).
- **Module 07 Digital Twin:** `DigitalTwinSnapshot`, `DigitalTwinSimulationResult`, `MultiScenarioComparisonResult` (cross-checked against matching `as_of_date` and `snapshot_fingerprint`).

---

## 4. Observation Windows & Data-Quality Completeness

Windows are anchored at `as_of_date` using inclusive exact calendar-date boundaries (`[as_of_date - (days - 1), as_of_date]`):
- **Short window:** `30` days (`SHORT_WINDOW_DAYS`)
- **Medium window:** `60` days (`MEDIUM_WINDOW_DAYS`)
- **Main window:** `90` days (`DEFAULT_MAIN_WINDOW_DAYS`)

`compute_window_metrics` reports exact `expected_observation_count`, `actual_observation_count`, `missing_observations`, `coverage_ratio`, and earliest/latest observation dates. Missing observations are never converted into zero consumption or zero stockout records. When coverage falls below `min_coverage_ratio_for_sufficient` (`0.70`) or `min_history_days_for_recurrence` (`7`), findings surface as `UNKNOWN` (`INSUFFICIENT_EVIDENCE`) with `DATA_REVIEW_REQUIRED`.

---

## 5. Core Analytical Modules

### Facility Bottleneck Detection (`facility_analysis.py`)
Calculates over valid in-window observations:
- `STOCKOUT_FREQUENCY = stockout_occurrences / valid_observation_periods`
- `UNMET_DEMAND_RATE = unmet_demand_days / valid_observation_periods`
- `SHORTAGE_BURDEN = sum(unmet_demand_units)`

A single shortage observation never triggers `FACILITY_SHORTAGE_RECURRENCE`. Forward Module 01 `ForecastResponse` risk tiers remain tagged `PROJECTED` rather than completed historical stockouts.

### Supplier Dependency & HHI Calculation (`supplier_analysis.py`)
- **`SINGLE_SUPPLIER_DEPENDENCY`:** Classified `STRUCTURAL_ONLY` (`STRUCTURAL_VULNERABILITY`); single availability never implies past supplier failure.
- **Herfindahl-Hirschman Index (`HHI`):** Computed strictly on `[0.0, 1.0]` as $\text{HHI} = \sum_i s_i^2$ **only** when comparable `SupplierSupplyShareRecord` rows exist summing to `1.0 ± 1e-4`. Without comparable shares, HHI is `None` (`INSUFFICIENT_SUPPLIER_HISTORY`).
- **Repeated Supplier Delays (`SUPPLIER_DELAY_PATTERN`):** Requires both `>= min_supplier_delivery_observations` (`3`) and `>= min_supplier_delay_occurrences` (`2`). Long configured lead times emit `LONG_SUPPLIER_LEAD_TIME` (`STRUCTURAL_ONLY`) without inferring unreliability.

### Directed Transportation Graph & Critical Edge Analysis (`graph.py`, `route_analysis.py`)
Uses standard-library Python graph structures (`collections.deque`, `heapq`, frozen tuple adjacency) respecting strictly directed `TransitLink` records—never inferring reverse routes:
- **Directed Reachability (`compute_directed_reachability`):** Deterministic BFS over sorted neighbors.
- **Shortest Path (`shortest_transit_path_dijkstra`):** Deterministic Dijkstra weighted by `transit_days`, tie-breaking lexicographically on edge sequence IDs.
- **Alternative Paths (`find_alternative_directed_paths`):** Bounded simple-path DFS up to `MAX_ALTERNATIVE_PATHS=20` and `MAX_DEPENDENCY_PATH_LENGTH=8`.
- **Copied-Graph Edge Removal (`analyze_link_removal_impact`):** Evaluates reachable pair loss and complete target isolation after removing one directed link.

Links with zero directed alternatives emit `SINGLE_ROUTE_DEPENDENCY` (`STRUCTURAL_VULNERABILITY`). Historical disruptions (`REPEATED_ROUTE_DISRUPTION`) count only observed `RouteDisruptionObservation` records, never Module 07 hypothetical route events.

### Redistribution, Expiry, & Demand-Supply Analysis
- **Redistribution (`redistribution_analysis.py`):** Deduplicates Module 03 `RejectedCandidate` records before counting `REDISTRIBUTION_FAILURE_PATTERN`, tracks unresolved shortages separately from candidate rejection volume, and identifies `LINK_CAPACITY_BOTTLENECK`.
- **Expiry (`expiry_analysis.py`):** Separates recurring observed `ExpiryObservationRecord` wastage hotspots from Module 02 forward FEFO `projected_wastage`. Computes safe zero-denominator `FACILITY_WASTAGE_SHARE = facility_wastage / network_wastage`.
- **Demand-Supply Mismatch (`demand_supply_analysis.py`):** Compares split-half consumption ratios (`SUSTAINED_DEMAND_PRESSURE`), coefficient of variation noise (`DEMAND_VOLATILITY_EXPOSURE`), `REPEATED_REPLENISHMENT_GAP`, and current zero-stock episodes (`DEMAND_SUPPLY_MISMATCH`).

### Dependency Chains, Systemic Risk, & Digital Twin Integration (`systemic_risk.py`, `dependency_analysis.py`)
- **`systemic_risk.py`:** Emits `SINGLE_POINT_OF_FAILURE` / `CASCADING_SUPPLY_RISK` only when a full evidenced chain `Supplier -> Medicine -> Donor Facility -> Transit Link -> Recipient Facility` exists with verified supplier fragility, evidenced donor link, and downstream exposure.
- **`dependency_analysis.py`:** Preserves baseline/scenario fingerprints, event IDs, and counterfactual classification (`HYPOTHETICAL_SCENARIO_RISK`) on `DIGITAL_TWIN_EXPOSED_VULNERABILITY`.

---

## 6. Explainable Scoring & Advisory Review Policy (`scoring.py`, `explanations.py`)

Each finding exposes separated `ScoreDimensions`: `severity`, `recurrence_score`, `impact_score`, `dependency_score`, `evidence_quality_score`, `data_completeness_score`, and documented `normalized_priority_index = 0.35*impact + 0.30*recurrence + 0.20*dependency + 0.15*evidence_quality`. Low-confidence or insufficient-data findings are capped so they never produce false `CRITICAL` alerts. Every finding carries deterministic `BNF-<16 hex>` IDs, `FACT-<12 hex>` evidence facts, source references, and advisory-only `ReviewActionItem`s.

---

## 7. Performance Benchmark (`6 facilities x 24 medicines x 90 days`)

Measured on [`backend/scripts/benchmark_network_intelligence.py`](file:///Users/agnidiptasarkar/Desktop/MEDSUPPLY/backend/scripts/benchmark_network_intelligence.py) (`144` pairs, `8` links, `12,960` inventory observations, `301` findings):

| Pipeline Stage | Measured Timing (`1 warmup + 5 runs`) |
| --- | --- |
| Snapshot validation & SHA-256 fingerprint | median `3.44 ms` (`min=3.27`, `max=3.57`) |
| Observation aggregation index | median `12.31 ms` (`min=10.06`, `max=41.16`) |
| Facility bottleneck analysis | median `13.07 ms` |
| Supplier dependency & HHI analysis | median `2.33 ms` |
| Directed route graph + edge-removal analysis | median `0.55 ms` + `0.85 ms` |
| Redistribution bottleneck analysis | median `0.16 ms` |
| Systemic risk chain detection | median `13.21 ms` |
| **Full end-to-end `NetworkIntelligenceReport`** | **cold `95.91 ms` / median `63.08 ms` (`max=101.77 ms`)** |

---

## 8. Worked Synthetic Network Example

On the two-facility synthetic network (`FAC-DONOR` holding `400` tablets, `FAC-RECV` experiencing `3` historical stockout days over `90` valid days, single supplier `SUP-1`, and sole directed link `LNK-D-R`):
1. `FACILITY_SHORTAGE_RECURRENCE` identifies `3` stockout occurrences (`stockout_frequency = 0.033333`) with `RECURRING_OBSERVED_PATTERN`.
2. `SINGLE_SUPPLIER_DEPENDENCY` records `SUP-1` (`STRUCTURAL_ONLY`), while `INSUFFICIENT_SUPPLIER_HISTORY` marks HHI `UNKNOWN` because no comparable share history was supplied.
3. `SINGLE_ROUTE_DEPENDENCY` detects `0` alternative paths bypassing `LNK-D-R`.
4. `SINGLE_POINT_OF_FAILURE` chains the complete evidenced path `SUP-1 -> MED-1 -> FAC-DONOR -[LNK-D-R]-> FAC-RECV` cleanly with zero modifications to source inputs.

---

## 9. Testing, Limitations, & Module 09 Integration Contract

**Verification:** Covered by `40` unit, integration, edge-case, and `HYPOTHESIS_PROFILE=extended` property tests across `20` separate invariants.

**Known Limitations:**
- Assumes `TransitLink` represents atomic facility-to-facility hops without carrier schedule calendars.
- Historical HHI requires comparable period-level shares normalized to `1.0`.
- Demand trend uses half-window sample mean ratios and CV; seasonal forecasting remains delegated to Module 01.

**Module 09 Contract:** Downstream UI, API, and executive reporting layers consume `NetworkIntelligenceReport` and `NetworkComparisonResult` strictly read-only, display `evidence_classification` badges beside `severity` and `confidence_status`, render `data_quality_summary.missing_evidence_categories`, and route any coordinator approvals back through Module 06 endpoints.
