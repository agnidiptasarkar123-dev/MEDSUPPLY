# MedSupply Module 01: Predictive Stockout Intelligence Engine

> [!NOTE]
> **Synthetic Data Disclaimer**: All calculations, examples, and tests in this module operate strictly on synthetic operational inventory data. This forecasting model has **not** been validated against real hospital, clinical, patient, or prescription datasets.

---

## 1. Module Purpose

MedSupply (Explainable Medicine Supply Intelligence Platform) predicts medicine shortages before they occur across a regional healthcare network. **Module 01 (Predictive Stockout Intelligence Engine)** provides the deterministic, explainable forecasting foundation for a single facility–medicine pair as of an explicit reference date `as_of_date` (`D`).

Given historical daily consumption, current batch-level inventory with expiry dates, and facility/medicine metadata, the engine computes:
- Usable (non-expired) vs. expired stock counts
- Day-of-week seasonality adjustments
- Deseasonalised Simple Exponential Smoothing (SES) demand forecasts
- Horizon-dependent approximate 95% prediction intervals
- Days of Cover and predicted stockout date
- Centralized Risk Tier (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`, or `UNKNOWN`)
- Data-quality confidence status and warnings
- A structured, calculation-derived `ReasoningTrace`

---

## 2. Architecture

The forecasting core is strictly isolated from HTTP frameworks (FastAPI), database sessions (SQLAlchemy), authentication, external AI/LLM providers, network calls, system clocks, randomness, and global mutable state.

```
backend/app/engine/forecasting/
├── constants.py              # Centralized thresholds, windows, and model hyperparameters
├── validation.py             # Strict field/collection validators and ForecastValidationError
├── domain.py                 # Immutable Pydantic v2 contracts & internal frozen dataclasses
├── inventory.py              # Pure usable/expired stock aggregation
├── demand.py                 # 90-day lookback window extraction & extreme spike detection
├── seasonality.py            # Shrunk, bounded, normalized weekday demand factors
├── exponential_smoothing.py  # SES level recursion, residuals, and daily forecast generation
├── confidence.py             # Residual std estimation and data-quality confidence tiering
├── risk.py                   # Days of Cover, stockout date, and risk tier classification
├── service.py                # Deterministic orchestrator (single & batch) + ReasoningTrace
└── __init__.py               # Public module export surface
```

### Dependency Flow (Acyclic)

`constants` → `validation` → `domain` → (`inventory`, `demand`, `seasonality`, `confidence`, `risk`) → `exponential_smoothing` → `service`.

---

## 3. Input Contract

External callers construct or validate `ForecastInput` (Pydantic v2 `frozen=True`, `from_attributes=True` for seamless SQLAlchemy ORM adaptation):

- **`facility` (`FacilityInfo`)**: `facility_id` (non-empty `str`), `facility_name` (non-empty `str`)
- **`medicine` (`MedicineInfo`)**: `medicine_id`, `medicine_name`, `unit`, `criticality` (`"essential"` or `"standard"`)
- **`as_of_date` (`datetime.date`)**: Explicit reference date `D` (rejects `datetime.datetime` and malformed dates)
- **`consumption_history` (`tuple[DailyConsumptionRecord, ...]`)**: Each record has `date` (`datetime.date`) and `units_used` (`float >= 0`, finite, non-bool)
- **`inventory_batches` (`tuple[InventoryBatch, ...]`)**: Each batch has `batch_id` (non-empty `str`), `quantity` (`int >= 0`, non-bool), and `expiry_date` (`datetime.date`)
- **`forecast_horizon_days` (`int`, default `30`)**: Valid range `1..365`
- **`alpha` (`float`, default `0.30`)**: SES smoothing factor in `(0.0, 1.0]`

---

## 4. 90-Day Historical Window

For an explicit `as_of_date` `D`, the engine evaluates the **previous 90 completed calendar days**:

$$\text{Window} = [D - 90\text{ days},\ D - 1\text{ day}] \text{ inclusive (90 calendar days)}$$

- Records strictly before `D - 90` are valid historical context outside the 90-day lookback window and are excluded from baseline estimation (tracked via `out_of_window_count`).
- Records on or after `D` (`date >= D`) are rejected with `ForecastValidationError` to prevent future/same-day data leakage.
- Duplicate observation dates are rejected with `ForecastValidationError`.
- **Missing observations vs. zero consumption**: Missing dates within `[D - 90, D - 1]` are tracked explicitly in `missing_dates` and are **never** converted into `0`. Genuine zero-consumption records (`units_used == 0.0`) are preserved as valid observations.
- **Minimum baseline policy**: At least `MIN_OBSERVATIONS_FOR_BASELINE = 28` valid observations inside `[D - 90, D - 1]` are required to produce a forecast.

---

## 5. Simple Exponential Smoothing (SES) Algorithm

Valid observations inside the 90-day window are sorted chronologically $(t_0, t_1, \dots, t_{m-1})$ and deseasonalised:

$$X(t_i) = \frac{y(t_i)}{f_{\text{weekday}(t_i)}}$$

Using default smoothing factor $\alpha = 0.30$:
- **Initialization**: $L(t_0) = X(t_0)$
- **Recursion** ($i = 1, \dots, m - 1$):
  1. One-step-ahead forecast in original units: $\hat{y}(t_i) = L(t_{i-1}) \cdot f_{\text{weekday}(t_i)}$
  2. One-step-ahead residual: $e(t_i) = y(t_i) - \hat{y}(t_i)$
  3. Level update: $L(t_i) = \alpha \cdot X(t_i) + (1 - \alpha) \cdot L(t_{i-1})$

Future predictions for horizon steps $h = 1, \dots, H$ (covering dates $d_h = D + (h - 1)$) are generated by reseasonalising the final smoothed level $L(t_{m-1})$:

$$\hat{y}(d_h) = \max\big(0,\ L(t_{m-1}) \cdot f_{\text{weekday}(d_h)}\big)$$

### Worked Synthetic Example (SES)

Suppose $\alpha = 0.30$, neutral weekday factors $f_w = 1.0$, and the first three observations are $y = [10, 20, 15]$:
- $L(t_0) = 10.0$
- At $t_1$: $\hat{y}(t_1) = 10.0$, $e(t_1) = 20 - 10 = 10.0$, $L(t_1) = 0.30(20) + 0.70(10) = 13.0$
- At $t_2$: $\hat{y}(t_2) = 13.0$, $e(t_2) = 15 - 13 = 2.0$, $L(t_2) = 0.30(15) + 0.70(13) = 13.6$

The final smoothed level is $13.6$ units/day.

---

## 6. Weekday-Factor Calculation

Weekday seasonality uses Python's `date.weekday()` (`0 = Monday` .. `6 = Sunday`):

1. Compute the global mean $\mu$ across all valid observations in the 90-day window.
2. Fallback to neutral factor `1.0` for all weekdays if total observations $< 28$, $\mu \le 10^{-9}$, or fewer than 2 weekdays meet the per-weekday minimum (`MIN_WEEKDAY_OBSERVATIONS = 4`).
3. For each weekday $w$ with $n_w \ge 4$ observations and weekday mean $\bar{x}_w$, apply Empirical Bayes shrinkage toward $\mu$ with prior strength $k = 4.0$:
   $$\bar{x}^{\text{shrunk}}_w = \frac{n_w \cdot \bar{x}_w + k \cdot \mu}{n_w + k}, \qquad f^{\text{raw}}_w = \text{clip}\left(\frac{\bar{x}^{\text{shrunk}}_w}{\mu},\ 0.25,\ 2.50\right)$$
4. Any weekday with $n_w < 4$ remains pinned at neutral `1.0`.
5. Normalize sufficient weekday factors via deterministic bounded bisection so that both the sufficient subset and all 7 weekdays have mean `1.0` while remaining within `[0.25, 2.50]`.

---

## 7. Uncertainty Estimation

One-step-ahead residuals $\{e(t_1), \dots, e(t_{m-1})\}$ are used to estimate residual standard deviation using sample standard deviation (`ddof=1` via NumPy) when at least `MIN_RESIDUAL_OBSERVATIONS = 2` residuals exist:

$$\hat{\sigma} = \sqrt{\frac{1}{(m - 1) - 1} \sum_{i=1}^{m-1} (e(t_i) - \bar{e})^2}$$

For each future horizon step $h \in \{1, \dots, H\}$, the approximate 95% prediction interval is:

$$\text{lower}_h = \max\left(0.0,\ \hat{y}(d_h) - 1.96 \cdot \hat{\sigma} \cdot \sqrt{h}\right)$$
$$\text{upper}_h = \max\left(\hat{y}(d_h),\ \hat{y}(d_h) + 1.96 \cdot \hat{\sigma} \cdot \sqrt{h}\right)$$

**Assumptions & Caveats**:
- Assumes approximately symmetric, independent one-step errors whose variance grows linearly with horizon step $h$ (random-walk-like variance accumulation $\propto \sqrt{h}$).
- Lower bounds are clamped at `0.0` because demand cannot be negative.
- This band is a heuristic predictive uncertainty indicator, **not** a formal statistical coverage guarantee.

---

## 8. Usable Stock Calculation

Implemented as a standalone pure function `calculate_usable_stock(batches, as_of_date)`:

$$\text{USABLE\_STOCK} = \sum_{b:\ b.\text{expiry\_date} \ge \text{as\_of\_date}} b.\text{quantity}$$

- Batches with `expiry_date == as_of_date` are considered usable through the end of their expiry date.
- Batches with `expiry_date < as_of_date` are accumulated in `expired_stock` and excluded from `usable_stock`.
- Negative, boolean, or non-integer quantities raise `ForecastValidationError`.
- Empty batch collections yield `usable_stock = 0`.
- Input batch collections are never mutated.

---

## 9. Days-of-Cover Calculation

First, compute `forecast_daily_demand` as the arithmetic mean of `predicted_units` over the next 7 calendar days (`as_of_date` through `as_of_date + 6`, computed internally even if `forecast_horizon_days < 7`):

$$\text{FORECAST\_DAILY\_DEMAND} = \frac{1}{7} \sum_{h=1}^{7} \hat{y}(d_h)$$

Then:
- If baseline demand cannot be estimated or `forecast_daily_demand <= 1e-9`: `days_of_cover = None`, `predicted_stockout_date = None`.
- Else if `usable_stock == 0`: `days_of_cover = 0.0`, `predicted_stockout_date = as_of_date`.
- Else:
  $$\text{DAYS\_OF\_COVER} = \frac{\text{USABLE\_STOCK}}{\text{FORECAST\_DAILY\_DEMAND}}$$
  $$\text{ESTIMATED\_STOCKOUT\_DATE} = \text{as\_of\_date} + \lceil \text{DAYS\_OF\_COVER} \rceil\text{ days}$$
  *(If `ceil(DAYS_OF_COVER)` would exceed `datetime.date.max`, `predicted_stockout_date` is set to `None` with an explicit overflow warning.)*

### Worked Synthetic Example (Cover & Stockout Date)

Suppose as of `2026-04-01`, `usable_stock = 100 tablets` (after excluding 50 expired tablets), and 7-day `forecast_daily_demand = 20.0 tablets/day`:
- `days_of_cover = 100 / 20.0 = 5.0` days
- `predicted_stockout_date = 2026-04-01 + ceil(5.0) = 2026-04-06`
- `risk_tier = HIGH` (since $3 < 5.0 \le 7$)

---

## 10. Risk Classification

Centralized in `risk.classify_risk(days_of_cover)`:

| Condition | Risk Tier |
|---|---|
| `days_of_cover is None` (insufficient data or zero/non-positive demand) | `UNKNOWN` |
| `days_of_cover <= 3.0` | `CRITICAL` |
| `3.0 < days_of_cover <= 7.0` | `HIGH` |
| `7.0 < days_of_cover <= 14.0` | `MEDIUM` |
| `days_of_cover > 14.0` | `LOW` |

---

## 11. Data-Quality Handling

The engine distinguishes and handles all data-quality conditions explicitly:
- **Insufficient history (`< 28` valid observations)**: Returns `RiskTier.UNKNOWN`, `ConfidenceStatus.INSUFFICIENT_DATA`, empty `daily_forecasts`, `None` cover/stockout/intervals, and an explicit warning.
- **All-zero demand**: Returns `0.0` predicted demand, `days_of_cover = None`, `predicted_stockout_date = None`, `RiskTier.UNKNOWN`, and `ConfidenceStatus.INSUFFICIENT_DATA` (never infinite cover or false `LOW` risk).
- **Missing historical days**: Reported explicitly; coverage ratio `observation_count / 90` degrades confidence (`< 85%` -> at most `MEDIUM`; `< 50%` -> `LOW`).
- **Sparse weekdays (`< 4` observations)**: Reverts affected weekdays to neutral `1.0` and caps confidence at `MEDIUM`.
- **Extreme spikes / high residual volatility**: Spike z-score $> 4.0$ or residual $CV > 1.0$ emits a warning and degrades confidence (`CV > 1.5` -> `LOW`).
- **Expired inventory**: Excluded from usable stock and flagged in `data_quality_warnings`.
- **Invalid records** (negative consumption/stock, future/same-day consumption `>= as_of_date`, duplicate consumption dates, invalid dates, NaN/Inf, booleans): Rejected immediately with `ForecastValidationError` / Pydantic `ValidationError`.

---

## 12. Known Limitations

1. **Level-only SES**: Does not model long-term linear trend (Holt) or multi-month/annual seasonality; sudden regime shifts adjust gradually according to `alpha`.
2. **Additive Gaussian-style intervals**: Normal-approximation intervals clamped at zero may under-cover strongly skewed or intermittent (Croston-like) count series.
3. **No batch FEFO depletion simulation**: `usable_stock` aggregates all non-expired stock as of `as_of_date`; batches expiring during the 30-day forecast horizon are left to the future **Expiry Engine (Module 03)**.
4. **No censored-demand reconstruction**: Historical stockout days where recorded consumption was `0` due to zero on-hand inventory cannot be distinguished from genuine zero demand without stockout ledger flags.

---

## 13. Test Strategy

Located under `backend/tests/engine/forecasting/`:
- **Unit tests**: Every pure module (`validation`, `inventory`, `demand`, `seasonality`, `exponential_smoothing`, `confidence`, `risk`, `service`).
- **Edge-case tests**: Empty batches, all-expired stock, same-day expiry, all-zero demand, extreme spikes, missing weekdays, 27 vs 28 observation boundary, exact risk boundaries (`3`, `7`, `14`, and just above), invalid alpha/horizon, huge integer overflow safety, leap-year dates, sub-threshold floating-point demand, and SQLAlchemy attribute validation (`from_attributes=True`).
- **Property-based tests (Hypothesis)**: Deterministic (`derandomize=True`) verification of all 16 domain invariants across `ci` (`max_examples=50`) and `extended` (`max_examples=500`) profiles.
- **Branch coverage target**: 100% branch coverage on `app.engine.forecasting`.

---

## 14. Performance Benchmark Methodology

Benchmark script: `backend/scripts/benchmark_forecasting.py`.
- **Workload**: 6 synthetic facilities × 24 medicines = **144** facility–medicine forecast jobs, each with 90 daily consumption records and 3 inventory batches (12,960 daily observations total).
- **Protocol**: 1 warm-up pass followed by 10 timed `forecast_batch(requests)` executions using `time.perf_counter()`.
- **Target**: `<= 200.00 ms` per full network pass.
- **Run command**:
  ```bash
  cd backend && PYTHONPATH=. .venv/bin/python scripts/benchmark_forecasting.py
  ```
- **Observed development benchmark** (Python 3.12.14, macOS arm64, 10 runs after warm-up):
  - Min: `56.73 ms`
  - Median: `58.08 ms`
  - Mean: `59.22 ms`
  - Max: `69.44 ms`
  - Status: **PASS** (`<= 200.00 ms` target)

---

## 15. Integration Contract for Future Modules

Downstream modules consume `ForecastResponse` directly without touching internal forecasting logic:
- **Module 02 (Redistribution Engine)**: Uses `facility_id`, `medicine_id`, `usable_stock`, `forecast_daily_demand`, `days_of_cover`, `predicted_stockout_date`, and `risk_tier`.
- **Module 03 (Expiry Engine)**: Uses `as_of_date` and raw `InventoryBatch` records alongside `forecast_daily_demand` for FEFO wastage simulation.
- **Module 04 (Procurement Engine)**: Uses `forecast_daily_demand`, `demand_std`, `demand_upper_bound`, `usable_stock`, and `predicted_stockout_date`.
- **Module 05 (Decision Intelligence)**: Uses `reasoning_trace` (11 structured calculation fields) and `data_quality_warnings` to generate grounded coordinator explanations.
- **Dashboard**: Uses `ForecastResponse` and `daily_forecasts` for risk badges, cover metrics, and time-series charts with prediction intervals.
