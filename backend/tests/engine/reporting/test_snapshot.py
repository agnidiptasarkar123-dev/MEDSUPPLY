import datetime

import pytest
from app.engine.network_intelligence import (
    ExpiryObservationRecord,
    HistoricalInventoryObservation,
    RouteDisruptionObservation,
    SupplierDeliveryObservation,
    SupplierSupplyShareRecord,
)
from app.engine.procurement.domain import SupplierOption
from app.engine.redistribution.domain import TransitLink
from app.engine.reporting import (
    AuditVerificationSnapshot,
    AuditVerificationState,
    ReportConfig,
    ReportingCompatibilityError,
    ReportingValidationError,
    ReportSnapshot,
    ReportSnapshotMetadata,
    SanitisedAuditSummaryRecord,
    SanitisedDecisionSummaryRecord,
    SanitisedWorkflowSummaryRecord,
    create_report_snapshot,
    validate_snapshot_compatibility,
)

from tests.engine.digital_twin.helpers import AS_OF
from tests.engine.reporting.helpers import make_full_reporting_snapshot


def test_snapshot_immutability_fingerprints_and_compatibility_guards() -> None:
    snap_a = make_full_reporting_snapshot(as_of=AS_OF)
    snap_b = make_full_reporting_snapshot(as_of=AS_OF + datetime.timedelta(days=7))
    assert snap_a.metadata.snapshot_fingerprint.startswith("RSNAP-")
    assert snap_a.metadata.snapshot_fingerprint != snap_b.metadata.snapshot_fingerprint

    validate_snapshot_compatibility(snap_a, snap_b)

    # Incompatible contract versions
    bad_ver_meta = snap_b.metadata.model_copy(update={"contract_version": "2.0.0"})
    with pytest.raises(ReportingCompatibilityError):
        validate_snapshot_compatibility(
            snap_a, snap_b.model_copy(update={"metadata": bad_ver_meta})
        )

    # Incompatible config fingerprints
    bad_cfg_meta = snap_b.metadata.model_copy(
        update={"report_configuration_fingerprint": "RCFG-DIFF"}
    )
    with pytest.raises(ReportingCompatibilityError):
        validate_snapshot_compatibility(
            snap_a, snap_b.model_copy(update={"metadata": bad_cfg_meta})
        )

    # Out-of-order snapshot dates
    with pytest.raises(ReportingValidationError):
        validate_snapshot_compatibility(snap_b, snap_a)

    # Different period lengths
    snap_short = make_full_reporting_snapshot(
        as_of=AS_OF + datetime.timedelta(days=7), period_days=14
    )
    with pytest.raises(ReportingCompatibilityError):
        validate_snapshot_compatibility(snap_a, snap_short)

    # Incompatible unit change on same medicine_id
    snap_diff_unit = make_full_reporting_snapshot(
        as_of=AS_OF + datetime.timedelta(days=7), include_second_medicine=True, multi_unit=True
    )
    snap_a_m2 = make_full_reporting_snapshot(
        as_of=AS_OF, include_second_medicine=True, multi_unit=False
    )
    with pytest.raises(ReportingCompatibilityError):
        validate_snapshot_compatibility(snap_a_m2, snap_diff_unit)


def test_snapshot_validation_rejects_bad_configs_periods_and_unverified_contradictions() -> None:
    with pytest.raises(ValueError, match="default_page_size"):
        ReportConfig(default_page_size=50, max_page_size=25)
    with pytest.raises(ValueError, match="comparison_index_weights"):
        ReportConfig(comparison_index_weights=(0.5, 0.5, 0.5))

    with pytest.raises(ValueError, match="NOT_VERIFIED"):
        AuditVerificationSnapshot(
            verification_performed=False,
            verification_state=AuditVerificationState.VERIFIED,
        )
    with pytest.raises(ValueError, match="verified=True"):
        AuditVerificationSnapshot(
            verification_performed=True,
            verification_state=AuditVerificationState.VERIFIED,
            verified=None,
        )
    with pytest.raises(ValueError, match="contradicts"):
        AuditVerificationSnapshot(
            verification_performed=True,
            verification_state=AuditVerificationState.FAILED,
            verified=True,
        )

    with pytest.raises(ValueError, match="as_of_date"):
        ReportSnapshotMetadata(
            report_snapshot_id="S1",
            as_of_date=AS_OF,
            reporting_period_start=AS_OF - datetime.timedelta(days=5),
            reporting_period_end=AS_OF + datetime.timedelta(days=1),
            source_fingerprints={},
        )

    with pytest.raises(ValueError, match="Unknown workflow"):
        SanitisedWorkflowSummaryRecord(
            workflow_id="W1",
            recommendation_type="TRANSFER",
            facility_id="F1",
            medicine_id="M1",
            original_quantity=10,
            current_status="INVALID_STATE",
            source_recommendation_id="R1",
            source_snapshot_fingerprint="FP1",
            created_date=AS_OF,
            updated_date=AS_OF,
        )

    dec = SanitisedDecisionSummaryRecord(
        decision_id="D1",
        workflow_id="W1",
        recommendation_type="TRANSFER",
        facility_id="F1",
        medicine_id="M1",
        actor_role="SUPPLY_MANAGER",
        decision_type="APPROVE",
        reviewed_quantity=10,
        prior_status="PROPOSED",
        new_status="APPROVED",
        decided_date=AS_OF,
    )
    assert dec.decision_id == "D1"

    aud = SanitisedAuditSummaryRecord(
        sequence_number=1,
        event_id="E1",
        facility_id="F1",
        actor_role="ADMIN",
        action="AUDIT_CHECK",
        entity_type="System",
        entity_id="ALL",
        event_date=AS_OF,
    )
    assert aud.sequence_number == 1


