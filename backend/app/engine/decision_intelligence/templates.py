from dataclasses import dataclass

from app.engine.decision_intelligence.domain import (
    AlternativeExplanation,
    CalculationStep,
    ConstraintEvaluation,
    EpistemicCategory,
    EvidenceFact,
    ExpiryExplanationInput,
    ExplanationStatus,
    NetworkExplanationInput,
    ProcurementExplanationInput,
    RedistributionExplanationInput,
    StockoutExplanationInput,
    ThresholdCheck,
)
from app.engine.decision_intelligence.fact_registry import FactRegistry
from app.engine.expiry.domain import RecommendationType
from app.engine.forecasting.domain import RiskTier
from app.engine.procurement.domain import ProcurementAction


@dataclass(frozen=True, slots=True)
class RenderedTemplateContent:
    """Deterministic coordinator + technical text and structured calculation breakdowns."""

    title: str
    executive_summary: str
    plain_language_explanation: str
    technical_explanation: str
    why_it_was_flagged: str
    calculations: tuple[CalculationStep, ...]
    thresholds: tuple[ThresholdCheck, ...]
    constraints: tuple[ConstraintEvaluation, ...]
    rejected_alternatives: tuple[AlternativeExplanation, ...]
    recommended_review_steps: tuple[str, ...]


def _fact_ids_for(registry: FactRegistry, *metric_names: str) -> tuple[str, ...]:
    target = set(metric_names)
    return tuple(f.fact_id for f in registry.facts if f.metric_name in target)


def render_stockout_template(
    inp: StockoutExplanationInput,
    registry: FactRegistry,
    status: ExplanationStatus,
) -> RenderedTemplateContent:
    """Render Coordinator + Technical stockout narrative strictly from registered facts."""
    fc = inp.forecast
    facts_by_metric: dict[str, EvidenceFact] = {f.metric_name: f for f in registry.facts}

    demand_txt = (
        f"{fc.forecast_daily_demand:.2f} units/day"
        if fc.forecast_daily_demand is not None
        else "unavailable (insufficient history)"
    )
    doc_txt = f"{fc.days_of_cover:.1f} days" if fc.days_of_cover is not None else "unknown"
    stockout_txt = (
        fc.predicted_stockout_date.isoformat()
        if fc.predicted_stockout_date is not None
        else "not projected within available cover estimate"
    )

    title = (
        f"Stockout Risk Intelligence: {fc.medicine_name} at {fc.facility_name} "
        f"({fc.risk_tier.value})"
    )
    if status == ExplanationStatus.INSUFFICIENT_EVIDENCE:
        executive = (
            f"{fc.facility_name} has {fc.usable_stock} usable units of {fc.medicine_name}; "
            f"forecast confidence is {fc.confidence_status.value} due to limited history."
        )
    else:
        executive = (
            f"{fc.facility_name} holds {fc.usable_stock} usable units of {fc.medicine_name} "
            f"(estimated {doc_txt} of cover; {fc.risk_tier.value} risk classification)."
        )

    plain = (
        f"{fc.facility_name} currently has {fc.usable_stock} usable units of {fc.medicine_name} "
        f"(with {fc.expired_stock} expired units excluded). Based on {fc.observation_count} days "
        f"of recorded consumption, projected daily usage is {demand_txt}, giving an estimated "
        f"inventory cover of {doc_txt} and a projected stockout date of {stockout_txt}. This "
        f"places the medicine in the {fc.risk_tier.value} stockout risk tier with "
        f"{fc.confidence_status.value} forecast confidence."
    )

    calcs = (
        CalculationStep(
            name="Usable Inventory Sum",
            formula="sum(quantity for batch where expiry_date >= as_of_date)",
            inputs=f"snapshot={fc.as_of_date.isoformat()}, expired_excluded={fc.expired_stock}",
            output=f"{fc.usable_stock} {fc.unit}",
            fact_refs=_fact_ids_for(registry, "usable_stock", "expired_stock"),
            epistemic_category=EpistemicCategory.OBSERVED,
        ),
        CalculationStep(
            name="Estimated Days of Cover",
            formula="usable_stock / forecast_daily_demand",
            inputs=f"usable_stock={fc.usable_stock}, demand={demand_txt}",
            output=doc_txt,
            fact_refs=_fact_ids_for(
                registry, "usable_stock", "forecast_daily_demand", "days_of_cover"
            ),
            epistemic_category=EpistemicCategory.PROJECTED,
        ),
    )
    thresholds = (
        ThresholdCheck(
            threshold_name="Stockout Risk Tier",
            threshold_rule="CRITICAL <= 3d, HIGH <= 7d, MEDIUM <= 14d, LOW > 14d",
            observed_or_projected_value=doc_txt,
            outcome=fc.risk_tier.value,
            fact_refs=_fact_ids_for(registry, "days_of_cover", "risk_tier"),
        ),
    )
    technical = (
        f"[Module 01 | {fc.facility_id} | {fc.medicine_id} | as_of={fc.as_of_date.isoformat()}] "
        f"Usable stock={fc.usable_stock}, expired={fc.expired_stock}. "
        f"Demand method={fc.reasoning_trace.smoothing_alpha}; daily_demand={demand_txt}; "
        f"residual_std={facts_by_metric['demand_std'].typed_value}; days_of_cover={doc_txt}; "
        f"projected_stockout_date={stockout_txt}; threshold={fc.risk_tier.value}; "
        f"confidence={fc.confidence_status.value}."
    )
    why = (
        f"Classified as {fc.risk_tier.value} because estimated days of cover ({doc_txt}) "
        "crossed the system's stockout risk threshold."
        if fc.risk_tier in (RiskTier.CRITICAL, RiskTier.HIGH, RiskTier.MEDIUM)
        else (
            f"Routine status summary ({fc.risk_tier.value}) for {fc.medicine_name} "
            "inventory monitoring."
        )
    )
    review_steps = (
        (
            f"Verify physical stock count ({fc.usable_stock} usable units) against expired "
            f"exclusions ({fc.expired_stock})."
        ),
        (
            "Review Module 03 redistribution options or Module 04 replenishment recommendations "
            "before stock depletes."
            if fc.risk_tier in (RiskTier.CRITICAL, RiskTier.HIGH)
            else "Continue scheduled monitoring and confirm historical data completeness."
        ),
    )
    return RenderedTemplateContent(
        title=title,
        executive_summary=executive,
        plain_language_explanation=plain,
        technical_explanation=technical,
        why_it_was_flagged=why,
        calculations=calcs,
        thresholds=thresholds,
        constraints=(),
        rejected_alternatives=(),
        recommended_review_steps=review_steps,
    )


