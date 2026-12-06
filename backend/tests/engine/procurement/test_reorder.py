from app.engine.procurement import (
    calculate_inventory_position,
    calculate_reorder_point,
    is_reorder_triggered,
)


def test_reorder_point_position_and_trigger_boundaries() -> None:
    rop = calculate_reorder_point(lead_time_demand=50.5, safety_stock=15)
    assert rop == 65.5

    ip = calculate_inventory_position(
        usable_on_hand=40,
        eligible_confirmed_inbound=30,
        explicitly_reserved_stock=5,
    )
    assert ip == 65

    assert is_reorder_triggered(inventory_position=65, reorder_point=65.5) is True
    assert is_reorder_triggered(inventory_position=65, reorder_point=65.0) is True
    assert is_reorder_triggered(inventory_position=66, reorder_point=65.0) is False
