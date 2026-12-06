from collections.abc import Sequence

from app.engine.expiry.domain import (
    ExpiryBatch,
    ExpiryConfig,
    ExpiryInput,
    ExpiryMedicineInfo,
    FacilityMedicineExpirySummary,
)
from app.engine.expiry.service import analyze_facility_medicine_expiry
from app.engine.forecasting.domain import (
    DailyConsumptionRecord,
    ForecastInput,
    ForecastResponse,
    InventoryBatch,
)
from app.engine.forecasting.service import forecast_facility_medicine
from app.engine.redistribution.allocation import run_greedy_allocation
from app.engine.redistribution.domain import (
    ConfirmedInboundShipment,
    DonorCandidate,
    HistoricalConsumptionSeries,
    ReceiverCandidate,
    RedistributionConfig,
    RedistributionFacility,
    RedistributionInput,
    RedistributionSummary,
    RejectedCandidate,
    RejectionReason,
    SafetyStockOverride,
    SafetyStockResult,
    TransitLink,
)
from app.engine.redistribution.donors import assess_donor_candidate
from app.engine.redistribution.recipients import assess_receiver_candidate
from app.engine.redistribution.safety_stock import calculate_safety_stock
from app.engine.redistribution.transport import index_transit_links


def plan_redistribution(request: RedistributionInput) -> RedistributionSummary:
    """Compute a deterministic, advisory-only regional medicine redistribution plan.

    Integrates Module 01 stockout forecasts, Module 02 FEFO expiry projections,
    historical daily consumption variability for donor safety stock, directed transit
    links, and receiver FEFO absorption verification across the entire regional network.

    Never mutates inputs or modifies physical inventory.

    Args:
        request: Validated, immutable ``RedistributionInput`` snapshot.

    Returns:
        Immutable ``RedistributionSummary`` with proposals, rejections, and reconciled totals.
    """
    as_of_date = request.as_of_date
    medicines_by_id = {m.medicine_id: m for m in request.medicines}
    forecasts_by_pair: dict[tuple[str, str], ForecastResponse] = {
        (f.facility_id, f.medicine_id): f for f in request.forecasts
    }
    expiry_by_pair: dict[tuple[str, str], FacilityMedicineExpirySummary] = {
        (e.facility_id, e.medicine_id): e for e in request.expiry_summaries
    }
    batches_by_pair: dict[tuple[str, str], list[InventoryBatch]] = {}
    for batch in request.batches:
        batches_by_pair.setdefault((batch.facility_id, batch.medicine_id), []).append(batch)
    immutable_batches_by_pair: dict[tuple[str, str], tuple[InventoryBatch, ...]] = {
        pair: tuple(items) for pair, items in batches_by_pair.items()
    }

    histories_by_pair: dict[tuple[str, str], tuple[DailyConsumptionRecord, ...]] = {
        (h.facility_id, h.medicine_id): h.records for h in request.consumption_histories
    }
    overrides_by_pair: dict[tuple[str, str], SafetyStockOverride] = {
        (o.facility_id, o.medicine_id): o for o in request.safety_stock_overrides
    }
    inbound_by_pair_list: dict[tuple[str, str], list[ConfirmedInboundShipment]] = {}
    for shipment in request.confirmed_inbound_shipments:
        inbound_by_pair_list.setdefault((shipment.to_facility_id, shipment.medicine_id), []).append(
            shipment
        )
    confirmed_inbound_by_pair = {pair: tuple(items) for pair, items in inbound_by_pair_list.items()}

    links_by_edge = index_transit_links(request.transit_links)

    all_pairs = sorted(forecasts_by_pair.keys())
    receiver_assessments: list[ReceiverCandidate] = []
    donor_assessments: list[DonorCandidate] = []
    safety_stocks_by_pair: dict[tuple[str, str], SafetyStockResult] = {}
    pair_rejections: list[RejectedCandidate] = []

    for pair in all_pairs:
        fac_id, med_id = pair
        forecast = forecasts_by_pair[pair]
        pair_batches = immutable_batches_by_pair.get(pair, ())
        pair_inbound = confirmed_inbound_by_pair.get(pair, ())

        receiver = assess_receiver_candidate(
            forecast=forecast,
            existing_batches=pair_batches,
            confirmed_inbound=pair_inbound,
            config=request.config,
        )
        receiver_assessments.append(receiver)
        if not receiver.eligible and receiver.rejection_reason is not None:
            pair_rejections.append(
                RejectedCandidate(
                    from_facility_id=None,
                    to_facility_id=fac_id,
                    medicine_id=med_id,
                    batch_id=None,
                    link_id=None,
                    rejection_reason=receiver.rejection_reason,
                    detail=receiver.explanation,
                )
            )

        expiry_summary = expiry_by_pair.get(pair)
        if expiry_summary is None:
            continue

        hist = histories_by_pair.get(pair)
        override = overrides_by_pair.get(pair)
        safety_res = calculate_safety_stock(
            facility_id=fac_id,
            medicine_id=med_id,
            as_of_date=as_of_date,
            historical_records=hist,
            z_score=request.config.safety_stock_z_score,
            protection_horizon_days=request.config.donor_protection_horizon_days,
            min_observations=request.config.min_safety_stock_observations,
            override=override,
        )
        safety_stocks_by_pair[pair] = safety_res

        donor = assess_donor_candidate(
            forecast=forecast,
            expiry_summary=expiry_summary,
            medicine=medicines_by_id[med_id],
            historical_records=hist,
            safety_stock_override=override,
            config=request.config,
        )
        donor_assessments.append(donor)
        if not donor.eligible and donor.rejection_reason is not None:
            pair_rejections.append(
                RejectedCandidate(
                    from_facility_id=fac_id,
                    to_facility_id=None,
                    medicine_id=med_id,
                    batch_id=None,
                    link_id=None,
                    rejection_reason=donor.rejection_reason,
                    detail=donor.explanation,
                )
            )
        for batch_id, b_reason, b_detail in donor.rejected_batch_reasons:
            pair_rejections.append(
                RejectedCandidate(
                    from_facility_id=fac_id,
                    to_facility_id=None,
                    medicine_id=med_id,
                    batch_id=batch_id,
                    link_id=None,
                    rejection_reason=b_reason,
                    detail=b_detail,
                )
            )

    eligible_receivers = [r for r in receiver_assessments if r.eligible]
    eligible_donors = [d for d in donor_assessments if d.eligible]

    allocation = run_greedy_allocation(
        as_of_date=as_of_date,
        receivers=eligible_receivers,
        donors=eligible_donors,
        links_by_edge=links_by_edge,
        medicines_by_id=medicines_by_id,
        forecasts_by_pair=forecasts_by_pair,
        batches_by_pair=immutable_batches_by_pair,
        confirmed_inbound_by_pair=confirmed_inbound_by_pair,
        safety_stocks_by_pair=safety_stocks_by_pair,
        config=request.config,
    )

    all_rejected = tuple(pair_rejections) + allocation.rejected_candidates
    rejection_counts: dict[RejectionReason, int] = {}
    for rej in all_rejected:
        rejection_counts[rej.rejection_reason] = rejection_counts.get(rej.rejection_reason, 0) + 1

    proposed_units = sum(p.quantity for p in allocation.proposals)
    total_wastage_avoided = sum(p.projected_wastage_avoided for p in allocation.proposals)
    donor_facility_ids = {d.facility_id for d in eligible_donors}

    return RedistributionSummary(
        planning_as_of_date=as_of_date,
        facilities_analysed=len(request.facilities),
        medicines_analysed=len(request.medicines),
        receivers_identified=len(eligible_receivers),
        donor_facilities_identified=len(donor_facility_ids),
        eligible_routes=allocation.eligible_route_count,
        rejected_routes=allocation.rejected_route_count,
        proposals_generated=len(allocation.proposals),
        proposed_transfer_units=proposed_units,
        projected_wastage_avoided=total_wastage_avoided,
        unresolved_shortage_count=allocation.unresolved_shortage_count,
        unresolved_shortage_units=allocation.unresolved_shortage_units,
        rejection_reason_counts=rejection_counts,
        receiver_assessments=tuple(receiver_assessments),
        donor_assessments=tuple(donor_assessments),
        proposals=allocation.proposals,
        rejected_candidates=all_rejected,
    )