def render_expiry_template(
    inp: ExpiryExplanationInput,
    registry: FactRegistry,
    status: ExplanationStatus,
) -> RenderedTemplateContent:
    """Render Coordinator + Technical batch expiry FEFO explanation."""
    b = inp.batch_result
    rec = b.recommendation
    consumed_txt = f"{b.projected_consumed:.1f}" if b.projected_consumed is not None else "unknown"
    wastage_txt = f"{b.projected_wastage:.1f}" if b.projected_wastage is not None else "unknown"
    closing_txt = (
        f"{b.closing_usable_quantity:.2f}" if b.closing_usable_quantity is not None else "unknown"
    )
    consumed_tech = f"{b.projected_consumed:.2f}" if b.projected_consumed is not None else "unknown"
    wastage_tech = f"{b.projected_wastage:.2f}" if b.projected_wastage is not None else "unknown"

    title = f"Expiry Risk Analysis: Batch {b.batch_id} ({b.medicine_name}, {b.expiry_risk.value})"
    if status == ExplanationStatus.DATA_CONFLICT:
        executive = (
            f"Data conflict detected while verifying batch {b.batch_id} at {b.facility_name}; "
            "resolve mismatched source quantities or dates before acting."
        )
    elif status == ExplanationStatus.INSUFFICIENT_EVIDENCE or b.projected_wastage is None:
        executive = (
            f"Batch {b.batch_id} holds {b.original_quantity} {b.unit} expiring "
            f"{b.expiry_date.isoformat()}; expiry projection is {b.expiry_risk.value} "
            f"({b.confidence_status.value} confidence)."
        )
    else:
        executive = (
            f"Batch {b.batch_id} holds {b.original_quantity} {b.unit}; under FEFO simulation, "
            f"{wastage_txt} {b.unit} are projected to remain unused at expiry on "
            f"{b.expiry_date.isoformat()}."
        )

    plain = (
        f"Batch {b.batch_id} of {b.medicine_name} at {b.facility_name} has {b.original_quantity} "
        f"{b.unit} expiring on {b.expiry_date.isoformat()} ({b.days_until_expiry} days from "
        f"{b.as_of_date.isoformat()}). Because the system issues earliest-expiring stock first "
        f"(FEFO), projected consumption from this batch is estimated at {consumed_txt} {b.unit}, "
        f"leaving an estimated {wastage_txt} {b.unit} projected unused at expiry. This is "
        f"classified as {b.expiry_risk.value} expiry risk with advisory action "
        f"{rec.recommendation_type.value} ({b.confidence_status.value} confidence)."
    )

    calcs = (
        CalculationStep(
            name="FEFO Batch Projection",
            formula="Consume earliest-expiring usable batches sequentially against daily forecast",
            inputs=(
                f"batch={b.batch_id}, qty={b.original_quantity}, expiry={b.expiry_date.isoformat()}"
            ),
            output=f"consumed={consumed_txt}, projected_wastage={wastage_txt}",
            fact_refs=_fact_ids_for(
                registry,
                "original_quantity",
                "projected_consumed",
                "projected_wastage",
                "days_until_expiry",
            ),
            epistemic_category=EpistemicCategory.PROJECTED,
        ),
    )
    thresholds = (
        ThresholdCheck(
            threshold_name="Expiry Risk & Wastage Window",
            threshold_rule=(
                "Evaluates remaining shelf life and projected unconsumed wastage under FEFO"
            ),
            observed_or_projected_value=(
                f"{b.days_until_expiry} days remaining, {wastage_txt} projected unused"
            ),
            outcome=b.expiry_risk.value,
            fact_refs=_fact_ids_for(
                registry, "days_until_expiry", "projected_wastage", "expiry_risk"
            ),
        ),
    )
    technical = (
        f"[Module 02 | {b.facility_id} | {b.medicine_id} | batch={b.batch_id}] "
        f"method={b.reasoning_trace.method}; rule={b.reasoning_trace.batch_ordering_rule}; "
        f"consumed={consumed_tech}; projected_wastage={wastage_tech}; "
        f"closing_usable={closing_txt}; risk={b.expiry_risk.value}; "
        f"recommendation={rec.recommendation_type.value}; confidence={b.confidence_status.value}."
    )
    why = (
        f"Batch {b.batch_id} was flagged ({b.expiry_risk.value}) because {wastage_txt} {b.unit} "
        f"are projected to remain unconsumed by {b.expiry_date.isoformat()}."
        if b.projected_wastage is not None and b.projected_wastage > 0
        else f"Batch {b.batch_id} is evaluated at {b.expiry_risk.value} expiry risk under FEFO."
    )
    action_step = (
        f"Review batch {b.batch_id} for potential Module 03 transfer-out while shelf life permits "
        f"({b.days_until_expiry} days left)."
        if rec.recommendation_type == RecommendationType.REVIEW_TRANSFER_OUT
        else f"Review advisory expiry action ({rec.recommendation_type.value}): {rec.reason}"
    )
    review_steps = (
        action_step,
        "Confirm actual physical batch expiry label on shelf before initiating any movement.",
    )
    return RenderedTemplateContent(
        title=title,
        executive_summary=executive,
        plain_language_explanation=plain,
        technical_explanation=technical,
        why_it_was_flagged=why,
        calculations=calcs,
        thresholds=thresholds,
        constraints=(),
        rejected_alternatives=(),
        recommended_review_steps=review_steps,
    )


