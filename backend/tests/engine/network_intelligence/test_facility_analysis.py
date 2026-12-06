import datetime

from app.engine.forecasting.domain import ConfidenceStatus
from app.engine.network_intelligence import (
    EvidenceClassification,
    FindingSeverity,
    FindingType,
    HistoricalInventoryObservation,
    NetworkAnalysisConfig,
    NetworkAnalysisSnapshot,
    SanitisedWorkflowEvent,
    analyze_network_bottlenecks,
)

from tests.engine.digital_twin.helpers import AS_OF, make_forecast_response
from tests.engine.network_intelligence.helpers import (
    make_inventory_series,
    make_metadata,
    make_two_facility_network_snapshot,
)


def test_facility_recurring_shortage_vs_single_shortage_and_incomplete_history() -> None:
    cfg = NetworkAnalysisConfig()

    # 1. Recurring shortage (3 events over 90 valid days)
    snap_rec = make_two_facility_network_snapshot(stockout_offsets=(2, 8, 15), obs_days=90)
    rpt_rec = analyze_network_bottlenecks(snap_rec, cfg)
    rec_findings = [
        f
        for f in rpt_rec.findings
        if f.finding_type == FindingType.FACILITY_SHORTAGE_RECURRENCE
        and "FAC-RECV" in f.affected_facility_ids
    ]
    assert len(rec_findings) == 1
    rf = rec_findings[0]
    assert rf.evidence_classification == EvidenceClassification.RECURRING_OBSERVED_PATTERN
    assert rf.recurrence_information.is_recurring is True
    assert rf.raw_metrics["stockout_occurrences"] == 3
    assert rf.raw_metrics["stockout_frequency"] == round(3 / 90, 6)

    # 2. Single shortage in 90 days MUST NOT be labelled recurring
    snap_one = make_two_facility_network_snapshot(stockout_offsets=(0,), obs_days=90)
    rpt_one = analyze_network_bottlenecks(snap_one, cfg)
    assert not any(
        f.finding_type == FindingType.FACILITY_SHORTAGE_RECURRENCE for f in rpt_one.findings
    )

    # 3. Zero-usable-stock series (CV mean=0), missing forecast, and workflow rejection branch
    zero_stock_obs = tuple(
        HistoricalInventoryObservation(
            observation_id=f"ZOBS-{i}",
            facility_id="FAC-RECV",
            medicine_id="MED-1",
            observation_date=AS_OF - datetime.timedelta(days=i),
            usable_stock=0,
            stockout_status=True,
            unmet_demand_units=5.0,
            source_record_id=f"SRC-Z-{i}",
        )
        for i in range(90)
    )
    snap_no_fc = NetworkAnalysisSnapshot(
        metadata=make_metadata(),
        facilities=snap_rec.facilities,
        medicines=snap_rec.medicines,
        inventory_observations=zero_stock_obs,
        forecasts=(),
        workflow_events=(
            SanitisedWorkflowEvent(
                event_id="WF-REJ-FAC",
                workflow_id="WF-REJ-FAC",
                recommendation_type="TRANSFER",
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                action="TRANSFER_REJECTED",
                previous_status="PROPOSED",
                new_status="REJECTED",
                rejection_category="STOCK_CHANGED",
                event_date=AS_OF - datetime.timedelta(days=2),
            ),
        ),
    )
    rpt_no_fc = analyze_network_bottlenecks(snap_no_fc, cfg)
    assert any(
        f.finding_type == FindingType.FACILITY_SHORTAGE_RECURRENCE
        and f.raw_metrics["inventory_cv"] is None
        and f.raw_metrics["current_days_of_cover"] is None
        for f in rpt_no_fc.findings
    )

    # 4. Incomplete history with zero obs & LOW confidence forecast -> INSUFFICIENT_EVIDENCE_GAP
    sparse_obs = make_inventory_series(
        facility_id="FAC-RECV", medicine_id="MED-1", days=5, stockout_offsets=(0, 1, 2)
    )
    snap_sparse = snap_rec.model_copy(
        update={
            "inventory_observations": (
                *make_inventory_series(
                    facility_id="FAC-DONOR", medicine_id="MED-1", days=90, stockout_offsets=()
                ),
                *sparse_obs,
            ),
            "forecasts": (
                make_forecast_response(
                    facility_id="FAC-DONOR",
                    medicine_id="MED-1",
                    usable_stock=10,
                    daily_units=5.0,
                    horizon_days=30,
                    confidence_status=ConfidenceStatus.LOW,
                ),
                make_forecast_response(
                    facility_id="FAC-RECV",
                    medicine_id="MED-1",
                    usable_stock=10,
                    daily_units=10.0,
                    horizon_days=30,
                ),
            ),
        }
    )
    rpt_sparse = analyze_network_bottlenecks(snap_sparse, cfg)
    assert any(
        f.finding_type == FindingType.INSUFFICIENT_EVIDENCE_GAP
        and f.severity == FindingSeverity.UNKNOWN
        for f in rpt_sparse.findings
    )

    # 5. Volatile high-CV inventory series + 0 inventory observations with CRITICAL forecast
    swing_obs = tuple(
        HistoricalInventoryObservation(
            observation_id=f"SWING-{i}",
            facility_id="FAC-RECV",
            medicine_id="MED-1",
            observation_date=AS_OF - datetime.timedelta(days=i),
            usable_stock=200 if i % 2 == 0 else 0,
            stockout_status=i % 2 == 1,
            unmet_demand_units=10.0 if i % 2 == 1 else 0.0,
            source_record_id=f"SRC-SW-{i}",
        )
        for i in range(90)
    )
    snap_swing = NetworkAnalysisSnapshot(
        metadata=make_metadata(),
        facilities=snap_rec.facilities,
        medicines=snap_rec.medicines,
        inventory_observations=swing_obs,
        forecasts=(
            make_forecast_response(
                facility_id="FAC-DONOR",
                medicine_id="MED-1",
                usable_stock=10,
                daily_units=5.0,
                horizon_days=30,
                confidence_status=ConfidenceStatus.HIGH,
            ),
            make_forecast_response(
                facility_id="FAC-RECV",
                medicine_id="MED-1",
                usable_stock=0,
                daily_units=10.0,
                horizon_days=30,
            ),
        ),
    )
    rpt_swing = analyze_network_bottlenecks(snap_swing, cfg)
    assert any(
        f.finding_type == FindingType.FACILITY_SHORTAGE_RECURRENCE
        and isinstance(f.raw_metrics["inventory_cv"], float)
        and f.raw_metrics["inventory_cv"] > 0.5
        for f in rpt_swing.findings
    )
    assert any(
        f.finding_type == FindingType.INSUFFICIENT_EVIDENCE_GAP
        and "FAC-DONOR" in f.affected_facility_ids
        for f in rpt_swing.findings
    )
