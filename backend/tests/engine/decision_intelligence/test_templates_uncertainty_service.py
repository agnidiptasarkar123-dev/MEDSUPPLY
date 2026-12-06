import datetime

from app.engine.decision_intelligence import (
    EpistemicCategory,
    ExpiryExplanationInput,
    NetworkExplanationInput,
    ProcurementExplanationInput,
    RedistributionExplanationInput,
    StockoutExplanationInput,
    UncertaintyKind,
    conservative_confidence_status,
    explain_batch_expiry,
    explain_network,
    explain_procurement_suggestion,
    explain_stockout,
    explain_transfer_proposal,
    generate_decision_explanation,
    get_explanation_for_recommendation,
    index_explanations_by_recommendation_id,
)
from app.engine.expiry.domain import (
    ExpiryBatch,
    ExpiryMedicineInfo,
    ExpiryRiskTier,
    RecommendationType,
)
from app.engine.forecasting.domain import (
    ConfidenceStatus,
    Criticality,
    DailyConsumptionRecord,
    RiskTier,
)
from app.engine.procurement import (
    ProcurementFacilityMedicineInput,
    SupplierOption,
    plan_facility_medicine_procurement,
)
from app.engine.redistribution.domain import FacilityInfo

from tests.engine.decision_intelligence.helpers import (
    AS_OF,
    make_batch_expiry_result,
    make_forecast,
    make_network_summaries,
    make_procurement_suggestion,
    make_transfer_proposal,
)


def test_templates_language_policies_and_epistemic_separation() -> None:
    fc_low_risk = make_forecast(usable_stock=500, daily_demand=10.0, risk_tier=RiskTier.LOW)
    e_low = explain_stockout(StockoutExplanationInput(forecast=fc_low_risk))
    assert "routine status summary" in e_low.why_it_was_flagged.lower()
    assert "projected" in e_low.plain_language_explanation.lower()

    b_keep = make_batch_expiry_result(
        projected_wastage=0.0,
        expiry_risk=ExpiryRiskTier.LOW,
        recommendation_type=RecommendationType.PRIORITISE_USE,
    )
    e_exp = explain_batch_expiry(ExpiryExplanationInput(batch_result=b_keep))
    assert "PRIORITISE_USE" in e_exp.recommended_review_steps[0]

    # Redistribution without rejected_candidates or trace summary -> NONE_RECORDED
    prop_no_alts = make_transfer_proposal()
    prop_clean = prop_no_alts.model_copy(
        update={
            "reason_trace": prop_no_alts.reason_trace.model_copy(
                update={"rejected_alternatives_summary": ()}
            )
        }
    )
    e_red_clean = explain_transfer_proposal(RedistributionExplanationInput(proposal=prop_clean))
    assert e_red_clean.rejected_alternatives[0].rejection_reason == "NONE_RECORDED"
    assert "not globally optimal" in e_red_clean.assumptions[0].lower()
    assert "PROPOSED" in e_red_clean.plain_language_explanation

    # Redistribution with only upstream trace rejected alternatives
    e_red_upstream = explain_transfer_proposal(
        RedistributionExplanationInput(proposal=prop_no_alts)
    )
    assert e_red_upstream.rejected_alternatives[0].rejection_reason == "REJECTED_UPSTREAM"

    # Epistemic check: proposed quantity stays PROPOSED, forecast remains PROJECTED
    metrics = {f.metric_name: f.epistemic_category for f in e_red_clean.evidence_facts}
    assert metrics["proposed_quantity"] == EpistemicCategory.PROPOSED
    assert metrics["receiver_projected_stock_at_arrival"] == EpistemicCategory.PROJECTED
    assert metrics["donor_protected_reserve"] == EpistemicCategory.CALCULATED