def render_redistribution_template(
    inp: RedistributionExplanationInput,
    registry: FactRegistry,
    status: ExplanationStatus,
) -> RenderedTemplateContent:
    """Render Coordinator + Technical Module 03 transfer proposal narrative."""
    p = inp.proposal
    trace = p.reason_trace
    title = (
        f"Proposed Transfer {p.proposal_id}: {p.quantity} units of {p.medicine_id} "
        f"({p.from_facility_id} -> {p.to_facility_id})"
    )
    if status == ExplanationStatus.DATA_CONFLICT:
        executive = (
            f"Data conflict detected across records supporting transfer proposal {p.proposal_id}; "
            "resolve snapshot discrepancies before review."
        )
    else:
        executive = (
            f"Proposal {p.proposal_id} recommends transferring {p.quantity} units of "
            f"{p.medicine_id} from {p.from_facility_id} to {p.to_facility_id}, arriving "
            f"{p.expected_arrival_date.isoformat()} (status: PROPOSED)."
        )

    plain = (
        f"Receiving facility {p.to_facility_id} faces {p.receiver_risk_before_transfer.value} risk "
        f"with an estimated shortage need of {p.receiver_need:.1f} units upon projected arrival "
        f"({p.expected_arrival_date.isoformat()}). Donor facility {p.from_facility_id} holds "
        f"projected usable stock of {p.donor_projected_stock_before_transfer:.1f} units and "
        f"retains a protected reserve of {p.donor_protected_reserve} units including safety "
        f"stock, leaving a calculated surplus. This PROPOSED transfer of {p.quantity} units from "
        f"batch {p.batch_id} has a {p.transit_days}-day transit time, retains "
        f"{p.remaining_shelf_life_on_arrival} days of shelf life at arrival, and could avoid an "
        f"estimated {p.projected_wastage_avoided:.1f} units of wastage if approved."
    )

    calcs = (
        CalculationStep(
            name="Donor Protected Reserve & Surplus",
            formula="donor_surplus = donor_projected_stock - donor_protected_reserve",
            inputs=(
                f"projected={p.donor_projected_stock_before_transfer:.1f}, "
                f"reserve={p.donor_protected_reserve}"
            ),
            output=f"remaining_surplus_after={p.donor_remaining_surplus:.1f} units",
            fact_refs=_fact_ids_for(
                registry,
                "donor_projected_stock_before_transfer",
                "donor_protected_reserve",
                "donor_remaining_surplus",
            ),
            epistemic_category=EpistemicCategory.CALCULATED,
        ),
        CalculationStep(
            name="Proposed Transfer Sizing",
            formula="min(donor_surplus, link_capacity, absorption_capacity) [greedy heuristic]",
            inputs=f"receiver_need={p.receiver_need:.1f}, donor_batch={p.batch_id}",
            output=f"{p.quantity} units (PROPOSED)",
            fact_refs=_fact_ids_for(
                registry,
                "proposed_quantity",
                "receiver_need",
                "remaining_shelf_life_on_arrival",
            ),
            epistemic_category=EpistemicCategory.PROPOSED,
        ),
    )
    thresholds = (
        ThresholdCheck(
            threshold_name="Receiver & Donor Risk Impact",
            threshold_rule=("Transfer must assist CRITICAL/HIGH receiver while keeping donor safe"),
            observed_or_projected_value=(
                f"receiver={p.receiver_risk_before_transfer.value}->"
                f"{p.receiver_risk_after_proposed_transfer.value}, "
                f"donor->{p.donor_risk_after_proposed_transfer.value}"
            ),
            outcome=p.status.value,
            fact_refs=_fact_ids_for(
                registry,
                "receiver_risk_before_transfer",
                "receiver_risk_after_proposed_transfer",
                "donor_risk_after_proposed_transfer",
            ),
        ),
    )
    c = trace.constraints
    constraints = (
        ConstraintEvaluation(
            constraint_name="Donor Safety Protection",
            status=c.donor_safety.value,
            detail=trace.safety_stock_explanation,
            fact_refs=_fact_ids_for(registry, "donor_protected_reserve", "donor_remaining_surplus"),
        ),
        ConstraintEvaluation(
            constraint_name="Transit Timing & Capacity",
            status=f"{c.transit_timing.value} / {c.link_capacity.value}",
            detail=trace.transport_feasibility_explanation,
            fact_refs=_fact_ids_for(registry, "transit_days", "expected_arrival_date"),
        ),
        ConstraintEvaluation(
            constraint_name="Minimum Shelf Life on Arrival",
            status=c.minimum_shelf_life.value,
            detail=trace.batch_suitability_explanation,
            fact_refs=_fact_ids_for(
                registry, "remaining_shelf_life_on_arrival", "donor_batch_expiry_date"
            ),
        ),
        ConstraintEvaluation(
            constraint_name="Receiver Absorption Capacity",
            status=c.receiver_absorption.value,
            detail=trace.wastage_avoidance_explanation,
            fact_refs=_fact_ids_for(registry, "receiver_need", "proposed_quantity"),
        ),
    )

    rejected = [
        AlternativeExplanation(
            candidate_id=alt.link_id or alt.from_facility_id or alt.batch_id or "ALTERNATIVE",
            candidate_type="RedistributionCandidate",
            rejection_reason=alt.rejection_reason.value,
            detail=alt.detail,
        )
        for alt in inp.rejected_candidates
    ]
    if not rejected and trace.rejected_alternatives_summary:
        rejected = [
            AlternativeExplanation(
                candidate_id="UPSTREAM-ALTERNATIVE",
                candidate_type="RedistributionCandidate",
                rejection_reason="REJECTED_UPSTREAM",
                detail=item,
            )
            for item in trace.rejected_alternatives_summary
        ]
    if not rejected:
        rejected = [
            AlternativeExplanation(
                candidate_id="NONE",
                candidate_type="NoEvaluatedAlternatives",
                rejection_reason="NONE_RECORDED",
                detail=(
                    "The supplied source record does not contain evaluated rejected donor or "
                    "route alternatives."
                ),
            )
        ]

    technical = (
        f"[Module 03 | {p.proposal_id} | {p.from_facility_id}->{p.to_facility_id} | "
        f"{p.medicine_id}] Rule: greedy deterministic matching (not globally optimal). "
        f"Donor reserve={p.donor_protected_reserve}; quantity={p.quantity}; "
        f"transit={p.transit_days}d; arrival={p.expected_arrival_date.isoformat()}; "
        f"shelf_life_on_arrival={p.remaining_shelf_life_on_arrival}d; status={p.status.value}; "
        f"confidence={p.confidence_status.value}."
    )
    why = (
        f"{p.to_facility_id} was flagged at {p.receiver_risk_before_transfer.value} stockout risk "
        f"while {p.from_facility_id} holds verified transferable surplus without violating donor "
        "safety stock."
    )
    review_steps = (
        (
            f"Confirm donor batch {p.batch_id} physical availability at {p.from_facility_id} "
            f"before approving {p.proposal_id}."
        ),
        (
            "If kept pending/unapproved, Module 04 Scenario B ignores this transfer and keeps "
            "committed procurement higher."
        ),
    )
    return RenderedTemplateContent(
        title=title,
        executive_summary=executive,
        plain_language_explanation=plain,
        technical_explanation=technical,
        why_it_was_flagged=why,
        calculations=calcs,
        thresholds=thresholds,
        constraints=tuple(constraints),
        rejected_alternatives=tuple(rejected),
        recommended_review_steps=review_steps,
    )


