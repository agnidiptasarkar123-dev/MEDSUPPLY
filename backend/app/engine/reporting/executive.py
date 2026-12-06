import datetime
from collections import defaultdict

from app.engine.forecasting.domain import ConfidenceStatus, RiskTier
from app.engine.network_intelligence.constants import FindingSeverity, FindingType
from app.engine.procurement.domain import InboundStatus
from app.engine.reporting.aggregation import ReportAggregationIndex
from app.engine.reporting.constants import (
    EpistemicClassification,
    ReportSourceModule,
)
from app.engine.reporting.domain import (
    DataQualityReport,
    ExecutiveNarrative,
    ExecutiveOverviewReport,
    FacilityPerformanceReport,
    GovernanceAuditReport,
    MedicinePerformanceReport,
    NarrativeSection,
    NetworkVulnerabilityReport,
    ProcurementPerformanceReport,
    RedistributionPerformanceReport,
    ReportFilter,
    ReportMetric,
    ReportSnapshot,
    ReportSourceReference,
    StockoutExpiryReport,
    SupplierPerformanceReport,
)
from app.engine.reporting.filters import facility_allowed, medicine_allowed
from app.engine.reporting.provenance import build_report_metric, build_source_reference
from app.engine.reporting.validation import compute_canonical_sha256, safe_divide


