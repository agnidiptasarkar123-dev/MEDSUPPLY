from app.engine.digital_twin.constants import CONSERVATION_TOLERANCE
from app.engine.digital_twin.domain import (
    DeltaAssessment,
    DigitalTwinSimulationResult,
    MetricDelta,
    MetricPolarity,
    ScenarioComparison,
    ScenarioMetrics,
    ScenarioRankingEntry,
)
from app.engine.digital_twin.events import (
    DemandShockEvent,
    FacilityDisruptionEvent,
    InventoryDisruptionEvent,
    ScenarioEvent,
    SupplierDelayEvent,
    TransportDisruptionEvent,
)
from app.engine.digital_twin.validation import DigitalTwinValidationError

METRIC_SPECIFICATIONS: tuple[tuple[str, MetricPolarity, str], ...] = (
    (
        "total_unmet_demand_units",
        MetricPolarity.LOWER_IS_BETTER,
        "Projected cumulative medicine demand units left unsatisfied across the horizon.",
    ),
    (
        "total_unmet_demand_days",
        MetricPolarity.LOWER_IS_BETTER,
        "Calendar days experiencing positive unmet demand anywhere in the network.",
    ),
    (
        "unresolved_shortage_count",
        MetricPolarity.LOWER_IS_BETTER,
        "Number of facility-medicine pairs ending the horizon with unmet demand.",
    ),
    (
        "unresolved_shortage_units",
        MetricPolarity.LOWER_IS_BETTER,
        "Cumulative units short across unresolved facility-medicine pairs.",
    ),
    (
        "stockout_risk_count",
        MetricPolarity.LOWER_IS_BETTER,
        "Count of facility-medicine pairs classified CRITICAL or HIGH stockout risk.",
    ),
    (
        "critical_stockout_count",
        MetricPolarity.LOWER_IS_BETTER,
        "Count of facility-medicine pairs in CRITICAL risk tier.",
    ),
    (
        "high_stockout_count",
        MetricPolarity.LOWER_IS_BETTER,
        "Count of facility-medicine pairs in HIGH risk tier.",
    ),
    (
        "projected_expiry_wastage_units",
        MetricPolarity.LOWER_IS_BETTER,
        "Simulated units expiring unused at end of applicable batch expiry dates.",
    ),
    (
        "at_risk_batch_count",
        MetricPolarity.LOWER_IS_BETTER,
        "Number of simulated batches experiencing positive expiry wastage.",
    ),
    (
        "feasible_redistribution_proposal_count",
        MetricPolarity.HIGHER_IS_BETTER,
        "Candidate transfers satisfying Module 03 donor safety and route feasibility.",
    ),
    (
        "hypothetical_transfer_units",
        MetricPolarity.CONTEXTUAL,
        "Units moved by hypothetical transfers; beneficial only when donor safety holds.",
    ),
    (
        "hypothetical_procurement_units",
        MetricPolarity.CONTEXTUAL,
        "Units ordered under hypothetical procurement intervention assumptions.",
    ),
    (
        "committed_procurement_order_units",
        MetricPolarity.LOWER_IS_BETTER,
        "Module 04 Scenario B committed order units still required under current assumptions.",
    ),
    (
        "conditional_procurement_order_units",
        MetricPolarity.LOWER_IS_BETTER,
        "Module 04 Scenario C conditional procurement order requirement.",
    ),
    (
        "emergency_procurement_review_count",
        MetricPolarity.LOWER_IS_BETTER,
        "Facilities where stockout occurs faster than supplier lead time.",
    ),
    (
        "blocked_route_count",
        MetricPolarity.LOWER_IS_BETTER,
        "Unique directed TransitLinks blocked at some point in the simulation window.",
    ),
    (
        "delayed_delivery_count",
        MetricPolarity.LOWER_IS_BETTER,
        "Confirmed unreceived supplier deliveries delayed under scenario events.",
    ),
)


def compute_safe_percentage_delta(baseline_value: float, scenario_value: float) -> float | None:
    """Compute percentage delta safely returning ``None`` when baseline denominator is zero."""
    if abs(baseline_value) <= CONSERVATION_TOLERANCE:
        return None
    return round(((scenario_value - baseline_value) / abs(baseline_value)) * 100.0, 4)


def assess_metric_delta(
    *,
    baseline_value: float,
    scenario_value: float,
    polarity: MetricPolarity,
) -> DeltaAssessment:
    """Classify delta cleanly into IMPROVED, REGRESSED, UNCHANGED, or CONTEXTUAL_CHANGE."""
    diff = scenario_value - baseline_value
    if abs(diff) <= CONSERVATION_TOLERANCE:
        return DeltaAssessment.UNCHANGED
    if polarity == MetricPolarity.CONTEXTUAL:
        return DeltaAssessment.CONTEXTUAL_CHANGE
    if polarity == MetricPolarity.LOWER_IS_BETTER:
        return DeltaAssessment.IMPROVED if diff < 0.0 else DeltaAssessment.REGRESSED
    return DeltaAssessment.IMPROVED if diff > 0.0 else DeltaAssessment.REGRESSED


