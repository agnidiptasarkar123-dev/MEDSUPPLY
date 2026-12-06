import datetime

from app.engine.expiry.domain import (
    ExpiryBatch,
    ExpiryConfig,
    ExpiryInput,
    ExpiryMedicineInfo,
    RecommendationType,
)
from app.engine.expiry.service import analyze_facility_medicine_expiry
from app.engine.forecasting.domain import ConfidenceStatus, FacilityInfo
from app.engine.network_intelligence import ExpiryObservationRecord
from app.engine.reporting import (
    EpistemicClassification,
    ReportFilter,
    create_report_snapshot,
    generate_operational_report,
)

from tests.engine.digital_twin.helpers import AS_OF
from tests.engine.reporting.helpers import make_full_reporting_snapshot


def test_expiry_report_separates_projected_wastage_from_observed_expiry() -> None:
    base = make_full_reporting_snapshot()
    obs_exp = ExpiryObservationRecord(
        observation_id="EXP-OBS-1",
        facility_id="FAC-DONOR",
        medicine_id="MED-1",
        batch_id="B-HIST-EXP",
        observation_date=AS_OF - datetime.timedelta(days=3),
        observed_wastage_units=17.0,
        source_record_id="EXP-LOG-1",
    )
    snap = create_report_snapshot(
        snapshot_id="REP-EXP-OBS",
        as_of_date=base.metadata.as_of_date,
        reporting_period_start=base.metadata.reporting_period_start,
        reporting_period_end=base.metadata.reporting_period_end,
        facilities=base.facilities,
        medicines=base.medicines,
        forecasts=base.forecasts,
        batches=base.batches,
        expiry_summaries=base.expiry_summaries,
        expiry_observations=(obs_exp,),
    )
    rep = generate_operational_report(snap)
    ser = rep.stockout_expiry_report

    assert ser.observed_wastage_by_unit == {"tablets": 17.0}
    assert ser.projected_wastage_by_unit["tablets"] >= 0.0
    assert rep.executive_overview.observed_expiry_event_count == 1
    assert ser.observed_expiry_rows[0].evidence_classification == EpistemicClassification.OBSERVED
    assert all(
        r.evidence_classification == EpistemicClassification.PROJECTED
        for r in ser.expiry_batch_rows
    )

    # Filter branches on expiry recommendation_types, confidence_statuses, & observed rows
    rep_rec_flt = generate_operational_report(
        snap,
        report_filter=ReportFilter(
            facility_ids=("FAC-RECV",),
            recommendation_types=(RecommendationType.REVIEW_SUPPLIER_RETURN.value,),
        ),
    )
    assert rep_rec_flt.stockout_expiry_report.expiry_batch_rows == ()

    rep_conf_flt = generate_operational_report(
        snap,
        report_filter=ReportFilter(
            facility_ids=("FAC-RECV",),
            confidence_statuses=(ConfidenceStatus.LOW,),
        ),
    )
    assert rep_conf_flt.stockout_expiry_report.observed_expiry_rows == ()
    assert rep_conf_flt.stockout_expiry_report.expiry_batch_rows == ()

    # Already-expired batch included in ExpirySummary fills already_expired_stock_by_unit
    b_past = ExpiryBatch(
        batch_id="B-ALREADY-EXP",
        facility_id="FAC-DONOR",
        medicine_id="MED-1",
        quantity=14,
        expiry_date=AS_OF - datetime.timedelta(days=2),
    )
    med1 = snap.medicines[0]
    assert isinstance(med1, ExpiryMedicineInfo)
    exp_past = analyze_facility_medicine_expiry(
        ExpiryInput(
            facility=FacilityInfo(facility_id="FAC-DONOR", facility_name="Central Hub"),
            medicine=med1,
            batches=(b_past,),
            forecast=snap.forecasts[0],
            config=ExpiryConfig(expiry_window_days=30),
        )
    )
    snap_past = create_report_snapshot(
        snapshot_id="REP-EXP-PAST",
        as_of_date=AS_OF,
        reporting_period_start=snap.metadata.reporting_period_start,
        reporting_period_end=AS_OF,
        facilities=snap.facilities,
        medicines=snap.medicines,
        forecasts=snap.forecasts,
        batches=(b_past,),
        expiry_summaries=(exp_past,),
    )
    rep_past = generate_operational_report(snap_past)
    assert rep_past.stockout_expiry_report.already_expired_stock_by_unit == {"tablets": 14}
