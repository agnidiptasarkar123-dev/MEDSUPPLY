"""Benchmark for the MedSupply Predictive Stockout Intelligence Engine (Module 01).

Simulates the seeded network topology:
- 6 healthcare facilities
- 24 medicines per facility (144 facility-medicine forecasts)
- 90 days of daily consumption history per pair
- Multiple inventory batches per pair

Usage:
    .venv/bin/python scripts/benchmark_forecasting.py
"""

from __future__ import annotations

import datetime
import statistics
import time

from app.engine.forecasting import (
    Criticality,
    DailyConsumptionRecord,
    FacilityInfo,
    ForecastInput,
    InventoryBatch,
    MedicineInfo,
    forecast_batch,
)


def build_seeded_network_inputs(
    as_of_date: datetime.date,
    num_facilities: int = 6,
    num_medicines: int = 24,
) -> tuple[ForecastInput, ...]:
    """Construct deterministic synthetic inputs matching the seeded MedSupply network."""
    window_start = as_of_date - datetime.timedelta(days=90)
    requests: list[ForecastInput] = []

    for f_idx in range(num_facilities):
        facility = FacilityInfo(
            facility_id=f"FAC-{f_idx + 1:03d}",
            facility_name=f"Synthetic Health Center {f_idx + 1}",
        )
        for m_idx in range(num_medicines):
            medicine = MedicineInfo(
                medicine_id=f"MED-{m_idx + 1:03d}",
                medicine_name=f"Synthetic Medicine {m_idx + 1}",
                unit="units",
                criticality=Criticality.ESSENTIAL if m_idx % 2 == 0 else Criticality.STANDARD,
            )
            base_demand = 8.0 + ((f_idx + m_idx) % 15) * 2.5
            history = tuple(
                DailyConsumptionRecord(
                    date=window_start + datetime.timedelta(days=day_offset),
                    units_used=max(
                        0.0,
                        base_demand
                        * (
                            1.2
                            if (window_start + datetime.timedelta(days=day_offset)).weekday() < 5
                            else 0.7
                        )
                        + ((day_offset + f_idx + m_idx) % 5)
                        - 2.0,
                    ),
                )
                for day_offset in range(90)
            )
            batches = (
                InventoryBatch(
                    batch_id=f"B-{f_idx}-{m_idx}-EXP",
                    quantity=15 if m_idx % 4 == 0 else 0,
                    expiry_date=as_of_date - datetime.timedelta(days=5),
                ),
                InventoryBatch(
                    batch_id=f"B-{f_idx}-{m_idx}-1",
                    quantity=int(base_demand * ((m_idx % 12) + 2)),
                    expiry_date=as_of_date + datetime.timedelta(days=30 + m_idx),
                ),
                InventoryBatch(
                    batch_id=f"B-{f_idx}-{m_idx}-2",
                    quantity=int(base_demand * 4),
                    expiry_date=as_of_date + datetime.timedelta(days=120 + f_idx),
                ),
            )
            requests.append(
                ForecastInput(
                    facility=facility,
                    medicine=medicine,
                    as_of_date=as_of_date,
                    consumption_history=history,
                    inventory_batches=batches,
                )
            )
    return tuple(requests)


def main() -> None:
    """Execute warm and repeated benchmarks and print summary statistics."""
    as_of_date = datetime.date(2026, 4, 1)
    requests = build_seeded_network_inputs(as_of_date)

    # Warm-up pass
    _ = forecast_batch(requests)

    timings_ms: list[float] = []
    for _ in range(10):
        t0 = time.perf_counter()
        responses = forecast_batch(requests)
        t1 = time.perf_counter()
        assert len(responses) == 144
        timings_ms.append((t1 - t0) * 1000.0)

    print(f"Forecasts evaluated per run: {len(requests)} (6 facilities x 24 medicines x 90 days)")
    print(f"Min time:    {min(timings_ms):.2f} ms")
    print(f"Median time: {statistics.median(timings_ms):.2f} ms")
    print(f"Mean time:   {statistics.mean(timings_ms):.2f} ms")
    print(f"Max time:    {max(timings_ms):.2f} ms")
    print(f"Target <= 200.00 ms: {'PASS' if statistics.median(timings_ms) <= 200.0 else 'FAIL'}")


if __name__ == "__main__":
    main()
