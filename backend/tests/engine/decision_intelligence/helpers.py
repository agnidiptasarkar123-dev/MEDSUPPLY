import datetime

from app.engine.decision_intelligence import (
    LLMSanitizedPayload,
)
from app.engine.expiry.domain import (
    BatchExpiryResult,
    BatchReasoningTrace,
    BatchRecommendation,
    BatchTraceInputs,
    ExpiryBatch,
    ExpiryMedicineInfo,
    ExpiryRiskTier,
    FacilityMedicineExpirySummary,
    RecommendationSupportingInputs,
    RecommendationType,
    ScenarioWastageRange,
    UrgencyLevel,
)
from app.engine.forecasting.domain import (
    ConfidenceStatus,
    Criticality,
    DailyConsumptionRecord,
    DailyForecastPoint,
    ForecastResponse,
    ReasoningTrace,
    RiskTier,
)
from app.engine.procurement import (
    ProcurementFacilityMedicineInput,
    ProcurementNetworkInput,
    ProcurementNetworkSummary,
    ProcurementSuggestion,
    SupplierOption,
    plan_facility_medicine_procurement,
    plan_network_procurement,
)
from app.engine.redistribution.domain import (
    ConstraintStatus,
    FacilityInfo,
    ProposalConstraintChecks,
    ProposalReasonTrace,
    ProposalStatus,
    ProposalTraceCalculations,
    ProposalTraceInputs,
    RedistributionSummary,
    RejectedCandidate,
    RejectionReason,
    TransferProposal,
)

AS_OF = datetime.date(2026, 4, 1)


class StaticMockLLMProvider:
    """Deterministic mock adapter returning pre-scripted JSON or raising an error."""

    def __init__(self, response_text: str | Exception) -> None:
        self._response = response_text
        self.last_payload: LLMSanitizedPayload | None = None

    def rephrase(self, payload: LLMSanitizedPayload) -> str:
        self.last_payload = payload
        if isinstance(self._response, Exception):
            raise self._response
        return self._response


def make_forecast(
    *,
    facility_id: str = "FAC-1",
    medicine_id: str = "MED-1",
    as_of_date: datetime.date = AS_OF,
    usable_stock: int = 30,
    expired_stock: int = 0,
    daily_demand: float | None = 10.0,
    confidence: ConfidenceStatus = ConfidenceStatus.HIGH,
    risk_tier: RiskTier = RiskTier.CRITICAL,
    observation_count: int = 60,
) -> ForecastResponse:
    days_cover = (
        usable_stock / daily_demand if daily_demand is not None and daily_demand > 0 else None
    )
    stockout_date = (
        as_of_date + datetime.timedelta(days=int(days_cover)) if days_cover is not None else None
    )
    pts = tuple(
        DailyForecastPoint(
            forecast_date=as_of_date + datetime.timedelta(days=i),
            weekday=(as_of_date + datetime.timedelta(days=i)).weekday(),
            weekday_name="Day",
            weekday_factor=1.0,
            predicted_units=daily_demand or 0.0,
            lower_prediction_bound=max(0.0, (daily_demand or 0.0) - 1.0),
            upper_prediction_bound=(daily_demand or 0.0) + 1.0,
        )
        for i in range(35)
    )
    return ForecastResponse(
        facility_id=facility_id,
        facility_name=f"Facility {facility_id}",
        medicine_id=medicine_id,
        medicine_name=f"Medicine {medicine_id}",
        unit="tablets",
        criticality=Criticality.ESSENTIAL,
        as_of_date=as_of_date,
        usable_stock=usable_stock,
        expired_stock=expired_stock,
        forecast_daily_demand=daily_demand,
        demand_std=1.5 if daily_demand is not None else None,
        demand_lower_bound=max(0.0, daily_demand - 1.5) if daily_demand is not None else None,
        demand_upper_bound=daily_demand + 1.5 if daily_demand is not None else None,
        days_of_cover=days_cover,
        predicted_stockout_date=stockout_date,
        risk_tier=risk_tier,
        observation_count=observation_count,
        observation_coverage=observation_count / 90.0,
        confidence_status=confidence,
        data_quality_warnings=(),
        forecast_horizon_days=len(pts),
        daily_forecasts=pts,
        reasoning_trace=ReasoningTrace(
            inputs_used="history",
            historical_period="90d",
            usable_inventory_calculation="valid batches",
            smoothing_alpha="SES(alpha=0.3)",
            weekday_adjustment_method="multiplicative",
            forecast_daily_demand="ses",
            confidence_interval_methodology="empirical",
            days_of_cover_formula="usable / demand",
            risk_threshold_applied="days_of_cover",
            predicted_stockout_date="floor cover",
            data_quality_warnings=(),
        ),
    )


