# MedSupply Module 02: Medicine Expiry Intelligence & FEFO Simulation Engine

> [!NOTE]
> **Synthetic Data Disclaimer**: All calculations, worked examples, and benchmarks in this module use synthetic operational inventory data only. These expiry and wastage projections have **not** been validated against actual hospital, clinical, patient, or dispensing datasets.

---

## 1. Module Purpose

**Module 02 (Medicine Expiry Intelligence & FEFO Simulation Engine)** identifies medicine batches at risk of expiring before consumption across a regional healthcare network. By combining batch-level inventory snapshots with daily demand forecasts from Module 01, it simulates **First Expiry, First Out (FEFO)** consumption over a forward horizon, computes projected wastage, classifies expiry risk, and generates deterministic, advisory-only recommendations with structured reasoning traces.

---

## 2. Architecture

Located at `backend/app/engine/expiry/` as a pure, stateless sibling engine decoupled from FastAPI, SQLAlchemy sessions, external AI providers, and system clocks:

```
backend/app/engine/expiry/
├── constants.py        # Centralized windows, thresholds, and numerical tolerances
├── validation.py       # Batch ownership, uniqueness, forecast continuity, and config validators
├── domain.py           # Immutable Pydantic v2 contracts reusing Module 01 core types
├── wastage.py          # Inventory conservation verifier and wastage rate/percentage helpers
├── fefo.py             # Pure daily FEFO simulation kernel (`simulate_fefo`)
├── projection.py       # Module 01 forecast readiness check & sensitivity scenario runner
├── risk.py             # Centralized expiry risk tiering (distinct from Module 01 stockout tiers)
├── recommendations.py  # Advisory-only recommendation rules & deterministic expiry-window alerts
├── service.py          # Facility-medicine, batch, and Module 01 integration orchestrators
└── __init__.py         # Public export surface
```

---

## 3. Input Contracts

- **`FacilityInfo`** (reused from Module 01): `facility_id`, `facility_name`
- **`ExpiryMedicineInfo`** (extends Module 01 `MedicineInfo`): adds `minimum_remaining_shelf_life_for_transfer` (default `14` days)
- **`ExpiryBatch`** (extends Module 01 `InventoryBatch`): adds `facility_id`, `medicine_id`; enforces integer `quantity >= 0`, `expiry_date`, batch ownership matching, and unique `batch_id`s per snapshot
- **`ForecastResponse`** (reused directly from Module 01): `daily_forecasts`, `as_of_date`, `forecast_horizon_days`, `confidence_status`, `observation_count`, `demand_std`, `data_quality_warnings`
- **`ExpiryConfig`**: `expiry_window_days = 30`, `fefo_enabled = True`, `analysis_horizon_days = None`, `critical_days_threshold = 7`, `high_days_threshold = 14`, `medium_days_threshold = 30`, `include_sensitivity_scenarios = True`
- **`SupplierReturnPolicy`** *(optional, opt-in)*: `eligible = False`, `minimum_days_before_expiry = 0`, `policy_reference = None`

---

## 4. Module 01 Integration

Module 02 consumes Module 01's `ForecastResponse` directly without duplicating SES or seasonality logic:
- Reuses `FacilityInfo`, `MedicineInfo`, `InventoryBatch`, `ForecastResponse`, `DailyForecastPoint`, `ConfidenceStatus`, and `summarize_inventory`.
- Validates that `forecast.facility_id`, `forecast.medicine_id`, and `forecast.as_of_date` align with the inventory snapshot.
- Provides `analyze_expiry_from_forecast_input(...)`, which automatically requests at least `effective_horizon_days + 1` (= `31` by default) daily forecast points from Module 01's `forecast_facility_medicine` so the full 31-date expiry window is covered without extrapolation.

---

## 5. Date and Expiry Semantics

All date arithmetic uses Python `datetime.date` consistently:
- **Usable vs. already expired**:
  - Usable at snapshot: `expiry_date >= as_of_date`
  - Already expired: `expiry_date < as_of_date` (excluded from FEFO consumption and tracked separately in `already_expired_inventory`)
- **Inclusive expiry-day convention**: A batch may be consumed throughout `expiry_date`. Any remaining units at the end of `expiry_date` become **projected wastage** and cannot be consumed on `expiry_date + 1 day`.
- **Default expiry risk window**: `as_of_date <= expiry_date <= as_of_date + 30 days` (31 inclusive dates, `D` through `D + 30`).

---

## 6. FEFO Algorithm

