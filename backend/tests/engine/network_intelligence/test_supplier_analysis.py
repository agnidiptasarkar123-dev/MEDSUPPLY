import datetime

from app.engine.network_intelligence import (
    EvidenceClassification,
    FindingSeverity,
    FindingType,
    NetworkAnalysisConfig,
    SupplierDeliveryObservation,
    SupplierSupplyShareRecord,
    analyze_network_bottlenecks,
)
from app.engine.procurement.domain import SupplierOption

from tests.engine.digital_twin.helpers import AS_OF
from tests.engine.network_intelligence.helpers import make_two_facility_network_snapshot


def test_supplier_hhi_single_supplier_long_lead_time_and_delay_patterns() -> None:
    snap = make_two_facility_network_snapshot()
    cfg = NetworkAnalysisConfig()

    # 1. Single supplier SUP-1 with NO share data -> structural dependency + UNKNOWN HHI
    rpt1 = analyze_network_bottlenecks(snap, cfg)
    assert rpt1.supplier_dependency_summary.hhi_by_medicine["MED-1"] is None
    assert "MED-1" in rpt1.data_quality_summary.medicines_with_unknown_hhi
    single_f = [
        f for f in rpt1.findings if f.finding_type == FindingType.SINGLE_SUPPLIER_DEPENDENCY
    ]
    assert len(single_f) == 1
    assert single_f[0].severity == FindingSeverity.STRUCTURAL_ONLY
    assert single_f[0].evidence_classification == EvidenceClassification.STRUCTURAL_VULNERABILITY

    # 2. Balanced 3-supplier HHI < high_hhi_threshold (0.40^2 + 0.35^2 + 0.25^2 = 0.345 < 0.50)
    sup_2 = SupplierOption(
        supplier_id="SUP-2",
        supplier_name="Secondary Pharma",
        medicine_id="MED-1",
        lead_time_days=5,
        minimum_order_quantity=10,
        order_multiple=10,
        maximum_order_quantity=1000,
    )
    sup_3 = SupplierOption(
        supplier_id="SUP-3",
        supplier_name="Tertiary Pharma",
        medicine_id="MED-1",
        lead_time_days=5,
        minimum_order_quantity=10,
        order_multiple=10,
        maximum_order_quantity=1000,
    )
    balanced_snap = snap.model_copy(
        update={
            "suppliers": (snap.suppliers[0], sup_2, sup_3),
            "supplier_shares": (
                SupplierSupplyShareRecord(
                    share_id="SH-B1",
                    supplier_id="SUP-1",
                    medicine_id="MED-1",
                    supply_share=0.40,
                    total_units_supplied=400,
                    observation_start_date=AS_OF - datetime.timedelta(days=89),
                    observation_end_date=AS_OF,
                    source_record_id="SRC-B1",
                ),
                SupplierSupplyShareRecord(
                    share_id="SH-B2",
                    supplier_id="SUP-2",
                    medicine_id="MED-1",
                    supply_share=0.35,
                    total_units_supplied=350,
                    observation_start_date=AS_OF - datetime.timedelta(days=89),
                    observation_end_date=AS_OF,
                    source_record_id="SRC-B2",
                ),
                SupplierSupplyShareRecord(
                    share_id="SH-B3",
                    supplier_id="SUP-3",
                    medicine_id="MED-1",
                    supply_share=0.25,
                    total_units_supplied=250,
                    observation_start_date=AS_OF - datetime.timedelta(days=89),
                    observation_end_date=AS_OF,
                    source_record_id="SRC-B3",
                ),
            ),
        }
    )
    rpt_bal = analyze_network_bottlenecks(balanced_snap, cfg)
    assert rpt_bal.supplier_dependency_summary.hhi_by_medicine["MED-1"] == 0.345
    assert not any(
        f.finding_type == FindingType.HIGH_SUPPLIER_CONCENTRATION for f in rpt_bal.findings
    )

    # 3. Long lead time + single delay record MUST NOT trigger repeated supplier delay pattern
    sup_slow = SupplierOption(
        supplier_id="SUP-SLOW",
        supplier_name="Remote Pharma",
        medicine_id="MED-1",
        lead_time_days=21,
        minimum_order_quantity=10,
        order_multiple=10,
        maximum_order_quantity=1000,
    )
    one_delay = SupplierDeliveryObservation(
        observation_id="DEL-1",
        supplier_id="SUP-SLOW",
        medicine_id="MED-1",
        facility_id="FAC-DONOR",
        expected_date=AS_OF - datetime.timedelta(days=10),
        actual_date=AS_OF - datetime.timedelta(days=5),
        delay_days=5,
        quantity_delivered=50,
        source_record_id="PO-1",
    )
    snap2 = snap.model_copy(
        update={
            "suppliers": (snap.suppliers[0], sup_slow),
            "supplier_deliveries": (one_delay,),
            "supplier_shares": (
                SupplierSupplyShareRecord(
                    share_id="SH-1",
                    supplier_id="SUP-1",
                    medicine_id="MED-1",
                    supply_share=0.8,
                    total_units_supplied=800,
                    observation_start_date=AS_OF - datetime.timedelta(days=89),
                    observation_end_date=AS_OF,
                    source_record_id="SRC-SH1",
                ),
                SupplierSupplyShareRecord(
                    share_id="SH-2",
                    supplier_id="SUP-SLOW",
                    medicine_id="MED-1",
                    supply_share=0.2,
                    total_units_supplied=200,
                    observation_start_date=AS_OF - datetime.timedelta(days=89),
                    observation_end_date=AS_OF,
                    source_record_id="SRC-SH2",
                ),
            ),
        }
    )
    rpt2 = analyze_network_bottlenecks(snap2, cfg)
    assert rpt2.supplier_dependency_summary.hhi_by_medicine["MED-1"] == round(0.8**2 + 0.2**2, 6)
    assert any(f.finding_type == FindingType.HIGH_SUPPLIER_CONCENTRATION for f in rpt2.findings)
    long_lt = [f for f in rpt2.findings if f.finding_type == FindingType.LONG_SUPPLIER_LEAD_TIME]
    assert len(long_lt) == 1
    assert long_lt[0].severity == FindingSeverity.STRUCTURAL_ONLY
    assert not any(f.finding_type == FindingType.SUPPLIER_DELAY_PATTERN for f in rpt2.findings)

    # 4. Multiple late deliveries >= min_supplier_delivery_observations -> SUPPLIER_DELAY_PATTERN
    delivs = tuple(
        SupplierDeliveryObservation(
            observation_id=f"DEL-R-{i}",
            supplier_id="SUP-SLOW",
            medicine_id="MED-1",
            facility_id="FAC-DONOR",
            expected_date=AS_OF - datetime.timedelta(days=20 - 4 * i),
            actual_date=AS_OF - datetime.timedelta(days=15 - 4 * i),
            delay_days=5,
            quantity_delivered=40,
            source_record_id=f"PO-R-{i}",
        )
        for i in range(3)
    )
    snap3 = snap2.model_copy(update={"supplier_deliveries": delivs})
    rpt3 = analyze_network_bottlenecks(snap3, cfg)
    delay_f = [f for f in rpt3.findings if f.finding_type == FindingType.SUPPLIER_DELAY_PATTERN]
    assert len(delay_f) == 1
    assert delay_f[0].recurrence_information.is_recurring is True
    assert delay_f[0].evidence_classification == EvidenceClassification.RECURRING_OBSERVED_PATTERN