def make_batch_expiry_result(
    *,
    batch_id: str = "BATCH-1",
    facility_id: str = "FAC-1",
    medicine_id: str = "MED-1",
    as_of_date: datetime.date = AS_OF,
    original_quantity: int = 100,
    projected_consumed: float | None = 60.0,
    projected_wastage: float | None = 40.0,
    closing_usable_quantity: float | None = 0.0,
    expiry_risk: ExpiryRiskTier = ExpiryRiskTier.HIGH,
    confidence: ConfidenceStatus = ConfidenceStatus.HIGH,
    recommendation_type: RecommendationType = RecommendationType.REVIEW_TRANSFER_OUT,
) -> BatchExpiryResult:
    exp_date = as_of_date + datetime.timedelta(days=10)
    wastage_pct = (
        (projected_wastage / original_quantity) * 100.0
        if projected_wastage is not None and original_quantity > 0
        else None
    )
    return BatchExpiryResult(
        facility_id=facility_id,
        facility_name=f"Facility {facility_id}",
        medicine_id=medicine_id,
        medicine_name=f"Medicine {medicine_id}",
        unit="tablets",
        batch_id=batch_id,
        as_of_date=as_of_date,
        expiry_date=exp_date,
        days_until_expiry=10,
        within_expiry_window=True,
        original_quantity=original_quantity,
        projected_consumed=projected_consumed,
        projected_wastage=projected_wastage,
        projected_wastage_percentage=wastage_pct,
        closing_usable_quantity=closing_usable_quantity,
        expiry_risk=expiry_risk,
        confidence_status=confidence,
        recommendation=BatchRecommendation(
            recommendation_id=f"REC-{batch_id}",
            facility_id=facility_id,
            medicine_id=medicine_id,
            batch_id=batch_id,
            recommendation_type=recommendation_type,
            affected_quantity=int(projected_wastage or 0),
            urgency=UrgencyLevel.HIGH,
            reason="Batch projects wastage prior to expiry.",
            supporting_inputs=RecommendationSupportingInputs(
                original_quantity=original_quantity,
                days_until_expiry=10,
                projected_consumed=projected_consumed,
                projected_wastage=projected_wastage,
                minimum_remaining_shelf_life_for_transfer=14,
                supplier_return_eligible=False,
            ),
            assumptions=("Demand trajectory matches SES forecast.",),
            prerequisites=("Verify physical shelf expiry label.",),
            expected_outcome="Potentially recover surplus stock via transfer.",
            confidence_status=confidence,
        ),
        data_quality_warnings=(),
        reasoning_trace=BatchReasoningTrace(
            batch_id=batch_id,
            inputs=BatchTraceInputs(
                initial_quantity=original_quantity,
                expiry_date=exp_date,
                as_of_date=as_of_date,
                days_until_expiry=10,
            ),
            method="FEFO simulation",
            forecast_source="Module 01",
            forecast_dates_considered="10 days",
            forecast_demand_used="60.0 units" if projected_consumed is not None else "unavailable",
            batch_ordering_rule="expiry_date ascending, batch_id ascending",
            consumption_allocation=f"consumed={projected_consumed}",
            expiry_day_treatment="expires at end of expiry_date",
            projected_consumption=projected_consumed,
            remaining_at_expiry=projected_wastage,
            expiry_risk=expiry_risk,
            recommended_action=recommendation_type,
            decision_reason="Projected unconsumed balance exceeds threshold.",
            uncertainty_warnings=(),
        ),
    )


def make_expiry_summary(
    *,
    batch_result: BatchExpiryResult,
    opening_usable: int = 100,
    total_wastage: float | None = 40.0,
) -> FacilityMedicineExpirySummary:
    return FacilityMedicineExpirySummary(
        facility_id=batch_result.facility_id,
        facility_name=batch_result.facility_name,
        medicine_id=batch_result.medicine_id,
        medicine_name=batch_result.medicine_name,
        unit=batch_result.unit,
        as_of_date=batch_result.as_of_date,
        opening_usable_inventory=opening_usable,
        already_expired_inventory=0,
        projected_consumption=batch_result.projected_consumed,
        total_projected_wastage=total_wastage,
        closing_usable_inventory=batch_result.closing_usable_quantity,
        total_unmet_demand=0.0 if batch_result.projected_consumed is not None else None,
        wastage_rate=0.4 if total_wastage is not None else None,
        expiring_batch_count=1,
        at_risk_batch_count=1,
        overall_expiry_status=batch_result.expiry_risk,
        confidence_status=batch_result.confidence_status,
        simulation_period=(batch_result.as_of_date, batch_result.expiry_date),
        sensitivity_scenarios=ScenarioWastageRange(
            available=total_wastage is not None,
            low_demand_wastage=total_wastage,
            expected_demand_wastage=total_wastage,
            high_demand_wastage=total_wastage,
            unavailable_reason=None if total_wastage is not None else "insufficient data",
        ),
        data_quality_warnings=(),
        batch_results=(batch_result,),
    )


