# MedSupply Module 04 — Intelligent Procurement Planning & Replenishment Engine

> **Advisory Disclaimer:** Module 04 (`app.engine.procurement`) operates strictly on simulated healthcare operational data for decision support only. It does **not** execute real purchase orders, dispatch financial transactions, or interact with production ERP/hospital procurement records. All procurement suggestions require explicit human review and authorisation. No validation has been performed against live clinical or commercial healthcare procurement datasets.

---

## 1. Purpose & System Role

Healthcare facilities face compound supply risk when on-hand stock falls below supplier lead-time coverage while nearby facilities may hold redistributable surplus or inbound deliveries remain unconfirmed. Module 04 converts upstream demand, expiry, and redistribution intelligence into deterministic, constraint-aware replenishment advice across three distinct planning scenarios.

## 2. Core Integration Across Modules 01–03

Module 04 consumes upstream domain contracts directly without duplicating logic or mutating upstream state:

| Upstream Module | Consumed Contracts / Functions | Role in Module 04 |
| --- | --- | --- |
| **Module 01** (`app.engine.forecasting`) | `ForecastResponse`, `DailyForecastPoint`, `DailyConsumptionRecord`, `InventoryBatch`, `ConfidenceStatus`, `calculate_usable_stock` | Usable stock check, confidence gate, daily demand trajectory for lead-time and target-cover windows |
| **Module 02** (`app.engine.expiry`) | `ExpiryBatch`, `ExpiryMedicineInfo`, `simulate_fefo` | Post-arrival FEFO consumption & expiry wastage assessment (`PostArrivalExpiryRisk`) |
| **Module 03** (`app.engine.redistribution`) | `calculate_safety_stock`, `simulate_batches_with_confirmed_inbound`, `TransferProposal`, `RedistributionSummary`, `ConfirmedInboundShipment`, `SafetyStockOverride`, `validate_forecast_window_coverage` | Historical-variability safety stock, pre-arrival FEFO depletion projection, and conditional transfer impact analysis |

Helper `extract_proposals_for_facility_medicine` filters `RedistributionSummary.proposals` cleanly for direct network pipelining.

## 3. Architectural Boundaries & Purity Guarantees

- **Zero I/O & Clock Independence:** Every function takes explicit `as_of_date` and immutable `BaseModel(frozen=True, extra="forbid")` or frozen dataclass inputs. No database sessions, FastAPI handlers, `datetime.date.today()`, RNGs, or LLM calls exist inside `app/engine/procurement/`.
- **Zero Heuristic Fabrication:** Missing supplier lead times, truncated forecast horizons, or insufficient historical demand records (`< min_safety_stock_observations` without `SafetyStockOverride`) return `None` calculation fields and route cleanly to `ProcurementAction.DATA_REVIEW_REQUIRED` rather than silently defaulting missing uncertainty to zero.
- **No Unreachable Coverage Exemptions:** Tested under `mypy --strict` and `pytest --cov-branch` at **100.00% branch coverage** without `# type: ignore`, `Any`, or `# pragma: no cover`.

## 4. Package Structure

```text
backend/app/engine/procurement/
├── __init__.py             # Public exports
├── constants.py            # Default thresholds and numerical tolerances
├── validation.py           # ProcurementValidationError, supplier/config validators
├── domain.py               # Immutable Pydantic contracts, enums, trace & summary models
├── suppliers.py            # Deterministic supplier ranking & rejected alternatives trace
├── inbound.py              # Inbound supply separation & arrival cutoff classification
├── demand.py               # Date-aligned lead-time & target-cover forecast sums
├── safety_stock.py         # Delegation to Module 03 historical ddof=1 safety stock
├── reorder.py              # Reorder point, inventory position, trigger logic
├── inventory_position.py   # FEFO stock-at-arrival projection & reservation deduction
├── order_quantity.py       # Order multiples, MOQ, max cap, & post-arrival expiry risk
├── scenarios.py            # Parallel Scenario A (Baseline), B (Committed), C (Conditional)
├── recommendations.py      # Strict action precedence classification
├── explanations.py         # Deterministic SHA-256 suggestion ID & numeric reasoning trace
└── service.py              # Facility-medicine & network orchestration
```

## 5. Mathematical Formulations

Let $D = \text{as\_of\_date}$, $L = \text{lead\_time\_days} \ge 1$, $C = \text{target\_cover\_days} \ge 1$, and $D_{\text{arr}} = D + L$:

1. **Usable Stock:**
   $$U = \sum_{b:\, \text{expiry}(b) \ge D,\, q(b) > 0} q(b)$$
