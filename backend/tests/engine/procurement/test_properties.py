import datetime

from app.engine.procurement import (
    InboundSourceType,
    InboundStatus,
    PostArrivalExpiryRisk,
    ProcurementAction,
    ProcurementConfig,
    ProcurementNetworkInput,
    calculate_order_quantity,
    plan_facility_medicine_procurement,
    plan_network_procurement,
)
from hypothesis import given
from hypothesis import strategies as st

from tests.engine.procurement.helpers import (
    make_batch,
    make_forecast,
    make_procurement_input,
    make_shipment,
    make_supplier,
    make_transfer_proposal,
)

AS_OF = datetime.date(2026, 4, 1)


@st.composite
def procurement_scenarios(draw: st.DrawFn) -> tuple[float, int, int, int, int, int | None]:
    daily_demand = draw(
        st.floats(min_value=1.0, max_value=40.0, allow_nan=False, allow_infinity=False)
    )
    stock_qty = draw(st.integers(min_value=0, max_value=800))
    lead_time = draw(st.integers(min_value=1, max_value=10))
    moq = draw(st.integers(min_value=1, max_value=100))
    multiple = draw(st.integers(min_value=1, max_value=25))
    has_cap = draw(st.booleans())
    max_cap = draw(st.integers(min_value=moq, max_value=500)) if has_cap else None
    return daily_demand, stock_qty, lead_time, moq, multiple, max_cap


# Property 1: Determinism
@given(params=procurement_scenarios())
def test_prop_01_determinism(params: tuple[float, int, int, int, int, int | None]) -> None:
    d, stock, lt, moq, mult, max_cap = params
    item = make_procurement_input(
        as_of_date=AS_OF,
        batches=(make_batch(quantity=stock, expiry_date=AS_OF + datetime.timedelta(days=180)),),
        daily_demands=[d] * 35,
        suppliers=(
            make_supplier(
                lead_time_days=lt,
                minimum_order_quantity=moq,
                order_multiple=mult,
                maximum_order_quantity=max_cap,
            ),
        ),
    )
    assert plan_facility_medicine_procurement(item) == plan_facility_medicine_procurement(item)


# Property 2: Non-negativity across outputs
@given(params=procurement_scenarios())
def test_prop_02_non_negativity(params: tuple[float, int, int, int, int, int | None]) -> None:
    d, stock, lt, moq, mult, max_cap = params
    item = make_procurement_input(
        as_of_date=AS_OF,
        batches=(make_batch(quantity=stock, expiry_date=AS_OF + datetime.timedelta(days=180)),),
        daily_demands=[d] * 35,
        suppliers=(
            make_supplier(
                lead_time_days=lt,
                minimum_order_quantity=moq,
                order_multiple=mult,
                maximum_order_quantity=max_cap,
            ),
        ),
    )
    sug = plan_facility_medicine_procurement(item)
    assert sug.usable_stock >= 0
    assert (sug.lead_time_demand or 0.0) >= 0.0
    assert (sug.safety_stock or 0) >= 0
    assert (sug.target_cover_demand or 0.0) >= 0.0
    assert (sug.projected_stock_at_receipt or 0.0) >= 0.0
    assert (sug.raw_order_quantity or 0.0) >= 0.0
    assert (sug.final_order_quantity or 0) >= 0
    assert (sug.uncovered_quantity or 0.0) >= 0.0
    assert sug.uncovered_demand_before_arrival >= 0.0


# Property 3: Order multiple and MOQ compliance
@given(params=procurement_scenarios())
def test_prop_03_multiple_and_moq_compliance(
    params: tuple[float, int, int, int, int, int | None],
) -> None:
    d, stock, lt, moq, mult, max_cap = params
    item = make_procurement_input(
        as_of_date=AS_OF,
        batches=(make_batch(quantity=stock, expiry_date=AS_OF + datetime.timedelta(days=180)),),
        daily_demands=[d] * 35,
        suppliers=(
            make_supplier(
                lead_time_days=lt,
                minimum_order_quantity=moq,
                order_multiple=mult,
                maximum_order_quantity=max_cap,
            ),
        ),
    )
    sug = plan_facility_medicine_procurement(item)
    qty = sug.final_order_quantity
    assert qty is not None
    if qty > 0:
        assert qty % mult == 0
        if sug.procurement_action != ProcurementAction.PARTIAL_SUPPLY_AVAILABLE:
            assert qty >= moq


