import datetime

from app.engine.expiry.domain import ExpiryBatch, ExpiryConfig, ExpiryInput, ExpiryMedicineInfo
from app.engine.expiry.service import analyze_facility_medicine_expiry
from app.engine.forecasting.domain import ConfidenceStatus, FacilityInfo
from app.engine.network_intelligence import (
    EvidenceClassification,
    ExpiryObservationRecord,
    FindingSeverity,
    FindingType,
    NetworkAnalysisConfig,
    analyze_network_bottlenecks,
)

from tests.engine.digital_twin.helpers import AS_OF, make_forecast_response
from tests.engine.network_intelligence.helpers import make_two_facility_network_snapshot


def test_expiry_projected_vs_observed_wastage_hotspot_and_zero_denominator() -> None:
    snap = make_two_facility_network_snapshot()
    cfg = NetworkAnalysisConfig()

    # Zero-projected-wastage network -> facility wastage shares are None (safe zero denominator)
    rpt_zero = analyze_network_bottlenecks(snap, cfg)
    assert rpt_zero.projected_wastage_summary.facility_wastage_shares["FAC-DONOR"] is None

    # Projected wastage only from Module 02 (MUST NOT be labelled observed wastage or recurring)
    exp_batch = ExpiryBatch(
        batch_id="B-DONOR-EXP",
        facility_id="FAC-DONOR",
        medicine_id="MED-1",
        quantity=300,
        expiry_date=AS_OF + datetime.timedelta(days=15),
    )
    fc_donor = make_forecast_response(
        facility_id="FAC-DONOR",
        medicine_id="MED-1",
        usable_stock=300,
        daily_units=5.0,
        horizon_days=31,
    )
    med_exp = snap.medicines[0]
    assert isinstance(med_exp, ExpiryMedicineInfo)
    exp_sum = analyze_facility_medicine_expiry(
        ExpiryInput(
            facility=FacilityInfo(facility_id="FAC-DONOR", facility_name="Central Hub"),
            medicine=med_exp,
            batches=(exp_batch,),
            forecast=fc_donor,
            config=ExpiryConfig(expiry_window_days=30),
        )
    )
    # Also test UNKNOWN future expiry summary branch
    fc_recv_insuf = make_forecast_response(
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        usable_stock=20,
        daily_units=0.0,
        horizon_days=31,
        confidence_status=ConfidenceStatus.INSUFFICIENT_DATA,
    )
    exp_sum_unk = analyze_facility_medicine_expiry(
        ExpiryInput(
            facility=FacilityInfo(facility_id="FAC-RECV", facility_name="Rural Clinic"),
            medicine=med_exp,
            batches=(snap.batches[1],),
            forecast=fc_recv_insuf,
            config=ExpiryConfig(expiry_window_days=30),
        )
    )
    snap_proj = snap.model_copy(
        update={
            "batches": (exp_batch, snap.batches[1]),
            "forecasts": (fc_donor, snap.forecasts[1]),
            "expiry_summaries": (exp_sum, exp_sum_unk),
        }
    )
    rpt_proj = analyze_network_bottlenecks(snap_proj, cfg)
    proj_findings = [
        f for f in rpt_proj.findings if f.finding_type == FindingType.EXPIRY_WASTAGE_HOTSPOT
    ]
    assert len(proj_findings) == 1
    assert proj_findings[0].recurrence_information.is_recurring is False
    assert proj_findings[0].raw_metrics["projected_not_observed"] is True
    assert proj_findings[0].evidence_classification == EvidenceClassification.CURRENT_PROBLEM
    assert rpt_proj.projected_wastage_summary.facility_wastage_shares["FAC-DONOR"] == 1.0
    assert any(
        f.finding_type == FindingType.INSUFFICIENT_EVIDENCE_GAP
        and "FAC-RECV" in f.affected_facility_ids
        for f in rpt_proj.findings
    )

    # Two observed wastage records establish recurring observed expiry hotspot
    snap_obs = snap_proj.model_copy(
        update={
            "expiry_observations": (
                ExpiryObservationRecord(
                    observation_id="EXP-OBS-1",
                    facility_id="FAC-DONOR",
                    medicine_id="MED-1",
                    batch_id="B-DONOR-EXP",
                    observation_date=AS_OF - datetime.timedelta(days=20),
                    observed_wastage_units=25.0,
                    source_record_id="SRC-EO-1",
                ),
                ExpiryObservationRecord(
                    observation_id="EXP-OBS-2",
                    facility_id="FAC-DONOR",
                    medicine_id="MED-1",
                    batch_id="B-DONOR-EXP",
                    observation_date=AS_OF - datetime.timedelta(days=5),
                    observed_wastage_units=30.0,
                    source_record_id="SRC-EO-2",
                ),
            )
        }
    )
    rpt_obs = analyze_network_bottlenecks(snap_obs, cfg)
    rec_exp = [
        f
        for f in rpt_obs.findings
        if f.finding_type == FindingType.EXPIRY_WASTAGE_HOTSPOT
        and f.evidence_classification == EvidenceClassification.RECURRING_OBSERVED_PATTERN
    ]
    assert len(rec_exp) == 1
    assert rec_exp[0].recurrence_information.is_recurring is True
    assert rec_exp[0].severity == FindingSeverity.HIGH