Implemented in `simulate_fefo(batches, daily_forecasts, as_of_date, simulation_end_date)`:
1. Validate unique batch IDs, valid dates, non-negative integer quantities, and complete contiguous daily forecast coverage across `[as_of_date, simulation_end_date]`.
2. Separate already-expired batches (`expiry_date < as_of_date`).
3. Sort usable batches **once** by `(expiry_date ASC, batch_id ASC)`.
4. Advance chronologically day-by-day from `as_of_date` through `simulation_end_date`:
   - Satisfy `expected_demand` greedily from the earliest-expiring eligible batch (`active_idx`), advancing only when exhausted (`remaining == 0.0`).
   - Record unmet demand if total usable stock runs out before daily demand is met.
   - At end of day `d`, retire every batch with `expiry_date == d`, classifying any remaining quantity as `projected_wastage`.
5. Record remaining stock on batches with `expiry_date > simulation_end_date` as `closing_usable_inventory`.

---

## 7. Daily Consumption Projection

Module 01 produces floating-point expected daily demand (`predicted_units`). `simulate_fefo` treats this as expected-demand flow rather than physical integer dispensing, preserving full IEEE 754 precision internally without premature rounding. Projected consumption and wastage can therefore be fractional estimates; rounding is deferred to presentation or reporting layers.

---

## 8. Wastage Formula

- **Per usable batch**:
  $$\text{projected\_wastage}_b = \text{remaining quantity of batch } b \text{ at end of } b.\text{expiry\_date}$$
- **Aggregate projected wastage**:
  $$\text{TOTAL\_PROJECTED\_WASTAGE} = \sum_{b \in \text{usable}} \text{projected\_wastage}_b$$
- **Wastage percentage (batch)**: `None` if `original_quantity == 0` or unknown; otherwise `(projected_wastage / original_quantity) * 100.0`.
- **Wastage rate (facility-medicine)**: `None` if `opening_usable_inventory == 0` or unknown; otherwise `TOTAL_PROJECTED_WASTAGE / OPENING_USABLE_INVENTORY`.
- Already-expired inventory (`expiry_date < as_of_date`) is never mixed into `TOTAL_PROJECTED_WASTAGE`.

### Worked Synthetic Example

As of `2026-12-06`, daily demand is `10.0 units/day` over `2026-12-06 .. 2026-12-10` (5 days):
- `B-EXP`: `15` units, expires `2026-12-05` → already expired (`15`), excluded from FEFO.
- `B-EARLY`: `25` units, expires `2026-12-07` → consumes `10` on Dec 6 + `10` on Dec 7 = `20` consumed; `5` remain at end of Dec 7 → `projected_wastage = 5.0`.
- `B-LATE`: `40` units, expires `2026-12-20` → consumes `30` across Dec 8–10 → `closing_usable_quantity = 10.0`, `projected_wastage = 0.0`.

---

## 9. Inventory Conservation

Verified on every `FEFOProjection` by `verify_inventory_conservation(...)` within tolerance `1e-6`:

$$\text{OPENING\_USABLE\_INVENTORY} = \text{PROJECTED\_CONSUMPTION} + \text{PROJECTED\_WASTAGE} + \text{CLOSING\_USABLE\_INVENTORY}$$

Checking: $65 = 50 + 5 + 10$ in the worked example above. Unmet demand is tracked separately and never counted as consumed stock.

---

## 10. Expiry Risk Classification

Strictly separate from Module 01's stockout `RiskTier`:

| Tier | Condition |
|---|---|
| `EXPIRED` | `expiry_date < as_of_date` (takes precedence over all other tiers) |
| `UNKNOWN` | Insufficient forecast confidence or incomplete forecast coverage |
| `CRITICAL` | `0 <= days_until_expiry <= 7` and `projected_wastage > 0` |
| `HIGH` | `7 < days_until_expiry <= 14` and `projected_wastage > 0` |
| `MEDIUM` | `14 < days_until_expiry <= 30` and `projected_wastage > 0` |
| `LOW` | `projected_wastage == 0` (including batches expiring within 30 days that are fully consumed) or `days_until_expiry > 30` |

---

## 11. Recommendation Logic

All recommendations are **advisory only** (zero automated stock mutations, returns, or transfers):
- **`DATA_REVIEW_REQUIRED`**: Used when `EXPIRED` (quarantine/write-off verification by authorised staff), `UNKNOWN` (insufficient forecast confidence/coverage), or positive wastage with zero local consumption and shelf life below `minimum_remaining_shelf_life_for_transfer`.
- **`REVIEW_SUPPLIER_RETURN`**: Used **only** when an explicit eligible `SupplierReturnPolicy` is provided and `days_until_expiry >= policy.minimum_days_before_expiry`.
- **`REVIEW_TRANSFER_OUT`**: Donor-side candidate when `projected_wastage > 0` and `days_until_expiry >= minimum_remaining_shelf_life_for_transfer`; explicitly requires Module 03 recipient/transit validation.
- **`PRIORITISE_USE`**: Used when approaching expiry (`<= 14` days with zero wastage) or short-dated (`< min_transfer_shelf_life`) with positive projected consumption; explicitly states that FEFO is already assumed in the mathematical projection.
- **`NO_ACTION`**: Zero-quantity batches or batches expected to consume completely beyond urgent intervention windows.

