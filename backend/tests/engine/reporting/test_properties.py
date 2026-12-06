import datetime
import os
import random

from app.core.security.permissions import UserRole
from app.engine.expiry.domain import (
    ExpiryBatch,
    ExpiryConfig,
    ExpiryInput,
    ExpiryMedicineInfo,
)
from app.engine.expiry.service import analyze_facility_medicine_expiry
from app.engine.forecasting.domain import ConfidenceStatus, Criticality, FacilityInfo, RiskTier
from app.engine.network_intelligence import ExpiryObservationRecord
from app.engine.procurement.domain import (
    ProcurementConfig,
    ProcurementFacilityMedicineInput,
    ProcurementNetworkInput,
    SupplierOption,
)
from app.engine.procurement.service import plan_network_procurement
from app.engine.redistribution.domain import (
    RedistributionConfig,
    RedistributionFacility,
    RedistributionInput,
    TransitLink,
)
from app.engine.redistribution.service import plan_redistribution
from app.engine.reporting import (
    AuditVerificationSnapshot,
    AuditVerificationState,
    ComparisonPolarity,
    CsvTableType,
    DeltaAssessment,
    EpistemicClassification,
    PaginationSpec,
    ReportFilter,
    ReportingCompatibilityError,
    SanitisedAuditSummaryRecord,
    compare_historical_snapshots,
    create_report_snapshot,
    export_report_csv,
    export_report_json,
    generate_operational_report,
    paginate_sequence,
    resolve_authorised_scope,
    sanitize_csv_cell,
    validate_filter_against_scope,
)
from app.engine.reporting.validation import compute_delta_values
from hypothesis import given, settings
from hypothesis import strategies as st

from tests.engine.digital_twin.helpers import (
    AS_OF,
    make_forecast_response,
    make_history_records,
)
from tests.engine.reporting.helpers import make_full_reporting_snapshot

settings.register_profile("extended", max_examples=500, deadline=None)
settings.register_profile("fast", max_examples=25, deadline=None)
settings.load_profile(os.getenv("HYPOTHESIS_PROFILE", "fast"))

_BASE_SNAPSHOT = make_full_reporting_snapshot(include_second_medicine=True, multi_unit=True)


# Property 1: Identical input snapshots produce identical reports.
@given(
    stock=st.integers(min_value=10, max_value=800),
    demand=st.floats(min_value=1.0, max_value=40.0, allow_nan=False, allow_infinity=False),
)
def test_prop_01_identical_snapshots_produce_identical_reports(stock: int, demand: float) -> None:
    med = ExpiryMedicineInfo(
        medicine_id="M1",
        medicine_name="Drug",
        unit="tablets",
        criticality=Criticality.ESSENTIAL,
    )
    fac = FacilityInfo(facility_id="F1", facility_name="Hub")
    fc = make_forecast_response(
        facility_id="F1",
        medicine_id="M1",
        usable_stock=stock,
        daily_units=demand,
        horizon_days=31,
    )
    snap = create_report_snapshot(
        snapshot_id="P1-S",
        as_of_date=AS_OF,
        reporting_period_start=AS_OF - datetime.timedelta(days=29),
        reporting_period_end=AS_OF,
        facilities=(fac,),
        medicines=(med,),
        forecasts=(fc,),
    )
    assert generate_operational_report(snap) == generate_operational_report(snap)


# Property 2: Identical report filters produce identical results.
@given(
    use_fac=st.booleans(),
    use_med=st.booleans(),
    page_size=st.integers(min_value=1, max_value=100),
    page=st.integers(min_value=1, max_value=5),
)
def test_prop_02_identical_filters_produce_identical_results(
    use_fac: bool, use_med: bool, page_size: int, page: int
) -> None:
    rf = ReportFilter(
        facility_ids=("FAC-DONOR",) if use_fac else (),
        medicine_ids=("MED-1",) if use_med else (),
    )
    pg = PaginationSpec(page=page, page_size=page_size)
    r1 = generate_operational_report(_BASE_SNAPSHOT, report_filter=rf, pagination=pg)
    r2 = generate_operational_report(_BASE_SNAPSHOT, report_filter=rf, pagination=pg)
    assert r1 == r2


