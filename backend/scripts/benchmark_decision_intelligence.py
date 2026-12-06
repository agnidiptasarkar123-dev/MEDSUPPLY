"""Performance benchmark for Module 05 decision intelligence and evidence generation."""

from __future__ import annotations

import datetime
import json
import time

from app.engine.decision_intelligence import (
    ClaimType,
    ExpiryExplanationInput,
    LLMStructuredResponse,
    NetworkExplanationInput,
    ProcurementExplanationInput,
    RedistributionExplanationInput,
    StockoutExplanationInput,
    build_stockout_deterministic,
    explain_batch_expiry,
    explain_network,
    explain_procurement_suggestion,
    explain_stockout,
    explain_transfer_proposal,
    validate_llm_response,
)
from app.engine.expiry import (
    ExpiryBatch,
    ExpiryInput,
    ExpiryMedicineInfo,
    FacilityMedicineExpirySummary,
    analyze_facility_medicine_expiry,
)
from app.engine.forecasting import (
    ConfidenceStatus,
    Criticality,
    DailyForecastPoint,
    ForecastResponse,
    ReasoningTrace,
    RiskTier,
)
from app.engine.forecasting.domain import DailyConsumptionRecord
from app.engine.procurement import (
    ProcurementConfig,
    ProcurementFacilityMedicineInput,
    ProcurementNetworkInput,
    SupplierOption,
    plan_network_procurement,
)
from app.engine.redistribution import (
    ConstraintStatus,
    ProposalConstraintChecks,
    ProposalReasonTrace,
    ProposalStatus,
    ProposalTraceCalculations,
    ProposalTraceInputs,
    RedistributionFacility,
    RedistributionSummary,
    RejectionReason,
    TransferProposal,
)


def _make_fc(fac_id: str, med_id: str, as_of: datetime.date, stock: int) -> ForecastResponse:
    pts = tuple(
        DailyForecastPoint(
            forecast_date=as_of + datetime.timedelta(days=d),
            weekday=(as_of + datetime.timedelta(days=d)).weekday(),
            weekday_name="Day",
            weekday_factor=1.0,
            predicted_units=10.0,
            lower_prediction_bound=8.0,
            upper_prediction_bound=12.0,
        )
        for d in range(45)
    )
    doc = stock / 10.0
    tier = (
        RiskTier.CRITICAL
        if doc <= 3.0
        else RiskTier.HIGH
        if doc <= 7.0
        else RiskTier.MEDIUM
        if doc <= 14.0
        else RiskTier.LOW
    )
    return ForecastResponse(
        facility_id=fac_id,
        facility_name=f"Facility {fac_id}",
        medicine_id=med_id,
        medicine_name=f"Medicine {med_id}",
        unit="tablets",
        criticality=Criticality.ESSENTIAL,
        as_of_date=as_of,
        usable_stock=stock,
        expired_stock=0,
        forecast_daily_demand=10.0,
        demand_std=1.5,
        demand_lower_bound=8.5,
        demand_upper_bound=11.5,
        days_of_cover=doc,
        predicted_stockout_date=as_of + datetime.timedelta(days=int(doc)),
        risk_tier=tier,
        observation_count=60,
        observation_coverage=1.0,
        confidence_status=ConfidenceStatus.HIGH,
        data_quality_warnings=(),
        forecast_horizon_days=len(pts),
        daily_forecasts=pts,
        reasoning_trace=ReasoningTrace(
            inputs_used="bench",
            historical_period="60d",
            usable_inventory_calculation="sum",
            smoothing_alpha="SES",
            weekday_adjustment_method="mult",
            forecast_daily_demand="10.0",
            confidence_interval_methodology="empirical",
            days_of_cover_formula="stock / demand",
            risk_threshold_applied=tier.value,
            predicted_stockout_date="date",
            data_quality_warnings=(),
        ),
    )


