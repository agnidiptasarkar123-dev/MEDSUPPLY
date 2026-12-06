import math
import statistics
from dataclasses import dataclass

from app.engine.decision_intelligence.domain import EpistemicCategory
from app.engine.forecasting.domain import ConfidenceStatus, RiskTier
from app.engine.network_intelligence.aggregation import SnapshotAggregationIndex
from app.engine.network_intelligence.constants import (
    EvidenceClassification,
    FindingSeverity,
    FindingType,
    ReviewActionCode,
)
from app.engine.network_intelligence.domain import (
    BottleneckFinding,
    HistoricalInventoryObservation,
    NetworkAnalysisConfig,
    NetworkAnalysisSnapshot,
    NetworkEvidenceFact,
    NetworkSourceModule,
    NetworkSourceReference,
    RecurrenceInfo,
)
from app.engine.network_intelligence.explanations import (
    assemble_bottleneck_finding,
    make_evidence_fact,
    make_review_action,
)
from app.engine.network_intelligence.validation import safe_divide


@dataclass(frozen=True, slots=True)
class FacilityAnalysisOutput:
    """Outputs of facility-medicine historical & current risk inspection."""

    findings: tuple[BottleneckFinding, ...]
    historical_stockout_events: int
    historical_unmet_demand_units: float
    recurring_shortage_pairs: int
    current_critical_or_high_risk_pairs: int
    expected_pair_days: int
    observed_pair_days: int
    facilities_with_insufficient_history: tuple[str, ...]
    recurring_pairs: frozenset[tuple[str, str]]
    current_at_risk_pairs: frozenset[tuple[str, str]]
    warnings: tuple[str, ...]


def _inventory_cv(observations: tuple[HistoricalInventoryObservation, ...]) -> float | None:
    if len(observations) < 2:
        return None
    stocks = [float(o.usable_stock) for o in observations]
    mean_s = statistics.fmean(stocks)
    if mean_s <= 0.0:
        return None
    return statistics.stdev(stocks) / mean_s