# Property 3: Shuffling input collection order does not change report values.
@given(seed=st.integers(min_value=0, max_value=10_000_000))
def test_prop_03_shuffled_collection_order_invariant(seed: int) -> None:
    rng = random.Random(seed)
    facs = list(_BASE_SNAPSHOT.facilities)
    meds = list(_BASE_SNAPSHOT.medicines)
    fcs = list(_BASE_SNAPSHOT.forecasts)
    batches = list(_BASE_SNAPSHOT.batches)
    exps = list(_BASE_SNAPSHOT.expiry_summaries)
    rng.shuffle(facs)
    rng.shuffle(meds)
    rng.shuffle(fcs)
    rng.shuffle(batches)
    rng.shuffle(exps)

    shuffled_snap = create_report_snapshot(
        snapshot_id=_BASE_SNAPSHOT.metadata.report_snapshot_id,
        as_of_date=_BASE_SNAPSHOT.metadata.as_of_date,
        reporting_period_start=_BASE_SNAPSHOT.metadata.reporting_period_start,
        reporting_period_end=_BASE_SNAPSHOT.metadata.reporting_period_end,
        facilities=tuple(facs),
        medicines=tuple(meds),
        forecasts=tuple(fcs),
        batches=tuple(batches),
        expiry_summaries=tuple(exps),
        inventory_observations=_BASE_SNAPSHOT.inventory_observations,
        consumption_histories=_BASE_SNAPSHOT.consumption_histories,
        transit_links=_BASE_SNAPSHOT.transit_links,
        redistribution_summaries=_BASE_SNAPSHOT.redistribution_summaries,
        procurement_summaries=_BASE_SNAPSHOT.procurement_summaries,
        suppliers=_BASE_SNAPSHOT.suppliers,
        supplier_deliveries=_BASE_SNAPSHOT.supplier_deliveries,
        supplier_shares=_BASE_SNAPSHOT.supplier_shares,
        explanations=_BASE_SNAPSHOT.explanations,
        workflows=_BASE_SNAPSHOT.workflows,
        decisions=_BASE_SNAPSHOT.decisions,
        audit_entries=_BASE_SNAPSHOT.audit_entries,
        audit_verification=_BASE_SNAPSHOT.audit_verification,
        digital_twin_results=_BASE_SNAPSHOT.digital_twin_results,
        network_report=_BASE_SNAPSHOT.network_report,
        source_fingerprints=_BASE_SNAPSHOT.metadata.source_fingerprints,
        source_contract_versions=_BASE_SNAPSHOT.metadata.source_contract_versions,
    )
    rep_orig = generate_operational_report(_BASE_SNAPSHOT)
    rep_shuf = generate_operational_report(shuffled_snap)
    assert rep_orig.report_id == rep_shuf.report_id
    assert rep_orig.executive_overview == rep_shuf.executive_overview
    assert rep_orig.facility_report == rep_shuf.facility_report
    assert rep_orig.medicine_report == rep_shuf.medicine_report


# Property 4: Report metric provenance always references a valid source.
@given(usable=st.integers(min_value=0, max_value=500))
def test_prop_04_metric_provenance_always_valid(usable: int) -> None:
    med = Medicine_m = ExpiryMedicineInfo(
        medicine_id="M1",
        medicine_name="Med1",
        unit="tablets",
        criticality=Criticality.STANDARD,
    )
    fac = FacilityInfo(facility_id="F1", facility_name="Fac1")
    fc = make_forecast_response(
        facility_id="F1",
        medicine_id=Medicine_m.medicine_id,
        usable_stock=usable,
        daily_units=5.0,
        horizon_days=31,
    )
    snap = create_report_snapshot(
        snapshot_id="P4-S",
        as_of_date=AS_OF,
        reporting_period_start=AS_OF - datetime.timedelta(days=29),
        reporting_period_end=AS_OF,
        facilities=(fac,),
        medicines=(med,),
        forecasts=(fc,),
    )
    rep = generate_operational_report(snap)
    for m in rep.report_metrics:
        assert m.metric_id.startswith("MET-")
        assert len(m.source_record_references) >= 1
        assert m.source_fingerprint == snap.metadata.snapshot_fingerprint
        assert m.formula_or_aggregation_rule


