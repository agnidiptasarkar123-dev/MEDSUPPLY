import datetime

from app.engine.decision_intelligence import (
    StockoutExplanationInput,
    explain_stockout,
)
from app.engine.digital_twin import (
    DigitalTwinSimulationResult,
    SupplierDelayEvent,
    TransportDisruptionEvent,
    create_digital_twin_snapshot,
    run_scenario_simulation,
)
from app.engine.expiry.domain import (
    ExpiryBatch,
    ExpiryConfig,
    ExpiryInput,
    ExpiryMedicineInfo,
)
from app.engine.expiry.service import analyze_facility_medicine_expiry
from app.engine.forecasting.domain import Criticality, FacilityInfo, ForecastInput
from app.engine.forecasting.service import forecast_facility_medicine
from app.engine.network_intelligence import (
    HistoricalInventoryObservation,
    NetworkAnalysisConfig,
    NetworkAnalysisSnapshot,
    NetworkSnapshotMetadata,
    SupplierDeliveryObservation,
    SupplierSupplyShareRecord,
    analyze_network_bottlenecks,
)
from app.engine.procurement.domain import (
    InboundShipment,
    InboundSourceType,
    InboundStatus,
    ProcurementConfig,
    ProcurementFacilityMedicineInput,
    ProcurementNetworkInput,
    SupplierOption,
)
from app.engine.procurement.service import plan_network_procurement
from app.engine.redistribution.domain import (
    HistoricalConsumptionSeries,
    RedistributionConfig,
    RedistributionFacility,
    RedistributionInput,
    TransitLink,
)
from app.engine.redistribution.service import plan_redistribution
from app.engine.reporting import (
    AuditVerificationSnapshot,
    AuditVerificationState,
    ReportConfig,
    ReportSnapshot,
    SanitisedAuditSummaryRecord,
    SanitisedWorkflowSummaryRecord,
    create_report_snapshot,
)

from tests.engine.digital_twin.helpers import (
    AS_OF,
    make_forecast_response,
    make_history_records,
    make_scenario,
)


