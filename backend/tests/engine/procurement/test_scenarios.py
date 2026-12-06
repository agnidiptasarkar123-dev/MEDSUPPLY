import datetime

from app.engine.forecasting.domain import InventoryBatch
from app.engine.procurement import (
    InboundSourceType,
    InboundStatus,
    classify_inbound_supply,
    compute_procurement_scenarios,
)

from tests.engine.procurement.helpers import (
    make_forecast,
    make_shipment,
    make_supplier,
    make_transfer_proposal,
)


def test_scenarios_baseline_committed_and_conditional_monotonicity() -> None:
    as_of = datetime.date(2026, 4, 1)
    arrival = datetime.date(2026, 4, 6)
    forecast = make_forecast(as_of_date=as_of, usable_stock=30, daily_demands=[10.0] * 30)
    sup = make_supplier(lead_time_days=5, minimum_order_quantity=10, order_multiple=10)

    shipments = (
        make_shipment(
            inbound_id="SUP-CONF",
            quantity=10,
            expected_arrival_date=datetime.date(2026, 4, 3),
            status=InboundStatus.CONFIRMED,
            source_type=InboundSourceType.SUPPLIER_PO,
        ),
        make_shipment(
            inbound_id="TRF-APP",
            quantity=20,
            expected_arrival_date=datetime.date(2026, 4, 4),
            status=InboundStatus.APPROVED,
            source_type=InboundSourceType.INTER_FACILITY_TRANSFER,
        ),
    )
    proposals = (
        make_transfer_proposal(
            proposal_id="PROP-1",
            as_of_date=as_of,
            quantity=20,
            expected_arrival_date=datetime.date(2026, 4, 4),
        ),
    )

    inbound = classify_inbound_supply(
        as_of_date=as_of,
        expected_arrival_cutoff=arrival,
        inbound_shipments=shipments,
        transfer_proposals=proposals,
    )
    analysis = compute_procurement_scenarios(
        usable_stock=30,
        explicitly_reserved_stock=0,
        reorder_point=70.0,
        safety_stock=20,
        target_cover_demand=140.0,
        forecast=forecast,
        existing_batches=(
            InventoryBatch(batch_id="B1", quantity=30, expiry_date=datetime.date(2026, 8, 1)),
        ),
        inbound_classification=inbound,
        supplier=sup,
        expected_arrival_date=arrival,
    )

    comp = analysis.comparison
    assert comp.confirmed_supplier_inbound == 10
    assert comp.approved_transfer_inbound == 20
    assert comp.pending_proposed_transfer_inbound == 20
    assert comp.baseline_order_quantity is not None
    assert comp.committed_order_quantity is not None
    assert comp.conditional_order_quantity is not None
    assert (
        comp.baseline_order_quantity
        >= comp.committed_order_quantity
        >= comp.conditional_order_quantity
    )
    assert comp.baseline_order_quantity > comp.committed_order_quantity
    assert comp.committed_order_quantity > comp.conditional_order_quantity