# Property 5: Report totals reconcile with their underlying detail records.
@given(
    q1=st.integers(min_value=1, max_value=500),
    q2=st.integers(min_value=1, max_value=500),
)
def test_prop_05_report_totals_reconcile_with_detail_rows(q1: int, q2: int) -> None:
    med = ExpiryMedicineInfo(
        medicine_id="M1",
        medicine_name="M1",
        unit="tablets",
        criticality=Criticality.ESSENTIAL,
    )
    fac1 = FacilityInfo(facility_id="F1", facility_name="F1")
    fac2 = FacilityInfo(facility_id="F2", facility_name="F2")
    fc1 = make_forecast_response(
        facility_id="F1", medicine_id="M1", usable_stock=q1, daily_units=5.0, horizon_days=31
    )
    fc2 = make_forecast_response(
        facility_id="F2", medicine_id="M1", usable_stock=q2, daily_units=5.0, horizon_days=31
    )
    snap = create_report_snapshot(
        snapshot_id="P5-S",
        as_of_date=AS_OF,
        reporting_period_start=AS_OF - datetime.timedelta(days=29),
        reporting_period_end=AS_OF,
        facilities=(fac1, fac2),
        medicines=(med,),
        forecasts=(fc1, fc2),
    )
    rep = generate_operational_report(snap)
    assert rep.executive_overview.usable_stock_by_unit["tablets"] == q1 + q2
    assert sum(r.usable_stock for r in rep.stockout_expiry_report.stockout_rows) == q1 + q2


# Property 6: Missing observations remain missing (never converted to zero).
@given(usable=st.integers(min_value=0, max_value=2000))
def test_prop_06_missing_observations_remain_missing(usable: int) -> None:
    med = ExpiryMedicineInfo(
        medicine_id="M1",
        medicine_name="Med1",
        unit="tablets",
        criticality=Criticality.ESSENTIAL,
    )
    fac = FacilityInfo(facility_id="F1", facility_name="Fac1")
    fc = make_forecast_response(
        facility_id="F1",
        medicine_id="M1",
        usable_stock=usable,
        daily_units=0.0,
        horizon_days=31,
        confidence_status=ConfidenceStatus.INSUFFICIENT_DATA,
    )
    snap = create_report_snapshot(
        snapshot_id="P6-S",
        as_of_date=AS_OF,
        reporting_period_start=AS_OF - datetime.timedelta(days=29),
        reporting_period_end=AS_OF,
        facilities=(fac,),
        medicines=(med,),
        forecasts=(fc,),
    )
    rep = generate_operational_report(snap)
    med_row = rep.medicine_report.rows[0]
    assert med_row.historical_consumption_total is None
    assert med_row.historical_consumption_epistemic == EpistemicClassification.UNKNOWN


# Property 7: Projected wastage cannot become observed wastage.
@given(
    proj_qty=st.integers(min_value=150, max_value=900),
    daily_u=st.floats(min_value=0.5, max_value=4.0, allow_nan=False, allow_infinity=False),
)
def test_prop_07_projected_wastage_never_observed_wastage(proj_qty: int, daily_u: float) -> None:
    med = ExpiryMedicineInfo(
        medicine_id="M1",
        medicine_name="M1",
        unit="tablets",
        criticality=Criticality.ESSENTIAL,
    )
    fac = FacilityInfo(facility_id="F1", facility_name="F1")
    batch = ExpiryBatch(
        batch_id="B1",
        facility_id="F1",
        medicine_id="M1",
        quantity=proj_qty,
        expiry_date=AS_OF + datetime.timedelta(days=10),
    )
    fc = make_forecast_response(
        facility_id="F1",
        medicine_id="M1",
        usable_stock=proj_qty,
        daily_units=daily_u,
        horizon_days=31,
    )
    exp_sum = analyze_facility_medicine_expiry(
        ExpiryInput(
            facility=fac,
            medicine=med,
            batches=(batch,),
            forecast=fc,
            config=ExpiryConfig(expiry_window_days=30),
        )
    )
    snap = create_report_snapshot(
        snapshot_id="P7-S",
        as_of_date=AS_OF,
        reporting_period_start=AS_OF - datetime.timedelta(days=29),
        reporting_period_end=AS_OF,
        facilities=(fac,),
        medicines=(med,),
        forecasts=(fc,),
        batches=(batch,),
        expiry_summaries=(exp_sum,),
    )
    rep = generate_operational_report(snap)
    assert rep.stockout_expiry_report.projected_wastage_by_unit.get("tablets", 0.0) > 0.0
    assert rep.stockout_expiry_report.observed_wastage_by_unit == {}
    assert rep.executive_overview.observed_expiry_event_count == 0