# Property 4: Maximum order quantity cap respected
@given(
    raw_need=st.floats(min_value=1.0, max_value=1000.0, allow_nan=False, allow_infinity=False),
    moq=st.integers(min_value=1, max_value=50),
    mult=st.integers(min_value=1, max_value=20),
    cap_extra=st.integers(min_value=0, max_value=300),
)
def test_prop_04_max_order_cap_respected(
    raw_need: float, moq: int, mult: int, cap_extra: int
) -> None:
    max_cap = moq + cap_extra
    sup = make_supplier(
        minimum_order_quantity=moq,
        order_multiple=mult,
        maximum_order_quantity=max_cap,
    )
    calc = calculate_order_quantity(
        raw_order_quantity=raw_need,
        supplier=sup,
        expected_arrival_date=AS_OF + datetime.timedelta(days=5),
        forecast=make_forecast(as_of_date=AS_OF, daily_demands=[10.0] * 30),
        surviving_batches_at_receipt=(),
    )
    assert calc.final_order_quantity <= max_cap
    if calc.final_order_quantity > 0:
        assert calc.final_order_quantity % mult == 0


# Property 5: Pre-arrival expiry erosion never reduces procurement need
@given(
    stock=st.integers(min_value=40, max_value=300),
    early_frac=st.floats(min_value=0.1, max_value=0.9, allow_nan=False, allow_infinity=False),
    daily_demand=st.floats(min_value=5.0, max_value=25.0, allow_nan=False, allow_infinity=False),
)
def test_prop_05_expiry_erosion_non_decreasing_need(
    stock: int, early_frac: float, daily_demand: float
) -> None:
    early_qty = int(stock * early_frac)
    long_qty = stock - early_qty
    long_only = make_procurement_input(
        as_of_date=AS_OF,
        batches=(
            make_batch(batch_id="L", quantity=stock, expiry_date=AS_OF + datetime.timedelta(180)),
        ),
        daily_demands=[daily_demand] * 35,
    )
    eroded = make_procurement_input(
        as_of_date=AS_OF,
        batches=(
            make_batch(batch_id="E", quantity=early_qty, expiry_date=AS_OF + datetime.timedelta(1)),
            make_batch(
                batch_id="L", quantity=long_qty, expiry_date=AS_OF + datetime.timedelta(180)
            ),
        ),
        daily_demands=[daily_demand] * 35,
    )
    s_long = plan_facility_medicine_procurement(long_only)
    s_erod = plan_facility_medicine_procurement(eroded)
    assert (s_erod.projected_stock_at_receipt or 0.0) <= (
        s_long.projected_stock_at_receipt or 0.0
    ) + 1e-6
    assert (s_erod.raw_order_quantity or 0.0) + 1e-6 >= (s_long.raw_order_quantity or 0.0)


