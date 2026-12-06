import datetime

import pytest
from app.engine.digital_twin import (
    compare_scenarios,
    create_digital_twin_snapshot,
)
from app.engine.expiry.domain import ExpiryBatch, ExpiryConfig, ExpiryInput, ExpiryMedicineInfo
from app.engine.expiry.service import analyze_facility_medicine_expiry
from app.engine.forecasting.domain import DailyConsumptionRecord, FacilityInfo
from app.engine.network_intelligence import (
    ExpiryObservationRecord,
    HistoricalInventoryObservation,
    NetworkAnalysisConfig,
    NetworkAnalysisSnapshot,
    NetworkIntelligenceIsolationError,
    NetworkIntelligenceReport,
    NetworkIntelligenceValidationError,
    NetworkSnapshotMetadata,
    RouteDisruptionObservation,
    SanitisedWorkflowEvent,
    SupplierDeliveryObservation,
    SupplierSupplyShareRecord,
    analyze_network_bottlenecks,
)
from app.engine.network_intelligence.validation import (
    safe_divide,
    validate_date_span,
    validate_date_value,
    validate_finite_float,
    validate_non_negative_int,
    validate_optional_text_id,
    validate_positive_int,
    validate_text_id,
    verify_no_sensitive_keys,
    verify_no_sensitive_value,
)
from app.engine.procurement.domain import (
    InboundShipment,
    InboundSourceType,
    InboundStatus,
    SupplierOption,
)
from app.engine.redistribution.domain import (
    HistoricalConsumptionSeries,
    RedistributionFacility,
    TransitLink,
)

from tests.engine.digital_twin.helpers import (
    AS_OF,
    make_scenario,
    make_standard_two_facility_snapshot,
)
from tests.engine.network_intelligence.helpers import (
    make_metadata,
    make_two_facility_network_snapshot,
)


def _rebuild_snapshot(
    base: NetworkAnalysisSnapshot, **overrides: object
) -> NetworkAnalysisSnapshot:
    payload: dict[str, object] = {
        "metadata": base.metadata,
        "facilities": base.facilities,
        "medicines": base.medicines,
        "inventory_observations": base.inventory_observations,
        "consumption_histories": base.consumption_histories,
        "forecasts": base.forecasts,
        "batches": base.batches,
        "expiry_summaries": base.expiry_summaries,
        "transit_links": base.transit_links,
        "redistribution_summaries": base.redistribution_summaries,
        "suppliers": base.suppliers,
        "supplier_deliveries": base.supplier_deliveries,
        "supplier_shares": base.supplier_shares,
        "inbound_shipments": base.inbound_shipments,
        "procurement_summaries": base.procurement_summaries,
        "route_disruption_observations": base.route_disruption_observations,
        "expiry_observations": base.expiry_observations,
        "digital_twin_snapshots": base.digital_twin_snapshots,
        "digital_twin_results": base.digital_twin_results,
        "digital_twin_comparisons": base.digital_twin_comparisons,
        "workflow_events": base.workflow_events,
    }
    payload.update(overrides)
    return NetworkAnalysisSnapshot.model_validate(payload)


