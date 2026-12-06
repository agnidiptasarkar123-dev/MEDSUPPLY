import datetime

from app.engine.decision_intelligence import (
    ExpiryExplanationInput,
    ExplanationStatus,
    ExplanationType,
    NetworkExplanationInput,
    ProcurementExplanationInput,
    RedistributionExplanationInput,
    StockoutExplanationInput,
    explain_batch_expiry,
    explain_network,
    explain_procurement_suggestion,
    explain_stockout,
    explain_transfer_proposal,
)
from app.engine.expiry.domain import ExpiryRiskTier
from app.engine.forecasting.domain import ConfidenceStatus, RiskTier

from tests.engine.decision_intelligence.helpers import (
    AS_OF,
    make_batch_expiry_result,
    make_expiry_summary,
    make_forecast,
    make_network_summaries,
    make_procurement_suggestion,
    make_rejected_candidate,
    make_transfer_proposal,
)


def test_valid_evidence_for_all_five_types_and_provenance() -> None:
    fc = make_forecast()
    e_stk = explain_stockout(StockoutExplanationInput(forecast=fc))
    assert e_stk.explanation_status == ExplanationStatus.COMPLETE
    assert e_stk.explanation_type == ExplanationType.STOCKOUT
    assert all(
        f.provenance.source_module.value == "MODULE_01_FORECASTING" for f in e_stk.evidence_facts
    )

    b = make_batch_expiry_result()
    es = make_expiry_summary(batch_result=b)
    e_exp = explain_batch_expiry(
        ExpiryExplanationInput(
            batch_result=b, expiry_summary=es, forecast=make_forecast(usable_stock=100)
        )
    )
    assert e_exp.explanation_status == ExplanationStatus.COMPLETE
    assert e_exp.batch_id == "BATCH-1"

    prop = make_transfer_proposal()
    e_red = explain_transfer_proposal(
        RedistributionExplanationInput(
            proposal=prop,
            rejected_candidates=(make_rejected_candidate(),),
            donor_forecast=make_forecast(
                facility_id="FAC-DONOR", usable_stock=200, risk_tier=RiskTier.LOW
            ),
            receiver_forecast=make_forecast(
                facility_id="FAC-RECV", usable_stock=20, risk_tier=RiskTier.CRITICAL
            ),
        )
    )
    assert e_red.explanation_status == ExplanationStatus.COMPLETE

    sug, fc_p, props_p = make_procurement_suggestion()
    e_proc = explain_procurement_suggestion(
        ProcurementExplanationInput(suggestion=sug, forecast=fc_p, transfer_proposals=props_p)
    )
    assert e_proc.explanation_status == ExplanationStatus.COMPLETE

    red_net, proc_net, fc_n = make_network_summaries()
    e_net = explain_network(
        NetworkExplanationInput(
            snapshot_date=AS_OF,
            redistribution_summary=red_net,
            procurement_summary=proc_net,
            forecasts=(fc_n,),
            expiry_summaries=(es,),
        )
    )
    assert e_net.explanation_status == ExplanationStatus.COMPLETE