# Property 6: Scenario A >= Scenario B >= Scenario C
@given(
    stock=st.integers(min_value=0, max_value=150),
    conf_qty=st.integers(min_value=0, max_value=80),
    app_qty=st.integers(min_value=0, max_value=80),
    prop_qty=st.integers(min_value=0, max_value=80),
)
def test_prop_06_three_scenario_monotonicity(
    stock: int, conf_qty: int, app_qty: int, prop_qty: int
) -> None:
    shipments = []
    if conf_qty > 0:
        shipments.append(
            make_shipment(
                inbound_id="CONF",
                quantity=conf_qty,
                expected_arrival_date=AS_OF + datetime.timedelta(days=2),
                status=InboundStatus.CONFIRMED,
                source_type=InboundSourceType.SUPPLIER_PO,
            )
        )
    if app_qty > 0:
        shipments.append(
            make_shipment(
                inbound_id="APP",
                quantity=app_qty,
                expected_arrival_date=AS_OF + datetime.timedelta(days=3),
                status=InboundStatus.APPROVED,
                source_type=InboundSourceType.INTER_FACILITY_TRANSFER,
            )
        )
    proposals = (
        (
            make_transfer_proposal(
                proposal_id="P1",
                as_of_date=AS_OF,
                quantity=prop_qty,
                expected_arrival_date=AS_OF + datetime.timedelta(days=3),
            ),
        )
        if prop_qty > 0
        else ()
    )
    item = make_procurement_input(
        as_of_date=AS_OF,
        batches=(make_batch(quantity=stock, expiry_date=AS_OF + datetime.timedelta(180)),),
        inbound_shipments=tuple(shipments),
        transfer_proposals=proposals,
    )
    scen = plan_facility_medicine_procurement(item).scenarios
    assert (
        (scen.baseline_order_quantity or 0)
        >= (scen.committed_order_quantity or 0)
        >= (scen.conditional_order_quantity or 0)
    )


# Property 7: Additional eligible confirmed inbound reduces or preserves committed order
@given(
    stock=st.integers(min_value=0, max_value=200),
    extra_inbound=st.integers(min_value=1, max_value=150),
)
def test_prop_07_eligible_inbound_monotonicity(stock: int, extra_inbound: int) -> None:
    base = make_procurement_input(
        as_of_date=AS_OF,
        batches=(make_batch(quantity=stock, expiry_date=AS_OF + datetime.timedelta(180)),),
    )
    with_inb = make_procurement_input(
        as_of_date=AS_OF,
        batches=(make_batch(quantity=stock, expiry_date=AS_OF + datetime.timedelta(180)),),
        inbound_shipments=(
            make_shipment(
                inbound_id="EXTRA",
                quantity=extra_inbound,
                expected_arrival_date=AS_OF + datetime.timedelta(days=3),
                status=InboundStatus.CONFIRMED,
            ),
        ),
    )
    s_base = plan_facility_medicine_procurement(base)
    s_inb = plan_facility_medicine_procurement(with_inb)
    assert s_inb.inventory_position >= s_base.inventory_position
    assert (s_inb.projected_stock_at_receipt or 0.0) + 1e-6 >= (
        s_base.projected_stock_at_receipt or 0.0
    )
    assert (s_inb.final_order_quantity or 0) <= (s_base.final_order_quantity or 0)


# Property 8: Pending PROPOSED transfers never alter committed order quantity
@given(
    stock=st.integers(min_value=0, max_value=200),
    prop_qty=st.integers(min_value=1, max_value=200),
)
def test_prop_08_proposed_transfer_does_not_reduce_committed(stock: int, prop_qty: int) -> None:
    without_prop = make_procurement_input(
        as_of_date=AS_OF,
        batches=(make_batch(quantity=stock, expiry_date=AS_OF + datetime.timedelta(180)),),
    )
    with_prop = make_procurement_input(
        as_of_date=AS_OF,
        batches=(make_batch(quantity=stock, expiry_date=AS_OF + datetime.timedelta(180)),),
        transfer_proposals=(
            make_transfer_proposal(
                proposal_id="P-WAIT",
                as_of_date=AS_OF,
                quantity=prop_qty,
                expected_arrival_date=AS_OF + datetime.timedelta(days=2),
            ),
        ),
    )
    s_no = plan_facility_medicine_procurement(without_prop)
    s_yes = plan_facility_medicine_procurement(with_prop)
    assert s_yes.final_order_quantity == s_no.final_order_quantity
    assert s_yes.scenarios.committed_order_quantity == s_no.scenarios.committed_order_quantity


