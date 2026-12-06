import datetime

import pytest
from app.engine.reporting import (
    ComparisonPolarity,
    DeltaAssessment,
    ReportingCompatibilityError,
    compare_historical_snapshots,
    compare_reports,
    generate_operational_report,
)

from tests.engine.digital_twin.helpers import AS_OF
from tests.engine.reporting.helpers import make_full_reporting_snapshot


def test_historical_report_comparison_computes_deltas_safely_with_zero_denom_and_polarity() -> None:
    prev_snap = make_full_reporting_snapshot(as_of=AS_OF)
    curr_snap = make_full_reporting_snapshot(as_of=AS_OF + datetime.timedelta(days=7))
    cmp = compare_historical_snapshots(prev_snap, curr_snap)

    assert cmp.compatibility_verified is True
    assert cmp.comparison_id.startswith("CMP-")
    by_name = {d.metric_name: d for d in cmp.metric_deltas}

    # Zero denominator handled safely: completed_simulated_transfers_count == 0 -> 0 => pct=None
    comp_row = by_name["completed_simulated_transfers_count"]
    assert comp_row.previous_value == 0.0
    assert comp_row.absolute_delta == 0.0
    assert comp_row.percentage_delta is None
    assert comp_row.polarity == ComparisonPolarity.CONTEXTUAL
    assert comp_row.assessment == DeltaAssessment.UNCHANGED

    # Supplier coverage unchanged across equal periods
    sup_cov = by_name["supplier_coverage_ratio"]
    assert sup_cov.polarity == ComparisonPolarity.HIGHER_IS_BETTER
    assert sup_cov.assessment == DeltaAssessment.UNCHANGED


def test_compare_reports_rejects_incompatible_reports() -> None:
    r_prev = generate_operational_report(make_full_reporting_snapshot(as_of=AS_OF))
    r_curr = generate_operational_report(
        make_full_reporting_snapshot(as_of=AS_OF + datetime.timedelta(days=7))
    )
    r_diff_short = generate_operational_report(
        make_full_reporting_snapshot(as_of=AS_OF + datetime.timedelta(days=7), period_days=14)
    )

    bad_ver = r_curr.model_copy(
        update={
            "snapshot_metadata": r_curr.snapshot_metadata.model_copy(
                update={"contract_version": "2.0.0"}
            )
        }
    )
    with pytest.raises(ReportingCompatibilityError):
        compare_reports(r_prev, bad_ver)

    bad_cfg = r_curr.model_copy(
        update={
            "snapshot_metadata": r_curr.snapshot_metadata.model_copy(
                update={"report_configuration_fingerprint": "RCFG-OTHER"}
            )
        }
    )
    with pytest.raises(ReportingCompatibilityError):
        compare_reports(r_prev, bad_cfg)

    with pytest.raises(ReportingCompatibilityError):
        compare_reports(r_prev, r_diff_short)

    with pytest.raises(ReportingCompatibilityError):
        compare_reports(r_curr, r_prev)
