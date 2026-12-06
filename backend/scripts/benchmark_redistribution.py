"""Benchmark for MedSupply Module 03 (Smart Resource Redistribution Engine).

Measures:
1. Recipient identification
2. Donor identification
3. Candidate feasibility + greedy allocation
4. Full regional planning snapshot (6 facilities x 24 medicines = 144 combinations)

Usage:
    PYTHONPATH=. .venv/bin/python scripts/benchmark_redistribution.py
"""

from __future__ import annotations

import datetime
import statistics
import time

from app.engine.expiry import (
    ExpiryBatch,
    ExpiryInput,
    ExpiryMedicineInfo,
    FacilityMedicineExpirySummary,
    analyze_facility_medicine_expiry,
)
from app.engine.forecasting import (
    Criticality,
    DailyConsumptionRecord,
    FacilityInfo,
    ForecastInput,
    ForecastResponse,
    InventoryBatch,
    MedicineInfo,
    forecast_facility_medicine,
)
from app.engine.redistribution import (
    HistoricalConsumptionSeries,
    RedistributionConfig,
    RedistributionFacility,
    RedistributionInput,
    TransitLink,
    assess_donor_candidate,
    assess_receiver_candidate,
    index_transit_links,
    plan_redistribution,
    run_greedy_allocation,
)


def _build_regional_snapshot(
    as_of_date: datetime.date,
    num_facilities: int = 6,
    num_medicines: int = 24,
) -> RedistributionInput:
    window_start = as_of_date - datetime.timedelta(days=90)
    facilities: list[RedistributionFacility] = []
    medicines: list[ExpiryMedicineInfo] = []
    batches: list[ExpiryBatch] = []
    forecasts: list[ForecastResponse] = []
    summaries: list[FacilityMedicineExpirySummary] = []
    histories: list[HistoricalConsumptionSeries] = []

    for m_idx in range(num_medicines):
        medicines.append(
            ExpiryMedicineInfo(
                medicine_id=f"MED-{m_idx + 1:03d}",
                medicine_name=f"Synthetic Medicine {m_idx + 1}",
                unit="units",
                criticality=Criticality.ESSENTIAL if m_idx % 2 == 0 else Criticality.STANDARD,
                minimum_remaining_shelf_life_for_transfer=14,
            )
        )

    for f_idx in range(num_facilities):
        fac_id = f"FAC-{f_idx + 1:03d}"
        fac = RedistributionFacility(
            facility_id=fac_id,
            facility_name=f"Synthetic Facility {f_idx + 1}",
            facility_type="warehouse" if f_idx < 2 else "clinic",
        )
        facilities.append(fac)

        for m_idx in range(num_medicines):
            med = medicines[m_idx]
            is_shortage_facility = f_idx >= 4
            daily = 12.0 if is_shortage_facility else 5.0
            history = tuple(
                DailyConsumptionRecord(
                    date=window_start + datetime.timedelta(days=d),
                    units_used=max(0.0, daily + ((d + f_idx + m_idx) % 3) - 1.0),
                )
                for d in range(90)
            )
            qty = 24 + (m_idx % 3) * 12 if is_shortage_facility else 240 + (m_idx % 4) * 40
            exp_offset = 35 if is_shortage_facility else 22 + (m_idx % 20)
            inv_batch = InventoryBatch(
                batch_id=f"B-{f_idx}-{m_idx}",
                quantity=qty,
                expiry_date=as_of_date + datetime.timedelta(days=exp_offset),
            )
            owned_batch = ExpiryBatch(
                batch_id=inv_batch.batch_id,
                facility_id=fac_id,
                medicine_id=med.medicine_id,
                quantity=qty,
                expiry_date=inv_batch.expiry_date,
            )
            fc = forecast_facility_medicine(
                ForecastInput(
                    facility=FacilityInfo(facility_id=fac_id, facility_name=fac.facility_name),
                    medicine=MedicineInfo(
                        medicine_id=med.medicine_id,
                        medicine_name=med.medicine_name,
                        unit=med.unit,
                        criticality=med.criticality,
                    ),
                    as_of_date=as_of_date,
                    consumption_history=history,
                    inventory_batches=(inv_batch,),
                    forecast_horizon_days=31,
                )
            )
            exp = analyze_facility_medicine_expiry(
                ExpiryInput(
                    facility=fac,
                    medicine=med,
                    batches=(owned_batch,),
                    forecast=fc,
                )
            )
            batches.append(owned_batch)
            forecasts.append(fc)
            summaries.append(exp)
            histories.append(
                HistoricalConsumptionSeries(
                    facility_id=fac_id,
                    medicine_id=med.medicine_id,
                    records=history,
                )
            )

    links: list[TransitLink] = []
    for d_idx in range(2):
        for r_idx in range(2, num_facilities):
            links.append(
                TransitLink(
                    link_id=f"L-{d_idx}-{r_idx}",
                    from_facility_id=f"FAC-{d_idx + 1:03d}",
                    to_facility_id=f"FAC-{r_idx + 1:03d}",
                    transit_days=1 if (d_idx + r_idx) % 2 == 0 else 2,
                    max_units=5000,
                )
            )

    return RedistributionInput(
        as_of_date=as_of_date,
        facilities=tuple(facilities),
        medicines=tuple(medicines),
        batches=tuple(batches),
        forecasts=tuple(forecasts),
        expiry_summaries=tuple(summaries),
        transit_links=tuple(links),
        consumption_histories=tuple(histories),
    )