# Property 9: Late committed inbound (after arrival cutoff) cannot cut lead-time need
@given(
    stock=st.integers(min_value=0, max_value=200),
    late_qty=st.integers(min_value=1, max_value=300),
)
def test_prop_09_late_committed_does_not_suppress_order(stock: int, late_qty: int) -> None:
    base = make_procurement_input(
        as_of_date=AS_OF,
        batches=(make_batch(quantity=stock, expiry_date=AS_OF + datetime.timedelta(180)),),
        suppliers=(make_supplier(lead_time_days=5),),
    )
    with_late = make_procurement_input(
        as_of_date=AS_OF,
        batches=(make_batch(quantity=stock, expiry_date=AS_OF + datetime.timedelta(180)),),
        suppliers=(make_supplier(lead_time_days=5),),
        inbound_shipments=(
            make_shipment(
                inbound_id="LATE",
                quantity=late_qty,
                expected_arrival_date=AS_OF + datetime.timedelta(days=12),
                status=InboundStatus.CONFIRMED,
            ),
        ),
    )
    s_base = plan_facility_medicine_procurement(base)
    s_late = plan_facility_medicine_procurement(with_late)
    assert s_late.inventory_position == s_base.inventory_position
    assert s_late.final_order_quantity == s_base.final_order_quantity


# Property 10: Reserved stock reduces inventory position and never reduces raw order need
@given(
    stock=st.integers(min_value=20, max_value=250),
    reserved=st.integers(min_value=1, max_value=100),
)
def test_prop_10_reserved_stock_monotonicity(stock: int, reserved: int) -> None:
    unres = make_procurement_input(
        as_of_date=AS_OF,
        batches=(make_batch(quantity=stock, expiry_date=AS_OF + datetime.timedelta(180)),),
        explicitly_reserved_stock=0,
    )
    res = make_procurement_input(
        as_of_date=AS_OF,
        batches=(make_batch(quantity=stock, expiry_date=AS_OF + datetime.timedelta(180)),),
        explicitly_reserved_stock=reserved,
    )
    s_u = plan_facility_medicine_procurement(unres)
    s_r = plan_facility_medicine_procurement(res)
    assert s_r.inventory_position == s_u.inventory_position - reserved
    assert (s_r.raw_order_quantity or 0.0) + 1e-6 >= (s_u.raw_order_quantity or 0.0)


# Property 11: Zero future demand yields zero order
@given(stock=st.integers(min_value=0, max_value=500))
def test_prop_11_zero_demand_no_order(stock: int) -> None:
    item = make_procurement_input(
        as_of_date=AS_OF,
        batches=(make_batch(quantity=stock, expiry_date=AS_OF + datetime.timedelta(180)),),
        daily_demands=[0.0] * 35,
        history_values=[0.0] * 30,
    )
    sug = plan_facility_medicine_procurement(item)
    assert sug.final_order_quantity == 0
    assert sug.raw_order_quantity == 0.0


# Property 12: Ample long-life inventory prevents unnecessary procurement
@given(
    daily_demand=st.floats(min_value=1.0, max_value=20.0, allow_nan=False, allow_infinity=False),
    lead_time=st.integers(min_value=1, max_value=7),
)
def test_prop_12_sufficient_inventory_zero_order(daily_demand: float, lead_time: int) -> None:
    ample_stock = int(daily_demand * (lead_time + 30)) + 200
    item = make_procurement_input(
        as_of_date=AS_OF,
        batches=(make_batch(quantity=ample_stock, expiry_date=AS_OF + datetime.timedelta(365)),),
        daily_demands=[daily_demand] * 35,
        suppliers=(make_supplier(lead_time_days=lead_time),),
    )
    sug = plan_facility_medicine_procurement(item)
    assert sug.final_order_quantity == 0
    assert sug.procurement_action == ProcurementAction.NO_ORDER


# Property 13: Insufficient historical observations block blind replenishment
@given(obs_count=st.integers(min_value=0, max_value=27))
def test_prop_13_insufficient_history_blocks_ordering(obs_count: int) -> None:
    item = make_procurement_input(
        as_of_date=AS_OF,
        history_values=[10.0] * obs_count,
    )
    sug = plan_facility_medicine_procurement(item)
    assert sug.safety_stock is None
    assert sug.final_order_quantity is None
    assert sug.procurement_action == ProcurementAction.DATA_REVIEW_REQUIRED