def make_full_reporting_snapshot(
    *,
    as_of: datetime.date = AS_OF,
    period_days: int = 30,
    multi_unit: bool = True,
    with_digital_twin: bool = True,
    with_network_report: bool = True,
    audit_verified: bool | None = None,
    include_second_medicine: bool = False,
) -> ReportSnapshot:
    """Build a complete deterministic Modules 01-08 ReportSnapshot."""
    med_1 = ExpiryMedicineInfo(
        medicine_id="MED-1",
        medicine_name="Amoxicillin 500mg",
        unit="tablets",
        criticality=Criticality.ESSENTIAL,
        minimum_remaining_shelf_life_for_transfer=14,
    )
    med_2 = ExpiryMedicineInfo(
        medicine_id="MED-2",
        medicine_name="Insulin Vial",
        unit="vials" if multi_unit else "tablets",
        criticality=Criticality.ESSENTIAL,
        minimum_remaining_shelf_life_for_transfer=14,
    )
    medicines: tuple[ExpiryMedicineInfo, ...] = (
        (med_1, med_2) if include_second_medicine else (med_1,)
    )

    fac_donor = RedistributionFacility(
        facility_id="FAC-DONOR",
        facility_name="Central Hub",
        facility_type="hospital",
        transport_capacity=500,
    )
    fac_recv = RedistributionFacility(
        facility_id="FAC-RECV",
        facility_name="Rural Clinic",
        facility_type="clinic",
        transport_capacity=300,
    )
    facilities: tuple[RedistributionFacility, ...] = (fac_donor, fac_recv)

    cons_donor = make_history_records(as_of_date=as_of, days=65, mean_units=10.0)
    cons_recv = make_history_records(as_of_date=as_of, days=65, mean_units=20.0)
    b_donor = ExpiryBatch(
        batch_id="B-DONOR-1",
        facility_id="FAC-DONOR",
        medicine_id="MED-1",
        quantity=600,
        expiry_date=as_of + datetime.timedelta(days=25),
    )
    b_recv = ExpiryBatch(
        batch_id="B-RECV-1",
        facility_id="FAC-RECV",
        medicine_id="MED-1",
        quantity=80,
        expiry_date=as_of + datetime.timedelta(days=60),
    )
    batches_list = [b_donor, b_recv]
    if include_second_medicine:
        batches_list.append(
            ExpiryBatch(
                batch_id="B-DONOR-M2",
                facility_id="FAC-DONOR",
                medicine_id="MED-2",
                quantity=50,
                expiry_date=as_of + datetime.timedelta(days=40),
            )
        )
        batches_list.append(
            ExpiryBatch(
                batch_id="B-RECV-M2",
                facility_id="FAC-RECV",
                medicine_id="MED-2",
                quantity=5,
                expiry_date=as_of + datetime.timedelta(days=45),
            )
        )

    fc_donor = forecast_facility_medicine(
        ForecastInput(
            facility=FacilityInfo(facility_id="FAC-DONOR", facility_name="Central Hub"),
            medicine=med_1,
            as_of_date=as_of,
            consumption_history=cons_donor,
            inventory_batches=(b_donor,),
            forecast_horizon_days=31,
        )
    )
    fc_recv = forecast_facility_medicine(
        ForecastInput(
            facility=FacilityInfo(facility_id="FAC-RECV", facility_name="Rural Clinic"),
            medicine=med_1,
            as_of_date=as_of,
            consumption_history=cons_recv,
            inventory_batches=(b_recv,),
            forecast_horizon_days=31,
        )
    )
    forecasts_list = [fc_donor, fc_recv]
    if include_second_medicine:
        forecasts_list.append(
            make_forecast_response(
                facility_id="FAC-DONOR",
                medicine_id="MED-2",
                as_of_date=as_of,
                usable_stock=50,
                daily_units=1.0,
                horizon_days=31,
            ).model_copy(update={"unit": med_2.unit})
        )
        forecasts_list.append(
            make_forecast_response(
                facility_id="FAC-RECV",
                medicine_id="MED-2",
                as_of_date=as_of,
                usable_stock=5,
                daily_units=3.0,
                horizon_days=31,
            ).model_copy(update={"unit": med_2.unit})
        )

    exp_donor = analyze_facility_medicine_expiry(
        ExpiryInput(
            facility=FacilityInfo(facility_id="FAC-DONOR", facility_name="Central Hub"),
            medicine=med_1,
            batches=(b_donor,),
            forecast=fc_donor,
            config=ExpiryConfig(expiry_window_days=30),
        )
    )
    exp_recv = analyze_facility_medicine_expiry(
        ExpiryInput(
            facility=FacilityInfo(facility_id="FAC-RECV", facility_name="Rural Clinic"),
            medicine=med_1,
            batches=(b_recv,),
            forecast=fc_recv,
            config=ExpiryConfig(expiry_window_days=30),
        )
    )
    exp_sums = [exp_donor, exp_recv]
    if include_second_medicine:
        exp_sums.append(
            analyze_facility_medicine_expiry(
                ExpiryInput(
                    facility=FacilityInfo(facility_id="FAC-DONOR", facility_name="Central Hub"),
                    medicine=med_2,
                    batches=(batches_list[2],),
                    forecast=forecasts_list[2],
                    config=ExpiryConfig(expiry_window_days=30),
                )
            )
        )
        exp_sums.append(
            analyze_facility_medicine_expiry(
                ExpiryInput(
                    facility=FacilityInfo(facility_id="FAC-RECV", facility_name="Rural Clinic"),
                    medicine=med_2,
                    batches=(batches_list[3],),
                    forecast=forecasts_list[3],
                    config=ExpiryConfig(expiry_window_days=30),
                )
            )
        )

    links = (
        TransitLink(
            link_id="LNK-D-R",
            from_facility_id="FAC-DONOR",
            to_facility_id="FAC-RECV",
            transit_days=2,
            max_units=250,
        ),
    )
    cons_series = (
        HistoricalConsumptionSeries(
            facility_id="FAC-DONOR", medicine_id="MED-1", records=cons_donor
        ),
        HistoricalConsumptionSeries(facility_id="FAC-RECV", medicine_id="MED-1", records=cons_recv),
    )

    redist_summary = plan_redistribution(
        RedistributionInput(
            as_of_date=as_of,
            facilities=facilities,
            medicines=medicines,
            forecasts=tuple(forecasts_list),
            batches=tuple(batches_list),
            expiry_summaries=tuple(exp_sums),
            transit_links=links,
            consumption_histories=cons_series,
            config=RedistributionConfig(),
        )
    )

    sup_1 = SupplierOption(
        supplier_id="SUP-1",
        supplier_name="GlobalPharma Supply",
        medicine_id="MED-1",
        lead_time_days=5,
        minimum_order_quantity=50,
        order_multiple=10,
        maximum_order_quantity=2000,
        minimum_shelf_life_on_delivery=180,
    )
    sup_list = [sup_1]
    if include_second_medicine:
        sup_list.append(
            SupplierOption(
                supplier_id="SUP-2",
                supplier_name="ColdChain Bio",
                medicine_id="MED-2",
                lead_time_days=7,
                minimum_order_quantity=10,
                order_multiple=5,
                maximum_order_quantity=500,
            )
        )

    matching_props = tuple(
        p
        for p in redist_summary.proposals
        if p.to_facility_id == "FAC-RECV" and p.medicine_id == "MED-1"
    )
    proc_items = (
        ProcurementFacilityMedicineInput(
            facility=FacilityInfo(facility_id="FAC-RECV", facility_name="Rural Clinic"),
            medicine=med_1,
            forecast=fc_recv,
            suppliers=(sup_1,),
            historical_records=cons_recv,
            transfer_proposals=matching_props,
            config=ProcurementConfig(),
        ),
    )
    proc_summary = plan_network_procurement(
        ProcurementNetworkInput(
            as_of_date=as_of,
            items=proc_items,
        )
    )

    expl = explain_stockout(StockoutExplanationInput(forecast=fc_recv))

    inv_obs = tuple(
        HistoricalInventoryObservation(
            observation_id=f"INV-{d}",
            facility_id="FAC-RECV",
            medicine_id="MED-1",
            observation_date=as_of - datetime.timedelta(days=d),
            usable_stock=0 if d in (2, 5, 10) else 25,
            stockout_status=d in (2, 5, 10),
            unmet_demand_units=20.0 if d in (2, 5, 10) else 0.0,
            source_record_id=f"REC-INV-{d}",
        )
        for d in range(15)
    )
    deliveries = (
        SupplierDeliveryObservation(
            observation_id="DEL-1",
            supplier_id="SUP-1",
            medicine_id="MED-1",
            facility_id="FAC-RECV",
            expected_date=as_of - datetime.timedelta(days=12),
            actual_date=as_of - datetime.timedelta(days=10),
            delay_days=2,
            quantity_delivered=100,
            source_record_id="PO-1",
        ),
    )
    shares = (
        SupplierSupplyShareRecord(
            share_id="SH-1",
            supplier_id="SUP-1",
            medicine_id="MED-1",
            supply_share=1.0,
            total_units_supplied=100,
            observation_start_date=as_of - datetime.timedelta(days=29),
            observation_end_date=as_of,
            source_record_id="SRC-SH-1",
        ),
    )

    prop = redist_summary.proposals[0] if redist_summary.proposals else None
    workflows = (
        (
            SanitisedWorkflowSummaryRecord(
                workflow_id="WF-TRF-1",
                recommendation_type="TRANSFER",
                facility_id=prop.from_facility_id,
                to_facility_id=prop.to_facility_id,
                medicine_id=prop.medicine_id,
                batch_id=prop.batch_id,
                original_quantity=prop.quantity,
                current_status="PROPOSED",
                source_recommendation_id=prop.proposal_id,
                source_snapshot_fingerprint="SNAP-FP-1",
                created_date=as_of,
                updated_date=as_of,
            ),
        )
        if prop is not None
        else ()
    )
    audit_entries = (
        SanitisedAuditSummaryRecord(
            sequence_number=1,
            event_id="AUD-00000001-ABC",
            facility_id="FAC-RECV",
            actor_role="SUPPLY_MANAGER",
            action="TRANSFER_REQUEST_CREATED",
            entity_type="WorkflowRecord",
            entity_id="WF-TRF-1",
            previous_status=None,
            new_status="PROPOSED",
            event_date=as_of,
        ),
    )
    if audit_verified is None:
        audit_ver = AuditVerificationSnapshot()
    elif audit_verified:
        audit_ver = AuditVerificationSnapshot(
            verification_performed=True,
            verification_state=AuditVerificationState.VERIFIED,
            verified=True,
            total_entries_checked=1,
            last_verified_sequence=1,
            chain_head_hash_ref="0123456789ABCDEF",
            verification_timestamp=f"{as_of.isoformat()}T00:00:00Z",
        )
    else:
        audit_ver = AuditVerificationSnapshot(
            verification_performed=True,
            verification_state=AuditVerificationState.FAILED,
            verified=False,
            total_entries_checked=1,
            first_invalid_sequence=1,
            verification_failure_type="HASH_MISMATCH",
            verification_errors=("Failure HASH_MISMATCH at sequence 1",),
        )

    dt_results_list: list[DigitalTwinSimulationResult] = []
    dt_inbounds = (
        InboundShipment(
            inbound_id="INB-DT-1",
            facility_id="FAC-RECV",
            medicine_id="MED-1",
            quantity=100,
            expected_arrival_date=as_of + datetime.timedelta(days=2),
            status=InboundStatus.CONFIRMED,
            source_type=InboundSourceType.SUPPLIER_PO,
            expected_batch_expiry_date=as_of + datetime.timedelta(days=180),
        ),
    )
    if with_digital_twin:
        dt_snap = create_digital_twin_snapshot(
            snapshot_id="DT-SNAP-09",
            as_of_date=as_of,
            source_version="v1.0-m09",
            simulator_seed=42,
            facilities=facilities,
            medicines=medicines,
            batches=tuple(batches_list),
            forecasts=tuple(forecasts_list),
            consumption_histories=cons_series,
            expiry_summaries=tuple(exp_sums),
            transit_links=links,
            suppliers=tuple(sup_list),
            inbound_shipments=dt_inbounds,
        )
        scn = make_scenario(
            dt_snap,
            horizon_days=7,
            scenario_id="SCN-ROUTE-BLOCK",
            events=(
                TransportDisruptionEvent(
                    event_id="EVT-BLK",
                    transit_link_id="LNK-D-R",
                    start_date=as_of,
                    end_date=as_of + datetime.timedelta(days=3),
                    route_blocked=True,
                ),
                SupplierDelayEvent(
                    event_id="EVT-SUP-DEL",
                    supplier_id="SUP-1",
                    inbound_shipment_id="INB-DT-1",
                    effective_date=as_of,
                    additional_delay_days=3,
                ),
            ),
        )
        dt_res = run_scenario_simulation(dt_snap, scn)
        dt_results_list.append(dt_res)
    dt_results = tuple(dt_results_list)

    net_report = None
    if with_network_report:
        src_fps = {"m01": "M01-FP"}
        if dt_results:
            src_fps["digital_twin:DT-SNAP-09"] = dt_results[0].provenance.snapshot_fingerprint
        net_snap = NetworkAnalysisSnapshot(
            metadata=NetworkSnapshotMetadata(
                snapshot_id="NET-SNAP-09",
                as_of_date=as_of,
                observation_start_date=as_of - datetime.timedelta(days=period_days - 1),
                observation_end_date=as_of,
                source_fingerprints=src_fps,
            ),
            facilities=facilities,
            medicines=medicines,
            inventory_observations=inv_obs,
            consumption_histories=cons_series,
            forecasts=tuple(forecasts_list),
            batches=tuple(batches_list),
            expiry_summaries=tuple(exp_sums),
            transit_links=links,
            redistribution_summaries=(redist_summary,),
            suppliers=tuple(sup_list),
            supplier_deliveries=deliveries,
            supplier_shares=shares,
            procurement_summaries=(proc_summary,),
            digital_twin_results=dt_results,
        )
        net_report = analyze_network_bottlenecks(net_snap, NetworkAnalysisConfig())

    return create_report_snapshot(
        snapshot_id="REP-SNAP-01",
        as_of_date=as_of,
        reporting_period_start=as_of - datetime.timedelta(days=period_days - 1),
        reporting_period_end=as_of,
        facilities=facilities,
        medicines=medicines,
        forecasts=tuple(forecasts_list),
        batches=tuple(batches_list),
        expiry_summaries=tuple(exp_sums),
        inventory_observations=inv_obs,
        consumption_histories=cons_series,
        transit_links=links,
        redistribution_summaries=(redist_summary,),
        suppliers=tuple(sup_list),
        supplier_deliveries=deliveries,
        supplier_shares=shares,
        procurement_summaries=(proc_summary,),
        explanations=(expl,),
        workflows=workflows,
        decisions=(),
        audit_entries=audit_entries,
        audit_verification=audit_ver,
        digital_twin_results=dt_results,
        network_report=net_report,
        config=ReportConfig(),
    )
