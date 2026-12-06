import datetime
from dataclasses import dataclass

from app.engine.expiry.domain import (
    ExpiryBatch,
    ExpiryMedicineInfo,
    FacilityMedicineExpirySummary,
)
from app.engine.forecasting.domain import (
    DailyConsumptionRecord,
    FacilityInfo,
    ForecastResponse,
    MedicineInfo,
)
from app.engine.network_intelligence.domain import (
    ExpiryObservationRecord,
    HistoricalInventoryObservation,
    NetworkAnalysisConfig,
    NetworkAnalysisSnapshot,
    RouteDisruptionObservation,
    SanitisedWorkflowEvent,
    SupplierDeliveryObservation,
    SupplierSupplyShareRecord,
    WindowMetrics,
)
from app.engine.network_intelligence.observations import (
    WindowBounds,
    compute_window_metrics,
    filter_deliveries_in_window,
    filter_expiry_observations_in_window,
    filter_inventory_observations_in_window,
    filter_route_disruptions_in_window,
    filter_shares_in_window,
    filter_workflow_events_in_window,
    resolve_analysis_windows,
)
from app.engine.procurement.domain import (
    InboundShipment,
    ProcurementSuggestion,
    SupplierOption,
)
from app.engine.redistribution.domain import (
    RedistributionFacility,
    RejectedCandidate,
    TransferProposal,
    TransitLink,
)


@dataclass(frozen=True, slots=True)
class SnapshotAggregationIndex:
    """Single-pass sorted index of all snapshot entities bounded to the main analysis window."""

    main_window: WindowBounds
    short_window: WindowBounds
    medium_window: WindowBounds
    multi_window_metrics: tuple[WindowMetrics, ...]

    facilities_by_id: dict[str, RedistributionFacility | FacilityInfo]
    medicines_by_id: dict[str, ExpiryMedicineInfo | MedicineInfo]
    sorted_facility_ids: tuple[str, ...]
    sorted_medicine_ids: tuple[str, ...]
    all_pairs: tuple[tuple[str, str], ...]

    inv_obs_by_pair: dict[tuple[str, str], tuple[HistoricalInventoryObservation, ...]]
    consumption_by_pair: dict[tuple[str, str], tuple[DailyConsumptionRecord, ...]]
    forecasts_by_pair: dict[tuple[str, str], ForecastResponse]
    batches_by_pair: dict[tuple[str, str], tuple[ExpiryBatch, ...]]
    expiry_summaries_by_pair: dict[tuple[str, str], FacilityMedicineExpirySummary]
    expiry_obs_by_pair: dict[tuple[str, str], tuple[ExpiryObservationRecord, ...]]

    suppliers_by_id: dict[str, SupplierOption]
    suppliers_by_medicine: dict[str, tuple[SupplierOption, ...]]
    deliveries_by_supplier: dict[str, tuple[SupplierDeliveryObservation, ...]]
    shares_by_medicine: dict[str, tuple[SupplierSupplyShareRecord, ...]]
    inbounds_by_pair: dict[tuple[str, str], tuple[InboundShipment, ...]]
    procurement_suggestions_by_pair: dict[tuple[str, str], tuple[ProcurementSuggestion, ...]]

    links_by_id: dict[str, TransitLink]
    route_disruptions_by_link: dict[str, tuple[RouteDisruptionObservation, ...]]

    unique_transfer_proposals: tuple[TransferProposal, ...]
    unique_rejected_candidates: tuple[RejectedCandidate, ...]
    workflow_events_in_window: tuple[SanitisedWorkflowEvent, ...]
    workflow_rejections_by_pair: dict[tuple[str, str], tuple[SanitisedWorkflowEvent, ...]]


