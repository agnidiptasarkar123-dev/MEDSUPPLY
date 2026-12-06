from app.engine.decision_intelligence import StockoutExplanationInput, explain_stockout
from app.engine.expiry.domain import ExpiryConfig, ExpiryInput, ExpiryMedicineInfo
from app.engine.expiry.service import analyze_facility_medicine_expiry
from app.engine.forecasting.domain import ConfidenceStatus, FacilityInfo
from app.engine.procurement.domain import (
    ProcurementConfig,
    ProcurementFacilityMedicineInput,
    ProcurementNetworkInput,
)
from app.engine.procurement.service import plan_network_procurement
from app.engine.reporting import (
    DataQualitySeverity,
    ReportFilter,
    ReportSourceModule,
    create_report_snapshot,
    generate_operational_report,
)

from tests.engine.digital_twin.helpers import make_forecast_response
from tests.engine.reporting.helpers import make_full_reporting_snapshot


def test_data_quality_report_retains_warnings_and_supports_filtering() -> None:
    base = make_full_reporting_snapshot(audit_verified=False)
    fc_insuf = make_forecast_response(
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        usable_stock=0,
        daily_units=0.0,
        horizon_days=31,
        confidence_status=ConfidenceStatus.INSUFFICIENT_DATA,
    ).model_copy(update={"data_quality_warnings": ("Only 3 valid history days present.",)})

    med1 = base.medicines[0]
    assert isinstance(med1, ExpiryMedicineInfo)
    exp_unk = analyze_facility_medicine_expiry(
        ExpiryInput(
            facility=FacilityInfo(facility_id="FAC-RECV", facility_name="Rural Clinic"),
            medicine=med1,
            batches=(base.batches[1],),
            forecast=fc_insuf,
            config=ExpiryConfig(expiry_window_days=30),
        )
    )
    proc_no_sup = plan_network_procurement(
        ProcurementNetworkInput(
            as_of_date=base.metadata.as_of_date,
            items=(
                ProcurementFacilityMedicineInput(
                    facility=FacilityInfo(facility_id="FAC-RECV", facility_name="Rural Clinic"),
                    medicine=med1,
                    forecast=fc_insuf,
                    suppliers=(),
                    config=ProcurementConfig(),
                ),
            ),
        )
    )
    expl_insuf = explain_stockout(StockoutExplanationInput(forecast=fc_insuf))

    snap = create_report_snapshot(
        snapshot_id="REP-DQ-1",
        as_of_date=base.metadata.as_of_date,
        reporting_period_start=base.metadata.reporting_period_start,
        reporting_period_end=base.metadata.reporting_period_end,
        facilities=base.facilities,
        medicines=base.medicines,
        forecasts=(base.forecasts[0], fc_insuf),
        batches=base.batches,
        expiry_summaries=(base.expiry_summaries[0], exp_unk),
        procurement_summaries=(proc_no_sup,),
        explanations=(expl_insuf,),
        audit_verification=base.audit_verification,
    )
    rep = generate_operational_report(snap)
    dq = rep.data_quality_report
    assert dq.total_issues >= 5
    assert dq.issues_by_severity[DataQualitySeverity.HIGH] >= 2
    assert any(i.issue_type == "AUDIT_CHAIN_VERIFICATION_FAILED" for i in dq.issues)
    assert any(i.issue_type == "INSUFFICIENT_FORECAST_CONFIDENCE" for i in dq.issues)
    assert any(i.issue_type == "MISSING_OR_UNKNOWN_EXPIRY_PROJECTION" for i in dq.issues)
    assert any(i.issue_type == "UNKNOWN_SUPPLIER_LEAD_TIME" for i in dq.issues)
    assert any(
        i.source_module == ReportSourceModule.MODULE_05_DECISION_INTELLIGENCE for i in dq.issues
    )

    m01_only = generate_operational_report(
        snap,
        report_filter=ReportFilter(source_modules=(ReportSourceModule.MODULE_01_FORECASTING,)),
    )
    assert all(
        i.source_module == ReportSourceModule.MODULE_01_FORECASTING
        for i in m01_only.data_quality_report.issues
    )
