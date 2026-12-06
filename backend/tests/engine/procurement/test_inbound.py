import datetime

from app.engine.procurement import (
    InboundSourceType,
    InboundStatus,
    classify_inbound_supply,
    to_confirmed_inbound_shipments,
)

from tests.engine.procurement.helpers import make_shipment, make_transfer_proposal


def test_classify_inbound_separates_committed_proposed_late_and_ignored() -> None:
    as_of = datetime.date(2026, 4, 1)
    cutoff = datetime.date(2026, 4, 6)

    shipments = (
        make_shipment(
            inbound_id="S-CONF",
            quantity=30,
            expected_arrival_date=datetime.date(2026, 4, 4),
            status=InboundStatus.CONFIRMED,
            source_type=InboundSourceType.SUPPLIER_PO,
        ),
        make_shipment(
            inbound_id="S-TRAN-SUP",
            quantity=20,
            expected_arrival_date=cutoff,
            status=InboundStatus.IN_TRANSIT,
            source_type=InboundSourceType.SUPPLIER_PO,
        ),
        make_shipment(
            inbound_id="S-APP-TRF",
            quantity=25,
            expected_arrival_date=datetime.date(2026, 4, 3),
            status=InboundStatus.APPROVED,
            source_type=InboundSourceType.INTER_FACILITY_TRANSFER,
        ),
        make_shipment(
            inbound_id="S-TRAN-TRF",
            quantity=15,
            expected_arrival_date=datetime.date(2026, 4, 5),
            status=InboundStatus.IN_TRANSIT,
            source_type=InboundSourceType.INTER_FACILITY_TRANSFER,
        ),
        make_shipment(
            inbound_id="S-LATE-CONF",
            quantity=100,
            expected_arrival_date=datetime.date(2026, 4, 10),
            status=InboundStatus.CONFIRMED,
            source_type=InboundSourceType.SUPPLIER_PO,
        ),
        make_shipment(
            inbound_id="S-LATE-TRF",
            quantity=45,
            expected_arrival_date=datetime.date(2026, 4, 11),
            status=InboundStatus.APPROVED,
            source_type=InboundSourceType.INTER_FACILITY_TRANSFER,
        ),
        make_shipment(
            inbound_id="S-PROP-SHIP",
            quantity=12,
            expected_arrival_date=datetime.date(2026, 4, 2),
            status=InboundStatus.PROPOSED,
            source_type=InboundSourceType.INTER_FACILITY_TRANSFER,
        ),
        make_shipment(
            inbound_id="S-PROP-LATE",
            quantity=99,
            expected_arrival_date=datetime.date(2026, 4, 15),
            status=InboundStatus.PROPOSED,
            source_type=InboundSourceType.INTER_FACILITY_TRANSFER,
        ),
        make_shipment(
            inbound_id="S-CANCELLED",
            quantity=50,
            expected_arrival_date=datetime.date(2026, 4, 2),
            status=InboundStatus.CANCELLED,
            source_type=InboundSourceType.SUPPLIER_PO,
        ),
    )
    proposals = (
        make_transfer_proposal(
            proposal_id="P1",
            as_of_date=as_of,
            quantity=40,
            expected_arrival_date=datetime.date(2026, 4, 4),
        ),
        make_transfer_proposal(
            proposal_id="P2-LATE",
            as_of_date=as_of,
            quantity=60,
            expected_arrival_date=datetime.date(2026, 4, 12),
        ),
    )

    result = classify_inbound_supply(
        as_of_date=as_of,
        expected_arrival_cutoff=cutoff,
        inbound_shipments=shipments,
        transfer_proposals=proposals,
    )

    assert result.confirmed_supplier_units_by_arrival == 50
    assert result.approved_transfer_units_by_arrival == 40
    assert result.pending_proposed_units_by_arrival == 52
    assert result.late_committed_units == 145
    assert result.ignored_inbound_ids == ("S-CANCELLED",)
    assert len(result.warnings) == 2
    assert "S-LATE-CONF" in result.warnings[0]

    converted = to_confirmed_inbound_shipments(
        (
            make_shipment(expected_batch_expiry_date=None, expected_arrival_date=as_of),
            make_shipment(
                inbound_id="INB-SL",
                expected_batch_expiry_date=None,
                expected_arrival_date=as_of,
            ).model_copy(update={"minimum_shelf_life_on_delivery": 45}),
        ),
        fallback_expiry_horizon_days=90,
    )
    assert converted[0].expiry_date == as_of + datetime.timedelta(days=90)
    assert converted[1].expiry_date == as_of + datetime.timedelta(days=45)