def test_source_conflicts_trigger_data_conflict_status() -> None:
    b = make_batch_expiry_result()
    wrong_date_summary = make_expiry_summary(
        batch_result=b.model_copy(update={"as_of_date": AS_OF + datetime.timedelta(days=1)})
    )
    wrong_fac_summary = make_expiry_summary(
        batch_result=b.model_copy(update={"facility_id": "FAC-OTHER"})
    )
    missing_batch_summary = make_expiry_summary(batch_result=b).model_copy(
        update={"batch_results": ()}
    )
    qty_mismatch_summary = make_expiry_summary(
        batch_result=b.model_copy(update={"original_quantity": 999})
    )

    for bad_sum in (
        wrong_date_summary,
        wrong_fac_summary,
        missing_batch_summary,
        qty_mismatch_summary,
    ):
        res = explain_batch_expiry(ExpiryExplanationInput(batch_result=b, expiry_summary=bad_sum))
        assert res.explanation_status == ExplanationStatus.DATA_CONFLICT

    res_bad_fc = explain_batch_expiry(
        ExpiryExplanationInput(
            batch_result=b,
            expiry_summary=make_expiry_summary(batch_result=b, opening_usable=100),
            forecast=make_forecast(
                facility_id="FAC-OTHER",
                as_of_date=AS_OF + datetime.timedelta(days=1),
                usable_stock=50,
            ),
        )
    )
    assert res_bad_fc.explanation_status == ExplanationStatus.DATA_CONFLICT

    prop = make_transfer_proposal()
    res_bad_red = explain_transfer_proposal(
        RedistributionExplanationInput(
            proposal=prop,
            donor_forecast=make_forecast(
                facility_id="FAC-WRONG",
                as_of_date=AS_OF + datetime.timedelta(days=2),
            ),
        )
    )
    assert res_bad_red.explanation_status == ExplanationStatus.DATA_CONFLICT

    sug, fc_p, props_p = make_procurement_suggestion()
    res_bad_proc = explain_procurement_suggestion(
        ProcurementExplanationInput(
            suggestion=sug,
            forecast=fc_p.model_copy(
                update={
                    "facility_id": "FAC-WRONG",
                    "as_of_date": AS_OF + datetime.timedelta(days=1),
                    "usable_stock": 999,
                }
            ),
            transfer_proposals=(
                props_p[0].model_copy(
                    update={
                        "to_facility_id": "FAC-OTHER",
                        "as_of_date": AS_OF + datetime.timedelta(days=1),
                    }
                ),
            ),
        )
    )
    assert res_bad_proc.explanation_status == ExplanationStatus.DATA_CONFLICT

    red_net, proc_net, fc_n = make_network_summaries()
    bad_exp_sum = make_expiry_summary(
        batch_result=make_batch_expiry_result(as_of_date=AS_OF + datetime.timedelta(days=3))
    )
    res_bad_net = explain_network(
        NetworkExplanationInput(
            snapshot_date=AS_OF + datetime.timedelta(days=1),
            redistribution_summary=red_net,
            procurement_summary=proc_net,
            forecasts=(fc_n,),
            expiry_summaries=(bad_exp_sum,),
        )
    )
    assert res_bad_net.explanation_status == ExplanationStatus.DATA_CONFLICT


def test_insufficient_evidence_states_report_missing_data_honestly() -> None:
    low_fc = make_forecast(
        daily_demand=None,
        confidence=ConfidenceStatus.INSUFFICIENT_DATA,
        risk_tier=RiskTier.UNKNOWN,
        observation_count=5,
    )
    res_stk = explain_stockout(StockoutExplanationInput(forecast=low_fc))
    assert res_stk.explanation_status == ExplanationStatus.INSUFFICIENT_EVIDENCE
    assert res_stk.confidence_status == ConfidenceStatus.INSUFFICIENT_DATA

    unk_b = make_batch_expiry_result(
        projected_consumed=None,
        projected_wastage=None,
        closing_usable_quantity=None,
        expiry_risk=ExpiryRiskTier.UNKNOWN,
        confidence=ConfidenceStatus.INSUFFICIENT_DATA,
    )
    res_exp = explain_batch_expiry(ExpiryExplanationInput(batch_result=unk_b))
    assert res_exp.explanation_status == ExplanationStatus.INSUFFICIENT_EVIDENCE
    assert "unknown" in res_exp.plain_language_explanation.lower()

    red_unk = make_transfer_proposal(confidence=ConfidenceStatus.INSUFFICIENT_DATA)
    res_red = explain_transfer_proposal(RedistributionExplanationInput(proposal=red_unk))
    assert res_red.explanation_status == ExplanationStatus.INSUFFICIENT_EVIDENCE

    sug_no_sup, _, _ = make_procurement_suggestion(with_supplier=False)
    res_proc = explain_procurement_suggestion(ProcurementExplanationInput(suggestion=sug_no_sup))
    assert res_proc.explanation_status == ExplanationStatus.INSUFFICIENT_EVIDENCE

    res_net_empty = explain_network(NetworkExplanationInput(snapshot_date=AS_OF))
    assert res_net_empty.explanation_status == ExplanationStatus.INSUFFICIENT_EVIDENCE

    unk_es = make_expiry_summary(batch_result=unk_b, total_wastage=None)
    red_net, proc_net, _ = make_network_summaries()
    res_net_unk_exp = explain_network(
        NetworkExplanationInput(
            snapshot_date=AS_OF,
            redistribution_summary=red_net,
            procurement_summary=proc_net,
            expiry_summaries=(unk_es,),
        )
    )
    assert res_net_unk_exp.explanation_status == ExplanationStatus.COMPLETE