# Property 14: Longer target cover monotonically increases or preserves raw order need
@given(
    c1=st.integers(min_value=3, max_value=12),
    delta=st.integers(min_value=1, max_value=10),
    stock=st.integers(min_value=0, max_value=150),
)
def test_prop_14_target_cover_monotonicity(c1: int, delta: int, stock: int) -> None:
    c2 = c1 + delta
    i1 = make_procurement_input(
        as_of_date=AS_OF,
        batches=(make_batch(quantity=stock, expiry_date=AS_OF + datetime.timedelta(180)),),
        config=ProcurementConfig(target_cover_days=c1),
    )
    i2 = make_procurement_input(
        as_of_date=AS_OF,
        batches=(make_batch(quantity=stock, expiry_date=AS_OF + datetime.timedelta(180)),),
        config=ProcurementConfig(target_cover_days=c2),
    )
    s1 = plan_facility_medicine_procurement(i1)
    s2 = plan_facility_medicine_procurement(i2)
    assert (s2.target_cover_demand or 0.0) + 1e-6 >= (s1.target_cover_demand or 0.0)
    assert (s2.raw_order_quantity or 0.0) + 1e-6 >= (s1.raw_order_quantity or 0.0)


# Property 15: Higher z-score increases or preserves safety stock, ROP, and raw order
@given(
    z1=st.floats(min_value=0.5, max_value=1.5, allow_nan=False, allow_infinity=False),
    z_delta=st.floats(min_value=0.2, max_value=1.5, allow_nan=False, allow_infinity=False),
    stock=st.integers(min_value=0, max_value=120),
)
def test_prop_15_z_score_monotonicity(z1: float, z_delta: float, stock: int) -> None:
    z2 = z1 + z_delta
    i1 = make_procurement_input(
        as_of_date=AS_OF,
        batches=(make_batch(quantity=stock, expiry_date=AS_OF + datetime.timedelta(180)),),
        config=ProcurementConfig(default_z_score=z1),
    )
    i2 = make_procurement_input(
        as_of_date=AS_OF,
        batches=(make_batch(quantity=stock, expiry_date=AS_OF + datetime.timedelta(180)),),
        config=ProcurementConfig(default_z_score=z2),
    )
    s1 = plan_facility_medicine_procurement(i1)
    s2 = plan_facility_medicine_procurement(i2)
    assert (s2.safety_stock or 0) >= (s1.safety_stock or 0)
    assert (s2.reorder_point or 0.0) + 1e-6 >= (s1.reorder_point or 0.0)
    assert (s2.raw_order_quantity or 0.0) + 1e-6 >= (s1.raw_order_quantity or 0.0)


# Property 16: Short shelf-life vs large order triggers post-arrival expiry warning
@given(
    shelf_life=st.integers(min_value=1, max_value=4),
    raw_need=st.floats(min_value=120.0, max_value=300.0, allow_nan=False, allow_infinity=False),
)
def test_prop_16_short_shelf_life_detected(shelf_life: int, raw_need: float) -> None:
    sup = make_supplier(
        minimum_order_quantity=10,
        order_multiple=10,
        minimum_shelf_life_on_delivery=shelf_life,
    )
    calc = calculate_order_quantity(
        raw_order_quantity=raw_need,
        supplier=sup,
        expected_arrival_date=AS_OF + datetime.timedelta(days=5),
        forecast=make_forecast(as_of_date=AS_OF, daily_demands=[5.0] * 30),
        surviving_batches_at_receipt=(),
    )
    assert calc.post_arrival_expiry_risk in (
        PostArrivalExpiryRisk.MEDIUM,
        PostArrivalExpiryRisk.HIGH,
    )