def render_procurement_template(
    inp: ProcurementExplanationInput,
    registry: FactRegistry,
    status: ExplanationStatus,
) -> RenderedTemplateContent:
    """Render Coordinator + Technical Module 04 three-scenario procurement explanation."""
    s = inp.suggestion
    scen = s.scenarios
    title = (
        f"Procurement Intelligence: {s.medicine_id} at {s.facility_id} "
        f"({s.procurement_action.value})"
    )

    if (
        status in (ExplanationStatus.DATA_CONFLICT, ExplanationStatus.INSUFFICIENT_EVIDENCE)
        or s.final_order_quantity is None
    ):
        executive = (
            f"Procurement decision for {s.medicine_id} at {s.facility_id} is "
            f"{s.procurement_action.value}; complete missing or conflicting inputs before "
            "authorizing an order."
        )
    else:
        executive = (
            f"Committed procurement recommendation for {s.medicine_id} at {s.facility_id} is "
            f"{s.final_order_quantity} units (action: {s.procurement_action.value}); "
            f"conditional order would be {scen.conditional_order_quantity} units if pending "
            "transfers are approved."
        )

    rop_txt = f"{s.reorder_point:.1f}" if s.reorder_point is not None else "unavailable"
    ltd_txt = f"{s.lead_time_demand:.1f}" if s.lead_time_demand is not None else "unavailable"
    ss_txt = str(s.safety_stock) if s.safety_stock is not None else "unavailable"
    proj_txt = (
        f"{s.projected_stock_at_receipt:.1f}"
        if s.projected_stock_at_receipt is not None
        else "unavailable"
    )
    qty_txt = str(s.final_order_quantity) if s.final_order_quantity is not None else "unavailable"
    committed_in_total = scen.confirmed_supplier_inbound + scen.approved_transfer_inbound

    plain = (
        f"{s.facility_id} currently holds {s.usable_stock} usable units of {s.medicine_id}, with "
        f"committed inbound of {committed_in_total} units ({scen.confirmed_supplier_inbound} "
        f"confirmed supplier, {scen.approved_transfer_inbound} approved transfers), giving a "
        f"committed inventory position of {s.inventory_position} units against an estimated "
        f"reorder point of {rop_txt} units (projected lead-time demand {ltd_txt} plus safety "
        f"stock {ss_txt}). Committed procurement recommends {qty_txt} units (Baseline without "
        f"transfers: {scen.baseline_order_quantity}; Conditional if "
        f"{scen.pending_proposed_transfer_inbound} pending transfer units are approved: "
        f"{scen.conditional_order_quantity}). Recommended action is {s.procurement_action.value}."
    )

    calcs = (
        CalculationStep(
            name="Reorder Point & Inventory Position",
            formula=(
                "ROP = lead_time_demand + safety_stock; IP = usable + confirmed_in + "
                "approved_transfers - reserved"
            ),
            inputs=(
                f"LTD={ltd_txt}, SS={ss_txt}, usable={s.usable_stock}, "
                f"committed_in={committed_in_total}"
            ),
            output=f"ROP={rop_txt}, IP={s.inventory_position}",
            fact_refs=_fact_ids_for(
                registry,
                "lead_time_demand",
                "safety_stock",
                "reorder_point",
                "inventory_position",
            ),
            epistemic_category=EpistemicCategory.CALCULATED,
        ),
        CalculationStep(
            name="Committed vs Conditional Order Sizing",
            formula=(
                "Order up to (target_cover_demand + safety_stock) - FEFO "
                "projected_stock_at_receipt, subject to multiple/MOQ/max"
            ),
            inputs=(
                f"projected_at_receipt={proj_txt}, baseline={scen.baseline_order_quantity}, "
                f"pending_proposed={scen.pending_proposed_transfer_inbound}"
            ),
            output=f"committed={qty_txt}, conditional={scen.conditional_order_quantity}",
            fact_refs=_fact_ids_for(
                registry,
                "projected_stock_at_receipt",
                "raw_order_quantity",
                "final_order_quantity",
                "baseline_order_quantity",
                "committed_order_quantity",
                "conditional_order_quantity",
            ),
            epistemic_category=EpistemicCategory.PROPOSED,
        ),
    )
    thresholds = (
        ThresholdCheck(
            threshold_name="Reorder & Pre-Arrival Trigger",
            threshold_rule="Order triggered if IP <= ROP or stockout occurs before arrival",
            observed_or_projected_value=(
                f"IP={s.inventory_position}, ROP={rop_txt}, "
                f"stockout_before_arrival={s.stockout_before_arrival}"
            ),
            outcome=s.procurement_action.value,
            fact_refs=_fact_ids_for(
                registry, "inventory_position", "reorder_point", "procurement_action"
            ),
        ),
    )
    constraints = (
        ConstraintEvaluation(
            constraint_name="Supplier Packaging & Cap",
            status="APPLIED" if s.supplier_id is not None else "UNAVAILABLE",
            detail=s.reasoning_trace.supplier_constraints_explanation,
            fact_refs=_fact_ids_for(registry, "final_order_quantity", "uncovered_quantity"),
        ),
        ConstraintEvaluation(
            constraint_name="Post-Arrival Expiry Risk",
            status=s.post_arrival_expiry_risk.value,
            detail=(
                f"Post-arrival FEFO expiry evaluation outcome: {s.post_arrival_expiry_risk.value}."
            ),
            fact_refs=_fact_ids_for(registry, "post_arrival_expiry_risk"),
        ),
    )
    rejected = [
        AlternativeExplanation(
            candidate_id=alt.supplier_id,
            candidate_type="SupplierOption",
            rejection_reason="SUPPLIER_RANKED_BELOW_PRIMARY",
            detail=alt.reason,
        )
        for alt in s.rejected_alternatives
    ]
    if not rejected:
        rejected = [
            AlternativeExplanation(
                candidate_id="NONE",
                candidate_type="NoEvaluatedAlternatives",
                rejection_reason="NONE_RECORDED",
                detail="No secondary supplier alternatives were supplied for this item.",
            )
        ]

    technical = (
        f"[Module 04 | {s.suggestion_id} | {s.facility_id} | {s.medicine_id} | "
        f"supplier={s.supplier_id}] {s.reasoning_trace.demand_window_explanation} "
        f"{s.reasoning_trace.safety_stock_explanation} "
        f"{s.reasoning_trace.order_rounding_explanation} "
        f"Scenarios(A={scen.baseline_order_quantity}, B={scen.committed_order_quantity}, "
        f"C={scen.conditional_order_quantity}); action={s.procurement_action.value}."
    )
    why = (
        f"Action is {s.procurement_action.value} based on committed inventory position "
        f"({s.inventory_position}), reorder point ({rop_txt}), and "
        f"pre-arrival stockout={s.stockout_before_arrival}."
    )
    if s.procurement_action == ProcurementAction.REVIEW_TRANSFERS_BEFORE_ORDER:
        next_step = (
            f"Review {scen.pending_proposed_transfer_inbound} pending proposed transfer units "
            f"first: approval could reduce procurement from {scen.committed_order_quantity} to "
            f"{scen.conditional_order_quantity} units."
        )
    elif s.procurement_action == ProcurementAction.EMERGENCY_REVIEW_REQUIRED:
        next_step = (
            f"Immediate manual intervention needed: {s.uncovered_demand_before_arrival:.1f} units "
            "are projected uncovered before standard supplier delivery can arrive."
        )
    else:
        next_step = (
            f"Verify inventory inputs and authorize advisory procurement review "
            f"({s.procurement_action.value})."
        )

    review_steps = (
        next_step,
        "No purchase order is placed automatically; explicit coordinator approval is required.",
    )
    return RenderedTemplateContent(
        title=title,
        executive_summary=executive,
        plain_language_explanation=plain,
        technical_explanation=technical,
        why_it_was_flagged=why,
        calculations=calcs,
        thresholds=thresholds,
        constraints=tuple(constraints),
        rejected_alternatives=tuple(rejected),
        recommended_review_steps=review_steps,
    )