def make_transfer_proposal(
    *,
    proposal_id: str = "RED-1",
    as_of_date: datetime.date = AS_OF,
    from_facility_id: str = "FAC-DONOR",
    to_facility_id: str = "FAC-RECV",
    medicine_id: str = "MED-1",
    quantity: int = 40,
    confidence: ConfidenceStatus = ConfidenceStatus.HIGH,
) -> TransferProposal:
    exp_date = as_of_date + datetime.timedelta(days=90)
    arrival = as_of_date + datetime.timedelta(days=2)
    return TransferProposal(
        proposal_id=proposal_id,
        as_of_date=as_of_date,
        from_facility_id=from_facility_id,
        to_facility_id=to_facility_id,
        medicine_id=medicine_id,
        batch_id="B-DONOR-1",
        link_id="LINK-1",
        quantity=quantity,
        transit_days=2,
        departure_date=as_of_date,
        expected_arrival_date=arrival,
        donor_projected_stock_before_transfer=200.0,
        donor_protected_reserve=100,
        donor_remaining_surplus=100.0 - quantity,
        receiver_projected_stock_at_arrival=10.0,
        receiver_need=80.0,
        receiver_risk_before_transfer=RiskTier.CRITICAL,
        receiver_risk_after_proposed_transfer=RiskTier.MEDIUM,
        donor_risk_after_proposed_transfer=RiskTier.LOW,
        donor_batch_expiry_date=exp_date,
        remaining_shelf_life_on_arrival=88,
        projected_wastage_avoided=15.0,
        status=ProposalStatus.PROPOSED,
        confidence_status=confidence,
        reason_trace=ProposalReasonTrace(
            proposal_id=proposal_id,
            medicine_id=medicine_id,
            source_facility=from_facility_id,
            destination_facility=to_facility_id,
            inputs=ProposalTraceInputs(
                donor_usable_stock=200,
                donor_safety_stock=20,
                donor_protection_demand=80.0,
                recipient_projected_stock_at_arrival=10.0,
                transit_days=2,
                batch_expiry=exp_date,
            ),
            calculations=ProposalTraceCalculations(
                donor_protected_reserve=100,
                donor_surplus_before_transfer=100.0,
                donor_surplus_after_transfer=100.0 - quantity,
                receiver_need_at_arrival=80.0,
                receiver_absorption_capacity=float(quantity),
                projected_wastage_avoided=15.0,
            ),
            constraints=ProposalConstraintChecks(
                donor_safety=ConstraintStatus.PASS,
                transit_timing=ConstraintStatus.PASS,
                minimum_shelf_life=ConstraintStatus.PASS,
                link_capacity=ConstraintStatus.PASS,
                receiver_absorption=ConstraintStatus.PASS,
            ),
            decision=ProposalStatus.PROPOSED,
            receiver_selection_reason="CRITICAL stockout risk",
            donor_selection_reason="Verified surplus",
            safety_stock_explanation="Protects 20 units historical buffer",
            surplus_explanation="100 excess units available",
            quantity_derivation=f"min(100, 80, {quantity}) = {quantity}",
            transport_feasibility_explanation="Transit 2d within capacity",
            batch_suitability_explanation="88d shelf life >= 14d minimum",
            wastage_avoidance_explanation="Avoids 15 units wastage",
            rejected_alternatives_summary=("LINK-ALT rejected: SLOW",),
        ),
        rejected_alternatives=(),
    )


def make_rejected_candidate() -> RejectedCandidate:
    return RejectedCandidate(
        from_facility_id="FAC-ALT",
        to_facility_id="FAC-RECV",
        medicine_id="MED-1",
        batch_id="B-ALT",
        link_id="LINK-ALT",
        rejection_reason=RejectionReason.TRANSIT_TOO_SLOW,
        detail="Transit 8d exceeds arrival urgency window.",
    )