def analyze_facility_bottlenecks(
    *,
    snapshot: NetworkAnalysisSnapshot,
    index: SnapshotAggregationIndex,
    config: NetworkAnalysisConfig,
) -> FacilityAnalysisOutput:
    """Detect recurring stockouts & missing-history gaps without conflating projections."""
    findings: list[BottleneckFinding] = []
    hist_stockout_events = 0
    hist_unmet_units = 0.0
    recurring_pairs: set[tuple[str, str]] = set()
    current_at_risk_pairs: set[tuple[str, str]] = set()
    insufficient_facs: set[str] = set()
    warnings: list[str] = []

    window = index.main_window
    expected_per_pair = window.days
    expected_pair_days = 0
    observed_pair_days = 0

    for pair in index.all_pairs:
        fac_id, med_id = pair
        obs = index.inv_obs_by_pair.get(pair, ())
        fc = index.forecasts_by_pair.get(pair)
        wf_events = index.workflow_rejections_by_pair.get(pair, ())

        expected_pair_days += expected_per_pair
        valid_periods = len(obs)
        observed_pair_days += min(valid_periods, expected_per_pair)

        stockout_occ = sum(1 for o in obs if o.stockout_status)
        unmet_days = sum(1 for o in obs if o.unmet_demand_units > 0.0)
        shortage_burden = sum(o.unmet_demand_units for o in obs)
        hist_stockout_events += stockout_occ
        hist_unmet_units += shortage_burden

        stockout_freq = safe_divide(float(stockout_occ), float(valid_periods))
        unmet_rate = safe_divide(float(unmet_days), float(valid_periods))
        cov_ratio = min(1.0, valid_periods / expected_per_pair) if expected_per_pair > 0 else 0.0
        inv_cv = _inventory_cv(obs)

        if fc is not None and fc.risk_tier in (RiskTier.CRITICAL, RiskTier.HIGH):
            current_at_risk_pairs.add(pair)

        has_enough_history = (
            valid_periods >= config.min_history_days_for_recurrence
            and cov_ratio >= config.min_coverage_ratio_for_sufficient
        )
        if not has_enough_history:
            insufficient_facs.add(fac_id)

        facts: list[NetworkEvidenceFact] = []
        refs: list[NetworkSourceReference] = []
        pair_warnings: list[str] = []
        as_of = snapshot.metadata.as_of_date

        if valid_periods > 0:
            latest_obs = obs[-1]
            facts.append(
                make_evidence_fact(
                    source_module=NetworkSourceModule.MODULE_01_FORECASTING,
                    source_entity_type="HistoricalInventoryObservation",
                    source_record_id=f"{fac_id}:{med_id}",
                    facility_id=fac_id,
                    medicine_id=med_id,
                    metric_name="valid_observation_periods",
                    display_label="Valid observation periods",
                    typed_value=valid_periods,
                    unit="days",
                    as_of_date=as_of,
                    confidence_status=(
                        ConfidenceStatus.HIGH if has_enough_history else ConfidenceStatus.LOW
                    ),
                    source_path="inventory_observations",
                    epistemic_category=EpistemicCategory.OBSERVED,
                )
            )
            facts.append(
                make_evidence_fact(
                    source_module=NetworkSourceModule.MODULE_01_FORECASTING,
                    source_entity_type="HistoricalInventoryObservation",
                    source_record_id=f"{fac_id}:{med_id}",
                    facility_id=fac_id,
                    medicine_id=med_id,
                    metric_name="stockout_occurrences",
                    display_label="Observed stockout occurrences",
                    typed_value=stockout_occ,
                    unit="events",
                    as_of_date=as_of,
                    confidence_status=(
                        ConfidenceStatus.HIGH if has_enough_history else ConfidenceStatus.LOW
                    ),
                    source_path="inventory_observations",
                    epistemic_category=EpistemicCategory.OBSERVED,
                )
            )
            for item in obs:
                if item.stockout_status or item.unmet_demand_units > 0.0:
                    refs.append(
                        NetworkSourceReference(
                            source_module=NetworkSourceModule.MODULE_01_FORECASTING,
                            entity_type="HistoricalInventoryObservation",
                            record_id=item.source_record_id,
                            observation_date=item.observation_date,
                        )
                    )
            if not refs:
                refs.append(
                    NetworkSourceReference(
                        source_module=NetworkSourceModule.MODULE_01_FORECASTING,
                        entity_type="HistoricalInventoryObservation",
                        record_id=latest_obs.source_record_id,
                        observation_date=latest_obs.observation_date,
                    )
                )

        if fc is not None:
            facts.append(
                make_evidence_fact(
                    source_module=NetworkSourceModule.MODULE_01_FORECASTING,
                    source_entity_type="ForecastResponse",
                    source_record_id=f"{fac_id}:{med_id}",
                    facility_id=fac_id,
                    medicine_id=med_id,
                    metric_name="forecast_risk_tier",
                    display_label="Current projected stockout risk tier",
                    typed_value=fc.risk_tier.value,
                    unit="tier",
                    as_of_date=as_of,
                    confidence_status=fc.confidence_status,
                    source_path="forecasts.risk_tier",
                    epistemic_category=EpistemicCategory.PROJECTED,
                )
            )
            refs.append(
                NetworkSourceReference(
                    source_module=NetworkSourceModule.MODULE_01_FORECASTING,
                    entity_type="ForecastResponse",
                    record_id=f"{fac_id}:{med_id}:{fc.as_of_date.isoformat()}",
                    observation_date=fc.as_of_date,
                )
            )

        is_recurring = has_enough_history and (
            stockout_occ >= config.min_stockout_occurrences_for_recurrence
            or unmet_days >= config.min_unmet_demand_days_for_recurrence
        )

        # Incomplete history with stockout/projected risk -> UNKNOWN finding
        if not has_enough_history and (
            stockout_occ > 0
            or (
                fc is not None
                and fc.risk_tier in (RiskTier.CRITICAL, RiskTier.HIGH, RiskTier.UNKNOWN)
            )
        ):
            missing_days = max(0, expected_per_pair - valid_periods)
            pair_warnings.append(
                f"Incomplete inventory history ({valid_periods}/{expected_per_pair} days, "
                f"missing={missing_days}); cannot assert recurring shortage pattern."
            )
            warnings.extend(pair_warnings)
            conf = (
                fc.confidence_status
                if fc is not None and valid_periods == 0
                else ConfidenceStatus.INSUFFICIENT_DATA
            )
            if conf not in (ConfidenceStatus.LOW, ConfidenceStatus.INSUFFICIENT_DATA):
                conf = ConfidenceStatus.INSUFFICIENT_DATA
            findings.append(
                assemble_bottleneck_finding(
                    finding_type=FindingType.INSUFFICIENT_EVIDENCE_GAP,
                    proposed_severity=FindingSeverity.UNKNOWN,
                    evidence_classification=EvidenceClassification.INSUFFICIENT_EVIDENCE,
                    confidence_status=conf,
                    title=(f"Insufficient shortage observation history at {fac_id} for {med_id}"),
                    summary=(
                        f"Only {valid_periods} of {expected_per_pair} historical inventory "
                        f"records exist (missing={missing_days}). Missing days are not treated as "
                        "zero; recurring shortage status is UNKNOWN pending complete history."
                    ),
                    affected_facility_ids=(fac_id,),
                    affected_medicine_ids=(med_id,),
                    affected_supplier_ids=(),
                    affected_transit_link_ids=(),
                    observation_start_date=window.start_date,
                    observation_end_date=window.end_date,
                    raw_metrics={
                        "valid_observation_periods": valid_periods,
                        "expected_observation_periods": expected_per_pair,
                        "missing_observations": missing_days,
                        "coverage_ratio": round(cov_ratio, 6),
                        "observed_stockout_occurrences": stockout_occ,
                        "shortage_burden_units": round(shortage_burden, 4),
                        "projected_risk_tier": fc.risk_tier.value if fc else None,
                    },
                    recurrence_information=RecurrenceInfo(
                        is_recurring=False,
                        recurrence_count=stockout_occ,
                        minimum_threshold_required=config.min_stockout_occurrences_for_recurrence,
                        observation_periods_with_data=valid_periods,
                        recurrence_rate=stockout_freq,
                        basis="Insufficient historical window coverage; recurrence undetermined.",
                    ),
                    dependency_path=None,
                    contributing_factors=(
                        f"Coverage ratio {cov_ratio:.2f} below "
                        f"{config.min_coverage_ratio_for_sufficient:.2f}",
                    ),
                    evidence_facts=tuple(facts),
                    source_references=tuple(refs),
                    data_quality_warnings=tuple(pair_warnings),
                    recommended_review_actions=(
                        make_review_action(
                            ReviewActionCode.DATA_REVIEW_REQUIRED,
                            f"Improve inventory & stockout logging for ({fac_id}, {med_id}).",
                            requires_data_review=True,
                        ),
                    ),
                    recurrence_score=0.0,
                    impact_score=0.25 if (fc and fc.risk_tier == RiskTier.CRITICAL) else 0.1,
                    dependency_score=0.1,
                    data_completeness_score=cov_ratio,
                    scoring_rationale="Incomplete observation window prevents recurrence scoring.",
                    qualifier="facility_history_gap",
                )
            )
            continue

        if is_recurring:
            recurring_pairs.add(pair)
            freq_val = stockout_freq or 0.0
            unmet_r_val = unmet_rate or 0.0
            recur_count = max(stockout_occ, unmet_days)
            prop_sev = (
                FindingSeverity.CRITICAL
                if (
                    stockout_occ >= max(4, config.min_stockout_occurrences_for_recurrence + 2)
                    or (freq_val >= 0.25 and shortage_burden >= 25.0)
                    or (fc is not None and fc.risk_tier == RiskTier.CRITICAL and stockout_occ >= 3)
                )
                else FindingSeverity.HIGH
                if (stockout_occ >= 3 or shortage_burden >= 15.0)
                else FindingSeverity.MEDIUM
            )
            conf = (
                fc.confidence_status
                if fc is not None and fc.confidence_status == ConfidenceStatus.LOW
                else ConfidenceStatus.HIGH
                if cov_ratio >= 0.90
                else ConfidenceStatus.MEDIUM
            )
            contrib: list[str] = [
                f"{stockout_occ} observed stockout event(s) over {valid_periods} valid days",
                f"{unmet_days} day(s) with unmet demand totaling {shortage_burden:.2f} units",
            ]
            if inv_cv is not None and inv_cv > 0.5:
                contrib.append(f"High historical inventory instability (CV={inv_cv:.2f})")
            if fc is not None and fc.days_of_cover is not None:
                contrib.append(
                    f"Module 01 forward risk={fc.risk_tier.value} (DOC={fc.days_of_cover:.1f}d)"
                )
            if wf_events:
                contrib.append(f"{len(wf_events)} sanitised workflow rejection(s) recorded on pair")
            findings.append(
                assemble_bottleneck_finding(
                    finding_type=FindingType.FACILITY_SHORTAGE_RECURRENCE,
                    proposed_severity=prop_sev,
                    evidence_classification=EvidenceClassification.RECURRING_OBSERVED_PATTERN,
                    confidence_status=conf,
                    title=f"Recurring medicine shortage at {fac_id} for {med_id}",
                    summary=(
                        f"{fac_id} recorded {stockout_occ} historical stockout(s) and "
                        f"{unmet_days} unmet-demand day(s) ({shortage_burden:.2f} unmet units) "
                        f"across {valid_periods} valid days in "
                        f"[{window.start_date.isoformat()}, {window.end_date.isoformat()}]."
                    ),
                    affected_facility_ids=(fac_id,),
                    affected_medicine_ids=(med_id,),
                    affected_supplier_ids=(),
                    affected_transit_link_ids=(),
                    observation_start_date=window.start_date,
                    observation_end_date=window.end_date,
                    raw_metrics={
                        "stockout_frequency": round(freq_val, 6),
                        "unmet_demand_rate": round(unmet_r_val, 6),
                        "shortage_burden_units": round(shortage_burden, 4),
                        "stockout_occurrences": stockout_occ,
                        "unmet_demand_days": unmet_days,
                        "valid_observation_periods": valid_periods,
                        "coverage_ratio": round(cov_ratio, 6),
                        "inventory_cv": round(inv_cv, 6) if inv_cv is not None else None,
                        "current_days_of_cover": fc.days_of_cover if fc else None,
                    },
                    recurrence_information=RecurrenceInfo(
                        is_recurring=True,
                        recurrence_count=recur_count,
                        minimum_threshold_required=config.min_stockout_occurrences_for_recurrence,
                        observation_periods_with_data=valid_periods,
                        recurrence_rate=round(max(freq_val, unmet_r_val), 6),
                        basis="Historical inventory observations exceeding recurrence threshold.",
                    ),
                    dependency_path=None,
                    contributing_factors=tuple(contrib),
                    evidence_facts=tuple(facts),
                    source_references=tuple(refs),
                    data_quality_warnings=tuple(pair_warnings),
                    recommended_review_actions=(
                        make_review_action(
                            ReviewActionCode.REASSESS_SAFETY_STOCK_POLICY,
                            f"Reassess safety-stock & replenishment for ({fac_id}, {med_id}).",
                        ),
                    ),
                    recurrence_score=min(1.0, max(freq_val * 2.0, recur_count / 6.0)),
                    impact_score=min(1.0, math.log1p(shortage_burden) / 6.0 + freq_val * 0.4),
                    dependency_score=0.25 if not wf_events else 0.5,
                    data_completeness_score=cov_ratio,
                    scoring_rationale=(
                        f"Recurring shortage rate={freq_val:.2f}, unmet={shortage_burden:.1f}u."
                    ),
                )
            )

    return FacilityAnalysisOutput(
        findings=tuple(findings),
        historical_stockout_events=hist_stockout_events,
        historical_unmet_demand_units=round(hist_unmet_units, 6),
        recurring_shortage_pairs=len(recurring_pairs),
        current_critical_or_high_risk_pairs=len(current_at_risk_pairs),
        expected_pair_days=expected_pair_days,
        observed_pair_days=observed_pair_days,
        facilities_with_insufficient_history=tuple(sorted(insufficient_facs)),
        recurring_pairs=frozenset(recurring_pairs),
        current_at_risk_pairs=frozenset(current_at_risk_pairs),
        warnings=tuple(sorted(set(warnings))),
    )