def test_validation_rejects_duplicates_invalid_links_shares_and_credentials() -> None:
    snap = make_two_facility_network_snapshot()

    # Conflicting observation dates
    with pytest.raises(ValueError, match="as_of_date"):
        NetworkSnapshotMetadata(
            snapshot_id="BAD-META",
            as_of_date=AS_OF,
            observation_start_date=AS_OF,
            observation_end_date=AS_OF + datetime.timedelta(days=1),
            source_fingerprints={"m01": "abc"},
        )

    # Privacy / isolation gates block secrets & JWT-like tokens
    with pytest.raises(ValueError, match="password_hash"):
        NetworkSnapshotMetadata(
            snapshot_id="SECRET-META",
            as_of_date=AS_OF,
            observation_start_date=AS_OF - datetime.timedelta(days=10),
            observation_end_date=AS_OF,
            source_fingerprints={"password_hash": "leak"},
        )
    with pytest.raises(ValueError, match="credential-like"):
        SanitisedWorkflowEvent(
            event_id="EV-BAD",
            workflow_id="WF-1",
            recommendation_type="TRANSFER",
            facility_id="FAC-DONOR",
            medicine_id="MED-1",
            action="Bearer eyJhbGciOi",
            new_status="APPROVED",
            event_date=AS_OF,
        )

    # Unknown workflow state rejected
    with pytest.raises(ValueError, match="Unknown workflow new_status"):
        SanitisedWorkflowEvent(
            event_id="EV-UNK-STATE",
            workflow_id="WF-1",
            recommendation_type="TRANSFER",
            facility_id="FAC-DONOR",
            medicine_id="MED-1",
            action="TRANSFER_APPROVED",
            new_status="INVENTED_STATUS",
            event_date=AS_OF,
        )

    # Duplicate suppliers rejected cleanly
    with pytest.raises(ValueError, match="supplier_id"):
        _rebuild_snapshot(
            snap,
            suppliers=(
                snap.suppliers[0],
                SupplierOption(
                    supplier_id=snap.suppliers[0].supplier_id,
                    supplier_name="Duplicate",
                    medicine_id="MED-1",
                    lead_time_days=5,
                ),
            ),
        )

    # Duplicate transit link & unknown endpoint rejected
    with pytest.raises(ValueError, match="link_id"):
        _rebuild_snapshot(snap, transit_links=(snap.transit_links[0], snap.transit_links[0]))

    with pytest.raises(ValueError, match="unknown facility"):
        _rebuild_snapshot(
            snap,
            transit_links=(
                TransitLink(
                    link_id="LNK-UNK",
                    from_facility_id="FAC-UNKNOWN",
                    to_facility_id="FAC-RECV",
                    transit_days=2,
                    max_units=50,
                ),
            ),
        )

    # Duplicate facilities rejected
    with pytest.raises(ValueError, match="facility_id"):
        _rebuild_snapshot(
            snap,
            facilities=(
                snap.facilities[0],
                RedistributionFacility(
                    facility_id=snap.facilities[0].facility_id, facility_name="Dup"
                ),
            ),
        )

    # Duplicate inventory observations rejected
    o = snap.inventory_observations[0]
    with pytest.raises(ValueError, match="Duplicate inventory observation"):
        _rebuild_snapshot(
            snap,
            inventory_observations=(
                o,
                HistoricalInventoryObservation(
                    observation_id="INVOBS-DUP",
                    facility_id=o.facility_id,
                    medicine_id=o.medicine_id,
                    observation_date=o.observation_date,
                    usable_stock=10,
                    stockout_status=False,
                    source_record_id="SRC-DUP",
                ),
            ),
        )

    # Invalid supplier share sum rejected
    with pytest.raises(ValueError, match="sum to"):
        _rebuild_snapshot(
            snap,
            supplier_shares=(
                SupplierSupplyShareRecord(
                    share_id="SH-BAD",
                    supplier_id="SUP-1",
                    medicine_id="MED-1",
                    supply_share=0.6,
                    total_units_supplied=60,
                    observation_start_date=AS_OF - datetime.timedelta(days=10),
                    observation_end_date=AS_OF,
                    source_record_id="SRC-SH",
                ),
            ),
        )

    # Inconsistent supplier delay days rejected
    with pytest.raises(ValueError, match="delay_days"):
        SupplierDeliveryObservation(
            observation_id="DEL-BAD",
            supplier_id="SUP-1",
            medicine_id="MED-1",
            facility_id="FAC-DONOR",
            expected_date=AS_OF - datetime.timedelta(days=5),
            actual_date=AS_OF,
            delay_days=1,
            quantity_delivered=10,
            source_record_id="PO-1",
        )

    # Unknown link reference on route disruption rejected
    with pytest.raises(ValueError, match="unknown link"):
        _rebuild_snapshot(
            snap,
            route_disruption_observations=(
                RouteDisruptionObservation(
                    observation_id="RDO-BAD",
                    transit_link_id="LNK-MISSING",
                    disruption_date=AS_OF,
                    effective_capacity_units=0,
                    source_record_id="SRC-RDO",
                ),
            ),
        )

    # Conflicting Digital Twin fingerprint & date rejected
    dt_snap = make_standard_two_facility_snapshot()
    with pytest.raises(ValueError, match="fingerprint"):
        NetworkAnalysisSnapshot(
            metadata=make_metadata(
                source_fingerprints={f"digital_twin:{dt_snap.metadata.snapshot_id}": "MISMATCH"}
            ),
            facilities=snap.facilities,
            medicines=snap.medicines,
            digital_twin_snapshots=(dt_snap,),
        )

    bad_dt = create_digital_twin_snapshot(
        snapshot_id="DT-BAD-DATE",
        as_of_date=AS_OF - datetime.timedelta(days=1),
        source_version="1.0",
        simulator_seed=1,
        facilities=dt_snap.facilities,
        medicines=dt_snap.medicines,
        batches=dt_snap.batches,
        forecasts=tuple(
            f.model_copy(
                update={
                    "as_of_date": AS_OF - datetime.timedelta(days=1),
                    "daily_forecasts": (
                        f.daily_forecasts[0].model_copy(
                            update={"forecast_date": AS_OF - datetime.timedelta(days=1)}
                        ),
                    ),
                }
            )
            for f in dt_snap.forecasts
        ),
    )
    with pytest.raises(ValueError, match="as_of_date"):
        NetworkAnalysisSnapshot(
            metadata=make_metadata(),
            facilities=snap.facilities,
            medicines=snap.medicines,
            digital_twin_snapshots=(bad_dt,),
        )

    # Invalid config ordering, negative stock, future observation date, unknown batch
    with pytest.raises(ValueError, match="short_window_days"):
        NetworkAnalysisConfig(short_window_days=90, medium_window_days=30, main_window_days=60)
    with pytest.raises(ValueError, match="high_hhi_threshold"):
        NetworkAnalysisConfig(high_hhi_threshold=0.9, critical_hhi_threshold=0.5)
    with pytest.raises(ValueError, match="usable_stock"):
        HistoricalInventoryObservation(
            observation_id="OBS-NEG",
            facility_id="FAC-DONOR",
            medicine_id="MED-1",
            observation_date=AS_OF,
            usable_stock=-1,
            stockout_status=False,
            source_record_id="SRC-NEG",
        )
    with pytest.raises(ValueError, match="as_of_date"):
        _rebuild_snapshot(
            snap,
            inventory_observations=(
                HistoricalInventoryObservation(
                    observation_id="OBS-FUT",
                    facility_id="FAC-DONOR",
                    medicine_id="MED-1",
                    observation_date=AS_OF + datetime.timedelta(days=2),
                    usable_stock=10,
                    stockout_status=False,
                    source_record_id="SRC-FUT",
                ),
            ),
        )
    with pytest.raises(ValueError, match="unknown facility or medicine"):
        _rebuild_snapshot(
            snap,
            batches=(
                ExpiryBatch(
                    batch_id="B-BAD",
                    facility_id="FAC-NONE",
                    medicine_id="MED-1",
                    quantity=10,
                    expiry_date=AS_OF + datetime.timedelta(days=10),
                ),
            ),
        )