def make_procurement_suggestion(
    *,
    facility_id: str = "FAC-RECV",
    medicine_id: str = "MED-1",
    as_of_date: datetime.date = AS_OF,
    usable_stock: int = 30,
    with_proposal: bool = True,
    with_supplier: bool = True,
    short_history: bool = False,
) -> tuple[ProcurementSuggestion, ForecastResponse, tuple[TransferProposal, ...]]:
    fc = make_forecast(
        facility_id=facility_id,
        medicine_id=medicine_id,
        as_of_date=as_of_date,
        usable_stock=usable_stock,
        daily_demand=10.0,
    )
    history = tuple(
        DailyConsumptionRecord(
            date=as_of_date - datetime.timedelta(days=30 - i),
            units_used=12.0 if i % 2 == 0 else 8.0,
        )
        for i in range(5 if short_history else 30)
    )
    proposals = (
        (
            make_transfer_proposal(
                to_facility_id=facility_id, medicine_id=medicine_id, as_of_date=as_of_date
            ),
        )
        if with_proposal
        else ()
    )
    suppliers = (
        (
            SupplierOption(
                supplier_id="SUP-1",
                supplier_name="Primary Pharma",
                medicine_id=medicine_id,
                lead_time_days=4,
                minimum_order_quantity=20,
                order_multiple=10,
                minimum_shelf_life_on_delivery=180,
            ),
            SupplierOption(
                supplier_id="SUP-2",
                supplier_name="Secondary Pharma",
                medicine_id=medicine_id,
                lead_time_days=8,
                minimum_order_quantity=20,
                order_multiple=10,
                minimum_shelf_life_on_delivery=180,
            ),
        )
        if with_supplier
        else ()
    )
    inp = ProcurementFacilityMedicineInput(
        facility=FacilityInfo(facility_id=facility_id, facility_name=f"Facility {facility_id}"),
        medicine=ExpiryMedicineInfo(
            medicine_id=medicine_id,
            medicine_name=f"Medicine {medicine_id}",
            unit="tablets",
            criticality=Criticality.ESSENTIAL,
            minimum_remaining_shelf_life_for_transfer=14,
        ),
        forecast=fc,
        batches=(
            ExpiryBatch(
                batch_id="B1",
                facility_id=facility_id,
                medicine_id=medicine_id,
                quantity=usable_stock,
                expiry_date=as_of_date + datetime.timedelta(days=120),
            ),
        ),
        suppliers=suppliers,
        transfer_proposals=proposals,
        historical_records=history,
    )
    sug = plan_facility_medicine_procurement(inp)
    return sug, fc, proposals


def make_network_summaries(
    *,
    as_of_date: datetime.date = AS_OF,
) -> tuple[RedistributionSummary, ProcurementNetworkSummary, ForecastResponse]:
    sug, fc, proposals = make_procurement_suggestion(as_of_date=as_of_date, usable_stock=45)
    proc_net = plan_network_procurement(
        ProcurementNetworkInput(
            as_of_date=as_of_date,
            items=(
                ProcurementFacilityMedicineInput(
                    facility=FacilityInfo(
                        facility_id="FAC-RECV", facility_name="Facility FAC-RECV"
                    ),
                    medicine=ExpiryMedicineInfo(
                        medicine_id="MED-1",
                        medicine_name="Medicine MED-1",
                        unit="tablets",
                        criticality=Criticality.ESSENTIAL,
                        minimum_remaining_shelf_life_for_transfer=14,
                    ),
                    forecast=fc,
                    batches=(
                        ExpiryBatch(
                            batch_id="B1",
                            facility_id="FAC-RECV",
                            medicine_id="MED-1",
                            quantity=45,
                            expiry_date=as_of_date + datetime.timedelta(days=120),
                        ),
                    ),
                    suppliers=(
                        SupplierOption(
                            supplier_id="SUP-1",
                            supplier_name="Primary Pharma",
                            medicine_id="MED-1",
                            lead_time_days=4,
                            minimum_order_quantity=20,
                            order_multiple=10,
                            minimum_shelf_life_on_delivery=180,
                        ),
                    ),
                    transfer_proposals=proposals,
                    historical_records=tuple(
                        DailyConsumptionRecord(
                            date=as_of_date - datetime.timedelta(days=30 - i),
                            units_used=12.0 if i % 2 == 0 else 8.0,
                        )
                        for i in range(30)
                    ),
                ),
            ),
        )
    )
    red_net = RedistributionSummary(
        planning_as_of_date=as_of_date,
        facilities_analysed=2,
        medicines_analysed=1,
        receivers_identified=1,
        donor_facilities_identified=1,
        eligible_routes=1,
        rejected_routes=1,
        proposals_generated=1,
        proposed_transfer_units=proposals[0].quantity,
        projected_wastage_avoided=proposals[0].projected_wastage_avoided,
        unresolved_shortage_count=0,
        unresolved_shortage_units=0.0,
        rejection_reason_counts={RejectionReason.TRANSIT_TOO_SLOW: 1},
        receiver_assessments=(),
        donor_assessments=(),
        proposals=proposals,
        rejected_candidates=(make_rejected_candidate(),),
    )
    _ = sug
    return red_net, proc_net, fc