def main() -> None:
    """Benchmark individual, 6x24=144 network, registry, and claim validation latencies."""
    as_of = datetime.date(2026, 4, 1)
    history = tuple(
        DailyConsumptionRecord(date=as_of - datetime.timedelta(days=40 - i), units_used=10.0)
        for i in range(40)
    )
    forecasts: list[ForecastResponse] = []
    expiries: list[FacilityMedicineExpirySummary] = []
    proc_items: list[ProcurementFacilityMedicineInput] = []

    for f in range(6):
        fac_id = f"FAC-{f:02d}"
        fac = RedistributionFacility(
            facility_id=fac_id, facility_name=f"Facility {fac_id}", facility_type="clinic"
        )
        for m in range(24):
            med_id = f"MED-{m:02d}"
            stock = 35 if (f + m) % 3 == 0 else 250
            fc = _make_fc(fac_id, med_id, as_of, stock)
            forecasts.append(fc)
            med = ExpiryMedicineInfo(
                medicine_id=med_id,
                medicine_name=f"Med {med_id}",
                unit="tablets",
                criticality=Criticality.ESSENTIAL,
                minimum_remaining_shelf_life_for_transfer=14,
            )
            batch = ExpiryBatch(
                batch_id=f"{fac_id}-{med_id}-B1",
                facility_id=fac_id,
                medicine_id=med_id,
                quantity=stock,
                expiry_date=as_of + datetime.timedelta(days=25),
            )
            expiries.append(
                analyze_facility_medicine_expiry(
                    ExpiryInput(facility=fac, medicine=med, batches=(batch,), forecast=fc)
                )
            )
            proc_items.append(
                ProcurementFacilityMedicineInput(
                    facility=fac,
                    medicine=med,
                    forecast=fc,
                    batches=(batch,),
                    suppliers=(
                        SupplierOption(
                            supplier_id=f"SUP-{m:02d}",
                            supplier_name="Supplier",
                            medicine_id=med_id,
                            lead_time_days=4,
                            minimum_order_quantity=20,
                            order_multiple=10,
                            minimum_shelf_life_on_delivery=180,
                        ),
                    ),
                    historical_records=history,
                    config=ProcurementConfig(),
                )
            )

    proc_net = plan_network_procurement(
        ProcurementNetworkInput(as_of_date=as_of, items=tuple(proc_items))
    )
    prop = TransferProposal(
        proposal_id="RED-BENCH",
        as_of_date=as_of,
        from_facility_id="FAC-01",
        to_facility_id="FAC-00",
        medicine_id="MED-00",
        batch_id="FAC-01-MED-00-B1",
        link_id="LINK-1",
        quantity=30,
        transit_days=2,
        departure_date=as_of,
        expected_arrival_date=as_of + datetime.timedelta(days=2),
        donor_projected_stock_before_transfer=250.0,
        donor_protected_reserve=100,
        donor_remaining_surplus=120.0,
        receiver_projected_stock_at_arrival=15.0,
        receiver_need=80.0,
        receiver_risk_before_transfer=RiskTier.CRITICAL,
        receiver_risk_after_proposed_transfer=RiskTier.MEDIUM,
        donor_risk_after_proposed_transfer=RiskTier.LOW,
        donor_batch_expiry_date=as_of + datetime.timedelta(days=25),
        remaining_shelf_life_on_arrival=23,
        projected_wastage_avoided=10.0,
        status=ProposalStatus.PROPOSED,
        confidence_status=ConfidenceStatus.HIGH,
        reason_trace=ProposalReasonTrace(
            proposal_id="RED-BENCH",
            medicine_id="MED-00",
            source_facility="FAC-01",
            destination_facility="FAC-00",
            inputs=ProposalTraceInputs(
                donor_usable_stock=250,
                donor_safety_stock=20,
                donor_protection_demand=80.0,
                recipient_projected_stock_at_arrival=15.0,
                transit_days=2,
                batch_expiry=as_of + datetime.timedelta(days=25),
            ),
            calculations=ProposalTraceCalculations(
                donor_protected_reserve=100,
                donor_surplus_before_transfer=150.0,
                donor_surplus_after_transfer=120.0,
                receiver_need_at_arrival=80.0,
                receiver_absorption_capacity=30.0,
                projected_wastage_avoided=10.0,
            ),
            constraints=ProposalConstraintChecks(
                donor_safety=ConstraintStatus.PASS,
                transit_timing=ConstraintStatus.PASS,
                minimum_shelf_life=ConstraintStatus.PASS,
                link_capacity=ConstraintStatus.PASS,
                receiver_absorption=ConstraintStatus.PASS,
            ),
            decision=ProposalStatus.PROPOSED,
            receiver_selection_reason="bench",
            donor_selection_reason="bench",
            safety_stock_explanation="bench",
            surplus_explanation="bench",
            quantity_derivation="bench",
            transport_feasibility_explanation="bench",
            batch_suitability_explanation="bench",
            wastage_avoidance_explanation="bench",
            rejected_alternatives_summary=(),
        ),
        rejected_alternatives=(),
    )
    red_net = RedistributionSummary(
        planning_as_of_date=as_of,
        facilities_analysed=6,
        medicines_analysed=24,
        receivers_identified=48,
        donor_facilities_identified=48,
        eligible_routes=1,
        rejected_routes=0,
        proposals_generated=1,
        proposed_transfer_units=30,
        projected_wastage_avoided=10.0,
        unresolved_shortage_count=0,
        unresolved_shortage_units=0.0,
        rejection_reason_counts={RejectionReason.TRANSIT_TOO_SLOW: 0},
        receiver_assessments=(),
        donor_assessments=(),
        proposals=(prop,),
        rejected_candidates=(),
    )

    t0 = time.perf_counter()
    for _ in range(50):
        _ = explain_stockout(StockoutExplanationInput(forecast=forecasts[0]))
    stk_ms = ((time.perf_counter() - t0) / 50.0) * 1000.0

    t1 = time.perf_counter()
    for _ in range(50):
        _ = explain_batch_expiry(ExpiryExplanationInput(batch_result=expiries[0].batch_results[0]))
    exp_ms = ((time.perf_counter() - t1) / 50.0) * 1000.0

    t2 = time.perf_counter()
    for _ in range(50):
        _ = explain_transfer_proposal(RedistributionExplanationInput(proposal=prop))
    red_ms = ((time.perf_counter() - t2) / 50.0) * 1000.0

    t3 = time.perf_counter()
    for _ in range(50):
        _ = explain_procurement_suggestion(
            ProcurementExplanationInput(suggestion=proc_net.suggestions[0])
        )
    proc_ms = ((time.perf_counter() - t3) / 50.0) * 1000.0

    net_inp = NetworkExplanationInput(
        snapshot_date=as_of,
        redistribution_summary=red_net,
        procurement_summary=proc_net,
        forecasts=tuple(forecasts),
        expiry_summaries=tuple(expiries),
    )
    t4 = time.perf_counter()
    for fc_i, exp_i, sug_i in zip(forecasts, expiries, proc_net.suggestions, strict=True):
        _ = explain_stockout(StockoutExplanationInput(forecast=fc_i))
        _ = explain_batch_expiry(ExpiryExplanationInput(batch_result=exp_i.batch_results[0]))
        _ = explain_procurement_suggestion(ProcurementExplanationInput(suggestion=sug_i))
    _ = explain_network(net_inp)
    full_net_ms = (time.perf_counter() - t4) * 1000.0

    built = build_stockout_deterministic(StockoutExplanationInput(forecast=forecasts[0]))
    usable_fact = next(f for f in built.bundle.facts if f.metric_name == "usable_stock")
    sample_resp = LLMStructuredResponse.model_validate_json(
        json.dumps(
            {
                "explanation_id": built.explanation.explanation_id,
                "segments": [
                    {
                        "segment_id": "S1",
                        "text": f"FAC-00 holds an estimated {forecasts[0].usable_stock} tablets.",
                        "fact_refs": [usable_fact.fact_id],
                        "claim_type": ClaimType.FORECAST_INTERPRETATION.value,
                    }
                ],
            }
        )
    )
    t5 = time.perf_counter()
    for _ in range(100):
        _ = validate_llm_response(sample_resp, built=built)
    val_ms = ((time.perf_counter() - t5) / 100.0) * 1000.0

    print(f"Single stockout explanation avg: {stk_ms:.3f} ms")
    print(f"Single batch expiry explanation avg: {exp_ms:.3f} ms")
    print(f"Single transfer proposal explanation avg: {red_ms:.3f} ms")
    print(f"Single procurement explanation avg: {proc_ms:.3f} ms")
    print(
        f"Full seeded network explanations (144 stockout + 144 expiry + 144 procurement + "
        f"network): {full_net_ms:.2f} ms"
    )
    print(f"Claim validation avg: {val_ms:.3f} ms")


if __name__ == "__main__":
    main()