def test_direct_validation_primitive_guards() -> None:
    assert validate_optional_text_id(None, "opt") is None
    assert validate_optional_text_id("  OK  ", "opt") == "OK"
    assert validate_text_id(" X ", "x") == "X"
    assert safe_divide(5.0, 0.0) is None
    assert safe_divide(6.0, 2.0) == 3.0

    with pytest.raises(NetworkIntelligenceValidationError):
        validate_text_id(123, "id")
    with pytest.raises(NetworkIntelligenceValidationError):
        validate_text_id("   ", "id")
    with pytest.raises(NetworkIntelligenceValidationError):
        validate_text_id("x" * 10, "id", max_length=5)
    with pytest.raises(NetworkIntelligenceValidationError):
        validate_date_value("2026-04-01", "dt")
    with pytest.raises(NetworkIntelligenceValidationError):
        validate_date_value(datetime.datetime(2026, 4, 1), "dt")
    with pytest.raises(NetworkIntelligenceValidationError):
        validate_date_span(AS_OF, AS_OF - datetime.timedelta(days=1))
    with pytest.raises(NetworkIntelligenceValidationError):
        validate_non_negative_int(True, "flag")
    with pytest.raises(NetworkIntelligenceValidationError):
        validate_non_negative_int(-1, "neg")
    with pytest.raises(NetworkIntelligenceValidationError):
        validate_positive_int(False, "flag")
    with pytest.raises(NetworkIntelligenceValidationError):
        validate_positive_int(0, "zero")
    with pytest.raises(NetworkIntelligenceValidationError):
        validate_finite_float("bad", "flt")
    with pytest.raises(NetworkIntelligenceValidationError):
        validate_finite_float(float("nan"), "flt")
    with pytest.raises(NetworkIntelligenceValidationError):
        validate_finite_float(-1.0, "flt", min_value=0.0)
    with pytest.raises(NetworkIntelligenceIsolationError):
        verify_no_sensitive_value("Bearer secret-tok", "hdr")
    with pytest.raises(NetworkIntelligenceIsolationError):
        verify_no_sensitive_keys({"nested": [{"access_token": "x"}]})
    verify_no_sensitive_keys({"safe": [123, "ok"]})

    # Additional NetworkAnalysisSnapshot cross-reference error branches
    snap = make_two_facility_network_snapshot()
    with pytest.raises(ValueError, match="facilities count"):
        _rebuild_snapshot(snap, facilities=())
    with pytest.raises(ValueError, match="medicines count"):
        _rebuild_snapshot(snap, medicines=())
    with pytest.raises(ValueError, match="Duplicate consumption"):
        _rebuild_snapshot(
            snap,
            consumption_histories=(snap.consumption_histories[0], snap.consumption_histories[0]),
        )
    with pytest.raises(ValueError, match="Duplicate forecast"):
        _rebuild_snapshot(snap, forecasts=(snap.forecasts[0], snap.forecasts[0]))
    with pytest.raises(ValueError, match="Conflicting snapshot as_of_date"):
        _rebuild_snapshot(
            snap,
            forecasts=(
                snap.forecasts[0].model_copy(
                    update={"as_of_date": AS_OF - datetime.timedelta(days=1)}
                ),
            ),
        )
    with pytest.raises(ValueError, match="unknown medicine"):
        _rebuild_snapshot(
            snap,
            suppliers=(
                SupplierOption(
                    supplier_id="SUP-X",
                    supplier_name="Unknown Med Sup",
                    medicine_id="MED-NONE",
                    lead_time_days=5,
                ),
            ),
        )
    with pytest.raises(ValueError, match="SanitisedWorkflowEvent"):
        _rebuild_snapshot(
            snap,
            workflow_events=(
                SanitisedWorkflowEvent(
                    event_id="WF-UNK-FAC",
                    workflow_id="WF-1",
                    recommendation_type="TRANSFER",
                    facility_id="FAC-NOPE",
                    medicine_id="MED-1",
                    action="TRANSFER_APPROVED",
                    new_status="APPROVED",
                    event_date=AS_OF,
                ),
            ),
        )
    with pytest.raises(ValueError, match="event_date exceeds"):
        _rebuild_snapshot(
            snap,
            workflow_events=(
                SanitisedWorkflowEvent(
                    event_id="WF-FUT",
                    workflow_id="WF-1",
                    recommendation_type="TRANSFER",
                    facility_id="FAC-DONOR",
                    medicine_id="MED-1",
                    action="TRANSFER_APPROVED",
                    new_status="APPROVED",
                    event_date=AS_OF + datetime.timedelta(days=1),
                ),
            ),
        )