# Property 8: Proposed transfer quantities cannot become completed quantities.
@given(
    donor_stock=st.integers(min_value=300, max_value=1200),
    recv_stock=st.integers(min_value=25, max_value=50),
)
def test_prop_08_proposed_transfers_never_become_completed(
    donor_stock: int, recv_stock: int
) -> None:
    med = ExpiryMedicineInfo(
        medicine_id="M1",
        medicine_name="M1",
        unit="tablets",
        criticality=Criticality.ESSENTIAL,
        minimum_remaining_shelf_life_for_transfer=14,
    )
    f_d = RedistributionFacility(facility_id="FD", facility_name="Donor", transport_capacity=400)
    f_r = RedistributionFacility(facility_id="FR", facility_name="Recv", transport_capacity=400)
    b_d = ExpiryBatch(
        batch_id="BD",
        facility_id="FD",
        medicine_id="M1",
        quantity=donor_stock,
        expiry_date=AS_OF + datetime.timedelta(days=45),
    )
    b_r = ExpiryBatch(
        batch_id="BR",
        facility_id="FR",
        medicine_id="M1",
        quantity=recv_stock,
        expiry_date=AS_OF + datetime.timedelta(days=60),
    )
    fc_d = make_forecast_response(
        facility_id="FD",
        medicine_id="M1",
        usable_stock=donor_stock,
        daily_units=5.0,
        horizon_days=31,
    )
    fc_r = make_forecast_response(
        facility_id="FR",
        medicine_id="M1",
        usable_stock=recv_stock,
        daily_units=10.0,
        horizon_days=31,
    )
    exp_d = analyze_facility_medicine_expiry(
        ExpiryInput(
            facility=FacilityInfo(facility_id="FD", facility_name="Donor"),
            medicine=med,
            batches=(b_d,),
            forecast=fc_d,
            config=ExpiryConfig(expiry_window_days=30),
        )
    )
    exp_r = analyze_facility_medicine_expiry(
        ExpiryInput(
            facility=FacilityInfo(facility_id="FR", facility_name="Recv"),
            medicine=med,
            batches=(b_r,),
            forecast=fc_r,
            config=ExpiryConfig(expiry_window_days=30),
        )
    )
    rs = plan_redistribution(
        RedistributionInput(
            as_of_date=AS_OF,
            facilities=(f_d, f_r),
            medicines=(med,),
            forecasts=(fc_d, fc_r),
            batches=(b_d, b_r),
            expiry_summaries=(exp_d, exp_r),
            transit_links=(
                TransitLink(
                    link_id="L-DR",
                    from_facility_id="FD",
                    to_facility_id="FR",
                    transit_days=2,
                    max_units=300,
                ),
            ),
            config=RedistributionConfig(),
        )
    )
    snap = create_report_snapshot(
        snapshot_id="P8-S",
        as_of_date=AS_OF,
        reporting_period_start=AS_OF - datetime.timedelta(days=29),
        reporting_period_end=AS_OF,
        facilities=(f_d, f_r),
        medicines=(med,),
        forecasts=(fc_d, fc_r),
        batches=(b_d, b_r),
        expiry_summaries=(exp_d, exp_r),
        transit_links=(
            TransitLink(
                link_id="L-DR",
                from_facility_id="FD",
                to_facility_id="FR",
                transit_days=2,
                max_units=300,
            ),
        ),
        redistribution_summaries=(rs,),
    )
    rep = generate_operational_report(snap)
    assert rep.redistribution_report.completed_simulated_quantities_by_unit == {}
    assert rep.executive_overview.completed_simulated_transfers_count == 0


