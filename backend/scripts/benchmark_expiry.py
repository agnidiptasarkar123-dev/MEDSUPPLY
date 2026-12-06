"""Benchmark for MedSupply Module 02 (Medicine Expiry & FEFO Simulation Engine).

Covers:
- One facility-medicine combination
- One full network snapshot (6 facilities x 24 medicines x 31 simulation dates)
- Large synthetic batch collection (500 batches)
- Repeated simulation runs

Usage:
    PYTHONPATH=. .venv/bin/python scripts/benchmark_expiry.py
"""

from __future__ import annotations

import datetime
import statistics
import time

from app.engine.expiry import (
    ExpiryBatch,
    ExpiryInput,
    ExpiryMedicineInfo,
    analyze_expiry_batch,
    analyze_expiry_from_forecast_input,
    analyze_facility_medicine_expiry,
    simulate_fefo,
)
from app.engine.forecasting import (
    Criticality,
    DailyConsumptionRecord,
    FacilityInfo,
    ForecastInput,
    InventoryBatch,
    MedicineInfo,
    forecast_facility_medicine,
)


def _build_network_inputs(
    as_of_date: datetime.date,
    num_facilities: int = 6,
    num_medicines: int = 24,
) -> tuple[list[ForecastInput], list[ExpiryInput]]:
    window_start = as_of_date - datetime.timedelta(days=90)
    forecast_inputs: list[ForecastInput] = []
    expiry_inputs: list[ExpiryInput] = []

    for f_idx in range(num_facilities):
        facility = FacilityInfo(
            facility_id=f"FAC-{f_idx + 1:03d}",
            facility_name=f"Synthetic Facility {f_idx + 1}",
        )
        for m_idx in range(num_medicines):
            med_id = f"MED-{m_idx + 1:03d}"
            medicine = MedicineInfo(
                medicine_id=med_id,
                medicine_name=f"Synthetic Medicine {m_idx + 1}",
                unit="units",
                criticality=Criticality.ESSENTIAL if m_idx % 2 == 0 else Criticality.STANDARD,
            )
            base_demand = 8.0 + ((f_idx + m_idx) % 12) * 2.0
            history = tuple(
                DailyConsumptionRecord(
                    date=window_start + datetime.timedelta(days=day_offset),
                    units_used=max(0.0, base_demand + ((day_offset + m_idx) % 4) - 1.5),
                )
                for day_offset in range(90)
            )
            inv_batches = (
                InventoryBatch(
                    batch_id=f"B-{f_idx}-{m_idx}-EXP",
                    quantity=10 if m_idx % 5 == 0 else 0,
                    expiry_date=as_of_date - datetime.timedelta(days=3),
                ),
                InventoryBatch(
                    batch_id=f"B-{f_idx}-{m_idx}-1",
                    quantity=int(base_demand * ((m_idx % 10) + 3)),
                    expiry_date=as_of_date + datetime.timedelta(days=5 + (m_idx % 20)),
                ),
                InventoryBatch(
                    batch_id=f"B-{f_idx}-{m_idx}-2",
                    quantity=int(base_demand * 15),
                    expiry_date=as_of_date + datetime.timedelta(days=45 + m_idx),
                ),
            )
            f_input = ForecastInput(
                facility=facility,
                medicine=medicine,
                as_of_date=as_of_date,
                consumption_history=history,
                inventory_batches=inv_batches,
                forecast_horizon_days=31,
            )
            forecast_inputs.append(f_input)
            f_resp = forecast_facility_medicine(f_input)
            expiry_inputs.append(
                ExpiryInput(
                    facility=facility,
                    medicine=ExpiryMedicineInfo(
                        medicine_id=med_id,
                        medicine_name=medicine.medicine_name,
                        unit=medicine.unit,
                        criticality=medicine.criticality,
                    ),
                    batches=tuple(
                        ExpiryBatch(
                            batch_id=b.batch_id,
                            facility_id=facility.facility_id,
                            medicine_id=med_id,
                            quantity=b.quantity,
                            expiry_date=b.expiry_date,
                        )
                        for b in inv_batches
                    ),
                    forecast=f_resp,
                )
            )

    return forecast_inputs, expiry_inputs


def main() -> None:
    """Execute and report Module 02 benchmark scenarios."""
    as_of = datetime.date(2026, 4, 1)
    forecast_inputs, expiry_inputs = _build_network_inputs(as_of)

    # Warm-up
    _ = analyze_expiry_batch(expiry_inputs)

    # 1. Single facility-medicine combination (100 runs)
    single_times: list[float] = []
    for _ in range(100):
        t0 = time.perf_counter()
        _ = analyze_facility_medicine_expiry(expiry_inputs[0])
        single_times.append((time.perf_counter() - t0) * 1000.0)

    # 2. Full network snapshot (144 pairs, Module 02 standalone, 10 runs)
    network_m2_times: list[float] = []
    for _ in range(10):
        t0 = time.perf_counter()
        res = analyze_expiry_batch(expiry_inputs)
        assert len(res) == 144
        network_m2_times.append((time.perf_counter() - t0) * 1000.0)

    # 3. Full end-to-end Module 01 + Module 02 network snapshot (144 pairs, 5 runs)
    e2e_times: list[float] = []
    for _ in range(5):
        t0 = time.perf_counter()
        e2e_res = [analyze_expiry_from_forecast_input(req) for req in forecast_inputs]
        assert len(e2e_res) == 144
        e2e_times.append((time.perf_counter() - t0) * 1000.0)

    # 4. Large synthetic batch collection (500 batches, 31 dates)
    large_batches = tuple(
        InventoryBatch(
            batch_id=f"LARGE-{i:04d}",
            quantity=25 + (i % 50),
            expiry_date=as_of + datetime.timedelta(days=i % 90),
        )
        for i in range(500)
    )
    large_forecasts = expiry_inputs[0].forecast.daily_forecasts
    end_date = as_of + datetime.timedelta(days=30)
    large_times: list[float] = []
    for _ in range(10):
        t0 = time.perf_counter()
        _ = simulate_fefo(large_batches, large_forecasts, as_of, end_date)
        large_times.append((time.perf_counter() - t0) * 1000.0)

    print(
        f"1) Single facility-medicine median: {statistics.median(single_times):.3f} ms "
        f"(min {min(single_times):.3f}, max {max(single_times):.3f})"
    )
    print(
        f"2) Full network Module 02 (144 pairs) median: "
        f"{statistics.median(network_m2_times):.2f} ms "
        f"(min {min(network_m2_times):.2f}, max {max(network_m2_times):.2f})"
    )
    print(
        f"3) End-to-end Module 01+02 (144 pairs) median: {statistics.median(e2e_times):.2f} ms "
        f"(min {min(e2e_times):.2f}, max {max(e2e_times):.2f})"
    )
    print(
        f"4) Large 500-batch FEFO simulation median: {statistics.median(large_times):.2f} ms "
        f"(min {min(large_times):.2f}, max {max(large_times):.2f})"
    )


if __name__ == "__main__":
    main()
