import datetime

import pytest
from app.engine.digital_twin import (
    compare_scenarios,
    create_digital_twin_snapshot,
    run_scenario_simulation,
)
from app.engine.expiry.domain import ExpiryMedicineInfo
from app.engine.redistribution.domain import RedistributionFacility
from app.engine.reporting import (
    EpistemicClassification,
    ReportFilter,
    ReportingCompatibilityError,
    create_report_snapshot,
    generate_operational_report,
)

from tests.engine.digital_twin.helpers import AS_OF, make_scenario
from tests.engine.reporting.helpers import make_full_reporting_snapshot


def test_scenario_report_keeps_results_hypothetical_and_guards_horizons() -> None:
    snap = make_full_reporting_snapshot(with_digital_twin=True)
    rep = generate_operational_report(snap)
    sr = rep.scenario_report
    assert "HYPOTHETICAL SIMULATION" in sr.hypothetical_banner
    assert len(sr.rows) == 1
    assert sr.rows[0].hypothetical_label == "HYPOTHETICAL SIMULATION"
    assert sr.rows[0].evidence_classification == EpistemicClassification.HYPOTHETICAL

    rep_obs = generate_operational_report(
        snap,
        report_filter=ReportFilter(evidence_classifications=(EpistemicClassification.OBSERVED,)),
    )
    assert rep_obs.scenario_report.rows == ()

    dt_facs = tuple(f for f in snap.facilities if isinstance(f, RedistributionFacility))
    dt_meds = tuple(m for m in snap.medicines if isinstance(m, ExpiryMedicineInfo))
    dt_snap = create_digital_twin_snapshot(
        snapshot_id="DT-SNAP-MISMATCH",
        as_of_date=AS_OF,
        source_version="v1.0",
        simulator_seed=7,
        facilities=dt_facs,
        medicines=dt_meds,
        batches=snap.batches,
        forecasts=snap.forecasts,
        expiry_summaries=snap.expiry_summaries,
        transit_links=snap.transit_links,
        consumption_histories=snap.consumption_histories,
        suppliers=snap.suppliers,
    )
    res_5 = run_scenario_simulation(
        dt_snap, make_scenario(dt_snap, horizon_days=5, scenario_id="SCN-5")
    )
    comp_res = compare_scenarios(
        dt_snap,
        (
            make_scenario(dt_snap, horizon_days=5, scenario_id="SCN-5"),
            make_scenario(dt_snap, horizon_days=5, scenario_id="SCN-5B"),
        ),
    )
    snap_with_comp = create_report_snapshot(
        snapshot_id="REP-COMP-SCN",
        as_of_date=AS_OF,
        reporting_period_start=AS_OF - datetime.timedelta(days=29),
        reporting_period_end=AS_OF,
        facilities=snap.facilities,
        medicines=snap.medicines,
        digital_twin_results=(res_5,),
        digital_twin_comparisons=(comp_res,),
    )
    rep_cmp = generate_operational_report(snap_with_comp)
    assert len(rep_cmp.scenario_report.rows) == 2

    rep_fac_miss = generate_operational_report(
        snap_with_comp, report_filter=ReportFilter(facility_ids=("FAC-NONE",))
    )
    assert rep_fac_miss.scenario_report.rows == ()

    rep_med_miss = generate_operational_report(
        snap_with_comp, report_filter=ReportFilter(medicine_ids=("MED-NONE",))
    )
    assert rep_med_miss.scenario_report.rows == ()

    res_10 = run_scenario_simulation(
        dt_snap, make_scenario(dt_snap, horizon_days=10, scenario_id="SCN-10")
    )
    bad_snap = create_report_snapshot(
        snapshot_id="REP-BAD-SCN",
        as_of_date=AS_OF,
        reporting_period_start=AS_OF - datetime.timedelta(days=29),
        reporting_period_end=AS_OF,
        facilities=snap.facilities,
        medicines=snap.medicines,
        digital_twin_results=(res_5, res_10),
    )
    with pytest.raises(ReportingCompatibilityError):
        generate_operational_report(bad_snap)