# Property 9: Conditional procurement cannot become committed procurement.
@given(
    stock=st.integers(min_value=0, max_value=150),
    lead_days=st.integers(min_value=2, max_value=14),
)
def test_prop_09_conditional_procurement_separate_from_committed(
    stock: int, lead_days: int
) -> None:
    med = ExpiryMedicineInfo(
        medicine_id="M1",
        medicine_name="M1",
        unit="tablets",
        criticality=Criticality.ESSENTIAL,
    )
    fac = FacilityInfo(facility_id="FR", facility_name="Recv")
    fc = make_forecast_response(
        facility_id="FR", medicine_id="M1", usable_stock=stock, daily_units=20.0, horizon_days=31
    )
    sup = SupplierOption(
        supplier_id="S1",
        supplier_name="Sup",
        medicine_id="M1",
        lead_time_days=lead_days,
        minimum_order_quantity=20,
        order_multiple=10,
    )
    ps = plan_network_procurement(
        ProcurementNetworkInput(
            as_of_date=AS_OF,
            items=(
                ProcurementFacilityMedicineInput(
                    facility=fac,
                    medicine=med,
                    forecast=fc,
                    suppliers=(sup,),
                    historical_records=make_history_records(
                        as_of_date=AS_OF, days=30, mean_units=20.0
                    ),
                    config=ProcurementConfig(),
                ),
            ),
        )
    )
    snap = create_report_snapshot(
        snapshot_id="P9-S",
        as_of_date=AS_OF,
        reporting_period_start=AS_OF - datetime.timedelta(days=29),
        reporting_period_end=AS_OF,
        facilities=(fac,),
        medicines=(med,),
        forecasts=(fc,),
        suppliers=(sup,),
        procurement_summaries=(ps,),
    )
    rep = generate_operational_report(snap)
    row = rep.procurement_report.rows[0]
    src = ps.suggestions[0].scenarios
    assert row.committed_order_quantity == src.committed_order_quantity
    assert row.conditional_order_quantity == src.conditional_order_quantity


# Property 10: Hypothetical scenario values remain explicitly hypothetical.
@given(idx=st.integers(min_value=1, max_value=1000))
def test_prop_10_hypothetical_scenarios_remain_hypothetical(idx: int) -> None:
    rep = generate_operational_report(_BASE_SNAPSHOT)
    assert "HYPOTHETICAL SIMULATION" in rep.scenario_report.hypothetical_banner
    for row in rep.scenario_report.rows:
        assert row.hypothetical_label == "HYPOTHETICAL SIMULATION"
        assert row.evidence_classification == EpistemicClassification.HYPOTHETICAL


# Property 11: Different medicine units are never aggregated as comparable units.
@given(
    qty_tab=st.integers(min_value=1, max_value=500),
    qty_vial=st.integers(min_value=1, max_value=500),
)
def test_prop_11_different_units_never_conflated(qty_tab: int, qty_vial: int) -> None:
    m1 = ExpiryMedicineInfo(
        medicine_id="M1", medicine_name="M1", unit="tablets", criticality=Criticality.STANDARD
    )
    m2 = ExpiryMedicineInfo(
        medicine_id="M2", medicine_name="M2", unit="vials", criticality=Criticality.STANDARD
    )
    fac = FacilityInfo(facility_id="F1", facility_name="F1")
    fc1 = make_forecast_response(
        facility_id="F1", medicine_id="M1", usable_stock=qty_tab, daily_units=5.0, horizon_days=31
    )
    fc2 = make_forecast_response(
        facility_id="F1", medicine_id="M2", usable_stock=qty_vial, daily_units=5.0, horizon_days=31
    ).model_copy(update={"unit": "vials"})
    snap = create_report_snapshot(
        snapshot_id="P11-S",
        as_of_date=AS_OF,
        reporting_period_start=AS_OF - datetime.timedelta(days=29),
        reporting_period_end=AS_OF,
        facilities=(fac,),
        medicines=(m1, m2),
        forecasts=(fc1, fc2),
    )
    rep = generate_operational_report(snap)
    assert rep.executive_overview.usable_stock_by_unit == {"tablets": qty_tab, "vials": qty_vial}
    assert rep.facility_report.rows[0].average_days_of_cover_same_unit is None


# Property 12: Percentage calculations handle zero denominators safely.
@given(
    curr=st.floats(min_value=-1000.0, max_value=1000.0, allow_nan=False, allow_infinity=False),
)
def test_prop_12_percentage_delta_handles_zero_denominator_safely(curr: float) -> None:
    abs_d, pct_d, assess = compute_delta_values(curr, 0.0, ComparisonPolarity.LOWER_IS_BETTER)
    assert abs_d is not None
    assert pct_d is None
    if abs(curr) <= 1e-9:
        assert assess == DeltaAssessment.UNCHANGED


