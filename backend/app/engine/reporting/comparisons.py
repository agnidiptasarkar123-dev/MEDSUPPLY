from app.engine.network_intelligence.constants import FindingSeverity
from app.engine.reporting.constants import ComparisonPolarity
from app.engine.reporting.domain import (
    AuthorisedReportScope,
    HistoricalComparisonReport,
    MetricDeltaRow,
    RegionalOperationalReport,
    ReportConfig,
    ReportFilter,
    ReportSnapshot,
)
from app.engine.reporting.service import generate_operational_report
from app.engine.reporting.snapshot import validate_snapshot_compatibility
from app.engine.reporting.validation import (
    ReportingCompatibilityError,
    compute_canonical_sha256,
    compute_delta_values,
)


def _compare_metric_row(
    *,
    domain: str,
    metric_name: str,
    unit: str,
    prev_val: float | None,
    curr_val: float | None,
    polarity: ComparisonPolarity,
    note: str,
) -> MetricDeltaRow:
    abs_d, pct_d, assess = compute_delta_values(curr_val, prev_val, polarity)
    return MetricDeltaRow(
        domain=domain,
        metric_name=metric_name,
        unit=unit,
        previous_value=prev_val,
        current_value=curr_val,
        absolute_delta=abs_d,
        percentage_delta=pct_d,
        polarity=polarity,
        assessment=assess,
        interpretation_note=note,
    )