def render_network_template(
    inp: NetworkExplanationInput,
    registry: FactRegistry,
    status: ExplanationStatus,
) -> RenderedTemplateContent:
    """Render regional network synthesis across redistribution, procurement, expiry, and risk."""
    snap = inp.snapshot_date
    rs = inp.redistribution_summary
    ps = inp.procurement_summary
    title = f"Regional Network Intelligence Overview ({snap.isoformat()})"

    if status == ExplanationStatus.INSUFFICIENT_EVIDENCE:
        executive = (
            f"Network overview at {snap.isoformat()} has missing summary inputs; only verified "
            "partial facts are shown."
        )
        plain = (
            f"The regional explanation at snapshot {snap.isoformat()} could not assemble both "
            "redistribution and procurement summaries because source summaries were omitted."
        )
        why = "Required network summary evidence was missing from the supplied bundle."
    else:
        red_part = (
            f"Module 03 generated {rs.proposals_generated} transfer proposal(s) covering "
            f"{rs.proposed_transfer_units} units with {rs.unresolved_shortage_units:.1f} "
            f"unresolved shortage units across {rs.receivers_identified} at-risk receiver pair(s)."
            if rs is not None
            else "No redistribution summary supplied."
        )
        proc_part = (
            f"Module 04 reports {ps.reorder_alert_count} active procurement alert(s), "
            f"{ps.emergency_review_count} emergency pre-arrival shortage(s), "
            f"{ps.total_committed_order_units} committed procurement units, and "
            f"{ps.total_conditional_order_units} conditional units pending transfer approval."
            if ps is not None
            else "No procurement summary supplied."
        )
        executive = f"Network summary ({snap.isoformat()}): {red_part} {proc_part}"
        plain = f"Across snapshot {snap.isoformat()}: {red_part} {proc_part}"
        why = (
            "Coordinated multi-facility shortages, pending proposed transfers, and replenishment "
            "needs require regional review."
        )

    at_risk_facs = sorted(
        {f.facility_id for f in inp.forecasts if f.risk_tier in (RiskTier.CRITICAL, RiskTier.HIGH)}
        | ({p.to_facility_id for p in rs.proposals} if rs is not None else set())
        | (
            {
                sug.facility_id
                for sug in ps.suggestions
                if sug.procurement_action
                in (
                    ProcurementAction.ORDER_NOW,
                    ProcurementAction.EMERGENCY_REVIEW_REQUIRED,
                    ProcurementAction.REVIEW_TRANSFERS_BEFORE_ORDER,
                    ProcurementAction.PARTIAL_SUPPLY_AVAILABLE,
                )
            }
            if ps is not None
            else set()
        )
    )
    fac_summary = ", ".join(at_risk_facs) if at_risk_facs else "none flagged in supplied records"
    wastage_total = sum(
        e.total_projected_wastage
        for e in inp.expiry_summaries
        if e.total_projected_wastage is not None
    )
    technical = (
        f"[Network Overview | snapshot={snap.isoformat()}] affected_facilities={fac_summary}; "
        f"redistribution_summary={'present' if rs is not None else 'missing'}; "
        f"procurement_summary={'present' if ps is not None else 'missing'}; "
        f"projected_expiry_wastage_sum={wastage_total:.2f}."
    )

    rejected = []
    if rs is not None:
        rejected = [
            AlternativeExplanation(
                candidate_id=rc.link_id or rc.from_facility_id or rc.batch_id or "CANDIDATE",
                candidate_type="NetworkTransferCandidate",
                rejection_reason=rc.rejection_reason.value,
                detail=rc.detail,
            )
            for rc in rs.rejected_candidates[:10]
        ]
    if not rejected:
        rejected = [
            AlternativeExplanation(
                candidate_id="NONE",
                candidate_type="NoEvaluatedAlternatives",
                rejection_reason="NONE_RECORDED",
                detail="No rejected network transfer alternatives were recorded in inputs.",
            )
        ]

    calcs = (
        CalculationStep(
            name="Network Committed vs Conditional Procurement",
            formula="Sum Scenario B and Scenario C quantities across facility-medicine pairs",
            inputs=f"affected_facilities={fac_summary}",
            output=(
                f"committed={ps.total_committed_order_units}, "
                f"conditional={ps.total_conditional_order_units}"
                if ps is not None
                else "unavailable"
            ),
            fact_refs=_fact_ids_for(
                registry,
                "total_committed_order_units",
                "total_conditional_order_units",
                "proposed_transfer_units",
            ),
            epistemic_category=EpistemicCategory.PROJECTED,
        ),
    )
    thresholds = (
        ThresholdCheck(
            threshold_name="Network Alert & Review Load",
            threshold_rule=(
                "Flags facilities requiring emergency review, transfer review, or data review"
            ),
            observed_or_projected_value=f"affected_facilities={fac_summary}",
            outcome=status.value,
            fact_refs=_fact_ids_for(
                registry,
                "emergency_review_count",
                "data_review_required_count",
                "reorder_alert_count",
            ),
        ),
    )
    review_steps = (
        f"Prioritize review for facilities flagged with shortages or transfers: {fac_summary}.",
        (
            "Decide proposed Module 03 transfers first so approved quantities transition "
            "procurement from Scenario C into Scenario B."
        ),
    )
    return RenderedTemplateContent(
        title=title,
        executive_summary=executive,
        plain_language_explanation=plain,
        technical_explanation=technical,
        why_it_was_flagged=why,
        calculations=calcs,
        thresholds=thresholds,
        constraints=(),
        rejected_alternatives=tuple(rejected),
        recommended_review_steps=review_steps,
    )
