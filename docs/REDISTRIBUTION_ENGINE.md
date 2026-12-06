# MedSupply Module 03: Smart Resource Redistribution & Transfer Optimisation Engine

> [!NOTE]
> **Synthetic Data Disclaimer**: All calculations, worked examples, and benchmarks in this module operate strictly on synthetic operational data. This redistribution engine has **not** been tested against actual hospital supply-chain operations, real patient demand, or physical medicine movements.

---

## 1. Module Purpose

**Module 03 (Smart Resource Redistribution & Transfer Optimisation Engine)** coordinates regional inventory across multiple healthcare facilities. It matches facilities experiencing `CRITICAL` or `HIGH` medicine shortages with donor facilities holding safe surplus stock (prioritizing expiring batches), subject to directed transit links, transit timing, minimum shelf life on arrival, donor safety-stock protection, and FEFO receiver absorption.

All outputs are **advisory `TransferProposal`s (`status="PROPOSED"`)** for authorised human review; physical stock levels are never mutated.

---

## 2. System Architecture

Located at `backend/app/engine/redistribution/`, independent of FastAPI, SQLAlchemy sessions, external routing APIs, and LLMs:

```
backend/app/engine/redistribution/
├── constants.py      # Centralized default horizons, z-score, risk rankings, tolerances
├── validation.py     # Strict integer, z-score, uniqueness, and forecast window validators
├── domain.py         # Immutable Pydantic v2 regional snapshot, proposal, trace & summary models
├── safety_stock.py   # Historical daily consumption std (ddof=1) & safety-stock calculation
├── transport.py      # Directed TransitLink indexing, arrival dates, shelf-life arithmetic
├── recipients.py     # Receiver eligibility, pre-arrival FEFO projection, target need
├── donors.py         # Donor eligibility, protected reserve, surplus, post-transfer risk cap
├── feasibility.py    # 8-constraint route/batch check + 2-phase Module 02 FEFO absorption
├── scoring.py        # Deterministic lexicographic receiver and donor-candidate ranking
├── explanations.py   # Deterministic proposal IDs & structured ProposalReasonTrace builders
├── allocation.py     # Network-wide greedy allocation ledger & post-allocation invariant verifier
├── service.py        # `plan_redistribution` & end-to-end Module 01->02->03 pipeline
└── __init__.py       # Public export surface
```

---

## 3. Existing Module Integration

- **Module 01 (`app.engine.forecasting`)**: Reuses `FacilityInfo`, `MedicineInfo`, `InventoryBatch`, `DailyConsumptionRecord`, `ForecastResponse`, `RiskTier`, `ConfidenceStatus`, `extract_demand_window`, `summarize_inventory`, `calculate_days_of_cover`, and `classify_risk`.
- **Module 02 (`app.engine.expiry`)**: Reuses `ExpiryMedicineInfo`, `ExpiryBatch`, `FacilityMedicineExpirySummary`, `ExpiryRiskTier`, `RecommendationType`, and `simulate_fefo`.

---

## 4. Input Contracts

`RedistributionInput` validates an entire regional snapshot at `as_of_date`:
- `facilities`: `tuple[RedistributionFacility, ...]` (`facility_id`, `facility_name`, `facility_type`, optional `transport_capacity`)
- `medicines`: `tuple[ExpiryMedicineInfo, ...]` (includes `minimum_remaining_shelf_life_for_transfer`)
- `batches`: `tuple[ExpiryBatch, ...]` (unique `batch_id`, owned by valid facility & medicine)
- `forecasts`: `tuple[ForecastResponse, ...]` (aligned to `as_of_date`)
- `expiry_summaries`: `tuple[FacilityMedicineExpirySummary, ...]` (verified against snapshot usable/expired totals and batch IDs)
- `transit_links`: `tuple[TransitLink, ...]` (directed `from_facility_id -> to_facility_id`, positive `transit_days` & `max_units`, no self-transfers)
- `consumption_histories`: `tuple[HistoricalConsumptionSeries, ...]` (for historical std in safety stock)
- `safety_stock_overrides`: optional `tuple[SafetyStockOverride, ...]`
- `confirmed_inbound_shipments`: optional `tuple[ConfirmedInboundShipment, ...]` (unapproved proposals are never included)
- `config`: `RedistributionConfig` (`target_cover_days = 14`, `donor_protection_horizon_days = 14`, `safety_stock_z_score = 1.645`)