def build_snapshot_aggregation_index(
    *,
    snapshot: NetworkAnalysisSnapshot,
    config: NetworkAnalysisConfig,
) -> SnapshotAggregationIndex:
    """Aggregate and sort all snapshot observations once into deterministic O(1) lookup tables."""
    short_w, med_w, main_w = resolve_analysis_windows(snapshot=snapshot, config=config)

    facilities_by_id = {f.facility_id: f for f in snapshot.facilities}
    medicines_by_id = {m.medicine_id: m for m in snapshot.medicines}
    sorted_fac_ids = tuple(sorted(facilities_by_id))
    sorted_med_ids = tuple(sorted(medicines_by_id))

    inv_filtered = filter_inventory_observations_in_window(snapshot.inventory_observations, main_w)
    inv_map: dict[tuple[str, str], list[HistoricalInventoryObservation]] = {}
    for inv in inv_filtered:
        inv_map.setdefault((inv.facility_id, inv.medicine_id), []).append(inv)

    cons_map: dict[tuple[str, str], tuple[DailyConsumptionRecord, ...]] = {}
    all_cons_dates: list[datetime.date] = []
    for series in snapshot.consumption_histories:
        in_win = tuple(
            sorted(
                (r for r in series.records if main_w.start_date <= r.date <= main_w.end_date),
                key=lambda r: r.date,
            )
        )
        cons_map[(series.facility_id, series.medicine_id)] = in_win
        all_cons_dates.extend(r.date for r in in_win)

    forecasts_by_pair = {(f.facility_id, f.medicine_id): f for f in snapshot.forecasts}

    batches_map: dict[tuple[str, str], list[ExpiryBatch]] = {}
    for b in sorted(snapshot.batches, key=lambda x: (x.facility_id, x.medicine_id, x.batch_id)):
        batches_map.setdefault((b.facility_id, b.medicine_id), []).append(b)

    expiry_summaries_by_pair = {
        (e.facility_id, e.medicine_id): e for e in snapshot.expiry_summaries
    }
    exp_obs_filtered = filter_expiry_observations_in_window(snapshot.expiry_observations, main_w)
    exp_obs_map: dict[tuple[str, str], list[ExpiryObservationRecord]] = {}
    for eo in exp_obs_filtered:
        exp_obs_map.setdefault((eo.facility_id, eo.medicine_id), []).append(eo)

    suppliers_by_id = {s.supplier_id: s for s in snapshot.suppliers}
    sup_by_med_map: dict[str, list[SupplierOption]] = {}
    for s in sorted(snapshot.suppliers, key=lambda x: (x.medicine_id, x.supplier_id)):
        sup_by_med_map.setdefault(s.medicine_id, []).append(s)

    deliv_filtered = filter_deliveries_in_window(snapshot.supplier_deliveries, main_w)
    deliv_by_sup: dict[str, list[SupplierDeliveryObservation]] = {}
    for d in deliv_filtered:
        deliv_by_sup.setdefault(d.supplier_id, []).append(d)

    shares_filtered = filter_shares_in_window(snapshot.supplier_shares, main_w)
    shares_by_med_map: dict[str, list[SupplierSupplyShareRecord]] = {}
    for sh in shares_filtered:
        shares_by_med_map.setdefault(sh.medicine_id, []).append(sh)

    inbounds_map: dict[tuple[str, str], list[InboundShipment]] = {}
    for ship in sorted(snapshot.inbound_shipments, key=lambda s: s.inbound_id):
        inbounds_map.setdefault((ship.facility_id, ship.medicine_id), []).append(ship)

    proc_sug_map: dict[tuple[str, str], list[ProcurementSuggestion]] = {}
    for summary in snapshot.procurement_summaries:
        for sug in sorted(summary.suggestions, key=lambda s: s.suggestion_id):
            proc_sug_map.setdefault((sug.facility_id, sug.medicine_id), []).append(sug)

    links_by_id = {t.link_id: t for t in snapshot.transit_links}
    route_obs_filtered = filter_route_disruptions_in_window(
        snapshot.route_disruption_observations, main_w
    )
    route_obs_map: dict[str, list[RouteDisruptionObservation]] = {}
    for ro in route_obs_filtered:
        route_obs_map.setdefault(ro.transit_link_id, []).append(ro)

    prop_by_id: dict[str, TransferProposal] = {}
    rej_by_key: dict[
        tuple[str | None, str | None, str, str | None, str | None, str], RejectedCandidate
    ] = {}
    for rs in snapshot.redistribution_summaries:
        for p in rs.proposals:
            prop_by_id.setdefault(p.proposal_id, p)
        for rc in rs.rejected_candidates:
            rkey = (
                rc.from_facility_id,
                rc.to_facility_id,
                rc.medicine_id,
                rc.batch_id,
                rc.link_id,
                rc.rejection_reason.value,
            )
            rej_by_key.setdefault(rkey, rc)

    wf_filtered = filter_workflow_events_in_window(snapshot.workflow_events, main_w)
    wf_rej_map: dict[tuple[str, str], list[SanitisedWorkflowEvent]] = {}
    for wf in wf_filtered:
        if wf.new_status == "REJECTED" or wf.rejection_category is not None:
            wf_rej_map.setdefault((wf.facility_id, wf.medicine_id), []).append(wf)

    active_pairs = sorted(
        set(inv_map)
        | set(cons_map)
        | set(forecasts_by_pair)
        | set(batches_map)
        | set(expiry_summaries_by_pair)
        | set(exp_obs_map)
    )
    expected_series = max(1, len(active_pairs))
    inv_dates = [r.observation_date for r in inv_filtered]
    completeness_dates = inv_dates if inv_dates else all_cons_dates

    window_metrics = (
        compute_window_metrics(
            window=short_w,
            observed_dates=completeness_dates,
            expected_series_count=expected_series,
        ),
        compute_window_metrics(
            window=med_w,
            observed_dates=completeness_dates,
            expected_series_count=expected_series,
        ),
        compute_window_metrics(
            window=main_w,
            observed_dates=completeness_dates,
            expected_series_count=expected_series,
        ),
    )

    return SnapshotAggregationIndex(
        main_window=main_w,
        short_window=short_w,
        medium_window=med_w,
        multi_window_metrics=window_metrics,
        facilities_by_id=facilities_by_id,
        medicines_by_id=medicines_by_id,
        sorted_facility_ids=sorted_fac_ids,
        sorted_medicine_ids=sorted_med_ids,
        all_pairs=tuple(active_pairs),
        inv_obs_by_pair={k: tuple(v) for k, v in inv_map.items()},
        consumption_by_pair=cons_map,
        forecasts_by_pair=forecasts_by_pair,
        batches_by_pair={k: tuple(v) for k, v in batches_map.items()},
        expiry_summaries_by_pair=expiry_summaries_by_pair,
        expiry_obs_by_pair={k: tuple(v) for k, v in exp_obs_map.items()},
        suppliers_by_id=suppliers_by_id,
        suppliers_by_medicine={k: tuple(v) for k, v in sup_by_med_map.items()},
        deliveries_by_supplier={k: tuple(v) for k, v in deliv_by_sup.items()},
        shares_by_medicine={k: tuple(v) for k, v in shares_by_med_map.items()},
        inbounds_by_pair={k: tuple(v) for k, v in inbounds_map.items()},
        procurement_suggestions_by_pair={k: tuple(v) for k, v in proc_sug_map.items()},
        links_by_id=links_by_id,
        route_disruptions_by_link={k: tuple(v) for k, v in route_obs_map.items()},
        unique_transfer_proposals=tuple(prop_by_id[k] for k in sorted(prop_by_id)),
        unique_rejected_candidates=tuple(
            rej_by_key[k]
            for k in sorted(
                rej_by_key,
                key=lambda x: (
                    x[0] or "",
                    x[1] or "",
                    x[2],
                    x[3] or "",
                    x[4] or "",
                    x[5],
                ),
            )
        ),
        workflow_events_in_window=wf_filtered,
        workflow_rejections_by_pair={k: tuple(v) for k, v in wf_rej_map.items()},
    )