def compare_reports(
    previous: RegionalOperationalReport,
    current: RegionalOperationalReport,
) -> HistoricalComparisonReport:
    """Compare two generated RegionalOperationalReports after compatibility validation."""
    if previous.snapshot_metadata.contract_version != current.snapshot_metadata.contract_version:
        raise ReportingCompatibilityError("Incompatible contract versions between reports.")
    if (
        previous.snapshot_metadata.report_configuration_fingerprint
        != current.snapshot_metadata.report_configuration_fingerprint
    ):
        raise ReportingCompatibilityError("Incompatible report configurations between reports.")

    prev_span = (
        previous.snapshot_metadata.reporting_period_end
        - previous.snapshot_metadata.reporting_period_start
    ).days
    curr_span = (
        current.snapshot_metadata.reporting_period_end
        - current.snapshot_metadata.reporting_period_start
    ).days
    if prev_span != curr_span:
        raise ReportingCompatibilityError(
            f"Incompatible reporting period lengths: {prev_span + 1}d vs {curr_span + 1}d."
        )
    if previous.snapshot_metadata.as_of_date > current.snapshot_metadata.as_of_date:
        raise ReportingCompatibilityError(
            "Previous report as_of_date cannot follow current report as_of_date."
        )

    pe = previous.executive_overview
    ce = current.executive_overview
    p_net_tot = sum(previous.network_report.findings_by_severity.values())
    c_net_tot = sum(current.network_report.findings_by_severity.values())

    rows: list[MetricDeltaRow] = [
        _compare_metric_row(
            domain="stockout_exposure",
            metric_name="critical_risk_combinations",
            unit="pairs",
            prev_val=float(pe.critical_risk_combinations),
            curr_val=float(ce.critical_risk_combinations),
            polarity=ComparisonPolarity.LOWER_IS_BETTER,
            note="Fewer CRITICAL projected stockout pairs indicates reduced acute shortage risk.",
        ),
        _compare_metric_row(
            domain="stockout_exposure",
            metric_name="high_risk_combinations",
            unit="pairs",
            prev_val=float(pe.high_risk_combinations),
            curr_val=float(ce.high_risk_combinations),
            polarity=ComparisonPolarity.LOWER_IS_BETTER,
            note="Fewer HIGH projected stockout pairs indicates reduced near-term risk.",
        ),
        _compare_metric_row(
            domain="expiry_exposure",
            metric_name="batches_approaching_expiry",
            unit="batches",
            prev_val=float(pe.batches_approaching_expiry),
            curr_val=float(ce.batches_approaching_expiry),
            polarity=ComparisonPolarity.LOWER_IS_BETTER,
            note="More batches approaching expiry increases wastage exposure.",
        ),
        _compare_metric_row(
            domain="redistribution",
            metric_name="proposals_generated",
            unit="proposals",
            prev_val=float(pe.proposals_generated),
            curr_val=float(ce.proposals_generated),
            polarity=ComparisonPolarity.CONTEXTUAL,
            note=(
                "Proposal count reflects actionable transfer opportunities, not outcome "
                "quality alone."
            ),
        ),
        _compare_metric_row(
            domain="redistribution",
            metric_name="completed_simulated_transfers_count",
            unit="transfers",
            prev_val=float(pe.completed_simulated_transfers_count),
            curr_val=float(ce.completed_simulated_transfers_count),
            polarity=ComparisonPolarity.CONTEXTUAL,
            note=(
                "More completed simulated transfers shows higher activity; does not itself "
                "prove improved stock outcomes."
            ),
        ),
        _compare_metric_row(
            domain="procurement",
            metric_name="emergency_procurement_review_count",
            unit="suggestions",
            prev_val=float(pe.emergency_procurement_review_count),
            curr_val=float(ce.emergency_procurement_review_count),
            polarity=ComparisonPolarity.LOWER_IS_BETTER,
            note=(
                "Fewer emergency procurement reviews indicates lower urgent replenishment pressure."
            ),
        ),
        _compare_metric_row(
            domain="supplier_dependency",
            metric_name="supplier_coverage_ratio",
            unit="ratio",
            prev_val=pe.supplier_coverage_ratio,
            curr_val=ce.supplier_coverage_ratio,
            polarity=ComparisonPolarity.HIGHER_IS_BETTER,
            note="Higher supplier coverage over tracked medicines reduces sourcing blind spots.",
        ),
        _compare_metric_row(
            domain="supplier_dependency",
            metric_name="single_supplier_dependencies",
            unit="findings",
            prev_val=float(pe.single_supplier_dependencies),
            curr_val=float(ce.single_supplier_dependencies),
            polarity=ComparisonPolarity.LOWER_IS_BETTER,
            note=(
                "Fewer single-supplier dependencies reduces structural concentration vulnerability."
            ),
        ),
        _compare_metric_row(
            domain="network_bottlenecks",
            metric_name="critical_bottleneck_findings",
            unit="findings",
            prev_val=float(
                previous.network_report.findings_by_severity.get(FindingSeverity.CRITICAL, 0)
            ),
            curr_val=float(
                current.network_report.findings_by_severity.get(FindingSeverity.CRITICAL, 0)
            ),
            polarity=ComparisonPolarity.LOWER_IS_BETTER,
            note="Fewer CRITICAL bottleneck findings suggests reduced urgent network fragility.",
        ),
        _compare_metric_row(
            domain="network_bottlenecks",
            metric_name="total_bottleneck_findings",
            unit="findings",
            prev_val=float(p_net_tot),
            curr_val=float(c_net_tot),
            polarity=ComparisonPolarity.CONTEXTUAL,
            note=(
                "Total detected findings may rise when historical data coverage improves "
                "rather than performance worsening."
            ),
        ),
        _compare_metric_row(
            domain="workflow_progress",
            metric_name="pending_approvals",
            unit="workflows",
            prev_val=float(pe.pending_approvals),
            curr_val=float(ce.pending_approvals),
            polarity=ComparisonPolarity.CONTEXTUAL,
            note=(
                "Pending approval volume reflects queue throughput relative to raised "
                "recommendations."
            ),
        ),
        _compare_metric_row(
            domain="data_quality",
            metric_name="total_data_quality_issues",
            unit="issues",
            prev_val=float(previous.data_quality_report.total_issues),
            curr_val=float(current.data_quality_report.total_issues),
            polarity=ComparisonPolarity.CONTEXTUAL,
            note="Additional surfaced data-quality issues may reflect stricter check coverage.",
        ),
    ]

    # Unit-consistent comparisons where both periods share exact identical medicine units
    all_units = sorted(set(pe.projected_wastage_by_unit) | set(ce.projected_wastage_by_unit))
    for u in all_units:
        rows.append(
            _compare_metric_row(
                domain="expiry_exposure",
                metric_name=f"projected_wastage_{u}",
                unit=u,
                prev_val=pe.projected_wastage_by_unit.get(u, 0.0),
                curr_val=ce.projected_wastage_by_unit.get(u, 0.0),
                polarity=ComparisonPolarity.LOWER_IS_BETTER,
                note=f"Higher projected wastage in {u} indicates worsening expiry loss exposure.",
            )
        )

    all_unres_units = sorted(
        set(pe.unresolved_receiver_needs_units_by_unit)
        | set(ce.unresolved_receiver_needs_units_by_unit)
    )
    for u in all_unres_units:
        rows.append(
            _compare_metric_row(
                domain="redistribution",
                metric_name=f"unresolved_shortage_{u}",
                unit=u,
                prev_val=float(pe.unresolved_receiver_needs_units_by_unit.get(u, 0)),
                curr_val=float(ce.unresolved_receiver_needs_units_by_unit.get(u, 0)),
                polarity=ComparisonPolarity.LOWER_IS_BETTER,
                note=(
                    f"More unresolved receiver shortage in {u} represents worse regional "
                    "unmet demand."
                ),
            )
        )

    cmp_id = compute_canonical_sha256(
        "CMP",
        {
            "prev": previous.report_id,
            "curr": current.report_id,
            "prev_date": pe.as_of_date.isoformat(),
            "curr_date": ce.as_of_date.isoformat(),
        },
    )
    summary = (
        f"Compared compatible report {previous.report_id} ({pe.as_of_date.isoformat()}) -> "
        f"{current.report_id} ({ce.as_of_date.isoformat()}) across {len(rows)} metrics."
    )
    return HistoricalComparisonReport(
        comparison_id=cmp_id,
        previous_report_id=previous.report_id,
        current_report_id=current.report_id,
        previous_as_of_date=pe.as_of_date,
        current_as_of_date=ce.as_of_date,
        previous_period=pe.reporting_period,
        current_period=ce.reporting_period,
        compatibility_verified=True,
        metric_deltas=tuple(rows),
        summary=summary,
    )


def compare_historical_snapshots(
    previous_snapshot: ReportSnapshot,
    current_snapshot: ReportSnapshot,
    *,
    report_filter: ReportFilter | None = None,
    scope: AuthorisedReportScope | None = None,
    config: ReportConfig | None = None,
) -> HistoricalComparisonReport:
    """Validate two compatible ReportSnapshots and compute historical period-over-period deltas."""
    validate_snapshot_compatibility(previous_snapshot, current_snapshot)
    prev_report = generate_operational_report(
        previous_snapshot, report_filter=report_filter, scope=scope, config=config
    )
    curr_report = generate_operational_report(
        current_snapshot, report_filter=report_filter, scope=scope, config=config
    )
    return compare_reports(prev_report, curr_report)