---

## 5. Receiver Identification

- Default eligible tiers: `CRITICAL` and `HIGH` (`MEDIUM`, `LOW`, and `UNKNOWN` are excluded).
- Requires forecast confidence $\ge$ `minimum_forecast_confidence` (rejecting `INSUFFICIENT_DATA`) and forecast coverage through `arrival_date + target_cover_days - 1`.
- **Pre-arrival depletion**: Dispatch occurs at the start of `as_of_date`; arrival occurs at the start of `arrival_date = as_of_date + transit_days`. `simulate_fefo` runs on `[as_of_date, arrival_date - 1]` (plus any confirmed inbound milestones) to determine `projected_stock_at_arrival` and verify zero unmet pre-arrival demand.
- **Timing rule**: `arrival_date` must be **strictly earlier** than `predicted_stockout_date`.
- **Need formula**:
  $$\text{TARGET\_DEMAND} = \sum_{d=\text{arrival\_date}}^{\text{arrival\_date} + C - 1} \hat{y}(d)$$
  $$\text{RECIPIENT\_NEED} = \left\lceil \max\big(0,\ \text{TARGET\_DEMAND} + \text{REQUIRED\_BUFFER} - \text{PROJECTED\_STOCK\_AT\_ARRIVAL}\big) \right\rceil$$

---

## 6. Donor Eligibility

A `(facility, medicine)` pair is eligible to donate only when:
1. `risk_tier` is neither `CRITICAL`, `HIGH`, nor `UNKNOWN`.
2. Forecast confidence satisfies `minimum_forecast_confidence` and forecast covers `donor_protection_horizon_days`.
3. Module 02 expiry summary is ready (`overall_expiry_status != UNKNOWN`).
4. Donor safety stock is known (calculated from historical records or explicit override).
5. `safe_surplus_units > 0` and at least one usable batch meets `minimum_remaining_shelf_life_for_transfer`.

---

## 7. Safety-Stock Methodology

Module 01's `demand_std` is one-step-ahead **forecast residual standard deviation**, not raw consumption variability. Module 03 therefore computes `DAILY_DEMAND_STD` using sample standard deviation (`ddof=1`) from validated historical daily consumption records inside `[D - 90, D - 1]`:

$$\text{SAFETY\_STOCK} = \left\lceil z \cdot \hat{\sigma}_{\text{hist}} \cdot \sqrt{H_{\text{prot}}} \right\rceil$$

Missing days are never replaced with zero. When fewer than `min_safety_stock_observations` (default `28`) records exist and no `SafetyStockOverride` is provided, donor safety stock is `UNKNOWN` and the donor is marked ineligible.

---

## 8. Donor Surplus Calculation

$$\text{DONOR\_PROTECTED\_RESERVE} = \max\left(\text{SAFETY\_STOCK},\ \sum_{d=D}^{D + H_{\text{prot}} - 1} \hat{y}(d)\right)$$
$$\text{DONOR\_SURPLUS} = \max\left(0,\ \left\lfloor \text{USABLE\_STOCK} - \text{DONOR\_PROTECTED\_RESERVE} \right\rfloor\right)$$

Surplus is further capped using Module 01's `calculate_days_of_cover` and `classify_risk` so post-transfer donor days of cover stays strictly above `7.0` (never entering `HIGH` or `CRITICAL` stockout risk).

---

## 9. Transportation Constraints

- Directed `TransitLink`s only; reverse routes are never assumed.
- Each link's `max_units` bounds total units allocated across all proposals using that link during the planning snapshot.

---

## 10. Remaining Shelf-Life Check

$$\text{ARRIVAL\_DATE} = \text{AS\_OF\_DATE} + \text{transit\_days}$$
$$\text{REMAINING\_SHELF\_LIFE} = (\text{expiry\_date} - \text{ARRIVAL\_DATE}).\text{days}$$

Requires `REMAINING_SHELF_LIFE >= medicine.minimum_remaining_shelf_life_for_transfer`. Already-expired batches (`< as_of_date`) are always excluded.