def plan_redistribution_from_forecast_inputs(
    *,
    forecast_inputs: Sequence[ForecastInput],
    facilities: Sequence[RedistributionFacility],
    medicines: Sequence[ExpiryMedicineInfo],
    transit_links: Sequence[TransitLink],
    safety_stock_overrides: Sequence[SafetyStockOverride] = (),
    confirmed_inbound_shipments: Sequence[ConfirmedInboundShipment] = (),
    config: RedistributionConfig | None = None,
    expiry_config: ExpiryConfig | None = None,
) -> RedistributionSummary:
    """Execute the full Module 01 -> Module 02 -> Module 03 pipeline from raw inputs.

    Args:
        forecast_inputs: Module 01 ``ForecastInput`` snapshots across the network.
        facilities: Regional facility definitions.
        medicines: Regional medicine definitions including transfer shelf-life limits.
        transit_links: Directed transportation network edges.
        safety_stock_overrides: Optional explicit safety-stock overrides.
        confirmed_inbound_shipments: Optional explicit confirmed inbound deliveries.
        config: Optional Module 03 ``RedistributionConfig``.
        expiry_config: Optional Module 02 ``ExpiryConfig``.

    Returns:
        Complete ``RedistributionSummary`` for the regional network.
    """
    active_config = config if config is not None else RedistributionConfig()
    active_expiry_config = expiry_config if expiry_config is not None else ExpiryConfig()
    required_horizon = max(
        active_expiry_config.effective_horizon_days + 1,
        active_config.target_cover_days
        + max((lnk.transit_days for lnk in transit_links), default=1),
        active_config.donor_protection_horizon_days,
    )

    med_map = {m.medicine_id: m for m in medicines}
    all_batches: list[ExpiryBatch] = []
    all_forecasts: list[ForecastResponse] = []
    all_expiry_summaries: list[FacilityMedicineExpirySummary] = []
    all_histories: list[HistoricalConsumptionSeries] = []

    fac_map = {f.facility_id: f for f in facilities}
    as_of_date = forecast_inputs[0].as_of_date

    for fi in forecast_inputs:
        adjusted_fi = (
            fi
            if fi.forecast_horizon_days >= required_horizon
            else ForecastInput(
                facility=fi.facility,
                medicine=fi.medicine,
                as_of_date=fi.as_of_date,
                consumption_history=fi.consumption_history,
                inventory_batches=fi.inventory_batches,
                forecast_horizon_days=required_horizon,
                alpha=fi.alpha,
            )
        )
        f_resp = forecast_facility_medicine(adjusted_fi)
        all_forecasts.append(f_resp)

        owned_batches = tuple(
            ExpiryBatch(
                batch_id=b.batch_id,
                facility_id=fi.facility.facility_id,
                medicine_id=fi.medicine.medicine_id,
                quantity=b.quantity,
                expiry_date=b.expiry_date,
            )
            for b in fi.inventory_batches
        )
        all_batches.extend(owned_batches)

        med_info = med_map[fi.medicine.medicine_id]
        exp_summary = analyze_facility_medicine_expiry(
            ExpiryInput(
                facility=fac_map[fi.facility.facility_id],
                medicine=med_info,
                batches=owned_batches,
                forecast=f_resp,
                config=active_expiry_config,
            )
        )
        all_expiry_summaries.append(exp_summary)
        all_histories.append(
            HistoricalConsumptionSeries(
                facility_id=fi.facility.facility_id,
                medicine_id=fi.medicine.medicine_id,
                records=fi.consumption_history,
            )
        )

    redistribution_input = RedistributionInput(
        as_of_date=as_of_date,
        facilities=tuple(facilities),
        medicines=tuple(medicines),
        batches=tuple(all_batches),
        forecasts=tuple(all_forecasts),
        expiry_summaries=tuple(all_expiry_summaries),
        transit_links=tuple(transit_links),
        consumption_histories=tuple(all_histories),
        safety_stock_overrides=tuple(safety_stock_overrides),
        confirmed_inbound_shipments=tuple(confirmed_inbound_shipments),
        config=active_config,
    )
    return plan_redistribution(redistribution_input)
