from app.engine.procurement import rank_suppliers, select_primary_supplier

from tests.engine.procurement.helpers import make_supplier


def test_empty_suppliers_returns_none_and_empty_rejected() -> None:
    assert rank_suppliers(()) == ()
    winner, rejected = select_primary_supplier(())
    assert winner is None
    assert rejected == ()


def test_ranking_prefers_lead_time_then_moq_multiple_shelf_life_and_id() -> None:
    s_slow = make_supplier(supplier_id="SUP-SLOW", lead_time_days=10)
    s_fast_high_moq = make_supplier(
        supplier_id="SUP-FAST-MOQ", lead_time_days=3, minimum_order_quantity=100
    )
    s_fast_low_moq = make_supplier(
        supplier_id="SUP-FAST", lead_time_days=3, minimum_order_quantity=10
    )
    ranked = rank_suppliers((s_slow, s_fast_high_moq, s_fast_low_moq))

    assert [s.supplier_id for s in ranked] == ["SUP-FAST", "SUP-FAST-MOQ", "SUP-SLOW"]

    winner, alt_rejected = select_primary_supplier((s_slow, s_fast_high_moq, s_fast_low_moq))
    assert winner is not None
    assert winner.supplier_id == "SUP-FAST"
    assert [r.supplier_id for r in alt_rejected] == ["SUP-FAST-MOQ", "SUP-SLOW"]
    assert all("SUP-FAST" in r.reason for r in alt_rejected)


def test_ranking_favors_suppliers_meeting_capacity_for_required_quantity() -> None:
    s_small_cap = make_supplier(
        supplier_id="SUP-CAPPED",
        lead_time_days=2,
        minimum_order_quantity=10,
        maximum_order_quantity=30,
    )
    s_unbounded = make_supplier(
        supplier_id="SUP-FULL",
        lead_time_days=2,
        minimum_order_quantity=50,
        maximum_order_quantity=None,
    )
    ranked = rank_suppliers((s_small_cap, s_unbounded), required_quantity=60.0)
    assert [s.supplier_id for s in ranked] == ["SUP-FULL", "SUP-CAPPED"]


def test_deterministic_tie_breaking_with_shelf_life_and_id() -> None:
    s_b = make_supplier(supplier_id="SUP-B", minimum_shelf_life_on_delivery=None)
    s_a = make_supplier(supplier_id="SUP-A", minimum_shelf_life_on_delivery=None)
    s_long = make_supplier(supplier_id="SUP-C", minimum_shelf_life_on_delivery=90)
    winner, rejected = select_primary_supplier((s_b, s_a, s_long))
    assert winner is not None
    assert winner.supplier_id == "SUP-C"
    assert [r.supplier_id for r in rejected] == ["SUP-A", "SUP-B"]