---

## 11. FEFO Absorption Check

Before accepting a candidate transfer of quantity $Q$, Module 03 executes a two-phase Module 02 `simulate_fefo` check at the receiver:
1. Pre-arrival phase `[as_of_date, arrival_date - 1]` computes surviving existing + confirmed/allocated stock at arrival.
2. Post-arrival phase `[arrival_date, min(batch.expiry_date, forecast_last_date)]` simulates the virtual inbound lot `(Q, batch.expiry_date)` alongside surviving/inbound receiver batches in strict FEFO order.

If the receiver cannot consume the inbound quantity before expiry without wastage, `receiver_absorption_capacity` caps or rejects (`RECEIVER_CANNOT_ABSORB_QUANTITY`) the transfer.

---

## 12. Transfer Quantity Calculation

$$\text{TRANSFER\_QUANTITY} = \min\big(\text{RECIPIENT\_NEED},\ \text{DONOR\_SURPLUS},\ \text{BATCH\_REMAINING},\ \text{LINK\_CAPACITY},\ \text{ABSORPTION\_CAP}\big)$$

Always an integer $> 0$. Zero-quantity candidates do not generate proposals.

---

## 13. Greedy Matching Algorithm

1. Evaluate all receiver and donor pairs across the network.
2. Sort eligible receivers deterministically by `(CRITICAL before HIGH, earliest stockout date, highest baseline need, facility_id, medicine_id)`.
3. For each receiver, evaluate candidate `(donor, batch, link)` routes against the live shared allocation ledger.
4. Prefer a single donor capable of fulfilling the receiver's full need; otherwise split deterministically across ranked donors while minimizing donor count.
5. Update shared donor surplus, batch quantity, batch avoidable wastage, link capacity, and cumulative receiver virtual inbound batches after each allocation.
6. Verify all conservation and capacity invariants after allocation completes.

---

## 14. Ranking Methodology

Lexicographic ordering ensures hard safety constraints are never overridden by opaque numeric weights:
- **Receivers**: Risk tier (`CRITICAL` < `HIGH`) → earliest `predicted_stockout_date` → highest `baseline_need_units` → `facility_id` → `medicine_id`.
- **Donor options**: Single-donor full fulfillment → larger shortage reduction → greater verified wastage avoided (`REVIEW_TRANSFER_OUT` batches) → greater remaining safe surplus → shorter `transit_days` → larger single-donor total capacity → `(from_facility_id, batch_id, link_id)`.

---

## 15. Allocation Ledger

Maintains pure, isolated in-memory copies of:
- Remaining donor safe surplus per `(facility_id, medicine_id)`
- Remaining unallocated units and remaining avoidable wastage per `batch_id`
- Remaining capacity per `link_id`
- Cumulative inbound units and virtual inbound shipments per `(to_facility_id, medicine_id)`
- Allocated `(from_facility_id, to_facility_id, medicine_id, batch_id, link_id)` set to prevent duplicate allocations

---

## 16. Inventory Conservation

Post-allocation verification (`verify_redistribution_invariants`) asserts:
- $\sum_{\text{out}(d)} q \le \text{safe\_surplus}_d$
- $\sum_{\text{out}(b)} q \le \text{quantity}_b$ and $\sum_{\text{out}(b)} \text{wastage\_avoided} \le \text{projected\_wastage}_b$
- $\sum_{\text{link}(l)} q \le \text{max\_units}_l$
- $\sum_{\text{in}(r)} q \le \text{need}_r$
- All quantities $> 0$, no self-transfers, no medicine mixing, shelf-life compliance, and post-transfer donor risk $\notin \{\text{CRITICAL}, \text{HIGH}\}$.

---

## 17. Rejection Reason Catalogue

All 15 canonical `RejectionReason` codes: `NO_DIRECT_TRANSIT_LINK`, `TRANSIT_TOO_SLOW`, `RECEIVER_NOT_AT_RISK`, `DONOR_AT_RISK`, `INSUFFICIENT_DONOR_SURPLUS`, `BELOW_SAFETY_STOCK`, `INSUFFICIENT_LINK_CAPACITY`, `BATCH_EXPIRED`, `INSUFFICIENT_SHELF_LIFE`, `RECEIVER_CANNOT_ABSORB_QUANTITY`, `INSUFFICIENT_FORECAST_COVERAGE`, `FORECAST_CONFIDENCE_INSUFFICIENT`, `EXPIRY_DATA_UNKNOWN`, `DUPLICATE_ALLOCATION`, `NO_REMAINING_RECIPIENT_NEED`.