def build_scenario_comparison(
    *,
    baseline_metrics: ScenarioMetrics,
    scenario_metrics: ScenarioMetrics,
    ordered_events: tuple[ScenarioEvent, ...],
    affected_facilities: tuple[str, ...],
) -> ScenarioComparison:
    """Compare scenario KPIs against equivalent baseline run from identical snapshot/horizon."""
    if baseline_metrics.snapshot_fingerprint != scenario_metrics.snapshot_fingerprint:
        raise DigitalTwinValidationError(
            "Cannot compare baseline and scenario built from different snapshot fingerprints."
        )
    if (
        baseline_metrics.simulation_start_date != scenario_metrics.simulation_start_date
        or baseline_metrics.simulation_end_date != scenario_metrics.simulation_end_date
    ):
        raise DigitalTwinValidationError(
            "Cannot compare baseline and scenario with mismatched planning windows."
        )

    event_refs = tuple(
        sorted(
            ev.event_id
            for ev in ordered_events
            if isinstance(
                ev,
                DemandShockEvent
                | SupplierDelayEvent
                | FacilityDisruptionEvent
                | TransportDisruptionEvent
                | InventoryDisruptionEvent,
            )
        )
    )

    deltas: list[MetricDelta] = []
    for attr, polarity, desc in METRIC_SPECIFICATIONS:
        b_val = float(getattr(baseline_metrics, attr))
        s_val = float(getattr(scenario_metrics, attr))
        abs_delta = round(s_val - b_val, 6)
        pct_delta = compute_safe_percentage_delta(b_val, s_val)
        assessment = assess_metric_delta(
            baseline_value=b_val,
            scenario_value=s_val,
            polarity=polarity,
        )
        deltas.append(
            MetricDelta(
                metric_name=attr,
                baseline_value=round(b_val, 6),
                scenario_value=round(s_val, 6),
                absolute_delta=abs_delta,
                percentage_delta=pct_delta,
                polarity=polarity,
                assessment=assessment,
                interpretation=f"{desc} ({assessment.value}: delta={abs_delta:+.2f}).",
                affected_facility_references=affected_facilities,
                relevant_event_references=event_refs,
            )
        )

    wastage_avoided = round(
        baseline_metrics.projected_expiry_wastage_units
        - scenario_metrics.projected_expiry_wastage_units,
        6,
    )
    unmet_reduced = round(
        baseline_metrics.total_unmet_demand_units - scenario_metrics.total_unmet_demand_units,
        6,
    )

    if (
        abs(unmet_reduced) <= CONSERVATION_TOLERANCE
        and abs(wastage_avoided) <= CONSERVATION_TOLERANCE
    ):
        headline = "Scenario matches baseline unmet demand and projected expiry wastage."
    elif unmet_reduced > 0.0:
        headline = (
            f"Scenario reduced projected unmet demand by {unmet_reduced:.2f} units "
            f"and shifted wastage delta by {-wastage_avoided:+.2f} units."
        )
    else:
        headline = (
            f"Scenario increased projected unmet demand by {-unmet_reduced:.2f} units "
            f"with {scenario_metrics.unresolved_shortage_count} unresolved shortage pair(s)."
        )

    return ScenarioComparison(
        baseline_metrics=baseline_metrics,
        scenario_metrics=scenario_metrics,
        deltas=tuple(deltas),
        wastage_avoided_units=wastage_avoided,
        unmet_demand_reduced_units=unmet_reduced,
        summary_headline=headline,
    )


def rank_scenario_results(
    results: tuple[DigitalTwinSimulationResult, ...],
) -> tuple[ScenarioRankingEntry, ...]:
    """Rank independent scenario runs deterministically by greatest shortage reduction."""
    if not results:
        raise DigitalTwinValidationError("At least one scenario result is required for ranking.")

    ordered = sorted(
        results,
        key=lambda r: (
            -round(r.comparison.unmet_demand_reduced_units, 6),
            -(
                r.baseline_metrics.unresolved_shortage_count
                - r.scenario_metrics.unresolved_shortage_count
            ),
            -round(r.comparison.wastage_avoided_units, 6),
            round(r.scenario_metrics.total_unmet_demand_units, 6),
            r.scenario_metrics.scenario_id,
        ),
    )
    ranked: list[ScenarioRankingEntry] = []
    for idx, res in enumerate(ordered, start=1):
        ranked.append(
            ScenarioRankingEntry(
                rank=idx,
                scenario_id=res.scenario_metrics.scenario_id,
                scenario_name=res.provenance.scenario_id,
                run_id=res.provenance.run_id,
                unmet_demand_reduction_units=res.comparison.unmet_demand_reduced_units,
                unresolved_shortage_reduction_units=float(
                    res.baseline_metrics.unresolved_shortage_count
                    - res.scenario_metrics.unresolved_shortage_count
                ),
                wastage_avoided_units=res.comparison.wastage_avoided_units,
                total_unmet_demand_units=res.scenario_metrics.total_unmet_demand_units,
                projected_expiry_wastage_units=res.scenario_metrics.projected_expiry_wastage_units,
            )
        )
    return tuple(ranked)