def test_snapshot_cross_reference_validators_reject_invalid_entities_and_dates() -> None:
    base = make_full_reporting_snapshot(with_digital_twin=False, with_network_report=False)
    meta = base.metadata

    with pytest.raises(ValueError, match="facilities count"):
        ReportSnapshot(metadata=meta, facilities=(), medicines=base.medicines)
    with pytest.raises(ValueError, match="medicines count"):
        ReportSnapshot(metadata=meta, facilities=base.facilities, medicines=())

    with pytest.raises(ValueError, match="unknown entity"):
        create_report_snapshot(
            snapshot_id="BAD-FC-ENT",
            as_of_date=AS_OF,
            reporting_period_start=meta.reporting_period_start,
            reporting_period_end=AS_OF,
            facilities=base.facilities,
            medicines=base.medicines,
            forecasts=(base.forecasts[0].model_copy(update={"facility_id": "UNKNOWN-FAC"}),),
        )
    with pytest.raises(ValueError, match="as_of_date"):
        create_report_snapshot(
            snapshot_id="BAD-FC-DATE",
            as_of_date=AS_OF,
            reporting_period_start=meta.reporting_period_start,
            reporting_period_end=AS_OF,
            facilities=base.facilities,
            medicines=base.medicines,
            forecasts=(
                base.forecasts[0].model_copy(
                    update={"as_of_date": AS_OF - datetime.timedelta(days=1)}
                ),
            ),
        )
    with pytest.raises(ValueError, match="unknown facility"):
        create_report_snapshot(
            snapshot_id="BAD-BATCH",
            as_of_date=AS_OF,
            reporting_period_start=meta.reporting_period_start,
            reporting_period_end=AS_OF,
            facilities=base.facilities,
            medicines=base.medicines,
            batches=(base.batches[0].model_copy(update={"facility_id": "NOPE"}),),
        )
    with pytest.raises(ValueError, match="unknown entity"):
        create_report_snapshot(
            snapshot_id="BAD-EXP-ENT",
            as_of_date=AS_OF,
            reporting_period_start=meta.reporting_period_start,
            reporting_period_end=AS_OF,
            facilities=base.facilities,
            medicines=base.medicines,
            expiry_summaries=(base.expiry_summaries[0].model_copy(update={"medicine_id": "NOPE"}),),
        )
    with pytest.raises(ValueError, match="Conflicting as_of_date"):
        create_report_snapshot(
            snapshot_id="BAD-EXP-DATE",
            as_of_date=AS_OF,
            reporting_period_start=meta.reporting_period_start,
            reporting_period_end=AS_OF,
            facilities=base.facilities,
            medicines=base.medicines,
            expiry_summaries=(
                base.expiry_summaries[0].model_copy(
                    update={"as_of_date": AS_OF - datetime.timedelta(days=1)}
                ),
            ),
        )
    with pytest.raises(ValueError, match="unknown facility"):
        create_report_snapshot(
            snapshot_id="BAD-LNK",
            as_of_date=AS_OF,
            reporting_period_start=meta.reporting_period_start,
            reporting_period_end=AS_OF,
            facilities=base.facilities,
            medicines=base.medicines,
            transit_links=(
                TransitLink(
                    link_id="L-BAD",
                    from_facility_id="FAC-DONOR",
                    to_facility_id="FAC-NOPE",
                    transit_days=1,
                    max_units=10,
                ),
            ),
        )
    with pytest.raises(ValueError, match="planning_as_of_date"):
        create_report_snapshot(
            snapshot_id="BAD-RS-DATE",
            as_of_date=AS_OF,
            reporting_period_start=meta.reporting_period_start,
            reporting_period_end=AS_OF,
            facilities=base.facilities,
            medicines=base.medicines,
            redistribution_summaries=(
                base.redistribution_summaries[0].model_copy(
                    update={"planning_as_of_date": AS_OF - datetime.timedelta(days=1)}
                ),
            ),
        )
    with pytest.raises(ValueError, match="unknown medicine"):
        create_report_snapshot(
            snapshot_id="BAD-SUP",
            as_of_date=AS_OF,
            reporting_period_start=meta.reporting_period_start,
            reporting_period_end=AS_OF,
            facilities=base.facilities,
            medicines=base.medicines,
            suppliers=(
                SupplierOption(
                    supplier_id="S-BAD",
                    supplier_name="Bad",
                    medicine_id="MED-NOPE",
                    lead_time_days=5,
                ),
            ),
        )
    with pytest.raises(ValueError, match="planning_as_of_date"):
        create_report_snapshot(
            snapshot_id="BAD-PS-DATE",
            as_of_date=AS_OF,
            reporting_period_start=meta.reporting_period_start,
            reporting_period_end=AS_OF,
            facilities=base.facilities,
            medicines=base.medicines,
            procurement_summaries=(
                base.procurement_summaries[0].model_copy(
                    update={"planning_as_of_date": AS_OF - datetime.timedelta(days=1)}
                ),
            ),
        )
    with pytest.raises(ValueError, match="exceeds as_of_date"):
        create_report_snapshot(
            snapshot_id="BAD-INV-FUT",
            as_of_date=AS_OF,
            reporting_period_start=meta.reporting_period_start,
            reporting_period_end=AS_OF,
            facilities=base.facilities,
            medicines=base.medicines,
            inventory_observations=(
                HistoricalInventoryObservation(
                    observation_id="INV-FUT",
                    facility_id="FAC-DONOR",
                    medicine_id="MED-1",
                    observation_date=AS_OF + datetime.timedelta(days=1),
                    usable_stock=10,
                    stockout_status=False,
                    source_record_id="SRC-FUT",
                ),
            ),
        )
    with pytest.raises(ValueError, match="exceeds as_of_date"):
        create_report_snapshot(
            snapshot_id="BAD-EXP-FUT",
            as_of_date=AS_OF,
            reporting_period_start=meta.reporting_period_start,
            reporting_period_end=AS_OF,
            facilities=base.facilities,
            medicines=base.medicines,
            expiry_observations=(
                ExpiryObservationRecord(
                    observation_id="EO-FUT",
                    facility_id="FAC-DONOR",
                    medicine_id="MED-1",
                    batch_id="B-1",
                    observation_date=AS_OF + datetime.timedelta(days=1),
                    observed_wastage_units=5.0,
                    source_record_id="SRC-EO-FUT",
                ),
            ),
        )
    with pytest.raises(ValueError, match="unknown link"):
        create_report_snapshot(
            snapshot_id="BAD-RTE-LNK",
            as_of_date=AS_OF,
            reporting_period_start=meta.reporting_period_start,
            reporting_period_end=AS_OF,
            facilities=base.facilities,
            medicines=base.medicines,
            route_disruption_observations=(
                RouteDisruptionObservation(
                    observation_id="RO-BAD",
                    transit_link_id="LNK-MISSING",
                    disruption_date=AS_OF,
                    route_blocked=True,
                    delay_days=1,
                    effective_capacity_units=0,
                    source_record_id="SRC-RO",
                ),
            ),
        )
    with pytest.raises(ValueError, match="exceeds as_of_date"):
        create_report_snapshot(
            snapshot_id="BAD-SH-FUT",
            as_of_date=AS_OF,
            reporting_period_start=meta.reporting_period_start,
            reporting_period_end=AS_OF,
            facilities=base.facilities,
            medicines=base.medicines,
            suppliers=base.suppliers,
            supplier_shares=(
                SupplierSupplyShareRecord(
                    share_id="SH-FUT",
                    supplier_id="SUP-1",
                    medicine_id="MED-1",
                    supply_share=1.0,
                    total_units_supplied=10,
                    observation_start_date=AS_OF,
                    observation_end_date=AS_OF + datetime.timedelta(days=1),
                    source_record_id="SRC-SH",
                ),
            ),
        )
    with pytest.raises(ValueError, match="unknown entity"):
        create_report_snapshot(
            snapshot_id="BAD-DEL-ENT",
            as_of_date=AS_OF,
            reporting_period_start=meta.reporting_period_start,
            reporting_period_end=AS_OF,
            facilities=base.facilities,
            medicines=base.medicines,
            suppliers=base.suppliers,
            supplier_deliveries=(
                SupplierDeliveryObservation(
                    observation_id="DEL-BAD",
                    supplier_id="SUP-NOPE",
                    medicine_id="MED-1",
                    facility_id="FAC-RECV",
                    expected_date=AS_OF - datetime.timedelta(days=2),
                    actual_date=AS_OF,
                    delay_days=2,
                    quantity_delivered=10,
                    source_record_id="SRC-DEL",
                ),
            ),
        )
