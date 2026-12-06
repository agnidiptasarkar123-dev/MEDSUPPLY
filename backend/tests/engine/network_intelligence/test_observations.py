import datetime

import pytest
from app.engine.network_intelligence import (
    NetworkAnalysisConfig,
    NetworkIntelligenceValidationError,
    WindowBounds,
    adapt_sanitised_workflow_event,
    build_snapshot_fingerprint,
    compute_window_metrics,
    create_network_analysis_snapshot,
    resolve_analysis_windows,
)

from tests.engine.digital_twin.helpers import AS_OF
from tests.engine.network_intelligence.helpers import make_two_facility_network_snapshot


def test_observation_windows_missing_days_not_zero_and_sanitised_adapter() -> None:
    snap = make_two_facility_network_snapshot(obs_days=45)
    cfg = NetworkAnalysisConfig()
    short_w, med_w, main_w = resolve_analysis_windows(snapshot=snap, config=cfg)
    assert short_w.days == 30
    assert med_w.days == 60
    assert main_w.days == 90
    assert (main_w.end_date - main_w.start_date).days + 1 == 90

    # Out-of-window date excluded from window completeness metrics
    observed = [
        AS_OF,
        AS_OF - datetime.timedelta(days=5),
        AS_OF - datetime.timedelta(days=120),
    ]
    wm = compute_window_metrics(window=short_w, observed_dates=observed, expected_series_count=1)
    assert wm.actual_observation_count == 2
    assert wm.expected_observation_count == 30
    assert wm.missing_observations == 28
    assert wm.earliest_observation_date == AS_OF - datetime.timedelta(days=5)
    assert wm.latest_observation_date == AS_OF
    assert wm.coverage_ratio == round(2 / 30, 6)

    # Empty observations produce None earliest/latest dates cleanly
    empty_wm = compute_window_metrics(
        window=WindowBounds(
            name="empty",
            days=30,
            start_date=AS_OF - datetime.timedelta(days=29),
            end_date=AS_OF,
        ),
        observed_dates=(),
    )
    assert empty_wm.actual_observation_count == 0
    assert empty_wm.coverage_ratio == 0.0
    assert empty_wm.earliest_observation_date is None

    # Fingerprint determinism + mismatch detection
    fp_snap = create_network_analysis_snapshot(snap)
    assert fp_snap.metadata.snapshot_fingerprint == build_snapshot_fingerprint(snap)
    with pytest.raises(NetworkIntelligenceValidationError):
        create_network_analysis_snapshot(
            fp_snap.model_copy(
                update={
                    "metadata": fp_snap.metadata.model_copy(
                        update={"snapshot_fingerprint": "NETSNAP-TAMPERED"}
                    )
                }
            )
        )

    # Sanitised workflow adapter parses ISO timestamps cleanly & blocks invalid ones
    wf = adapt_sanitised_workflow_event(
        event_id="EV-1",
        workflow_id="WF-1",
        recommendation_type="TRANSFER",
        facility_id="FAC-DONOR",
        to_facility_id="FAC-RECV",
        medicine_id="MED-1",
        action="TRANSFER_REJECTED",
        previous_status="PROPOSED",
        new_status="REJECTED",
        rejection_category="TRANSIT_CONSTRAINT",
        event_timestamp_iso="2026-04-01T10:15:00Z",
    )
    assert wf.event_date == datetime.date(2026, 4, 1)
    with pytest.raises(NetworkIntelligenceValidationError):
        adapt_sanitised_workflow_event(
            event_id="EV-BAD",
            workflow_id="WF-1",
            recommendation_type="TRANSFER",
            facility_id="FAC-DONOR",
            to_facility_id=None,
            medicine_id="MED-1",
            action="TRANSFER_APPROVED",
            previous_status=None,
            new_status="APPROVED",
            rejection_category=None,
            event_timestamp_iso="not-a-date",
        )
