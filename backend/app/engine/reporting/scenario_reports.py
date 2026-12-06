from app.engine.reporting.constants import EpistemicClassification
from app.engine.reporting.domain import (
    PaginationSpec,
    ReportFilter,
    ReportSnapshot,
    ScenarioOperationalReport,
    ScenarioOperationalRow,
)
from app.engine.reporting.filters import paginate_sequence
from app.engine.reporting.validation import ReportingCompatibilityError, compute_canonical_sha256


def build_scenario_operational_report(
    snapshot: ReportSnapshot,
    report_filter: ReportFilter,
    pagination: PaginationSpec | None = None,
) -> ScenarioOperationalReport:
    """Build Category 08 ScenarioOperationalReport strictly marked HYPOTHETICAL SIMULATION."""
    as_of = snapshot.metadata.as_of_date
    report_id = compute_canonical_sha256(
        "RPT-SCN",
        {
            "snapshot": snapshot.metadata.snapshot_fingerprint,
            "filter": report_filter.model_dump(mode="json"),
        },
    )

    dt_results = list(snapshot.digital_twin_results)
    seen_runs = {r.provenance.run_id for r in dt_results}
    for comp in snapshot.digital_twin_comparisons:
        for r in comp.results:
            if r.provenance.run_id not in seen_runs:
                seen_runs.add(r.provenance.run_id)
                dt_results.append(r)

    if report_filter.evidence_classifications and (
        EpistemicClassification.HYPOTHETICAL not in report_filter.evidence_classifications
    ):
        empty_rows: tuple[ScenarioOperationalRow, ...] = ()
        _, empty_meta = paginate_sequence(empty_rows, pagination)
        return ScenarioOperationalReport(
            report_id=report_id,
            as_of_date=as_of,
            source_snapshot_fingerprint=(
                dt_results[0].provenance.snapshot_fingerprint if dt_results else None
            ),
            rows=empty_rows,
            pagination=empty_meta,
        )

    horizons = {
        (
            r.scenario_metrics.simulation_start_date,
            r.scenario_metrics.simulation_end_date,
            r.provenance.snapshot_fingerprint,
        )
        for r in dt_results
    }
    if len(horizons) > 1:
        raise ReportingCompatibilityError(
            "Digital Twin scenarios with incompatible horizons or snapshot fingerprints cannot "
            "be merged into one ScenarioOperationalReport."
        )

    rows: list[ScenarioOperationalRow] = []
    for res in dt_results:
        aff_facs = tuple(sorted(res.explanation.affected_facilities))
        if (
            report_filter.facility_ids
            and aff_facs
            and not any(fid in report_filter.facility_ids for fid in aff_facs)
        ):
            continue
        aff_meds = tuple(sorted(res.explanation.affected_medicines))
        if (
            report_filter.medicine_ids
            and aff_meds
            and not any(mid in report_filter.medicine_ids for mid in aff_meds)
        ):
            continue

        b = res.baseline_metrics
        s = res.scenario_metrics
        assumptions = (
            res.confidence_and_assumptions.demand_overlay_assumptions
            + res.confidence_and_assumptions.supplier_delay_assumptions
            + res.confidence_and_assumptions.transport_and_facility_assumptions
            + res.confidence_and_assumptions.intervention_assumptions
            + (res.confidence_and_assumptions.synthetic_disclaimer,)
        )
        rows.append(
            ScenarioOperationalRow(
                scenario_id=res.provenance.scenario_id,
                scenario_name=res.scenario_metrics.scenario_id,
                run_id=res.provenance.run_id,
                snapshot_fingerprint=res.provenance.snapshot_fingerprint,
                scenario_fingerprint=res.provenance.scenario_fingerprint,
                hypothetical_label="HYPOTHETICAL SIMULATION",
                evidence_classification=EpistemicClassification.HYPOTHETICAL,
                applied_events=res.event_ledger,
                hypothetical_interventions=res.explanation.interventions_summary,
                baseline_unmet_demand_units=b.total_unmet_demand_units,
                scenario_unmet_demand_units=s.total_unmet_demand_units,
                change_in_unmet_demand_units=round(
                    s.total_unmet_demand_units - b.total_unmet_demand_units, 4
                ),
                baseline_projected_wastage_units=b.projected_expiry_wastage_units,
                scenario_projected_wastage_units=s.projected_expiry_wastage_units,
                change_in_projected_wastage_units=round(
                    s.projected_expiry_wastage_units - b.projected_expiry_wastage_units, 4
                ),
                baseline_blocked_routes=b.blocked_route_count,
                scenario_blocked_routes=s.blocked_route_count,
                baseline_committed_procurement_units=b.committed_procurement_order_units,
                scenario_committed_procurement_units=s.committed_procurement_order_units,
                unresolved_shortage_count=s.unresolved_shortage_count,
                unresolved_shortage_units=s.unresolved_shortage_units,
                affected_facilities=aff_facs,
                assumptions=assumptions,
            )
        )

    sorted_rows = tuple(sorted(rows, key=lambda r: (r.scenario_id, r.run_id)))
    paged_rows, page_meta = paginate_sequence(sorted_rows, pagination)
    return ScenarioOperationalReport(
        report_id=report_id,
        as_of_date=as_of,
        source_snapshot_fingerprint=(
            dt_results[0].provenance.snapshot_fingerprint if dt_results else None
        ),
        rows=paged_rows,
        pagination=page_meta,
    )