---

## 12. Confidence Handling

When Module 01 reports `ConfidenceStatus.INSUFFICIENT_DATA`, `forecast_daily_demand is None`, or `daily_forecasts` does not cover every calendar date through `simulation_end_date`:
- `simulate_fefo` is **not** run with fabricated or zero-filled demand.
- Known batch quantities, `expiry_date`, and `days_until_expiry` are preserved.
- `projected_consumed`, `projected_wastage`, and `projected_wastage_percentage` are set to `None`.
- Usable batches are classified `UNKNOWN` with `DATA_REVIEW_REQUIRED` (already-expired batches remain `EXPIRED`).

---

## 13. Sensitivity Scenarios

When `config.include_sensitivity_scenarios` is enabled and `forecast.demand_std is not None`, `run_wastage_sensitivity_scenarios` runs FEFO separately on Module 01's `lower_prediction_bound` (`low_demand_wastage`), `predicted_units` (`expected_demand_wastage`), and `upper_prediction_bound` (`high_demand_wastage`).
- **Caveat**: This range reflects Module 01's marginal daily demand bounds and is **not** a calibrated statistical confidence interval for cumulative batch wastage.

---

## 14. Known Limitations

1. **Deterministic point-flow consumption**: Uses expected daily demand without stochastic dispensing batch sizes or pack-size rounding.
2. **No physical quarantine / quality hold flags**: All batches with `expiry_date >= as_of_date` are treated as usable unless removed upstream.
3. **Donor-side only**: Transfer feasibility (recipient demand, transit lead time, transport cost) requires Module 03.
4. **No validation against real hospital records**: All validation rests on synthetic data and mathematical invariants.

---

## 15. Test Strategy

Located in `backend/tests/engine/expiry/`:
- Unit tests across `validation`, `fefo`, `projection`, `wastage`, `risk`, `recommendations`, and `service`.
- 20 mandatory scenario/edge-case tests (`test_edge_cases.py`), SQLAlchemy attribute compatibility (`from_attributes=True`), and Module 01 end-to-end integration tests (`test_integration.py`).
- 20 Hypothesis invariants (`test_properties.py`) under deterministic `ci` (`50` examples/test) and `extended` (`500` examples/test) profiles.
- Target: 100% branch coverage on `app.engine.expiry` while keeping Module 01 at 100% branch coverage.

---

## 16. Performance Methodology

Benchmark script: `backend/scripts/benchmark_expiry.py`.
Measures:
1. Single facility-medicine snapshot (`analyze_facility_medicine_expiry`, 100 runs)
2. Full seeded network standalone (`analyze_expiry_batch`, 6 facilities × 24 medicines = 144 snapshots × 31 days, 10 runs)
3. Full end-to-end Module 01 + Module 02 (`analyze_expiry_from_forecast_input`, 144 pairs, 5 runs)
4. Large synthetic batch collection (500 batches over 31 simulation dates, 10 runs)

**Run command**:
```bash
cd backend && PYTHONPATH=. .venv/bin/python scripts/benchmark_expiry.py
```

**Observed development results** (Python 3.12.14, macOS arm64):
- Single facility-medicine snapshot: `0.546 ms` median (`0.533`–`0.616 ms`)
- Full network Module 02 (144 pairs × 31 days): `91.85 ms` median (`89.32`–`109.11 ms`)
- End-to-end Module 01 + Module 02 (144 pairs): `162.00 ms` median (`160.44`–`181.49 ms`)
- Large 500-batch FEFO simulation: `2.40 ms` median (`2.33`–`2.54 ms`)

---

## 17. Future Module 03 Integration (Redistribution Engine)

Module 03 consumes `FacilityMedicineExpirySummary`, `BatchExpiryResult`, and `ExpiringBatchAlert`:
- **Donor supply candidates**: Batches with `recommendation.recommendation_type == REVIEW_TRANSFER_OUT` provide `affected_quantity` (unused units before expiry), `expiry_date`, `days_until_expiry`, and `minimum_remaining_shelf_life_for_transfer`.
- **Priority ordering**: `detect_expiring_batches_across_summaries(...)` produces a deterministically sorted queue across all facilities and medicines.
- **Safety gating**: `EXPIRED` and `UNKNOWN` batches are explicitly excluded from redistribution candidates.