def build_executive_overview_report(
    snapshot: ReportSnapshot,
    index: ReportAggregationIndex,
    report_filter: ReportFilter,
    *,
    stockout_expiry: StockoutExpiryReport,
    redistribution: RedistributionPerformanceReport,
    procurement: ProcurementPerformanceReport,
    supplier_rep: SupplierPerformanceReport,
    network_rep: NetworkVulnerabilityReport,
    governance_rep: GovernanceAuditReport,
) -> ExecutiveOverviewReport:
    """Build Category 01 ExecutiveOverviewReport strictly reconciled with upstream contracts."""
    as_of = snapshot.metadata.as_of_date
    p_start = report_filter.reporting_period_start or snapshot.metadata.reporting_period_start
    p_end = report_filter.reporting_period_end or snapshot.metadata.reporting_period_end
    obs_period = f"{p_start.isoformat()}..{p_end.isoformat()}"
    snap_fp = snapshot.metadata.snapshot_fingerprint
    report_id = compute_canonical_sha256(
        "RPT-EXEC",
        {"snapshot": snap_fp, "filter": report_filter.model_dump(mode="json")},
    )

    filtered_facs = [fid for fid in index.facility_by_id if facility_allowed(fid, report_filter)]
    filtered_meds = [mid for mid in index.medicine_by_id if medicine_allowed(mid, report_filter)]

    # B. Inventory (unit-safe) & C. Stockout Intelligence
    usable_by_unit: dict[str, int] = defaultdict(int)
    expired_by_unit: dict[str, int] = defaultdict(int)
    exposure_by_unit: dict[str, float] = defaultdict(float)
    crit_cases = 0
    high_cases = 0
    med_cases = 0
    unk_conf_cases = 0
    earliest_stockout: datetime.date | None = None
    facs_with_gaps: set[str] = set()
    m01_refs: list[ReportSourceReference] = []

    matched_forecasts = [
        fc
        for (fid, mid), fc in index.forecasts_by_pair.items()
        if facility_allowed(fid, report_filter) and medicine_allowed(mid, report_filter)
    ]
    if matched_forecasts:
        for fc in matched_forecasts:
            usable_by_unit[fc.unit] += fc.usable_stock
            expired_by_unit[fc.unit] += fc.expired_stock
            m01_refs.append(
                build_source_reference(
                    source_module=ReportSourceModule.MODULE_01_FORECASTING,
                    entity_type="ForecastResponse",
                    record_id=f"{fc.facility_id}:{fc.medicine_id}",
                    facility_id=fc.facility_id,
                    medicine_id=fc.medicine_id,
                    source_fingerprint=snap_fp,
                    as_of_date=as_of,
                )
            )
            if fc.risk_tier == RiskTier.CRITICAL:
                crit_cases += 1
            elif fc.risk_tier == RiskTier.HIGH:
                high_cases += 1
            elif fc.risk_tier == RiskTier.MEDIUM:
                med_cases += 1
            if fc.confidence_status == ConfidenceStatus.INSUFFICIENT_DATA:
                unk_conf_cases += 1
                facs_with_gaps.add(fc.facility_id)
            elif fc.data_quality_warnings or fc.observation_coverage < 0.70:
                facs_with_gaps.add(fc.facility_id)
            if fc.predicted_stockout_date is not None and (
                earliest_stockout is None or fc.predicted_stockout_date < earliest_stockout
            ):
                earliest_stockout = fc.predicted_stockout_date
            if fc.forecast_daily_demand is not None and fc.days_of_cover is not None:
                horizon_demand = fc.forecast_daily_demand * fc.forecast_horizon_days
                gap = max(0.0, horizon_demand - float(fc.usable_stock))
                if gap > 0.0:
                    exposure_by_unit[fc.unit] = round(exposure_by_unit[fc.unit] + gap, 4)
    else:
        for b in snapshot.batches:
            if facility_allowed(b.facility_id, report_filter) and medicine_allowed(
                b.medicine_id, report_filter
            ):
                unit = index.unit_by_medicine[b.medicine_id]
                if b.expiry_date < as_of:
                    expired_by_unit[unit] += b.quantity
                else:
                    usable_by_unit[unit] += b.quantity

    # D. Expiry counts (computed over full filtered batches, never truncated by pagination!)
    approaching_cnt = 0
    pos_wastage_cnt = 0
    for (fid, mid), exp_sum in index.expiry_summaries_by_pair.items():
        if not facility_allowed(fid, report_filter) or not medicine_allowed(mid, report_filter):
            continue
        for br in exp_sum.batch_results:
            if br.expiry_date >= as_of and br.within_expiry_window:
                approaching_cnt += 1
            if br.projected_wastage is not None and br.projected_wastage > 0.0:
                pos_wastage_cnt += 1

    obs_exp_cnt = sum(
        1
        for eo in snapshot.expiry_observations
        if facility_allowed(eo.facility_id, report_filter)
        and medicine_allowed(eo.medicine_id, report_filter)
    )

    # E. Redistribution workflow & proposal totals
    trf_awaiting = sum(
        1
        for p in index.dedup_proposals
        if (
            facility_allowed(p.from_facility_id, report_filter)
            or facility_allowed(p.to_facility_id, report_filter)
        )
        and medicine_allowed(p.medicine_id, report_filter)
        and (
            (wf := index.workflows_by_source_rec.get(p.proposal_id)) is None
            or wf.current_status in {"PROPOSED", "REQUIRES_REVIEW"}
        )
    )
    app_trf = sum(
        1
        for w in snapshot.workflows
        if w.recommendation_type == "TRANSFER"
        and (
            facility_allowed(w.facility_id, report_filter)
            or (w.to_facility_id is not None and facility_allowed(w.to_facility_id, report_filter))
        )
        and medicine_allowed(w.medicine_id, report_filter)
        and w.current_status == "APPROVED"
    )
    in_tr_trf = sum(
        1
        for w in snapshot.workflows
        if w.recommendation_type == "TRANSFER"
        and (
            facility_allowed(w.facility_id, report_filter)
            or (w.to_facility_id is not None and facility_allowed(w.to_facility_id, report_filter))
        )
        and medicine_allowed(w.medicine_id, report_filter)
        and w.current_status == "IN_TRANSIT"
    )
    comp_trf = sum(
        1
        for w in snapshot.workflows
        if w.recommendation_type == "TRANSFER"
        and (
            facility_allowed(w.facility_id, report_filter)
            or (w.to_facility_id is not None and facility_allowed(w.to_facility_id, report_filter))
        )
        and medicine_allowed(w.medicine_id, report_filter)
        and w.current_status == "COMPLETED"
    )
    rej_trf = sum(
        1
        for w in snapshot.workflows
        if w.recommendation_type == "TRANSFER"
        and (
            facility_allowed(w.facility_id, report_filter)
            or (w.to_facility_id is not None and facility_allowed(w.to_facility_id, report_filter))
        )
        and medicine_allowed(w.medicine_id, report_filter)
        and w.current_status == "REJECTED"
    )

    # F. Procurement & supplier coverage
    meds_with_sup = sum(
        1 for mid in filtered_meds if len(index.suppliers_by_medicine.get(mid, ())) > 0
    )
    sup_coverage_ratio = (
        round(val, 6)
        if (val := safe_divide(float(meds_with_sup), float(len(filtered_meds)))) is not None
        else None
    )
    committed_inbound_by_unit: dict[str, int] = defaultdict(int)
    for ship in snapshot.inbound_shipments:
        if (
            facility_allowed(ship.facility_id, report_filter)
            and medicine_allowed(ship.medicine_id, report_filter)
            and ship.status
            in (InboundStatus.CONFIRMED, InboundStatus.IN_TRANSIT, InboundStatus.APPROVED)
        ):
            committed_inbound_by_unit[index.unit_by_medicine[ship.medicine_id]] += ship.quantity

    # G. Network vulnerability counts
    m08_nr = snapshot.network_report
    single_sup_cnt = 0
    single_route_cnt = 0
    if m08_nr is not None:
        for finding in m08_nr.findings:
            if finding.finding_type == FindingType.SINGLE_SUPPLIER_DEPENDENCY:
                single_sup_cnt += 1
            elif finding.finding_type == FindingType.SINGLE_ROUTE_DEPENDENCY:
                single_route_cnt += 1

    # H. Governance summary
    completed_wfs = sum(
        1
        for w in snapshot.workflows
        if (
            facility_allowed(w.facility_id, report_filter)
            or (w.to_facility_id is not None and facility_allowed(w.to_facility_id, report_filter))
        )
        and medicine_allowed(w.medicine_id, report_filter)
        and w.current_status in {"COMPLETED", "SIMULATED_RECEIVED"}
    )

    unknown_ev_cats = (
        len(m08_nr.data_quality_summary.missing_evidence_categories) if m08_nr is not None else 0
    )

    default_ref = (
        build_source_reference(
            source_module=ReportSourceModule.MODULE_09_REPORTING,
            entity_type="ReportSnapshot",
            record_id=snapshot.metadata.report_snapshot_id,
            source_fingerprint=snap_fp,
            as_of_date=as_of,
        ),
    )

    kpis: list[ReportMetric] = [
        build_report_metric(
            metric_name="facilities_analysed",
            value=len(filtered_facs),
            unit="facilities",
            evidence_classification=EpistemicClassification.OBSERVED,
            source_module=ReportSourceModule.MODULE_09_REPORTING,
            source_record_references=default_ref,
            source_fingerprint=snap_fp,
            as_of_date=as_of,
            observation_period=obs_period,
            formula_or_aggregation_rule="count(filtered distinct facility_id)",
        ),
        build_report_metric(
            metric_name="medicines_tracked",
            value=len(filtered_meds),
            unit="medicines",
            evidence_classification=EpistemicClassification.OBSERVED,
            source_module=ReportSourceModule.MODULE_09_REPORTING,
            source_record_references=default_ref,
            source_fingerprint=snap_fp,
            as_of_date=as_of,
            observation_period=obs_period,
            formula_or_aggregation_rule="count(filtered distinct medicine_id)",
        ),
        build_report_metric(
            metric_name="critical_risk_combinations",
            value=crit_cases,
            unit="facility_medicine_pairs",
            evidence_classification=EpistemicClassification.PROJECTED,
            source_module=ReportSourceModule.MODULE_01_FORECASTING,
            source_record_references=tuple(m01_refs) or default_ref,
            source_fingerprint=snap_fp,
            as_of_date=as_of,
            observation_period=obs_period,
            formula_or_aggregation_rule="count(ForecastResponse where risk_tier == CRITICAL)",
        ),
        build_report_metric(
            metric_name="high_risk_combinations",
            value=high_cases,
            unit="facility_medicine_pairs",
            evidence_classification=EpistemicClassification.PROJECTED,
            source_module=ReportSourceModule.MODULE_01_FORECASTING,
            source_record_references=tuple(m01_refs) or default_ref,
            source_fingerprint=snap_fp,
            as_of_date=as_of,
            observation_period=obs_period,
            formula_or_aggregation_rule="count(ForecastResponse where risk_tier == HIGH)",
        ),
        build_report_metric(
            metric_name="batches_approaching_expiry",
            value=approaching_cnt,
            unit="batches",
            evidence_classification=EpistemicClassification.PROJECTED,
            source_module=ReportSourceModule.MODULE_02_EXPIRY,
            source_record_references=default_ref,
            source_fingerprint=snap_fp,
            as_of_date=as_of,
            observation_period=obs_period,
            formula_or_aggregation_rule=(
                "count(BatchExpiryResult where within_expiry_window and expiry_date >= as_of_date)"
            ),
        ),
        build_report_metric(
            metric_name="proposals_generated",
            value=redistribution.total_generated_proposals,
            unit="proposals",
            evidence_classification=EpistemicClassification.PROPOSED,
            source_module=ReportSourceModule.MODULE_03_REDISTRIBUTION,
            source_record_references=default_ref,
            source_fingerprint=snap_fp,
            as_of_date=as_of,
            observation_period=obs_period,
            formula_or_aggregation_rule="count(deduplicated TransferProposal matching filter)",
        ),
        build_report_metric(
            metric_name="emergency_procurement_review_count",
            value=procurement.emergency_review_count,
            unit="suggestions",
            evidence_classification=EpistemicClassification.CALCULATED,
            source_module=ReportSourceModule.MODULE_04_PROCUREMENT,
            source_record_references=default_ref,
            source_fingerprint=snap_fp,
            as_of_date=as_of,
            observation_period=obs_period,
            formula_or_aggregation_rule=(
                "count(ProcurementSuggestion where procurement_action == EMERGENCY_REVIEW_REQUIRED)"
            ),
        ),
        build_report_metric(
            metric_name="critical_bottleneck_findings",
            value=network_rep.findings_by_severity.get(FindingSeverity.CRITICAL, 0),
            unit="findings",
            evidence_classification=EpistemicClassification.CALCULATED,
            source_module=ReportSourceModule.MODULE_08_NETWORK_INTELLIGENCE,
            source_record_references=default_ref,
            source_fingerprint=snap_fp,
            as_of_date=as_of,
            observation_period=obs_period,
            formula_or_aggregation_rule=(
                "count(Module 08 BottleneckFinding where severity == CRITICAL)"
            ),
        ),
        build_report_metric(
            metric_name="pending_approvals",
            value=governance_rep.pending_decisions_count,
            unit="workflows",
            evidence_classification=EpistemicClassification.OBSERVED,
            source_module=ReportSourceModule.MODULE_06_WORKFLOW,
            source_record_references=default_ref,
            source_fingerprint=snap_fp,
            as_of_date=as_of,
            observation_period=obs_period,
            formula_or_aggregation_rule=(
                "count(SanitisedWorkflowSummaryRecord in pending review statuses)"
            ),
        ),
    ]

    return ExecutiveOverviewReport(
        report_id=report_id,
        as_of_date=as_of,
        reporting_period=obs_period,
        facilities_analysed=len(filtered_facs),
        medicines_tracked=len(filtered_meds),
        suppliers_represented=supplier_rep.suppliers_represented,
        directed_transport_links=sum(
            1
            for lnk in snapshot.transit_links
            if facility_allowed(lnk.from_facility_id, report_filter)
            or facility_allowed(lnk.to_facility_id, report_filter)
        ),
        usable_stock_by_unit=dict(sorted(usable_by_unit.items())),
        expired_stock_by_unit=dict(sorted(expired_by_unit.items())),
        facilities_with_inventory_data_gaps=len(facs_with_gaps),
        critical_risk_combinations=crit_cases,
        high_risk_combinations=high_cases,
        medium_risk_combinations=med_cases,
        unknown_confidence_cases=unk_conf_cases,
        earliest_predicted_stockout_date=earliest_stockout,
        projected_shortage_exposure_by_unit=dict(sorted(exposure_by_unit.items())),
        batches_approaching_expiry=approaching_cnt,
        positive_projected_wastage_batches=pos_wastage_cnt,
        projected_wastage_by_unit=stockout_expiry.projected_wastage_by_unit,
        observed_expiry_event_count=obs_exp_cnt,
        observed_wastage_by_unit=stockout_expiry.observed_wastage_by_unit,
        proposals_generated=redistribution.total_generated_proposals,
        proposals_awaiting_review=trf_awaiting,
        approved_transfers_count=app_trf,
        in_transit_transfers_count=in_tr_trf,
        completed_simulated_transfers_count=comp_trf,
        rejected_proposals_count=rej_trf,
        unresolved_receiver_needs_units_by_unit=redistribution.unresolved_receiver_demand_by_unit,
        proposed_transfer_units_by_unit=redistribution.proposed_quantities_by_unit,
        completed_simulated_transfer_units_by_unit=redistribution.completed_simulated_quantities_by_unit,
        committed_procurement_units_by_unit=procurement.committed_order_total_by_unit,
        conditional_procurement_units_by_unit=procurement.conditional_order_total_by_unit,
        emergency_procurement_review_count=procurement.emergency_review_count,
        supplier_coverage_ratio=sup_coverage_ratio,
        committed_inbound_supply_units_by_unit=dict(sorted(committed_inbound_by_unit.items())),
        critical_bottleneck_findings=network_rep.findings_by_severity.get(
            FindingSeverity.CRITICAL, 0
        ),
        high_bottleneck_findings=network_rep.findings_by_severity.get(FindingSeverity.HIGH, 0),
        single_supplier_dependencies=single_sup_cnt,
        single_route_dependencies=single_route_cnt,
        structural_only_vulnerabilities=network_rep.structural_only_count,
        unknown_evidence_categories_count=unknown_ev_cats,
        pending_approvals=governance_rep.pending_decisions_count,
        rejected_decisions=governance_rep.rejection_count,
        completed_simulated_workflows=completed_wfs,
        audit_verification_state=governance_rep.audit_verification_state,
        kpis=tuple(kpis),
    )


