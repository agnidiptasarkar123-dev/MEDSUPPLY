from dataclasses import dataclass

from app.engine.decision_intelligence.domain import EpistemicCategory
from app.engine.expiry.domain import ExpiryRiskTier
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
from app.engine.network_intelligence.validation import safe_divide


@dataclass(frozen=True, slots=True)
class ExpiryAnalysisOutput:
    """Outputs separating observed periodic wastage from forward Module 02 FEFO projections."""

    findings: tuple[BottleneckFinding, ...]
    observed_expiry_events: int
    observed_wastage_units: float
    projected_network_wastage_units: float
    facility_wastage_shares: dict[str, float | None]
    recurring_expiry_hotspot_pairs: int
    single_period_expiry_exposure_pairs: int


def analyze_expiry_hotspots(
    *,
    snapshot: NetworkAnalysisSnapshot,
    index: SnapshotAggregationIndex,
    config: NetworkAnalysisConfig,
) -> ExpiryAnalysisOutput:
    """Detect recurring expiry hotspots & mismatch exposure cleanly separate from projections."""
    findings: list[BottleneckFinding] = []
    as_of = snapshot.metadata.as_of_date
    win = index.main_window

    obs_events = 0
    obs_wastage = 0.0
    recurring_hotspots = 0
    single_exposures = 0

    proj_by_fac: dict[str, float] = {fid: 0.0 for fid in index.sorted_facility_ids}
    total_proj_wastage = 0.0
    for (fac_id, _med_id), summary in index.expiry_summaries_by_pair.items():
        if summary.total_projected_wastage is not None:
            proj_by_fac[fac_id] = proj_by_fac.get(fac_id, 0.0) + summary.total_projected_wastage
            total_proj_wastage += summary.total_projected_wastage

    fac_wastage_shares: dict[str, float | None] = {
        fid: (
            round(share, 6)
            if (share := safe_divide(proj_by_fac[fid], total_proj_wastage)) is not None
            else None
        )
        for fid in index.sorted_facility_ids
    }

    shortage_facs_by_med: dict[str, list[str]] = {}
    for (fac_id, med_id), fc in index.forecasts_by_pair.items():
        if fc.risk_tier in (RiskTier.CRITICAL, RiskTier.HIGH):
            shortage_facs_by_med.setdefault(med_id, []).append(fac_id)

    for pair in index.all_pairs:
        fac_id, med_id = pair
        e_obs = index.expiry_obs_by_pair.get(pair, ())
        exp_sum = index.expiry_summaries_by_pair.get(pair)
        positive_obs = [e for e in e_obs if e.observed_wastage_units > 0.0]
        obs_events += len(positive_obs)
        obs_pair_total = sum(e.observed_wastage_units for e in positive_obs)
        obs_wastage += obs_pair_total

        proj_val = (
            exp_sum.total_projected_wastage
            if exp_sum is not None and exp_sum.total_projected_wastage is not None
            else None
        )
        fac_share = fac_wastage_shares.get(fac_id)
        shortage_peers = sorted(f for f in shortage_facs_by_med.get(med_id, []) if f != fac_id)

        # Case 1: Recurring observed wastage pattern across >= min_expiry_periods_for_hotspot
        if len(positive_obs) >= config.min_expiry_periods_for_hotspot:
            recurring_hotspots += 1
            sev = (
                FindingSeverity.HIGH
                if (
                    obs_pair_total >= 40.0
                    or (fac_share is not None and fac_share >= config.high_wastage_share_threshold)
                )
                else FindingSeverity.MEDIUM
            )
            findings.append(
                assemble_bottleneck_finding(
                    finding_type=FindingType.EXPIRY_WASTAGE_HOTSPOT,
                    proposed_severity=sev,
                    evidence_classification=EvidenceClassification.RECURRING_OBSERVED_PATTERN,
                    confidence_status=ConfidenceStatus.HIGH,
                    title=f"Recurring observed expiry wastage hotspot at ({fac_id}, {med_id})",
                    summary=(
                        f"{len(positive_obs)} observed expiry wastage event(s) totaling "
                        f"{obs_pair_total:.2f} units occurred at {fac_id} for {med_id} inside "
                        f"[{win.start_date.isoformat()}, {win.end_date.isoformat()}]."
                    ),
                    affected_facility_ids=(fac_id,),
                    affected_medicine_ids=(med_id,),
                    affected_supplier_ids=(),
                    affected_transit_link_ids=(),
                    observation_start_date=win.start_date,
                    observation_end_date=win.end_date,
                    raw_metrics={
                        "observed_expiry_events": len(positive_obs),
                        "observed_wastage_units": round(obs_pair_total, 4),
                        "projected_wastage_units": proj_val,
                        "facility_wastage_share": fac_share,
                        "shortage_peer_facilities_count": len(shortage_peers),
                    },
                    recurrence_information=RecurrenceInfo(
                        is_recurring=True,
                        recurrence_count=len(positive_obs),
                        minimum_threshold_required=config.min_expiry_periods_for_hotspot,
                        observation_periods_with_data=len(e_obs),
                        recurrence_rate=round(len(positive_obs) / max(1, len(e_obs)), 6),
                        basis="Multiple observed ExpiryObservationRecord wastage occurrences.",
                    ),
                    dependency_path=None,
                    contributing_factors=(
                        f"{len(positive_obs)} observed wastage events in analysis window",
                        *(
                            (f"Shortage peers for {med_id}: {', '.join(shortage_peers)}",)
                            if shortage_peers
                            else ()
                        ),
                    ),
                    evidence_facts=(
                        make_evidence_fact(
                            source_module=NetworkSourceModule.MODULE_02_EXPIRY,
                            source_entity_type="ExpiryObservationRecord",
                            source_record_id=f"{fac_id}:{med_id}",
                            facility_id=fac_id,
                            medicine_id=med_id,
                            metric_name="observed_wastage_units",
                            display_label="Observed expiry wastage units",
                            typed_value=round(obs_pair_total, 4),
                            unit="units",
                            as_of_date=as_of,
                            confidence_status=ConfidenceStatus.HIGH,
                            source_path="expiry_observations.observed_wastage_units",
                            epistemic_category=EpistemicCategory.OBSERVED,
                        ),
                    ),
                    source_references=tuple(
                        NetworkSourceReference(
                            source_module=NetworkSourceModule.MODULE_02_EXPIRY,
                            entity_type="ExpiryObservationRecord",
                            record_id=eo.source_record_id,
                            observation_date=eo.observation_date,
                        )
                        for eo in positive_obs
                    ),
                    data_quality_warnings=(),
                    recommended_review_actions=(
                        make_review_action(
                            ReviewActionCode.REVIEW_EXPIRY_ALLOCATIONS,
                            f"Review replenishment & transfers for ({fac_id}, {med_id}).",
                        ),
                    ),
                    recurrence_score=min(1.0, len(positive_obs) / 4.0),
                    impact_score=min(1.0, obs_pair_total / 100.0),
                    dependency_score=0.4 if shortage_peers else 0.2,
                    data_completeness_score=1.0,
                    scoring_rationale=(
                        f"Observed wastage={obs_pair_total:.1f}u over {len(positive_obs)} events."
                    ),
                )
            )
        # Case 2: Forward Module 02 projection only — NEVER labelled observed wastage or recurring
        elif exp_sum is not None and (
            (proj_val is not None and proj_val > 0.0)
            or exp_sum.overall_expiry_status == ExpiryRiskTier.UNKNOWN
        ):
            is_unknown = exp_sum.overall_expiry_status == ExpiryRiskTier.UNKNOWN
            if proj_val is not None and proj_val > 0.0:
                single_exposures += 1
            findings.append(
                assemble_bottleneck_finding(
                    finding_type=(
                        FindingType.INSUFFICIENT_EVIDENCE_GAP
                        if is_unknown
                        else FindingType.EXPIRY_WASTAGE_HOTSPOT
                    ),
                    proposed_severity=(
                        FindingSeverity.UNKNOWN
                        if is_unknown
                        else FindingSeverity.LOW
                        if not shortage_peers
                        else FindingSeverity.MEDIUM
                    ),
                    evidence_classification=(
                        EvidenceClassification.INSUFFICIENT_EVIDENCE
                        if is_unknown
                        else EvidenceClassification.CURRENT_PROBLEM
                    ),
                    confidence_status=exp_sum.confidence_status,
                    title=(
                        f"Projected expiry exposure (not observed) at ({fac_id}, {med_id})"
                        if not is_unknown
                        else f"Unknown future expiry projection at ({fac_id}, {med_id})"
                    ),
                    summary=(
                        f"Module 02 projects {proj_val or 0.0:.2f}u future FEFO wastage for "
                        f"({fac_id}, {med_id}) (status={exp_sum.overall_expiry_status.value}). "
                        "Forward projected exposure only, not observed wastage or recurrence."
                        if not is_unknown
                        else f"Module 02 expiry projection for ({fac_id}, {med_id}) is UNKNOWN."
                    ),
                    affected_facility_ids=(fac_id,),
                    affected_medicine_ids=(med_id,),
                    affected_supplier_ids=(),
                    affected_transit_link_ids=(),
                    observation_start_date=win.start_date,
                    observation_end_date=win.end_date,
                    raw_metrics={
                        "observed_expiry_events": len(positive_obs),
                        "observed_wastage_units": round(obs_pair_total, 4),
                        "projected_wastage_units": proj_val,
                        "facility_wastage_share": fac_share,
                        "projected_not_observed": True,
                        "shortage_peer_facilities_count": len(shortage_peers),
                    },
                    recurrence_information=RecurrenceInfo(
                        is_recurring=False,
                        recurrence_count=len(positive_obs),
                        minimum_threshold_required=config.min_expiry_periods_for_hotspot,
                        observation_periods_with_data=len(e_obs),
                        recurrence_rate=None,
                        basis="Single-period M02 projection; not a recurring observed hotspot.",
                    ),
                    dependency_path=None,
                    contributing_factors=(
                        f"Module 02 expiry_status={exp_sum.overall_expiry_status.value}",
                        *(
                            (f"Concurrent shortage facility peers: {', '.join(shortage_peers)}",)
                            if shortage_peers
                            else ()
                        ),
                    ),
                    evidence_facts=(
                        make_evidence_fact(
                            source_module=NetworkSourceModule.MODULE_02_EXPIRY,
                            source_entity_type="FacilityMedicineExpirySummary",
                            source_record_id=f"{fac_id}:{med_id}",
                            facility_id=fac_id,
                            medicine_id=med_id,
                            metric_name="projected_wastage_units",
                            display_label="Module 02 projected expiry wastage",
                            typed_value=proj_val,
                            unit="units",
                            as_of_date=as_of,
                            confidence_status=exp_sum.confidence_status,
                            source_path="expiry_summaries.total_projected_wastage",
                            epistemic_category=EpistemicCategory.PROJECTED,
                        ),
                    ),
                    source_references=(
                        NetworkSourceReference(
                            source_module=NetworkSourceModule.MODULE_02_EXPIRY,
                            entity_type="FacilityMedicineExpirySummary",
                            record_id=f"{fac_id}:{med_id}:{exp_sum.as_of_date.isoformat()}",
                            observation_date=exp_sum.as_of_date,
                        ),
                    ),
                    data_quality_warnings=exp_sum.data_quality_warnings,
                    recommended_review_actions=(
                        make_review_action(
                            ReviewActionCode.REVIEW_EXPIRY_ALLOCATIONS,
                            f"Review forward expiry & redistribution for ({fac_id}, {med_id}).",
                            requires_data_review=is_unknown,
                        ),
                    ),
                    recurrence_score=0.0,
                    impact_score=0.0 if proj_val is None else min(1.0, proj_val / 100.0),
                    dependency_score=0.35 if shortage_peers else 0.15,
                    data_completeness_score=0.5 if is_unknown else 0.85,
                    scoring_rationale="Single-period forward Module 02 FEFO projection.",
                    qualifier="projected_only",
                )
            )

    return ExpiryAnalysisOutput(
        findings=tuple(findings),
        observed_expiry_events=obs_events,
        observed_wastage_units=round(obs_wastage, 6),
        projected_network_wastage_units=round(total_proj_wastage, 6),
        facility_wastage_shares=fac_wastage_shares,
        recurring_expiry_hotspot_pairs=recurring_hotspots,
        single_period_expiry_exposure_pairs=single_exposures,
    )
