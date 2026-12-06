import statistics

from app.engine.decision_intelligence.domain import EpistemicCategory
from app.engine.forecasting.domain import ConfidenceStatus
from app.engine.network_intelligence.aggregation import SnapshotAggregationIndex
from app.engine.network_intelligence.constants import (
    EvidenceClassification,
    FindingSeverity,
    FindingType,
    ReviewActionCode,
)
from app.engine.network_intelligence.domain import (
    BottleneckFinding,
    NetworkAnalysisConfig,
    NetworkAnalysisSnapshot,
    NetworkSourceModule,
    NetworkSourceReference,
    RecurrenceInfo,
)
from app.engine.network_intelligence.explanations import (
    assemble_bottleneck_finding,
    make_evidence_fact,
    make_review_action,
)
from app.engine.network_intelligence.facility_analysis import FacilityAnalysisOutput
from app.engine.procurement.domain import InboundStatus


def analyze_demand_supply_mismatch(
    *,
    snapshot: NetworkAnalysisSnapshot,
    index: SnapshotAggregationIndex,
    config: NetworkAnalysisConfig,
    facility_output: FacilityAnalysisOutput,
) -> tuple[BottleneckFinding, ...]:
    """Detect sustained demand pressure, replenishment gaps, and demand volatility."""
    findings: list[BottleneckFinding] = []
    as_of = snapshot.metadata.as_of_date
    win = index.main_window

    for pair in index.all_pairs:
        fac_id, med_id = pair
        cons = index.consumption_by_pair.get(pair, ())
        fc = index.forecasts_by_pair.get(pair)
        sugs = index.procurement_suggestions_by_pair.get(pair, ())
        inbounds = index.inbounds_by_pair.get(pair, ())
        inv_obs = index.inv_obs_by_pair.get(pair, ())

        # 1. Historical consumption trend & noise/volatility analysis (min observations guarded)
        if len(cons) >= config.min_demand_trend_observations:
            units = [float(r.units_used) for r in cons]
            mid = len(units) // 2
            first_mean = statistics.fmean(units[:mid]) if mid > 0 else 0.0
            second_mean = statistics.fmean(units[mid:])
            overall_mean = statistics.fmean(units)
            overall_std = statistics.stdev(units) if len(units) >= 2 else 0.0
            cv = overall_std / overall_mean if overall_mean > 0.0 else 0.0
            trend_ratio = second_mean / first_mean if first_mean > 0.0 else 1.0

            # High noise CV without sustained half-to-half trend -> DEMAND_VOLATILITY_EXPOSURE
            if (
                cv >= config.demand_volatility_cv_threshold
                and trend_ratio < config.sustained_demand_pressure_ratio
            ):
                findings.append(
                    assemble_bottleneck_finding(
                        finding_type=FindingType.DEMAND_VOLATILITY_EXPOSURE,
                        proposed_severity=FindingSeverity.LOW,
                        evidence_classification=EvidenceClassification.RECURRING_OBSERVED_PATTERN,
                        confidence_status=ConfidenceStatus.HIGH,
                        title=(f"High demand volatility without drift at ({fac_id}, {med_id})"),
                        summary=(
                            f"Observed consumption over {len(cons)} days exhibits dispersion "
                            f"(CV={cv:.2f} >= {config.demand_volatility_cv_threshold:.2f}) while "
                            f"half-window mean ratio is {trend_ratio:.2f}; safety-stock buffers "
                            "face noisy fluctuation risk."
                        ),
                        affected_facility_ids=(fac_id,),
                        affected_medicine_ids=(med_id,),
                        affected_supplier_ids=(),
                        affected_transit_link_ids=(),
                        observation_start_date=win.start_date,
                        observation_end_date=win.end_date,
                        raw_metrics={
                            "consumption_observations": len(cons),
                            "mean_daily_units": round(overall_mean, 4),
                            "stdev_daily_units": round(overall_std, 4),
                            "demand_cv": round(cv, 6),
                            "half_window_trend_ratio": round(trend_ratio, 6),
                        },
                        recurrence_information=RecurrenceInfo(
                            is_recurring=True,
                            recurrence_count=len(cons),
                            minimum_threshold_required=config.min_demand_trend_observations,
                            observation_periods_with_data=len(cons),
                            recurrence_rate=round(cv, 6),
                            basis="Sample CV over supported historical consumption series.",
                        ),
                        dependency_path=None,
                        contributing_factors=(f"Demand CV={cv:.2f}",),
                        evidence_facts=(
                            make_evidence_fact(
                                source_module=NetworkSourceModule.MODULE_01_FORECASTING,
                                source_entity_type="DailyConsumptionRecord",
                                source_record_id=f"{fac_id}:{med_id}",
                                facility_id=fac_id,
                                medicine_id=med_id,
                                metric_name="demand_cv",
                                display_label="Historical consumption coefficient of variation",
                                typed_value=round(cv, 4),
                                unit="ratio",
                                as_of_date=as_of,
                                confidence_status=ConfidenceStatus.HIGH,
                                source_path="consumption_histories",
                                epistemic_category=EpistemicCategory.OBSERVED,
                            ),
                        ),
                        source_references=(
                            NetworkSourceReference(
                                source_module=NetworkSourceModule.MODULE_01_FORECASTING,
                                entity_type="HistoricalConsumptionSeries",
                                record_id=f"{fac_id}:{med_id}",
                                observation_date=cons[-1].date,
                            ),
                        ),
                        data_quality_warnings=(),
                        recommended_review_actions=(
                            make_review_action(
                                ReviewActionCode.REASSESS_SAFETY_STOCK_POLICY,
                                "Verify statistical safety-stock z-score coverage for "
                                f"({fac_id}, {med_id}).",
                            ),
                        ),
                        recurrence_score=min(1.0, cv),
                        impact_score=0.35,
                        dependency_score=0.2,
                        data_completeness_score=min(1.0, len(cons) / win.days),
                        scoring_rationale=f"Noisy demand dispersion CV={cv:.2f}.",
                    )
                )

            if trend_ratio >= config.sustained_demand_pressure_ratio:
                findings.append(
                    assemble_bottleneck_finding(
                        finding_type=FindingType.SUSTAINED_DEMAND_PRESSURE,
                        proposed_severity=(
                            FindingSeverity.HIGH if trend_ratio >= 1.4 else FindingSeverity.MEDIUM
                        ),
                        evidence_classification=EvidenceClassification.RECURRING_OBSERVED_PATTERN,
                        confidence_status=ConfidenceStatus.HIGH,
                        title=f"Sustained demand pressure at ({fac_id}, {med_id})",
                        summary=(
                            f"Half-window mean consumption rose by ratio={trend_ratio:.2f} "
                            f"({first_mean:.2f} -> {second_mean:.2f} units/day) across {len(cons)} "
                            "historical daily records."
                        ),
                        affected_facility_ids=(fac_id,),
                        affected_medicine_ids=(med_id,),
                        affected_supplier_ids=(),
                        affected_transit_link_ids=(),
                        observation_start_date=win.start_date,
                        observation_end_date=win.end_date,
                        raw_metrics={
                            "consumption_observations": len(cons),
                            "first_half_mean": round(first_mean, 4),
                            "second_half_mean": round(second_mean, 4),
                            "half_window_trend_ratio": round(trend_ratio, 6),
                        },
                        recurrence_information=RecurrenceInfo(
                            is_recurring=True,
                            recurrence_count=len(cons) - mid,
                            minimum_threshold_required=config.min_demand_trend_observations,
                            observation_periods_with_data=len(cons),
                            recurrence_rate=round(min(1.0, trend_ratio - 1.0), 6),
                            basis="Split-half comparison over min_demand_trend_observations.",
                        ),
                        dependency_path=None,
                        contributing_factors=(
                            f"Second-half daily consumption +{(trend_ratio - 1.0) * 100:.1f}%",
                        ),
                        evidence_facts=(
                            make_evidence_fact(
                                source_module=NetworkSourceModule.MODULE_01_FORECASTING,
                                source_entity_type="DailyConsumptionRecord",
                                source_record_id=f"{fac_id}:{med_id}",
                                facility_id=fac_id,
                                medicine_id=med_id,
                                metric_name="half_window_trend_ratio",
                                display_label="Sustained consumption trend ratio",
                                typed_value=round(trend_ratio, 4),
                                unit="ratio",
                                as_of_date=as_of,
                                confidence_status=ConfidenceStatus.HIGH,
                                source_path="consumption_histories",
                                epistemic_category=EpistemicCategory.CALCULATED,
                            ),
                        ),
                        source_references=(
                            NetworkSourceReference(
                                source_module=NetworkSourceModule.MODULE_01_FORECASTING,
                                entity_type="HistoricalConsumptionSeries",
                                record_id=f"{fac_id}:{med_id}",
                                observation_date=cons[-1].date,
                            ),
                        ),
                        data_quality_warnings=(),
                        recommended_review_actions=(
                            make_review_action(
                                ReviewActionCode.REVIEW_DEMAND_SUPPLY_MISMATCH,
                                "Review baseline allocation & supplier capacity for "
                                f"({fac_id}, {med_id}).",
                            ),
                        ),
                        recurrence_score=min(1.0, trend_ratio - 1.0),
                        impact_score=min(1.0, (trend_ratio - 1.0) * 1.5),
                        dependency_score=0.35,
                        data_completeness_score=min(1.0, len(cons) / win.days),
                        scoring_rationale=f"Trend ratio={trend_ratio:.2f} >= threshold.",
                    )
                )

        # 2. Historical or projected demand-supply / replenishment mismatch
        committed_inbound = sum(
            s.quantity
            for s in inbounds
            if s.status
            in (InboundStatus.CONFIRMED, InboundStatus.APPROVED, InboundStatus.IN_TRANSIT)
        )
        uncovered_sugs = [
            s for s in sugs if s.stockout_before_arrival or (s.uncovered_quantity or 0.0) > 0.0
        ]
        is_recurring_shortage = pair in facility_output.recurring_pairs
        low_doc = (
            fc is not None
            and fc.days_of_cover is not None
            and fc.days_of_cover <= config.low_days_of_cover_threshold
        )

        # Recurring gap when unmet days >= threshold + deficit; single episode -> CURRENT
        unmet_obs_days = sum(1 for o in inv_obs if o.unmet_demand_units > 0.0)
        if is_recurring_shortage or (
            len(inv_obs) >= config.min_history_days_for_recurrence
            and unmet_obs_days >= 2
            and uncovered_sugs
        ):
            sup_ids = tuple(
                sorted({s.supplier_id for s in uncovered_sugs if s.supplier_id is not None})
            )
            findings.append(
                assemble_bottleneck_finding(
                    finding_type=FindingType.REPEATED_REPLENISHMENT_GAP,
                    proposed_severity=(
                        FindingSeverity.HIGH if uncovered_sugs else FindingSeverity.MEDIUM
                    ),
                    evidence_classification=EvidenceClassification.RECURRING_OBSERVED_PATTERN,
                    confidence_status=fc.confidence_status if fc else ConfidenceStatus.MEDIUM,
                    title=(f"Repeated replenishment gap & mismatch at ({fac_id}, {med_id})"),
                    summary=(
                        f"Pair ({fac_id}, {med_id}) experienced {unmet_obs_days} day(s) with unmet "
                        f"demand while committed inbound stock totals {committed_inbound} units."
                    ),
                    affected_facility_ids=(fac_id,),
                    affected_medicine_ids=(med_id,),
                    affected_supplier_ids=sup_ids,
                    affected_transit_link_ids=(),
                    observation_start_date=win.start_date,
                    observation_end_date=win.end_date,
                    raw_metrics={
                        "unmet_demand_days": unmet_obs_days,
                        "committed_inbound_units": committed_inbound,
                        "uncovered_procurement_suggestions": len(uncovered_sugs),
                        "current_days_of_cover": fc.days_of_cover if fc else None,
                    },
                    recurrence_information=RecurrenceInfo(
                        is_recurring=True,
                        recurrence_count=unmet_obs_days,
                        minimum_threshold_required=config.min_unmet_demand_days_for_recurrence,
                        observation_periods_with_data=len(inv_obs),
                        recurrence_rate=round(unmet_obs_days / max(1, len(inv_obs)), 6),
                        basis="Multiple observed unmet-demand records paired with supply deficit.",
                    ),
                    dependency_path=None,
                    contributing_factors=(
                        f"Unmet demand days={unmet_obs_days}",
                        f"Committed inbound units={committed_inbound}",
                    ),
                    evidence_facts=(
                        make_evidence_fact(
                            source_module=NetworkSourceModule.MODULE_04_PROCUREMENT,
                            source_entity_type="InboundShipment",
                            source_record_id=f"{fac_id}:{med_id}",
                            facility_id=fac_id,
                            medicine_id=med_id,
                            metric_name="committed_inbound_units",
                            display_label="Committed inbound replenishment",
                            typed_value=committed_inbound,
                            unit="units",
                            as_of_date=as_of,
                            confidence_status=ConfidenceStatus.HIGH,
                            source_path="inbound_shipments",
                            epistemic_category=EpistemicCategory.CONFIRMED,
                        ),
                    ),
                    source_references=tuple(
                        [
                            *(
                                NetworkSourceReference(
                                    source_module=NetworkSourceModule.MODULE_04_PROCUREMENT,
                                    entity_type="ProcurementSuggestion",
                                    record_id=s.suggestion_id,
                                    observation_date=s.as_of_date,
                                )
                                for s in uncovered_sugs
                            ),
                            *(
                                NetworkSourceReference(
                                    source_module=NetworkSourceModule.MODULE_04_PROCUREMENT,
                                    entity_type="InboundShipment",
                                    record_id=ship.inbound_id,
                                    observation_date=ship.expected_arrival_date,
                                )
                                for ship in inbounds
                            ),
                            *(
                                (
                                    NetworkSourceReference(
                                        source_module=NetworkSourceModule.MODULE_01_FORECASTING,
                                        entity_type="ForecastResponse",
                                        record_id=f"{fac_id}:{med_id}:{fc.as_of_date.isoformat()}",
                                        observation_date=fc.as_of_date,
                                    ),
                                )
                                if fc is not None
                                else ()
                            ),
                            *(
                                (
                                    NetworkSourceReference(
                                        source_module=NetworkSourceModule.MODULE_01_FORECASTING,
                                        entity_type="HistoricalInventoryObservation",
                                        record_id=inv_obs[-1].source_record_id,
                                        observation_date=inv_obs[-1].observation_date,
                                    ),
                                )
                                if inv_obs and fc is None and not uncovered_sugs and not inbounds
                                else ()
                            ),
                        ]
                    ),
                    data_quality_warnings=(),
                    recommended_review_actions=(
                        make_review_action(
                            ReviewActionCode.REVIEW_DEMAND_SUPPLY_MISMATCH,
                            f"Review procurement lead times & triggers for ({fac_id}, {med_id}).",
                        ),
                    ),
                    recurrence_score=min(1.0, unmet_obs_days / 5.0),
                    impact_score=0.75 if low_doc else 0.45,
                    dependency_score=0.5 if sup_ids else 0.25,
                    data_completeness_score=min(1.0, len(inv_obs) / win.days) if inv_obs else 0.5,
                    scoring_rationale="Repeated observed unmet demand paired with supply deficit.",
                )
            )
        elif (
            low_doc
            and fc is not None
            and fc.usable_stock == 0
            and len(inv_obs) >= config.min_history_days_for_recurrence
            and unmet_obs_days <= 1
        ):
            # Explicit CURRENT_PROBLEM for current depletion (is_recurring=False)
            findings.append(
                assemble_bottleneck_finding(
                    finding_type=FindingType.DEMAND_SUPPLY_MISMATCH,
                    proposed_severity=FindingSeverity.MEDIUM,
                    evidence_classification=EvidenceClassification.CURRENT_PROBLEM,
                    confidence_status=fc.confidence_status,
                    title=f"Current zero-stock supply deficit at ({fac_id}, {med_id})",
                    summary=(
                        f"Usable stock is depleted (0 units, DOC={fc.days_of_cover or 0.0:.1f}d) "
                        f"with {unmet_obs_days} historical unmet-demand observation(s); flagged "
                        "as a current operational problem, NOT a recurring historical pattern."
                    ),
                    affected_facility_ids=(fac_id,),
                    affected_medicine_ids=(med_id,),
                    affected_supplier_ids=(),
                    affected_transit_link_ids=(),
                    observation_start_date=win.start_date,
                    observation_end_date=win.end_date,
                    raw_metrics={
                        "usable_stock": fc.usable_stock,
                        "unmet_demand_days": unmet_obs_days,
                        "committed_inbound_units": committed_inbound,
                    },
                    recurrence_information=RecurrenceInfo(
                        is_recurring=False,
                        recurrence_count=unmet_obs_days,
                        minimum_threshold_required=config.min_unmet_demand_days_for_recurrence,
                        observation_periods_with_data=len(inv_obs),
                        recurrence_rate=None,
                        basis="Single/current stockout episode; recurrence threshold not met.",
                    ),
                    dependency_path=None,
                    contributing_factors=("Usable stock=0 on as_of_date",),
                    evidence_facts=(
                        make_evidence_fact(
                            source_module=NetworkSourceModule.MODULE_01_FORECASTING,
                            source_entity_type="ForecastResponse",
                            source_record_id=f"{fac_id}:{med_id}",
                            facility_id=fac_id,
                            medicine_id=med_id,
                            metric_name="usable_stock",
                            display_label="Current usable stock",
                            typed_value=fc.usable_stock,
                            unit="units",
                            as_of_date=as_of,
                            confidence_status=fc.confidence_status,
                            source_path="forecasts.usable_stock",
                            epistemic_category=EpistemicCategory.OBSERVED,
                        ),
                    ),
                    source_references=(
                        NetworkSourceReference(
                            source_module=NetworkSourceModule.MODULE_01_FORECASTING,
                            entity_type="ForecastResponse",
                            record_id=f"{fac_id}:{med_id}:{fc.as_of_date.isoformat()}",
                            observation_date=fc.as_of_date,
                        ),
                    ),
                    data_quality_warnings=(),
                    recommended_review_actions=(
                        make_review_action(
                            ReviewActionCode.REVIEW_DEMAND_SUPPLY_MISMATCH,
                            f"Review immediate replenishment for ({fac_id}, {med_id}).",
                        ),
                    ),
                    recurrence_score=0.0,
                    impact_score=0.6,
                    dependency_score=0.25,
                    data_completeness_score=min(1.0, len(inv_obs) / win.days),
                    scoring_rationale="Current zero-stock episode without historical recurrence.",
                )
            )

    return tuple(findings)