def build_executive_narrative(
    *,
    snapshot: ReportSnapshot,
    executive: ExecutiveOverviewReport,
    facility_report: FacilityPerformanceReport,
    medicine_report: MedicinePerformanceReport,
    stockout_expiry: StockoutExpiryReport,
    redistribution: RedistributionPerformanceReport,
    procurement: ProcurementPerformanceReport,
    network_report: NetworkVulnerabilityReport,
    data_quality: DataQualityReport,
) -> ExecutiveNarrative:
    """Generate deterministic evidence-grounded narrative answering all 9 coordinator questions."""
    as_of = snapshot.metadata.as_of_date
    snap_fp = snapshot.metadata.snapshot_fingerprint
    kpi_ids = tuple(k.metric_id for k in executive.kpis)
    snap_ref = (
        build_source_reference(
            source_module=ReportSourceModule.MODULE_09_REPORTING,
            entity_type="ExecutiveOverviewReport",
            record_id=executive.report_id,
            source_fingerprint=snap_fp,
            as_of_date=as_of,
        ),
    )

    attn_meds = sorted(
        m.medicine_id
        for m in medicine_report.rows
        if (
            m.stockout_risk_distribution.get(RiskTier.CRITICAL, 0)
            + m.stockout_risk_distribution.get(RiskTier.HIGH, 0)
        )
        > 0
        or (m.projected_wastage_units or 0.0) > 0.0
    )
    high_facs = sorted(
        (f.facility_id, f.critical_or_high_risk_medicine_count)
        for f in facility_report.rows
        if f.critical_or_high_risk_medicine_count > 0
    )
    high_facs.sort(key=lambda x: (-x[1], x[0]))

    sections = (
        NarrativeSection(
            question_number=1,
            question="What is the current regional position?",
            answer=(
                f"Across {executive.facilities_analysed} facilities and "
                f"{executive.medicines_tracked} medicines as of {as_of.isoformat()}, usable "
                f"stock by unit is {executive.usable_stock_by_unit}, with "
                f"{executive.critical_risk_combinations} CRITICAL and "
                f"{executive.high_risk_combinations} HIGH projected stockout combinations."
            ),
            evidence_classification=EpistemicClassification.PROJECTED,
            metric_ids=kpi_ids[:4],
            source_references=snap_ref,
            insufficient_evidence=(
                executive.unknown_confidence_cases == len(snapshot.forecasts)
                and len(snapshot.forecasts) > 0
            ),
            generation_method="DETERMINISTIC",
        ),
        NarrativeSection(
            question_number=2,
            question="Which medicines require attention?",
            answer=(
                "Medicines showing CRITICAL/HIGH stockout exposure or projected expiry "
                f"wastage in this scope: {', '.join(attn_meds)}."
                if attn_meds
                else (
                    "No medicines currently exhibit CRITICAL/HIGH stockout risk or projected "
                    "expiry wastage in scope."
                )
            ),
            evidence_classification=EpistemicClassification.PROJECTED,
            metric_ids=kpi_ids[2:5],
            source_references=snap_ref,
            insufficient_evidence=len(medicine_report.rows) == 0,
            generation_method="DETERMINISTIC",
        ),
        NarrativeSection(
            question_number=3,
            question="Which facilities have the highest supported shortage exposure?",
            answer=(
                "Facilities ranked by CRITICAL/HIGH risk pair count: "
                f"{', '.join(f'{fid} ({cnt} pairs)' for fid, cnt in high_facs[:5])}."
                if high_facs
                else (
                    "No facilities currently show CRITICAL or HIGH stockout exposure in "
                    "filtered records."
                )
            ),
            evidence_classification=EpistemicClassification.PROJECTED,
            metric_ids=kpi_ids[2:4],
            source_references=snap_ref,
            insufficient_evidence=(
                facility_report.facilities_with_insufficient_records > 0 and not high_facs
            ),
            generation_method="DETERMINISTIC",
        ),
        NarrativeSection(
            question_number=4,
            question="What expiry risks exist?",
            answer=(
                f"{executive.batches_approaching_expiry} batches are approaching expiry within "
                f"window; projected wastage by unit is {stockout_expiry.projected_wastage_by_unit} "
                "(observed historical wastage separated cleanly: "
                f"{stockout_expiry.observed_wastage_by_unit})."
            ),
            evidence_classification=EpistemicClassification.PROJECTED,
            metric_ids=kpi_ids[4:5],
            source_references=snap_ref,
            insufficient_evidence=len(stockout_expiry.expiry_batch_rows) == 0,
            generation_method="DETERMINISTIC",
        ),
        NarrativeSection(
            question_number=5,
            question="Which safe redistribution proposals are available?",
            answer=(
                f"Module 03 generated {redistribution.total_generated_proposals} proposals "
                f"covering {redistribution.proposed_quantities_by_unit} proposed units awaiting "
                f"coordinator approval; {executive.completed_simulated_transfers_count} "
                "transfers reached COMPLETED simulation."
            ),
            evidence_classification=EpistemicClassification.PROPOSED,
            metric_ids=kpi_ids[5:6],
            source_references=snap_ref,
            insufficient_evidence=False,
            generation_method="DETERMINISTIC",
        ),
        NarrativeSection(
            question_number=6,
            question="What procurement requirements remain?",
            answer=(
                "Scenario B committed procurement equals "
                f"{procurement.committed_order_total_by_unit}; Scenario C conditional procurement "
                f"equals {procurement.conditional_order_total_by_unit}; "
                f"{procurement.emergency_review_count} items require EMERGENCY_REVIEW_REQUIRED "
                f"(financial cost marked {procurement.monetary_valuation_status.value})."
            ),
            evidence_classification=EpistemicClassification.CALCULATED,
            metric_ids=kpi_ids[6:7],
            source_references=snap_ref,
            insufficient_evidence=False,
            generation_method="DETERMINISTIC",
        ),
        NarrativeSection(
            question_number=7,
            question="Which supplier or transport dependencies matter?",
            answer=(
                f"Detected {executive.single_supplier_dependencies} single-supplier structural "
                f"dependencies, {executive.single_route_dependencies} single-route directed "
                f"dependencies, and {network_report.critical_connectivity_links} critical "
                "connectivity bridges."
            ),
            evidence_classification=EpistemicClassification.CALCULATED,
            metric_ids=kpi_ids[7:8],
            source_references=snap_ref,
            insufficient_evidence=snapshot.network_report is None,
            generation_method="DETERMINISTIC",
        ),
        NarrativeSection(
            question_number=8,
            question="What unresolved issues remain?",
            answer=(
                "Unresolved redistribution receiver demand equals "
                f"{redistribution.unresolved_receiver_demand_by_unit}, pending workflow approvals "
                f"equal {executive.pending_approvals}, and audit verification state is "
                f"{executive.audit_verification_state.value}."
            ),
            evidence_classification=EpistemicClassification.OBSERVED,
            metric_ids=kpi_ids[7:9],
            source_references=snap_ref,
            insufficient_evidence=False,
            generation_method="DETERMINISTIC",
        ),
        NarrativeSection(
            question_number=9,
            question="What is the quality of the underlying evidence?",
            answer=(
                f"Data-quality ledger surfaced {data_quality.total_issues} explicit issue(s); "
                f"{executive.facilities_with_inventory_data_gaps} facility(ies) carry "
                f"forecast/coverage gaps and {executive.unknown_confidence_cases} pair(s) hold "
                "INSUFFICIENT_DATA confidence."
            ),
            evidence_classification=(
                EpistemicClassification.UNKNOWN
                if executive.unknown_confidence_cases > 0
                else EpistemicClassification.OBSERVED
            ),
            metric_ids=kpi_ids,
            source_references=snap_ref,
            insufficient_evidence=executive.unknown_confidence_cases > 0,
            generation_method="DETERMINISTIC",
        ),
    )

    return ExecutiveNarrative(
        narrative_id=compute_canonical_sha256("NAR", {"report_id": executive.report_id}),
        as_of_date=as_of,
        generation_method="DETERMINISTIC",
        sections=sections,
    )