2. **Lead-Time Demand:** Exact sum of Module 01 `DailyForecastPoint.predicted_units` over $[D,\, D + L - 1]$:
   $$\text{LTD} = \sum_{t = D}^{D + L - 1} \hat{d}_t$$
3. **Target-Cover Demand:** Exact sum over post-arrival cycle $[D_{\text{arr}},\, D_{\text{arr}} + C - 1]$:
   $$\text{TCD} = \sum_{t = D_{\text{arr}}}^{D_{\text{arr}} + C - 1} \hat{d}_t$$
4. **Safety Stock:** Via Module 03 `calculate_safety_stock` using historical daily sample standard deviation ($\text{ddof}=1$, strictly distinct from Module 01 forecast residuals) unless an explicit `SafetyStockOverride` is supplied:
   $$\text{SS} = \lceil z \cdot s_{\text{hist}} \cdot \sqrt{L} \rceil$$
5. **Reorder Point:**
   $$\text{ROP} = \text{LTD} + \text{SS}$$
6. **Inventory Position (Scenario-Dependent Committed Inbound $I_{\text{in}}$):**
   $$\text{IP} = U + I_{\text{in}} - R_{\text{explicit}}$$
   where $R_{\text{explicit}} = \text{explicitly\_reserved\_stock}$ is reserved FEFO from earliest-expiring usable batches.
7. **FEFO Stock at Receipt:** Using Module 03 `simulate_batches_with_confirmed_inbound` over $[D,\, D_{\text{arr}} - 1]$, batches expiring before $D_{\text{arr}}$ leave the usable pool early; surviving stock plus eligible receipts arriving on $D_{\text{arr}}$ give $S(D_{\text{arr}})$ (`projected_stock_at_receipt`) and `uncovered_demand_before_arrival`.
8. **Replenishment Trigger & Raw Order Need:** Triggered when $\text{IP} \le \text{ROP}$, or `stockout_before_arrival` is true, or $S(D_{\text{arr}}) < \text{SS}$ (catching FEFO expiry erosion masked by aggregate stock):
   $$Q_{\text{raw}} = \max\bigl(0.0,\, \text{TCD} + \text{SS} - S(D_{\text{arr}})\bigr)$$
9. **Supplier Constraint Rounding & Capping:** When $Q_{\text{raw}} > 10^{-9}$ with multiple $m \ge 1$ and $\text{MOQ} \ge 0$:
   $$Q_{\text{mult}} = \left\lceil \frac{Q_{\text{raw}} - 10^{-9}}{m} \right\rceil \cdot m, \qquad Q_{\text{floor}} = \left\lceil \frac{\text{MOQ}}{m} \right\rceil \cdot m, \qquad Q_{\text{cand}} = \max(Q_{\text{mult}}, Q_{\text{floor}})$$
   If `maximum_order_quantity` $M$ exists and $Q_{\text{cand}} > M$:
   $$Q_{\text{cap}} = \left\lfloor \frac{M}{m} \right\rfloor \cdot m, \qquad Q_{\text{final}} = \begin{cases} Q_{\text{cap}} & \text{if } Q_{\text{cap}} \ge \text{MOQ} \\ 0 & \text{otherwise} \end{cases}$$
   with `partial_fulfilment = True` and `uncovered_quantity = max(0.0, Q_raw - Q_final)`.

## 6. Three-Scenario Architecture

Module 04 never silently deducts unapproved proposals from the primary supplier recommendation:

- **Scenario A (`baseline_order_quantity`):** Considers existing batches and `CONFIRMED` / `IN_TRANSIT` `SUPPLIER_PO` shipments arriving $\le D_{\text{arr}}$. Excludes all inter-facility transfers.
- **Scenario B (`committed_order_quantity` — Authoritative):** Adds `APPROVED` / `IN_TRANSIT` / `CONFIRMED` `INTER_FACILITY_TRANSFER` inbound arriving $\le D_{\text{arr}}$. This drives `final_order_quantity` and `suggested_order_date`.
- **Scenario C (`conditional_order_quantity`):** Adds pending `PROPOSED` Module 03 transfers arriving $\le D_{\text{arr}}$ (without modifying Scenario B). When `committed_order_quantity - conditional_order_quantity >= transfer_review_reduction_threshold_units`, action shifts to `REVIEW_TRANSFERS_BEFORE_ORDER`.

Late committed shipments arriving strictly after $D_{\text{arr}}$ are excluded from lead-time protection (`late_committed_units`) and surfaced as warnings.

## 7. Action Precedence Hierarchy

`classify_procurement_action` enforces deterministic safety precedence:

1. `DATA_REVIEW_REQUIRED` — Forecast confidence below `minimum_forecast_confidence`, no supplier, insufficient forecast horizon, or missing historical safety stock basis (`status == UNKNOWN`).
2. `EMERGENCY_REVIEW_REQUIRED` — Pre-arrival stockout (`uncovered_demand_before_arrival > 1e-6`) with `emergency_escalation_enabled=True` (a normal order at $D + L$ arrives too late).
3. `PARTIAL_SUPPLY_AVAILABLE` — Active supplier `maximum_order_quantity` prevents full target replenishment.
4. `REVIEW_TRANSFERS_BEFORE_ORDER` — Committed order $> 0$ and pending Module 03 `PROPOSED` transfers materially lower conditional order size.
5. `ORDER_NOW` — Positive committed order with no higher-priority escalation.
6. `MONITOR` — `final_order_quantity == 0` while stock lies near ROP ($\le 1.2 \cdot \text{ROP} + 1$), late committed/proposed transfers exist, or elevated post-arrival expiry risk applies.
7. `NO_ORDER` — Healthy inventory coverage without pending anomalies.

## 8. Post-Arrival FEFO Expiry Verification

`evaluate_post_arrival_expiry_risk` adds a simulated lot at $D_{\text{arr}}$ expiring at $D_{\text{arr}} + \text{minimum\_shelf\_life\_on\_delivery}$ alongside `surviving_batches_at_receipt` and invokes Module 02 `simulate_fefo`. Wasted fraction $w = \text{projected\_wasted} / Q_{\text{final}}$ classifies into:

- `HIGH`: $w \ge 0.25$
- `MEDIUM`: $10^{-6} < \text{projected\_wasted}$ and $w < 0.25$
- `LOW`: negligible projected wastage (or $Q_{\text{final}} = 0$)
- `UNKNOWN`: `minimum_shelf_life_on_delivery` omitted on a positive order or forecast horizon ends before $D_{\text{arr}}$

## 9. Worked Synthetic Example

Consider facility `FAC-RECV`, medicine `MED-AMOX`, `as_of_date = 2026-04-01`:
- Usable batch stock: `45` units expiring in 180 days; daily forecast demand $\approx 10.3$ units/day; historical safety stock ($L=4$, $z=1.645$) from 90 days of history; supplier MOQ $= 20$, multiple $= 10$.
- Module 03 proposes a `PROPOSED` transfer arriving day `2026-04-03` from surplus hub `FAC-DONOR`.
- **Scenario B (Committed):** `45` usable units cover pre-arrival demand $\approx 41.2$ units through `2026-04-05`, leaving $\approx 3.8$ units at receipt (`stockout_before_arrival = False`), triggering a committed order of ~`160` units (`ORDER_NOW` absent transfers).
- **Scenario C (Conditional):** Counting the proposed donor transfer raises stock at receipt and drops `conditional_order_quantity` below `committed_order_quantity`, causing `classify_procurement_action` to emit `REVIEW_TRANSFERS_BEFORE_ORDER`.

## 10. Verification, Coverage, Property Testing & Benchmarks

All checks ran after final implementation in `backend/` with `.venv/bin/`:

- **Unit, Integration, Edge-Case & Property Tests:** `pytest tests/engine/procurement --cov=app.engine.procurement --cov-branch --cov-report=term-missing`
  - **48 passed**, **762 statements / 0 missed**, **150 branches / 0 partial**, **100.00% branch coverage**.
- **Extended Property-Based Suite:** `HYPOTHESIS_PROFILE=extended .venv/bin/pytest tests/engine/procurement/test_properties.py`
  - **20 Hypothesis properties passed in 16.80s** (19 properties × 500 examples + exhaustive 28-case boundary check = 9,528 verified cases across determinism, non-negativity, MOQ/multiple/cap conformance, expiry erosion monotonicity, three-scenario monotonicity, late-inbound safety, zero-demand & ample-stock inactivity, insufficient-history safety, permutation invariance, conservation, and trace parity).
- **Performance Benchmark (`scripts/benchmark_procurement.py`):**
  - Single facility-medicine procurement avg: **0.82 ms**
  - Full network (`6 facilities × 24 medicines = 144 combinations`) min: **111.79 ms**
  - Heavy single item (100 batches, 10 suppliers, 20 inbound shipments): **5.63 ms**

## 11. Downstream Integration Boundary (Module 05 / Application Layer)

Future API routes and digital-twin / coordinator workflows consume `ProcurementNetworkSummary` and `ProcurementSuggestion`:
- Persist or display `suggestion_id`, `procurement_action`, `final_order_quantity`, `scenarios`, and `reasoning_trace` directly.
- Convert an approved `REVIEW_TRANSFERS_BEFORE_ORDER` decision into an `APPROVED` `InboundShipment` and re-run `plan_network_procurement` so Scenario B recalculates cleanly with zero implicit state mutation.