# Property 13: Pagination does not duplicate report records.
@given(
    total=st.integers(min_value=1, max_value=60),
    page_size=st.integers(min_value=1, max_value=15),
)
def test_prop_13_pagination_never_duplicates_records(total: int, page_size: int) -> None:
    items = tuple(f"ROW-{i:03d}" for i in range(total))
    collected: list[str] = []
    page = 1
    while True:
        sliced, meta = paginate_sequence(items, PaginationSpec(page=page, page_size=page_size))
        collected.extend(sliced)
        if not meta.has_next:
            break
        page += 1
    assert len(collected) == total
    assert len(set(collected)) == total
    assert tuple(collected) == items


# Property 14: Stable sorting is invariant to input ordering.
@given(seed=st.integers(min_value=0, max_value=10_000_000))
def test_prop_14_stable_sorting_invariant_to_input_order(seed: int) -> None:
    rng = random.Random(seed)
    obs = [
        ExpiryObservationRecord(
            observation_id=f"EO-{i}",
            facility_id=_BASE_SNAPSHOT.facilities[i % 2].facility_id,
            medicine_id="MED-1",
            batch_id=f"B-{i}",
            observation_date=AS_OF - datetime.timedelta(days=i),
            observed_wastage_units=float(i + 1),
            source_record_id=f"SRC-{i}",
        )
        for i in range(6)
    ]
    shuffled = list(obs)
    rng.shuffle(shuffled)
    s1 = create_report_snapshot(
        snapshot_id="P14-A",
        as_of_date=AS_OF,
        reporting_period_start=AS_OF - datetime.timedelta(days=29),
        reporting_period_end=AS_OF,
        facilities=_BASE_SNAPSHOT.facilities,
        medicines=_BASE_SNAPSHOT.medicines,
        expiry_observations=tuple(obs),
    )
    s2 = create_report_snapshot(
        snapshot_id="P14-A",
        as_of_date=AS_OF,
        reporting_period_start=AS_OF - datetime.timedelta(days=29),
        reporting_period_end=AS_OF,
        facilities=_BASE_SNAPSHOT.facilities,
        medicines=_BASE_SNAPSHOT.medicines,
        expiry_observations=tuple(shuffled),
    )
    assert (
        generate_operational_report(s1).stockout_expiry_report.observed_expiry_rows
        == generate_operational_report(s2).stockout_expiry_report.observed_expiry_rows
    )


# Property 15: JSON serialization is deterministic.
@given(
    page_size=st.integers(min_value=1, max_value=100),
    page=st.integers(min_value=1, max_value=10),
)
def test_prop_15_json_serialization_deterministic(page_size: int, page: int) -> None:
    rep = generate_operational_report(
        _BASE_SNAPSHOT, pagination=PaginationSpec(page=page, page_size=page_size)
    )
    assert export_report_json(rep) == export_report_json(rep)


# Property 16: CSV exports never emit unescaped dangerous formula text.
@given(
    prefix=st.sampled_from(["=", "+", "-", "@", "\t", "\r"]),
    payload=st.text(
        alphabet=st.characters(min_codepoint=32, max_codepoint=122),
        min_size=1,
        max_size=20,
    ),
)
def test_prop_16_csv_never_emits_unescaped_formula(prefix: str, payload: str) -> None:
    raw = f"{prefix}{payload}"
    escaped = sanitize_csv_cell(raw)
    assert escaped.startswith("'")


# Property 17: Legitimate negative numeric values are preserved in numeric fields.
@given(
    neg_int=st.integers(min_value=-100_000, max_value=-1),
    neg_float=st.floats(
        min_value=-100_000.0, max_value=-0.01, allow_nan=False, allow_infinity=False
    ),
)
def test_prop_17_legitimate_negative_numbers_preserved(neg_int: int, neg_float: float) -> None:
    assert sanitize_csv_cell(neg_int) == str(neg_int)
    assert not sanitize_csv_cell(neg_int).startswith("'")
    assert sanitize_csv_cell(neg_float) == str(neg_float)
    assert not sanitize_csv_cell(neg_float).startswith("'")


# Property 18: Sensitive fields are never exported.
@given(
    table_type=st.sampled_from(list(CsvTableType)),
    page_size=st.integers(min_value=1, max_value=50),
    page=st.integers(min_value=1, max_value=4),
)
def test_prop_18_sensitive_fields_never_exported(
    table_type: CsvTableType, page_size: int, page: int
) -> None:
    rep = generate_operational_report(
        _BASE_SNAPSHOT, pagination=PaginationSpec(page=page, page_size=page_size)
    )
    artifact = export_report_csv(rep, table_type)
    lowered = artifact.content_utf8.lower()
    for secret_word in ("password_hash", "access_token", "refresh_token", "csrf_token", "$argon2"):
        assert secret_word not in lowered