def test_procurement_templates_all_major_actions_and_uncertainty_separation() -> None:
    # 1. EMERGENCY_REVIEW_REQUIRED + missing supplier shelf life uncertainty
    fc_em = make_forecast(usable_stock=5, daily_demand=10.0)
    hist = tuple(
        DailyConsumptionRecord(date=AS_OF - datetime.timedelta(days=30 - i), units_used=10.0)
        for i in range(30)
    )
    sug_em = plan_facility_medicine_procurement(
        ProcurementFacilityMedicineInput(
            facility=FacilityInfo(facility_id="FAC-1", facility_name="F1"),
            medicine=ExpiryMedicineInfo(
                medicine_id="MED-1",
                medicine_name="M1",
                unit="tablets",
                criticality=Criticality.ESSENTIAL,
                minimum_remaining_shelf_life_for_transfer=14,
            ),
            forecast=fc_em,
            batches=(
                ExpiryBatch(
                    batch_id="B1",
                    facility_id="FAC-1",
                    medicine_id="MED-1",
                    quantity=5,
                    expiry_date=AS_OF + datetime.timedelta(days=120),
                ),
            ),
            suppliers=(
                SupplierOption(
                    supplier_id="SUP-NOLIFE",
                    supplier_name="No Shelf",
                    medicine_id="MED-1",
                    lead_time_days=5,
                    minimum_order_quantity=20,
                    order_multiple=10,
                    maximum_order_quantity=60,
                    minimum_shelf_life_on_delivery=None,
                ),
            ),
            historical_records=hist,
        )
    )
    e_em = explain_procurement_suggestion(ProcurementExplanationInput(suggestion=sug_em))
    assert "Immediate manual intervention" in e_em.recommended_review_steps[0]
    kinds = {u.kind for u in e_em.uncertainties}
    assert UncertaintyKind.MISSING_EXPIRY_INFORMATION in kinds

    # 2. PARTIAL_SUPPLY_AVAILABLE without emergency shortage (stock >= lead time)
    sug_part = plan_facility_medicine_procurement(
        ProcurementFacilityMedicineInput(
            facility=FacilityInfo(facility_id="FAC-1", facility_name="F1"),
            medicine=ExpiryMedicineInfo(
                medicine_id="MED-1",
                medicine_name="M1",
                unit="tablets",
                criticality=Criticality.ESSENTIAL,
                minimum_remaining_shelf_life_for_transfer=14,
            ),
            forecast=make_forecast(usable_stock=40, daily_demand=10.0),
            batches=(
                ExpiryBatch(
                    batch_id="B1",
                    facility_id="FAC-1",
                    medicine_id="MED-1",
                    quantity=40,
                    expiry_date=AS_OF + datetime.timedelta(days=120),
                ),
            ),
            suppliers=(
                SupplierOption(
                    supplier_id="SUP-CAP",
                    supplier_name="Cap Sup",
                    medicine_id="MED-1",
                    lead_time_days=4,
                    minimum_order_quantity=20,
                    order_multiple=10,
                    maximum_order_quantity=50,
                    minimum_shelf_life_on_delivery=180,
                ),
            ),
            historical_records=hist,
        )
    )
    e_part = explain_procurement_suggestion(ProcurementExplanationInput(suggestion=sug_part))
    assert any(
        u.kind == UncertaintyKind.SUPPLIER_DELIVERY_UNCERTAINTY for u in e_part.uncertainties
    )
    assert e_part.rejected_alternatives[0].rejection_reason == "NONE_RECORDED"

    # 3. REVIEW_TRANSFERS_BEFORE_ORDER
    sug_rev, fc_rev, props_rev = make_procurement_suggestion(usable_stock=45, with_proposal=True)
    e_rev = explain_procurement_suggestion(
        ProcurementExplanationInput(
            suggestion=sug_rev, forecast=fc_rev, transfer_proposals=props_rev
        )
    )
    assert "pending proposed transfer units first" in e_rev.recommended_review_steps[0]
    assert conservative_confidence_status({}) == ConfidenceStatus.INSUFFICIENT_DATA


def test_unified_router_and_recommendation_lookup_index() -> None:
    fc = make_forecast()
    b = make_batch_expiry_result()
    prop = make_transfer_proposal()
    sug, _, _ = make_procurement_suggestion()
    red_net, proc_net, _ = make_network_summaries()

    exps = [
        generate_decision_explanation(StockoutExplanationInput(forecast=fc)),
        generate_decision_explanation(ExpiryExplanationInput(batch_result=b)),
        generate_decision_explanation(RedistributionExplanationInput(proposal=prop)),
        generate_decision_explanation(ProcurementExplanationInput(suggestion=sug)),
        generate_decision_explanation(
            NetworkExplanationInput(
                snapshot_date=AS_OF, redistribution_summary=red_net, procurement_summary=proc_net
            )
        ),
    ]
    index = index_explanations_by_recommendation_id(exps)
    for exp in exps:
        assert get_explanation_for_recommendation(index, exp.recommendation_id) == exp
    assert get_explanation_for_recommendation(index, "MISSING-REC") is None

    # Network without rejected alternatives in redistribution summary still reports NONE_RECORDED
    red_clean = red_net.model_copy(update={"rejected_candidates": ()})
    e_net_clean = explain_network(
        NetworkExplanationInput(
            snapshot_date=AS_OF,
            redistribution_summary=red_clean,
            procurement_summary=proc_net.model_copy(update={"suggestions": ()}),
        )
    )
    assert e_net_clean.rejected_alternatives[0].rejection_reason == "NONE_RECORDED"