---

## 18. Reasoning Trace Format

Each `TransferProposal` carries a deterministic `proposal_id` (`TRF-YYYYMMDD-MED-FROM-TO-NNN`) and a structured `ProposalReasonTrace` containing numerical `inputs`, `calculations`, `constraints` (`PASS`), `decision="PROPOSED"`, narrative explanations derived from runtime values, and `rejected_alternatives_summary`.

### Worked Synthetic Example

As of `2026-04-01`:
- **Receiver (`FAC-REC`)**: `Amoxicillin 500mg`, `24` tablets (`2.0` days of cover at `12/day`, `CRITICAL`, stockout `2026-04-03`). Over `transit_days=1` (`arrival_date=2026-04-02`), `12` tablets are consumed on `2026-04-01`, leaving `12` at arrival. Target 14-day demand (`Apr 2..Apr 15`) = `168` → `need = 168 - 12 = 156`.
- **Donor (`FAC-DON`)**: `220` tablets in batch `DON-B1` (expires `2026-04-21`), `5/day` demand (`70` over 14d), `safety_stock=5` → `protected_reserve = 70`, `safe_surplus = 150`. Remaining shelf life on arrival = `19` days ($\ge 14$).
- **Allocation**: `quantity = min(156, 150, 220, 200, 150) = 150` tablets via `L-DR`, leaving `FAC-DON` with `70` tablets (`14.0` days of cover, `MEDIUM` risk) and avoiding `115` tablets of projected donor wastage!

---

## 19. Test Strategy

Located in `backend/tests/engine/redistribution/`:
- Unit tests across `validation`, `safety_stock`, `transport`, `recipients`, `donors`, `feasibility`, `scoring`, `explanations`, `allocation`, and `service`.
- 35+ scenario and edge-case tests (`test_edge_cases.py`, `test_allocation.py`, `test_integration.py`).
- 20 Hypothesis invariants (`test_properties.py`), achieving `10,000` generated property examples under `extended` (`max_examples=500`).
- Target: 100% branch coverage on `app.engine.redistribution` while keeping Modules 01–02 at 100%.

---

## 20. Performance Methodology

Benchmark script: `backend/scripts/benchmark_redistribution.py` (6 facilities × 24 medicines = 144 combinations, 90 days history, directed links, 10 runs after warm-up). Target: `<= 200 ms` per full regional planning run.

**Run command**:
```bash
cd backend && PYTHONPATH=. .venv/bin/python scripts/benchmark_redistribution.py
```

**Observed development results** (Python 3.12.14, macOS arm64):
- Recipient identification (144 pairs): `1.82 ms`
- Donor identification (144 pairs): `14.57 ms`
- Full regional plan median: `64.52 ms` (`63.93`–`81.45 ms`, generating `48` proposals / `7,488` units) — **PASS** (`<= 200 ms`)

---

## 21. Limitations

1. **Greedy heuristic**: Deterministic lexicographic matching does not guarantee global min-cost flow optimality on dense multi-commodity networks.
2. **No vehicle routing / split-trip scheduling**: Link capacity is an aggregate per-snapshot cap.
3. **No clinical substitution**: Transfers strictly match identical `medicine_id`s.
4. **Synthetic validation only**: Not tested with actual hospital inventory operations.

---

## 22. Integration Contract for Module 04 (Procurement / Decision Workflow)

- **Unresolved shortages**: `RedistributionSummary.unresolved_shortage_units` and receiver pairs with remaining gap after proposals feed directly into **Module 04 (Procurement Engine)** so procurement only orders what intra-regional redistribution cannot safely resolve.
- **Workflow approval**: `TransferProposal`s (`status=PROPOSED`) enter future human-approval workflows, while `ProposalReasonTrace` feeds **Module 05 (Decision Intelligence)**.