# Property 19: Report generation does not mutate source objects.
@given(stock=st.integers(min_value=0, max_value=2000))
def test_prop_19_report_generation_never_mutates_source(stock: int) -> None:
    med = ExpiryMedicineInfo(
        medicine_id="M1", medicine_name="M1", unit="tablets", criticality=Criticality.STANDARD
    )
    fac = FacilityInfo(facility_id="F1", facility_name="F1")
    fc = make_forecast_response(
        facility_id="F1", medicine_id="M1", usable_stock=stock, daily_units=4.0, horizon_days=31
    )
    snap = create_report_snapshot(
        snapshot_id="P19-S",
        as_of_date=AS_OF,
        reporting_period_start=AS_OF - datetime.timedelta(days=29),
        reporting_period_end=AS_OF,
        facilities=(fac,),
        medicines=(med,),
        forecasts=(fc,),
    )
    before = snap.model_dump_json()
    _ = generate_operational_report(snap)
    assert snap.model_dump_json() == before


# Property 20: Source fingerprints change when relevant source facts change.
@given(
    q1=st.integers(min_value=1, max_value=400),
    delta=st.integers(min_value=1, max_value=100),
)
def test_prop_20_fingerprints_change_when_source_changes(q1: int, delta: int) -> None:
    med = ExpiryMedicineInfo(
        medicine_id="M1", medicine_name="M1", unit="tablets", criticality=Criticality.STANDARD
    )
    fac = FacilityInfo(facility_id="F1", facility_name="F1")
    fc1 = make_forecast_response(
        facility_id="F1", medicine_id="M1", usable_stock=q1, daily_units=4.0, horizon_days=31
    )
    fc2 = make_forecast_response(
        facility_id="F1",
        medicine_id="M1",
        usable_stock=q1 + delta,
        daily_units=4.0,
        horizon_days=31,
    )
    s1 = create_report_snapshot(
        snapshot_id="P20-S",
        as_of_date=AS_OF,
        reporting_period_start=AS_OF - datetime.timedelta(days=29),
        reporting_period_end=AS_OF,
        facilities=(fac,),
        medicines=(med,),
        forecasts=(fc1,),
    )
    s2 = create_report_snapshot(
        snapshot_id="P20-S",
        as_of_date=AS_OF,
        reporting_period_start=AS_OF - datetime.timedelta(days=29),
        reporting_period_end=AS_OF,
        facilities=(fac,),
        medicines=(med,),
        forecasts=(fc2,),
    )
    assert s1.metadata.snapshot_fingerprint != s2.metadata.snapshot_fingerprint


# Property 21: Comparison metrics use compatible periods.
@given(
    span_a=st.integers(min_value=5, max_value=30),
    span_b=st.integers(min_value=31, max_value=60),
)
def test_prop_21_comparison_rejects_incompatible_period_lengths(span_a: int, span_b: int) -> None:
    s1 = make_full_reporting_snapshot(
        as_of=AS_OF,
        period_days=span_a,
        with_digital_twin=False,
        with_network_report=False,
    )
    s2 = make_full_reporting_snapshot(
        as_of=AS_OF + datetime.timedelta(days=7),
        period_days=span_b,
        with_digital_twin=False,
        with_network_report=False,
    )
    raised = False
    try:
        compare_historical_snapshots(s1, s2)
    except ReportingCompatibilityError:
        raised = True
    assert raised is True


# Property 22: Comparison metrics use compatible metric definitions.
@given(
    offset_days=st.integers(min_value=1, max_value=60),
    period_days=st.integers(min_value=10, max_value=30),
)
def test_prop_22_comparison_checks_metric_unit_definition_compatibility(
    offset_days: int, period_days: int
) -> None:
    s1 = make_full_reporting_snapshot(
        as_of=AS_OF,
        period_days=period_days,
        include_second_medicine=True,
        multi_unit=False,
        with_digital_twin=False,
        with_network_report=False,
    )
    s2 = make_full_reporting_snapshot(
        as_of=AS_OF + datetime.timedelta(days=offset_days),
        period_days=period_days,
        include_second_medicine=True,
        multi_unit=True,
        with_digital_twin=False,
        with_network_report=False,
    )
    raised = False
    try:
        compare_historical_snapshots(s1, s2)
    except ReportingCompatibilityError:
        raised = True
    assert raised is True