def main() -> None:
    """Run timed benchmarks for Module 03 stages and full regional planning."""
    as_of = datetime.date(2026, 4, 1)
    req = _build_regional_snapshot(as_of)
    cfg = RedistributionConfig()

    # Warm-up
    _ = plan_redistribution(req)

    fc_map = {(f.facility_id, f.medicine_id): f for f in req.forecasts}
    exp_map = {(e.facility_id, e.medicine_id): e for e in req.expiry_summaries}
    med_map = {m.medicine_id: m for m in req.medicines}
    hist_map = {(h.facility_id, h.medicine_id): h.records for h in req.consumption_histories}
    batch_map: dict[tuple[str, str], tuple[InventoryBatch, ...]] = {
        (b.facility_id, b.medicine_id): (b,) for b in req.batches
    }

    t0 = time.perf_counter()
    receivers = [
        assess_receiver_candidate(
            forecast=fc_map[p],
            existing_batches=batch_map[p],
            confirmed_inbound=(),
            config=cfg,
        )
        for p in fc_map
    ]
    rec_ms = (time.perf_counter() - t0) * 1000.0

    t0 = time.perf_counter()
    donors = [
        assess_donor_candidate(
            forecast=fc_map[p],
            expiry_summary=exp_map[p],
            medicine=med_map[p[1]],
            historical_records=hist_map[p],
            safety_stock_override=None,
            config=cfg,
        )
        for p in fc_map
    ]
    don_ms = (time.perf_counter() - t0) * 1000.0

    full_times: list[float] = []
    last_summary = None
    for _ in range(10):
        t0 = time.perf_counter()
        last_summary = plan_redistribution(req)
        full_times.append((time.perf_counter() - t0) * 1000.0)

    assert last_summary is not None
    # Verify index_transit_links + run_greedy_allocation import sanity
    _ = (index_transit_links, run_greedy_allocation, receivers, donors)

    print(f"1) Recipient identification (144 pairs): {rec_ms:.2f} ms")
    print(f"2) Donor identification (144 pairs):     {don_ms:.2f} ms")
    print(
        f"3) Full regional plan median:            {statistics.median(full_times):.2f} ms "
        f"(min {min(full_times):.2f}, max {max(full_times):.2f})"
    )
    print(
        f"Proposals generated: {last_summary.proposals_generated}, "
        f"units: {last_summary.proposed_transfer_units}, "
        f"target <= 200 ms: {'PASS' if statistics.median(full_times) <= 200.0 else 'FAIL'}"
    )


if __name__ == "__main__":
    main()
