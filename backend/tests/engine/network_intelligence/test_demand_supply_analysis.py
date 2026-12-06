import datetime

from app.engine.forecasting.domain import DailyConsumptionRecord
from app.engine.network_intelligence import (
    EvidenceClassification,
    FindingType,
    NetworkAnalysisConfig,
    analyze_network_bottlenecks,
)
from app.engine.redistribution.domain import HistoricalConsumptionSeries

from tests.engine.digital_twin.helpers import AS_OF, make_forecast_response
from tests.engine.network_intelligence.helpers import make_two_facility_network_snapshot


def test_demand_supply_pressure_volatility_and_current_depletion() -> None:
    snap = make_two_facility_network_snapshot(stockout_offsets=(), obs_days=90)
    cfg = NetworkAnalysisConfig()

    # Upward trend (first 10 days = 5/day, next 10 days = 12/day -> ratio > 1.15) at FAC-RECV
    upward = tuple(
        DailyConsumptionRecord(
            date=AS_OF - datetime.timedelta(days=20 - i),
            units_used=5.0 if i < 10 else 12.0,
        )
        for i in range(20)
    )
    # High noise without half-window drift (alternating 1 and 25 across equal halves) at FAC-DONOR
    noisy = tuple(
        DailyConsumptionRecord(
            date=AS_OF - datetime.timedelta(days=20 - i),
            units_used=1.0 if i % 2 == 0 else 25.0,
        )
        for i in range(20)
    )
    snap2 = snap.model_copy(
        update={
            "consumption_histories": (
                HistoricalConsumptionSeries(
                    facility_id="FAC-DONOR", medicine_id="MED-1", records=noisy
                ),
                HistoricalConsumptionSeries(
                    facility_id="FAC-RECV", medicine_id="MED-1", records=upward
                ),
            ),
            "forecasts": (
                snap.forecasts[0],
                make_forecast_response(
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    usable_stock=0,
                    daily_units=12.0,
                    horizon_days=30,
                ),
            ),
        }
    )
    rpt = analyze_network_bottlenecks(snap2, cfg)
    assert any(
        f.finding_type == FindingType.SUSTAINED_DEMAND_PRESSURE
        and "FAC-RECV" in f.affected_facility_ids
        for f in rpt.findings
    )
    assert any(
        f.finding_type == FindingType.DEMAND_VOLATILITY_EXPOSURE
        and "FAC-DONOR" in f.affected_facility_ids
        for f in rpt.findings
    )
    curr_deficit = [f for f in rpt.findings if f.finding_type == FindingType.DEMAND_SUPPLY_MISMATCH]
    assert len(curr_deficit) == 1
    assert curr_deficit[0].evidence_classification == EvidenceClassification.CURRENT_PROBLEM
    assert curr_deficit[0].recurrence_information.is_recurring is False