# Property 23: Audit verification cannot be assumed successful without evidence.
@given(
    entry_count=st.integers(min_value=0, max_value=30),
    day_offset=st.integers(min_value=0, max_value=25),
)
def test_prop_23_audit_never_assumed_verified_without_verification(
    entry_count: int, day_offset: int
) -> None:
    auds = tuple(
        SanitisedAuditSummaryRecord(
            sequence_number=i + 1,
            event_id=f"AUD-{i + 1}",
            actor_role="ADMIN",
            action="USER_CREATED",
            entity_type="User",
            entity_id=f"U-{i + 1}",
            event_date=AS_OF - datetime.timedelta(days=day_offset),
        )
        for i in range(entry_count)
    )
    snap = create_report_snapshot(
        snapshot_id="P23-S",
        as_of_date=AS_OF,
        reporting_period_start=AS_OF - datetime.timedelta(days=29),
        reporting_period_end=AS_OF,
        facilities=_BASE_SNAPSHOT.facilities,
        medicines=(_BASE_SNAPSHOT.medicines[0],),
        audit_entries=auds,
        audit_verification=AuditVerificationSnapshot(),
    )
    rep = generate_operational_report(snap)
    assert rep.governance_report.audit_verification_state == AuditVerificationState.NOT_VERIFIED
    assert rep.governance_report.audit_verified is None


# Property 24: Unknown confidence remains unknown in report outputs.
@given(usable=st.integers(min_value=0, max_value=2000))
def test_prop_24_unknown_confidence_remains_unknown(usable: int) -> None:
    med = ExpiryMedicineInfo(
        medicine_id="M1", medicine_name="M1", unit="tablets", criticality=Criticality.STANDARD
    )
    fac = FacilityInfo(facility_id="F1", facility_name="F1")
    fc = make_forecast_response(
        facility_id="F1",
        medicine_id="M1",
        usable_stock=usable,
        daily_units=0.0,
        horizon_days=31,
        confidence_status=ConfidenceStatus.INSUFFICIENT_DATA,
    )
    snap = create_report_snapshot(
        snapshot_id="P24-S",
        as_of_date=AS_OF,
        reporting_period_start=AS_OF - datetime.timedelta(days=29),
        reporting_period_end=AS_OF,
        facilities=(fac,),
        medicines=(med,),
        forecasts=(fc,),
    )
    rep = generate_operational_report(snap)
    assert rep.executive_overview.unknown_confidence_cases == 1
    assert (
        rep.stockout_expiry_report.stockout_rows[0].confidence_status
        == ConfidenceStatus.INSUFFICIENT_DATA
    )


# Property 25: Filter combinations cannot reveal restricted records beyond authorised scope.
@given(
    target_is_donor=st.booleans(),
    use_med=st.booleans(),
    page_size=st.integers(min_value=1, max_value=50),
    risk_idx=st.integers(min_value=0, max_value=4),
)
def test_prop_25_filters_cannot_reveal_restricted_records(
    target_is_donor: bool, use_med: bool, page_size: int, risk_idx: int
) -> None:
    pharm_scope = resolve_authorised_scope(
        role=UserRole.PHARMACIST, is_active=True, assigned_facility_id="FAC-RECV"
    )
    tiers = tuple(RiskTier)
    rf = ReportFilter(
        facility_ids=("FAC-DONOR",) if target_is_donor else ("FAC-RECV",),
        medicine_ids=("MED-1",) if use_med else (),
        risk_tiers=(tiers[risk_idx],),
    )
    if target_is_donor:
        blocked = False
        try:
            validate_filter_against_scope(rf, pharm_scope)
        except PermissionError:
            blocked = True
        assert blocked is True
    else:
        rep = generate_operational_report(
            _BASE_SNAPSHOT,
            report_filter=rf,
            scope=pharm_scope,
            pagination=PaginationSpec(page=1, page_size=page_size),
        )
        assert all(r.facility_id == "FAC-RECV" for r in rep.facility_report.rows)
        assert all(r.facility_id == "FAC-RECV" for r in rep.stockout_expiry_report.stockout_rows)
