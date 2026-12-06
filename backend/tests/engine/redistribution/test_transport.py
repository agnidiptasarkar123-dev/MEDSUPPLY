import datetime

from app.engine.redistribution import (
    TransitLink,
    compute_arrival_date,
    compute_remaining_shelf_life,
    index_transit_links,
)


def test_transit_dates_shelf_life_and_directed_indexing():
    as_of = datetime.date(2026, 4, 1)
    arrival = compute_arrival_date(as_of, 3)
    assert arrival == datetime.date(2026, 4, 4)
    assert compute_remaining_shelf_life(datetime.date(2026, 4, 20), arrival) == 16
    assert compute_remaining_shelf_life(datetime.date(2026, 4, 2), arrival) == -2

    l1 = TransitLink(
        link_id="L-SLOW", from_facility_id="F1", to_facility_id="F2", transit_days=3, max_units=50
    )
    l2 = TransitLink(
        link_id="L-FAST", from_facility_id="F1", to_facility_id="F2", transit_days=1, max_units=50
    )
    indexed = index_transit_links([l1, l2])
    assert ("F1", "F2") in indexed
    assert ("F2", "F1") not in indexed
    assert [lnk.link_id for lnk in indexed[("F1", "F2")]] == ["L-FAST", "L-SLOW"]