def test_domain_cross_reference_validation_complete() -> None:
    snap = make_two_facility_network_snapshot()

    # Observation list size limit & unknown inventory entity
    with pytest.raises(ValueError, match="unknown entity"):
        _rebuild_snapshot(
            snap,
            inventory_observations=(
                HistoricalInventoryObservation(
                    observation_id="INV-UNK",
                    facility_id="FAC-NOPE",
                    medicine_id="MED-1",
                    observation_date=AS_OF,
                    usable_stock=10,
                    stockout_status=False,
                    source_record_id="SRC-U",
                ),
            ),
        )

    # Consumption history unknown entity, future date, duplicate date
    with pytest.raises(ValueError, match="unknown entity"):
        _rebuild_snapshot(
            snap,
            consumption_histories=(
                HistoricalConsumptionSeries(
                    facility_id="FAC-NOPE", medicine_id="MED-1", records=()
                ),
            ),
        )
    with pytest.raises(ValueError, match="exceeds as_of_date"):
        _rebuild_snapshot(
            snap,
            consumption_histories=(
                HistoricalConsumptionSeries(
                    facility_id="FAC-DONOR",
                    medicine_id="MED-1",
                    records=(
                        DailyConsumptionRecord(
                            date=AS_OF + datetime.timedelta(days=1), units_used=5.0
                        ),
                    ),
                ),
            ),
        )
    with pytest.raises(ValueError, match="Duplicate consumption date"):
        _rebuild_snapshot(
            snap,
            consumption_histories=(
                HistoricalConsumptionSeries(
                    facility_id="FAC-DONOR",
                    medicine_id="MED-1",
                    records=(
                        DailyConsumptionRecord(date=AS_OF, units_used=5.0),
                        DailyConsumptionRecord(date=AS_OF, units_used=6.0),
                    ),
                ),
            ),
        )

    # Forecast unknown entity & ExpirySummary unknown/conflicting/duplicate
    with pytest.raises(ValueError, match="unknown entity"):
        _rebuild_snapshot(
            snap,
            forecasts=(snap.forecasts[0].model_copy(update={"facility_id": "FAC-NOPE"}),),
        )
    med_exp = snap.medicines[0]
    assert isinstance(med_exp, ExpiryMedicineInfo)
    exp_ok = analyze_facility_medicine_expiry(
        ExpiryInput(
            facility=FacilityInfo(facility_id="FAC-DONOR", facility_name="Central Hub"),
            medicine=med_exp,
            batches=(snap.batches[0],),
            forecast=snap.forecasts[0],
            config=ExpiryConfig(expiry_window_days=29),
        )
    )
    with pytest.raises(ValueError, match="unknown entity"):
        _rebuild_snapshot(
            snap,
            expiry_summaries=(exp_ok.model_copy(update={"facility_id": "FAC-NOPE"}),),
        )
    with pytest.raises(ValueError, match="Conflicting as_of_date"):
        _rebuild_snapshot(
            snap,
            expiry_summaries=(
                exp_ok.model_copy(update={"as_of_date": AS_OF - datetime.timedelta(days=1)}),
            ),
        )
    with pytest.raises(ValueError, match="Duplicate expiry summary"):
        _rebuild_snapshot(snap, expiry_summaries=(exp_ok, exp_ok))

    # InboundShipment, SupplierDelivery, SupplierShare, ExpiryObs, Workflow to_facility_id guards
    with pytest.raises(ValueError, match="unknown entity"):
        _rebuild_snapshot(
            snap,
            inbound_shipments=(
                InboundShipment(
                    inbound_id="INB-U",
                    facility_id="FAC-NOPE",
                    medicine_id="MED-1",
                    quantity=10,
                    expected_arrival_date=AS_OF + datetime.timedelta(days=2),
                    status=InboundStatus.CONFIRMED,
                    source_type=InboundSourceType.SUPPLIER_PO,
                ),
            ),
        )
    with pytest.raises(ValueError, match="unknown ID"):
        _rebuild_snapshot(
            snap,
            supplier_deliveries=(
                SupplierDeliveryObservation(
                    observation_id="DEL-U",
                    supplier_id="SUP-NOPE",
                    medicine_id="MED-1",
                    facility_id="FAC-DONOR",
                    expected_date=AS_OF,
                    actual_date=AS_OF,
                    delay_days=0,
                    quantity_delivered=10,
                    source_record_id="PO-U",
                ),
            ),
        )
    with pytest.raises(ValueError, match="exceeds as_of_date"):
        _rebuild_snapshot(
            snap,
            supplier_deliveries=(
                SupplierDeliveryObservation(
                    observation_id="DEL-F",
                    supplier_id="SUP-1",
                    medicine_id="MED-1",
                    facility_id="FAC-DONOR",
                    expected_date=AS_OF,
                    actual_date=AS_OF + datetime.timedelta(days=1),
                    delay_days=1,
                    quantity_delivered=10,
                    source_record_id="PO-F",
                ),
            ),
        )
    with pytest.raises(ValueError, match="unknown entity"):
        _rebuild_snapshot(
            snap,
            supplier_shares=(
                SupplierSupplyShareRecord(
                    share_id="SH-U",
                    supplier_id="SUP-NOPE",
                    medicine_id="MED-1",
                    supply_share=1.0,
                    total_units_supplied=10,
                    observation_start_date=AS_OF,
                    observation_end_date=AS_OF,
                    source_record_id="SRC-U",
                ),
            ),
        )
    with pytest.raises(ValueError, match="exceeds as_of_date"):
        _rebuild_snapshot(
            snap,
            supplier_shares=(
                SupplierSupplyShareRecord(
                    share_id="SH-F",
                    supplier_id="SUP-1",
                    medicine_id="MED-1",
                    supply_share=1.0,
                    total_units_supplied=10,
                    observation_start_date=AS_OF,
                    observation_end_date=AS_OF + datetime.timedelta(days=1),
                    source_record_id="SRC-F",
                ),
            ),
        )
    with pytest.raises(ValueError, match="unknown entity"):
        _rebuild_snapshot(
            snap,
            expiry_observations=(
                ExpiryObservationRecord(
                    observation_id="EO-U",
                    facility_id="FAC-NOPE",
                    medicine_id="MED-1",
                    batch_id="B1",
                    observation_date=AS_OF,
                    observed_wastage_units=5.0,
                    source_record_id="SRC-EO-U",
                ),
            ),
        )
    with pytest.raises(ValueError, match="exceeds as_of_date"):
        _rebuild_snapshot(
            snap,
            expiry_observations=(
                ExpiryObservationRecord(
                    observation_id="EO-F",
                    facility_id="FAC-DONOR",
                    medicine_id="MED-1",
                    batch_id="B1",
                    observation_date=AS_OF + datetime.timedelta(days=1),
                    observed_wastage_units=5.0,
                    source_record_id="SRC-EO-F",
                ),
            ),
        )
    with pytest.raises(ValueError, match="unknown to_facility_id"):
        _rebuild_snapshot(
            snap,
            workflow_events=(
                SanitisedWorkflowEvent(
                    event_id="WF-BAD-TO",
                    workflow_id="WF-1",
                    recommendation_type="TRANSFER",
                    facility_id="FAC-DONOR",
                    to_facility_id="FAC-NOPE",
                    medicine_id="MED-1",
                    action="TRANSFER_APPROVED",
                    new_status="APPROVED",
                    event_date=AS_OF,
                ),
            ),
        )

    # MultiScenarioComparisonResult fingerprint conflict + Report invariant checks
    dt_base = make_standard_two_facility_snapshot()
    dt_cmp = compare_scenarios(dt_base, (make_scenario(dt_base, scenario_id="SC-CMP"),))
    dt_other = create_digital_twin_snapshot(
        snapshot_id=dt_base.metadata.snapshot_id,
        as_of_date=AS_OF,
        source_version="alt",
        simulator_seed=77,
        facilities=dt_base.facilities,
        medicines=dt_base.medicines,
        batches=dt_base.batches,
        forecasts=dt_base.forecasts,
    )
    with pytest.raises(ValueError, match="MultiScenarioComparisonResult"):
        _rebuild_snapshot(
            snap,
            digital_twin_snapshots=(dt_other,),
            digital_twin_comparisons=(dt_cmp,),
        )

    rpt = analyze_network_bottlenecks(snap, NetworkAnalysisConfig())
    raw_rpt = rpt.model_dump()
    if rpt.findings:
        with pytest.raises(ValueError, match="Duplicate finding_id"):
            NetworkIntelligenceReport.model_validate(
                {**raw_rpt, "findings": [raw_rpt["findings"][0], raw_rpt["findings"][0]]}
            )
    with pytest.raises(ValueError, match="affected_medicines"):
        NetworkIntelligenceReport.model_validate({**raw_rpt, "affected_medicines": []})
