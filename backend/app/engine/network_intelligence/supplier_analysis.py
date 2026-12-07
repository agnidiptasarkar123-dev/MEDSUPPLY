import statistics
from dataclasses import dataclass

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


@dataclass(frozen=True, slots=True)
class SupplierAnalysisOutput:
    """Outputs of medicine supplier concentration, dependency, and delay checks."""

    findings: tuple[BottleneckFinding, ...]
    medicines_with_suppliers: int
    single_supplier_medicines: tuple[str, ...]
    high_concentration_medicines: tuple[str, ...]
    unknown_hhi_medicines: tuple[str, ...]
    hhi_by_medicine: dict[str, float | None]
    repeated_delay_supplier_ids: tuple[str, ...]
    long_lead_time_supplier_ids: tuple[str, ...]
    warnings: tuple[str, ...]


def analyze_supplier_dependencies(
    *,
    snapshot: NetworkAnalysisSnapshot,
    index: SnapshotAggregationIndex,
    config: NetworkAnalysisConfig,
) -> SupplierAnalysisOutput:
    """Detect single-supplier structures, HHI concentration, and verified delay patterns."""
    findings: list[BottleneckFinding] = []
    single_sup_meds: list[str] = []
    high_conc_meds: list[str] = []
    unknown_hhi_meds: list[str] = []
    hhi_by_medicine: dict[str, float | None] = {}
    repeated_delay_sups: list[str] = []
    long_lt_sups: list[str] = []
    warnings: list[str] = []

    as_of = snapshot.metadata.as_of_date
    win = index.main_window
    medicines_with_sup = 0

    for med_id in index.sorted_medicine_ids:
        sup_opts = index.suppliers_by_medicine.get(med_id, ())
        shares = index.shares_by_medicine.get(med_id, ())

        if not sup_opts:
            hhi_by_medicine[med_id] = None
            unknown_hhi_meds.append(med_id)
            warnings.append(f"Medicine {med_id} has zero registered suppliers in snapshot.")
            findings.append(
                assemble_bottleneck_finding(
                    finding_type=FindingType.INSUFFICIENT_SUPPLIER_HISTORY,
                    proposed_severity=FindingSeverity.UNKNOWN,
                    evidence_classification=EvidenceClassification.INSUFFICIENT_EVIDENCE,
                    confidence_status=ConfidenceStatus.INSUFFICIENT_DATA,
                    title=f"No supplier options or supply-share history for {med_id}",
                    summary=(
                        f"Medicine {med_id} has no SupplierOption records; procurement redundancy "
                        "and supplier concentration HHI are UNKNOWN."
                    ),
                    affected_facility_ids=(),
                    affected_medicine_ids=(med_id,),
                    affected_supplier_ids=(),
                    affected_transit_link_ids=(),
                    observation_start_date=win.start_date,
                    observation_end_date=win.end_date,
                    raw_metrics={"supplier_count": 0, "hhi": None},
                    recurrence_information=RecurrenceInfo(
                        is_recurring=False,
                        recurrence_count=0,
                        minimum_threshold_required=config.min_supplier_delivery_observations,
                        observation_periods_with_data=0,
                        recurrence_rate=None,
                        basis="No supplier metadata or share history present.",
                    ),
                    dependency_path=None,
                    contributing_factors=("Zero SupplierOption entries registered",),
                    evidence_facts=(),
                    source_references=(
                        NetworkSourceReference(
                            source_module=NetworkSourceModule.MODULE_04_PROCUREMENT,
                            entity_type="MedicineCatalog",
                            record_id=med_id,
                        ),
                    ),
                    data_quality_warnings=(f"Missing supplier configuration for {med_id}.",),
                    recommended_review_actions=(
                        make_review_action(
                            ReviewActionCode.DATA_REVIEW_REQUIRED,
                            f"Verify supplier catalog & historical data for {med_id}.",
                            requires_data_review=True,
                        ),
                    ),
                    recurrence_score=0.0,
                    impact_score=0.2,
                    dependency_score=0.2,
                    data_completeness_score=0.0,
                    scoring_rationale="Missing supplier configuration yields UNKNOWN finding.",
                )
            )
            continue

        medicines_with_sup += 1
        sup_ids = tuple(s.supplier_id for s in sup_opts)

        # Single-supplier structural dependency (never implies supplier unreliability)
        if len(sup_opts) == 1:
            single_sup_meds.append(med_id)
            sole = sup_opts[0]
            facts = (
                make_evidence_fact(
                    source_module=NetworkSourceModule.MODULE_04_PROCUREMENT,
                    source_entity_type="SupplierOption",
                    source_record_id=sole.supplier_id,
                    facility_id="NETWORK",
                    medicine_id=med_id,
                    metric_name="eligible_supplier_count",
                    display_label="Eligible supplier count",
                    typed_value=1,
                    unit="suppliers",
                    as_of_date=as_of,
                    confidence_status=ConfidenceStatus.HIGH,
                    source_path="suppliers",
                    epistemic_category=EpistemicCategory.CALCULATED,
                ),
            )
            refs = (
                NetworkSourceReference(
                    source_module=NetworkSourceModule.MODULE_04_PROCUREMENT,
                    entity_type="SupplierOption",
                    record_id=sole.supplier_id,
                ),
            )
            findings.append(
                assemble_bottleneck_finding(
                    finding_type=FindingType.SINGLE_SUPPLIER_DEPENDENCY,
                    proposed_severity=FindingSeverity.STRUCTURAL_ONLY,
                    evidence_classification=EvidenceClassification.STRUCTURAL_VULNERABILITY,
                    confidence_status=ConfidenceStatus.HIGH,
                    title=f"Single-supplier dependency for {med_id} ({sole.supplier_id})",
                    summary=(
                        f"Only one configured SupplierOption ({sole.supplier_id}) supplies "
                        f"{med_id} (lead_time={sole.lead_time_days}d). Represents structural "
                        "concentration, not evidence of past supplier failure."
                    ),
                    affected_facility_ids=(),
                    affected_medicine_ids=(med_id,),
                    affected_supplier_ids=(sole.supplier_id,),
                    affected_transit_link_ids=(),
                    observation_start_date=win.start_date,
                    observation_end_date=win.end_date,
                    raw_metrics={
                        "supplier_count": 1,
                        "lead_time_days": sole.lead_time_days,
                        "hhi": round(sum(s.supply_share**2 for s in shares), 6) if shares else None,
                    },
                    recurrence_information=RecurrenceInfo(
                        is_recurring=False,
                        recurrence_count=0,
                        minimum_threshold_required=config.min_supplier_delay_occurrences,
                        observation_periods_with_data=len(
                            index.deliveries_by_supplier.get(sole.supplier_id, ())
                        ),
                        recurrence_rate=None,
                        basis="Structural graph/catalog property; not a repeated failure claim.",
                    ),
                    dependency_path=None,
                    contributing_factors=(
                        f"Single active SupplierOption {sole.supplier_id} for {med_id}",
                    ),
                    evidence_facts=facts,
                    source_references=refs,
                    data_quality_warnings=(),
                    recommended_review_actions=(
                        make_review_action(
                            ReviewActionCode.REVIEW_ADDITIONAL_SUPPLIER,
                            f"Review adding a secondary qualified supplier for {med_id}.",
                        ),
                    ),
                    recurrence_score=0.0,
                    impact_score=0.5,
                    dependency_score=1.0,
                    data_completeness_score=1.0,
                    scoring_rationale="100% structural source reliance on a single supplier.",
                )
            )

        # HHI computation ONLY from explicit comparable supply shares
        if shares:
            hhi = round(sum(s.supply_share**2 for s in shares), 6)
            hhi_by_medicine[med_id] = hhi
            if hhi >= config.high_hhi_threshold:
                high_conc_meds.append(med_id)
            if hhi >= config.high_hhi_threshold and len(sup_opts) > 1:
                sev = (
                    FindingSeverity.HIGH
                    if hhi >= config.critical_hhi_threshold
                    else FindingSeverity.MEDIUM
                )
                dominant = max(shares, key=lambda x: (x.supply_share, x.supplier_id))
                facts_hhi = tuple(
                    make_evidence_fact(
                        source_module=NetworkSourceModule.MODULE_04_PROCUREMENT,
                        source_entity_type="SupplierSupplyShareRecord",
                        source_record_id=sh.share_id,
                        facility_id="NETWORK",
                        medicine_id=med_id,
                        metric_name=f"supply_share_{sh.supplier_id}",
                        display_label=f"Historical supply share for {sh.supplier_id}",
                        typed_value=sh.supply_share,
                        unit="share_0_to_1",
                        as_of_date=as_of,
                        confidence_status=ConfidenceStatus.HIGH,
                        source_path="supplier_shares.supply_share",
                        epistemic_category=EpistemicCategory.OBSERVED,
                    )
                    for sh in shares
                )
                refs_hhi = tuple(
                    NetworkSourceReference(
                        source_module=NetworkSourceModule.MODULE_04_PROCUREMENT,
                        entity_type="SupplierSupplyShareRecord",
                        record_id=sh.source_record_id,
                        observation_date=sh.observation_end_date,
                    )
                    for sh in shares
                )
                findings.append(
                    assemble_bottleneck_finding(
                        finding_type=FindingType.HIGH_SUPPLIER_CONCENTRATION,
                        proposed_severity=sev,
                        evidence_classification=EvidenceClassification.STRUCTURAL_VULNERABILITY,
                        confidence_status=ConfidenceStatus.HIGH,
                        title=f"High supplier concentration (HHI={hhi:.3f}) for {med_id}",
                        summary=(
                            f"Comparable shares across {len(shares)} supplier(s) for {med_id} "
                            f"yield HHI={hhi:.3f} (threshold={config.high_hhi_threshold:.2f}); "
                            f"{dominant.supplier_id} holds {dominant.supply_share:.1%}."
                        ),
                        affected_facility_ids=(),
                        affected_medicine_ids=(med_id,),
                        affected_supplier_ids=tuple(sh.supplier_id for sh in shares),
                        affected_transit_link_ids=(),
                        observation_start_date=win.start_date,
                        observation_end_date=win.end_date,
                        raw_metrics={
                            "hhi": hhi,
                            "hhi_scale": "0_to_1",
                            "supplier_count_with_shares": len(shares),
                            "dominant_supplier_id": dominant.supplier_id,
                            "dominant_share": dominant.supply_share,
                        },
                        recurrence_information=RecurrenceInfo(
                            is_recurring=False,
                            recurrence_count=0,
                            minimum_threshold_required=1,
                            observation_periods_with_data=len(shares),
                            recurrence_rate=None,
                            basis="Period-level HHI computed from comparable share data.",
                        ),
                        dependency_path=None,
                        contributing_factors=(
                            f"HHI={hhi:.3f} >= {config.high_hhi_threshold:.2f}",
                            f"Dominant supplier {dominant.supplier_id} "
                            f"share={dominant.supply_share:.2f}",
                        ),
                        evidence_facts=facts_hhi,
                        source_references=refs_hhi,
                        data_quality_warnings=(),
                        recommended_review_actions=(
                            make_review_action(
                                ReviewActionCode.REVIEW_ADDITIONAL_SUPPLIER,
                                f"Review order allocation balance for {med_id}.",
                            ),
                        ),
                        recurrence_score=0.0,
                        impact_score=min(1.0, hhi),
                        dependency_score=min(1.0, hhi),
                        data_completeness_score=1.0,
                        scoring_rationale=f"Computed verified HHI={hhi:.3f} on [0, 1] scale.",
                    )
                )
        else:
            hhi_by_medicine[med_id] = None
            unknown_hhi_meds.append(med_id)
            warnings.append(
                f"Comparable supply-share history unavailable for {med_id}; HHI marked UNKNOWN."
            )
            findings.append(
                assemble_bottleneck_finding(
                    finding_type=FindingType.INSUFFICIENT_SUPPLIER_HISTORY,
                    proposed_severity=FindingSeverity.UNKNOWN,
                    evidence_classification=EvidenceClassification.INSUFFICIENT_EVIDENCE,
                    confidence_status=ConfidenceStatus.INSUFFICIENT_DATA,
                    title=f"Historical supplier concentration UNKNOWN for {med_id}",
                    summary=(
                        f"{len(sup_opts)} supplier option(s) exist for {med_id}, but comparable "
                        "historical supply-share records are absent. HHI is not estimated "
                        "from supplier counts alone."
                    ),
                    affected_facility_ids=(),
                    affected_medicine_ids=(med_id,),
                    affected_supplier_ids=sup_ids,
                    affected_transit_link_ids=(),
                    observation_start_date=win.start_date,
                    observation_end_date=win.end_date,
                    raw_metrics={"supplier_count": len(sup_opts), "hhi": None},
                    recurrence_information=RecurrenceInfo(
                        is_recurring=False,
                        recurrence_count=0,
                        minimum_threshold_required=config.min_supplier_delivery_observations,
                        observation_periods_with_data=0,
                        recurrence_rate=None,
                        basis="No comparable SupplierSupplyShareRecord records provided.",
                    ),
                    dependency_path=None,
                    contributing_factors=("Missing SupplierSupplyShareRecord entries",),
                    evidence_facts=(),
                    source_references=tuple(
                        NetworkSourceReference(
                            source_module=NetworkSourceModule.MODULE_04_PROCUREMENT,
                            entity_type="SupplierOption",
                            record_id=sid,
                        )
                        for sid in sup_ids
                    ),
                    data_quality_warnings=(
                        f"Missing comparable historical supply shares for {med_id}.",
                    ),
                    recommended_review_actions=(
                        make_review_action(
                            ReviewActionCode.DATA_REVIEW_REQUIRED,
                            f"Collect comparable historical supply volume shares for {med_id}.",
                            requires_data_review=True,
                        ),
                    ),
                    recurrence_score=0.0,
                    impact_score=0.1,
                    dependency_score=0.2,
                    data_completeness_score=0.0,
                    scoring_rationale="HHI omitted rather than fabricated without share data.",
                )
            )

    # Supplier-level delay pattern & long lead time evaluation
    for sup_id in sorted(index.suppliers_by_id):
        sup = index.suppliers_by_id[sup_id]
        delivs = index.deliveries_by_supplier.get(sup_id, ())
        delayed = [d for d in delivs if d.delay_days >= config.significant_delay_days_threshold]

        if sup.lead_time_days >= config.long_lead_time_days_threshold:
            long_lt_sups.append(sup_id)
            findings.append(
                assemble_bottleneck_finding(
                    finding_type=FindingType.LONG_SUPPLIER_LEAD_TIME,
                    proposed_severity=FindingSeverity.STRUCTURAL_ONLY,
                    evidence_classification=EvidenceClassification.STRUCTURAL_VULNERABILITY,
                    confidence_status=ConfidenceStatus.HIGH,
                    title=f"Long nominal lead time ({sup.lead_time_days}d) for {sup_id}",
                    summary=(
                        f"Supplier {sup_id} has configured lead_time={sup.lead_time_days} days for "
                        f"{sup.medicine_id}. Long lead time elevates pipeline transit exposure but "
                        "does not by itself imply supplier unreliability or delivery failure."
                    ),
                    affected_facility_ids=(),
                    affected_medicine_ids=(sup.medicine_id,),
                    affected_supplier_ids=(sup_id,),
                    affected_transit_link_ids=(),
                    observation_start_date=win.start_date,
                    observation_end_date=win.end_date,
                    raw_metrics={
                        "lead_time_days": sup.lead_time_days,
                        "delivery_observations": len(delivs),
                        "delayed_observations": len(delayed),
                    },
                    recurrence_information=RecurrenceInfo(
                        is_recurring=False,
                        recurrence_count=0,
                        minimum_threshold_required=config.min_supplier_delay_occurrences,
                        observation_periods_with_data=len(delivs),
                        recurrence_rate=None,
                        basis="Nominal configured supplier lead time; distinct from delays.",
                    ),
                    dependency_path=None,
                    contributing_factors=(
                        f"Configured lead_time_days={sup.lead_time_days} >= "
                        f"{config.long_lead_time_days_threshold}",
                    ),
                    evidence_facts=(
                        make_evidence_fact(
                            source_module=NetworkSourceModule.MODULE_04_PROCUREMENT,
                            source_entity_type="SupplierOption",
                            source_record_id=sup_id,
                            facility_id="NETWORK",
                            medicine_id=sup.medicine_id,
                            metric_name="lead_time_days",
                            display_label="Supplier configured lead time",
                            typed_value=sup.lead_time_days,
                            unit="days",
                            as_of_date=as_of,
                            confidence_status=ConfidenceStatus.HIGH,
                            source_path="suppliers.lead_time_days",
                            epistemic_category=EpistemicCategory.OBSERVED,
                        ),
                    ),
                    source_references=(
                        NetworkSourceReference(
                            source_module=NetworkSourceModule.MODULE_04_PROCUREMENT,
                            entity_type="SupplierOption",
                            record_id=sup_id,
                        ),
                    ),
                    data_quality_warnings=(),
                    recommended_review_actions=(
                        make_review_action(
                            ReviewActionCode.REASSESS_SAFETY_STOCK_POLICY,
                            f"Verify reorder point & lead-time buffer for {sup.medicine_id}.",
                        ),
                    ),
                    recurrence_score=0.0,
                    impact_score=min(1.0, sup.lead_time_days / 30.0),
                    dependency_score=0.4,
                    data_completeness_score=1.0,
                    scoring_rationale=(
                        "Structural lead-time exposure without assuming unreliability."
                    ),
                )
            )

        # Repeated supplier delays require BOTH min deliveries and min delayed records
        if (
            len(delivs) >= config.min_supplier_delivery_observations
            and len(delayed) >= config.min_supplier_delay_occurrences
        ):
            repeated_delay_sups.append(sup_id)
            delay_rate = len(delayed) / len(delivs)
            avg_delay = statistics.fmean(d.delay_days for d in delivs)
            delay_std = (
                statistics.stdev(float(d.delay_days) for d in delivs) if len(delivs) >= 2 else 0.0
            )
            sev = (
                FindingSeverity.HIGH
                if (len(delayed) >= 3 and avg_delay >= 4.0)
                else FindingSeverity.MEDIUM
            )
            findings.append(
                assemble_bottleneck_finding(
                    finding_type=FindingType.SUPPLIER_DELAY_PATTERN,
                    proposed_severity=sev,
                    evidence_classification=EvidenceClassification.RECURRING_OBSERVED_PATTERN,
                    confidence_status=ConfidenceStatus.HIGH,
                    title=f"Repeated supplier delivery delays for {sup_id} ({sup.medicine_id})",
                    summary=(
                        f"{len(delayed)} of {len(delivs)} deliveries from {sup_id} for "
                        f"{sup.medicine_id} were delayed >= "
                        f"{config.significant_delay_days_threshold}d "
                        f"(mean delay={avg_delay:.2f}d, stdev={delay_std:.2f}d)."
                    ),
                    affected_facility_ids=tuple(sorted({d.facility_id for d in delayed})),
                    affected_medicine_ids=(sup.medicine_id,),
                    affected_supplier_ids=(sup_id,),
                    affected_transit_link_ids=(),
                    observation_start_date=win.start_date,
                    observation_end_date=win.end_date,
                    raw_metrics={
                        "delivery_observations": len(delivs),
                        "delayed_observations": len(delayed),
                        "delay_rate": round(delay_rate, 6),
                        "mean_delay_days": round(avg_delay, 4),
                        "delay_stdev_days": round(delay_std, 4),
                    },
                    recurrence_information=RecurrenceInfo(
                        is_recurring=True,
                        recurrence_count=len(delayed),
                        minimum_threshold_required=config.min_supplier_delay_occurrences,
                        observation_periods_with_data=len(delivs),
                        recurrence_rate=round(delay_rate, 6),
                        basis="Multiple observed late supplier deliveries across supported rows.",
                    ),
                    dependency_path=None,
                    contributing_factors=(
                        f"{len(delayed)}/{len(delivs)} deliveries delayed >= "
                        f"{config.significant_delay_days_threshold}d",
                    ),
                    evidence_facts=(
                        make_evidence_fact(
                            source_module=NetworkSourceModule.MODULE_04_PROCUREMENT,
                            source_entity_type="SupplierDeliveryObservation",
                            source_record_id=sup_id,
                            facility_id="NETWORK",
                            medicine_id=sup.medicine_id,
                            metric_name="delayed_deliveries_count",
                            display_label="Delayed supplier deliveries count",
                            typed_value=len(delayed),
                            unit="deliveries",
                            as_of_date=as_of,
                            confidence_status=ConfidenceStatus.HIGH,
                            source_path="supplier_deliveries",
                            epistemic_category=EpistemicCategory.OBSERVED,
                        ),
                    ),
                    source_references=tuple(
                        NetworkSourceReference(
                            source_module=NetworkSourceModule.MODULE_04_PROCUREMENT,
                            entity_type="SupplierDeliveryObservation",
                            record_id=d.source_record_id,
                            observation_date=d.actual_date,
                        )
                        for d in delayed
                    ),
                    data_quality_warnings=(),
                    recommended_review_actions=(
                        make_review_action(
                            ReviewActionCode.INVESTIGATE_SUPPLIER_DELAYS,
                            f"Investigate recurring fulfillment delays with supplier {sup_id}.",
                        ),
                    ),
                    recurrence_score=delay_rate,
                    impact_score=min(1.0, avg_delay / 10.0),
                    dependency_score=0.7 if sup.medicine_id in single_sup_meds else 0.4,
                    data_completeness_score=1.0,
                    scoring_rationale=f"Delay rate={delay_rate:.2f}, avg delay={avg_delay:.2f}d.",
                )
            )

    return SupplierAnalysisOutput(
        findings=tuple(findings),
        medicines_with_suppliers=medicines_with_sup,
        single_supplier_medicines=tuple(sorted(single_sup_meds)),
        high_concentration_medicines=tuple(sorted(high_conc_meds)),
        unknown_hhi_medicines=tuple(sorted(unknown_hhi_meds)),
        hhi_by_medicine=hhi_by_medicine,
        repeated_delay_supplier_ids=tuple(sorted(repeated_delay_sups)),
        long_lead_time_supplier_ids=tuple(sorted(long_lt_sups)),
        warnings=tuple(sorted(set(warnings))),
    )