# Property 17: Stock < pre-arrival demand always detects stockout before arrival
@given(
    daily_demand=st.floats(min_value=5.0, max_value=20.0, allow_nan=False, allow_infinity=False),
    lead_time=st.integers(min_value=3, max_value=8),
)
def test_prop_17_pre_arrival_shortage_triggers_emergency(
    daily_demand: float, lead_time: int
) -> None:
    short_stock = int(daily_demand * (lead_time - 2))
    item = make_procurement_input(
        as_of_date=AS_OF,
        batches=(make_batch(quantity=short_stock, expiry_date=AS_OF + datetime.timedelta(180)),),
        daily_demands=[daily_demand] * 35,
        suppliers=(make_supplier(lead_time_days=lead_time),),
    )
    sug = plan_facility_medicine_procurement(item)
    assert sug.stockout_before_arrival is True
    assert sug.uncovered_demand_before_arrival > 0.0
    assert sug.procurement_action == ProcurementAction.EMERGENCY_REVIEW_REQUIRED


# Property 18: Network input ordering permutation invariance
@given(stocks=st.lists(st.integers(min_value=0, max_value=300), min_size=3, max_size=3))
def test_prop_18_network_permutation_invariance(stocks: list[int]) -> None:
    items = [
        make_procurement_input(
            facility_id=f"FAC-{idx}",
            medicine_id="MED-1",
            as_of_date=AS_OF,
            batches=(
                make_batch(
                    batch_id=f"B-{idx}",
                    facility_id=f"FAC-{idx}",
                    medicine_id="MED-1",
                    quantity=qty,
                ),
            ),
        )
        for idx, qty in enumerate(stocks)
    ]
    fwd = plan_network_procurement(ProcurementNetworkInput(as_of_date=AS_OF, items=tuple(items)))
    rev = plan_network_procurement(
        ProcurementNetworkInput(as_of_date=AS_OF, items=tuple(reversed(items)))
    )
    assert fwd == rev


# Property 19: Exact network summary total conservation
@given(stocks=st.lists(st.integers(min_value=0, max_value=250), min_size=2, max_size=5))
def test_prop_19_network_aggregation_conservation(stocks: list[int]) -> None:
    items = tuple(
        make_procurement_input(
            facility_id=f"FAC-{idx}",
            medicine_id="MED-1",
            as_of_date=AS_OF,
            batches=(
                make_batch(
                    batch_id=f"B-{idx}",
                    facility_id=f"FAC-{idx}",
                    medicine_id="MED-1",
                    quantity=qty,
                ),
            ),
        )
        for idx, qty in enumerate(stocks)
    )
    summary = plan_network_procurement(ProcurementNetworkInput(as_of_date=AS_OF, items=items))
    assert summary.total_committed_order_units == sum(
        s.final_order_quantity or 0 for s in summary.suggestions
    )
    assert summary.total_conditional_order_units == sum(
        s.scenarios.conditional_order_quantity or 0 for s in summary.suggestions
    )
    assert summary.facilities_analysed == len(stocks)


# Property 20: Exact numerical parity between suggestion fields and trace
@given(params=procurement_scenarios())
def test_prop_20_reasoning_trace_numerical_parity(
    params: tuple[float, int, int, int, int, int | None],
) -> None:
    d, stock, lt, moq, mult, max_cap = params
    item = make_procurement_input(
        as_of_date=AS_OF,
        batches=(make_batch(quantity=stock, expiry_date=AS_OF + datetime.timedelta(180)),),
        daily_demands=[d] * 35,
        suppliers=(
            make_supplier(
                lead_time_days=lt,
                minimum_order_quantity=moq,
                order_multiple=mult,
                maximum_order_quantity=max_cap,
            ),
        ),
    )
    sug = plan_facility_medicine_procurement(item)
    tr = sug.reasoning_trace
    assert tr.inputs.usable_stock == sug.usable_stock
    assert tr.calculations.lead_time_demand == sug.lead_time_demand
    assert tr.calculations.safety_stock == sug.safety_stock
    assert tr.calculations.reorder_point == sug.reorder_point
    assert tr.calculations.target_cover_demand == sug.target_cover_demand
    assert tr.calculations.projected_stock_at_arrival == sug.projected_stock_at_receipt
    assert tr.calculations.raw_order_quantity == sug.raw_order_quantity
    assert tr.calculations.final_order_quantity == sug.final_order_quantity
    assert tr.decision == sug.procurement_action
