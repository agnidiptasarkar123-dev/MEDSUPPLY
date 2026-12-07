import datetime
import hashlib
import math
import random

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time_utils import resolve_demo_reference_date
from app.engine.expiry.domain import ExpiryBatch, ExpiryConfig, ExpiryInput, ExpiryMedicineInfo
from app.engine.expiry.service import analyze_expiry_batch
from app.engine.forecasting.domain import (
    Criticality,
    DailyConsumptionRecord,
    ForecastInput,
    ForecastResponse,
    InventoryBatch,
)
from app.engine.forecasting.service import forecast_facility_medicine
from app.engine.network_intelligence.domain import (
    ExpiryObservationRecord,
    HistoricalInventoryObservation,
    RouteDisruptionObservation,
    SupplierDeliveryObservation,
    SupplierSupplyShareRecord,
)
from app.engine.procurement.domain import (
    InboundShipment,
    InboundSourceType,
    InboundStatus,
    ProcurementConfig,
    ProcurementFacilityMedicineInput,
    ProcurementNetworkInput,
    SupplierOption,
)
from app.engine.procurement.service import (
    extract_proposals_for_facility_medicine,
    plan_network_procurement,
)
from app.engine.redistribution.domain import (
    HistoricalConsumptionSeries,
    RedistributionConfig,
    RedistributionFacility,
    RedistributionInput,
    TransitLink,
)
from app.engine.redistribution.service import plan_redistribution
from app.models.regional_platform import RegionalStateRecord
from app.models.workflow import SimulatedOperationalState, WorkflowRecord
from app.schemas.platform import PlatformSettingsConfig, RegionalWorldData
from app.services.workflow_service import (
    register_procurement_suggestion_workflow,
    register_transfer_proposal_workflow,
)

DEMO_SEED: int = 20260401
REGIONAL_STATE_KEY: str = "CURRENT_REGION"


def _compute_snapshot_hash(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _generate_consumption_series(
    *,
    rng: random.Random,
    facility_id: str,
    medicine_id: str,
    as_of_date: datetime.date,
    base_demand: float,
    amplitude: float,
    missing_offsets: frozenset[int] = frozenset(),
) -> HistoricalConsumptionSeries:
    records: list[DailyConsumptionRecord] = []
    # Weekday weights: clinics busier Mon/Wed/Fri, lighter weekends
    weekday_mults = (1.14, 1.04, 1.12, 1.02, 1.10, 0.84, 0.74)
    # Generate trailing 90 days first so Module 01-04 exact baseline draws stay deterministic,
    # followed by days 365..91 to power genuine 6M / 1Y time-series historical aggregation.
    for days_back in list(range(90, 0, -1)) + list(range(365, 90, -1)):
        if days_back in missing_offsets:
            continue
        obs_date = as_of_date - datetime.timedelta(days=days_back)
        w_mult = weekday_mults[obs_date.weekday()]
        seasonal_wave = math.sin((365 - days_back) / 14.0) * amplitude
        noise = rng.gauss(0.0, max(0.4, base_demand * 0.08))
        qty = max(1, round(base_demand * w_mult + seasonal_wave + noise))
        records.append(DailyConsumptionRecord(date=obs_date, units_used=float(qty)))
    records.sort(key=lambda r: r.date)
    return HistoricalConsumptionSeries(
        facility_id=facility_id,
        medicine_id=medicine_id,
        records=tuple(records),
    )


def build_seeded_regional_world(
    *, seed: int = DEMO_SEED, reference_date: datetime.date | None = None
) -> RegionalWorldData:
    """Construct reproducible synthetic healthcare network relative to demo clock."""
    rng = random.Random(seed)
    as_of = reference_date if reference_date is not None else resolve_demo_reference_date()

    facilities = (
        RedistributionFacility(
            facility_id="FAC-A",
            facility_name="Facility A — Metro General Depot",
            facility_type="central_depot",
            transport_capacity=1200,
        ),
        RedistributionFacility(
            facility_id="FAC-B",
            facility_name="Facility B — North Valley Clinic",
            facility_type="clinic",
            transport_capacity=400,
        ),
        RedistributionFacility(
            facility_id="FAC-C",
            facility_name="Facility C — East Ridge Hospital",
            facility_type="hospital",
            transport_capacity=650,
        ),
        RedistributionFacility(
            facility_id="FAC-D",
            facility_name="Facility D — South River Outpost",
            facility_type="clinic",
            transport_capacity=240,
        ),
    )

    medicines = (
        ExpiryMedicineInfo(
            medicine_id="MED-X",
            medicine_name="Medicine X — Amoxicillin 500 mg",
            unit="capsules",
            criticality=Criticality.ESSENTIAL,
            minimum_remaining_shelf_life_for_transfer=14,
        ),
        ExpiryMedicineInfo(
            medicine_id="MED-Y",
            medicine_name="Medicine Y — Insulin Glargine 100U/mL",
            unit="vials",
            criticality=Criticality.ESSENTIAL,
            minimum_remaining_shelf_life_for_transfer=21,
        ),
        ExpiryMedicineInfo(
            medicine_id="MED-Z",
            medicine_name="Medicine Z — Oral Rehydration Salts",
            unit="sachets",
            criticality=Criticality.STANDARD,
            minimum_remaining_shelf_life_for_transfer=14,
        ),
    )

    # Mandatory demonstration scenario quantities:
    # Medicine X: Facility A = 5 (critical shortage), Facility B = 100 (surplus + expiry exposure),
    #             Facility C = 20.
    # Medicine Y: Facility A = 80 (surplus), Facility B = 10, Facility C = 15 (shortage).
    # Medicine Z: Facility A = 20, Facility B = 15, Facility C = 120 (surplus).
    batches = (
        ExpiryBatch(
            batch_id="B-AX-CRIT",
            facility_id="FAC-A",
            medicine_id="MED-X",
            quantity=5,
            expiry_date=as_of + datetime.timedelta(days=65),
        ),
        ExpiryBatch(
            batch_id="B-AY-1",
            facility_id="FAC-A",
            medicine_id="MED-Y",
            quantity=80,
            expiry_date=as_of + datetime.timedelta(days=95),
        ),
        ExpiryBatch(
            batch_id="B-AZ-1",
            facility_id="FAC-A",
            medicine_id="MED-Z",
            quantity=20,
            expiry_date=as_of + datetime.timedelta(days=120),
        ),
        ExpiryBatch(
            batch_id="B-BX-NEAR",
            facility_id="FAC-B",
            medicine_id="MED-X",
            quantity=75,
            expiry_date=as_of + datetime.timedelta(days=22),
        ),
        ExpiryBatch(
            batch_id="B-BX-LONG",
            facility_id="FAC-B",
            medicine_id="MED-X",
            quantity=25,
            expiry_date=as_of + datetime.timedelta(days=130),
        ),
        ExpiryBatch(
            batch_id="B-BX-EXP",
            facility_id="FAC-B",
            medicine_id="MED-X",
            quantity=8,
            expiry_date=as_of - datetime.timedelta(days=3),
        ),
        ExpiryBatch(
            batch_id="B-BY-1",
            facility_id="FAC-B",
            medicine_id="MED-Y",
            quantity=10,
            expiry_date=as_of + datetime.timedelta(days=88),
        ),
        ExpiryBatch(
            batch_id="B-BZ-1",
            facility_id="FAC-B",
            medicine_id="MED-Z",
            quantity=15,
            expiry_date=as_of + datetime.timedelta(days=75),
        ),
        ExpiryBatch(
            batch_id="B-CX-1",
            facility_id="FAC-C",
            medicine_id="MED-X",
            quantity=20,
            expiry_date=as_of + datetime.timedelta(days=110),
        ),
        ExpiryBatch(
            batch_id="B-CY-CRIT",
            facility_id="FAC-C",
            medicine_id="MED-Y",
            quantity=15,
            expiry_date=as_of + datetime.timedelta(days=92),
        ),
        ExpiryBatch(
            batch_id="B-CZ-NEAR",
            facility_id="FAC-C",
            medicine_id="MED-Z",
            quantity=70,
            expiry_date=as_of + datetime.timedelta(days=32),
        ),
        ExpiryBatch(
            batch_id="B-CZ-LONG",
            facility_id="FAC-C",
            medicine_id="MED-Z",
            quantity=50,
            expiry_date=as_of + datetime.timedelta(days=140),
        ),
        ExpiryBatch(
            batch_id="B-DX-1",
            facility_id="FAC-D",
            medicine_id="MED-X",
            quantity=18,
            expiry_date=as_of + datetime.timedelta(days=65),
        ),
        ExpiryBatch(
            batch_id="B-DY-1",
            facility_id="FAC-D",
            medicine_id="MED-Y",
            quantity=12,
            expiry_date=as_of + datetime.timedelta(days=85),
        ),
        ExpiryBatch(
            batch_id="B-DZ-LOW",
            facility_id="FAC-D",
            medicine_id="MED-Z",
            quantity=14,
            expiry_date=as_of + datetime.timedelta(days=70),
        ),
    )

    demand_profiles: dict[tuple[str, str], tuple[float, float, frozenset[int]]] = {
        ("FAC-A", "MED-X"): (2.1, 0.3, frozenset()),
        ("FAC-A", "MED-Y"): (2.2, 0.4, frozenset()),
        ("FAC-A", "MED-Z"): (3.0, 0.5, frozenset()),
        ("FAC-B", "MED-X"): (1.8, 0.3, frozenset()),
        ("FAC-B", "MED-Y"): (1.8, 0.3, frozenset()),
        ("FAC-B", "MED-Z"): (2.5, 0.4, frozenset()),
        ("FAC-C", "MED-X"): (2.2, 0.4, frozenset()),
        ("FAC-C", "MED-Y"): (3.2, 0.5, frozenset()),
        ("FAC-C", "MED-Z"): (2.2, 0.4, frozenset()),
        ("FAC-D", "MED-X"): (2.0, 0.3, frozenset({4, 17, 29})),
        ("FAC-D", "MED-Y"): (1.5, 0.3, frozenset({7, 19, 31})),
        ("FAC-D", "MED-Z"): (2.8, 0.4, frozenset()),
    }

    histories = tuple(
        _generate_consumption_series(
            rng=rng,
            facility_id=fid,
            medicine_id=mid,
            as_of_date=as_of,
            base_demand=base,
            amplitude=amp,
            missing_offsets=missing,
        )
        for (fid, mid), (base, amp, missing) in sorted(demand_profiles.items())
    )

    transit_links = (
        TransitLink(
            link_id="LNK-B-A",
            from_facility_id="FAC-B",
            to_facility_id="FAC-A",
            transit_days=1,
            max_units=80,
        ),
        TransitLink(
            link_id="LNK-A-B",
            from_facility_id="FAC-A",
            to_facility_id="FAC-B",
            transit_days=1,
            max_units=80,
        ),
        TransitLink(
            link_id="LNK-A-C",
            from_facility_id="FAC-A",
            to_facility_id="FAC-C",
            transit_days=3,
            max_units=80,
        ),
        TransitLink(
            link_id="LNK-C-A",
            from_facility_id="FAC-C",
            to_facility_id="FAC-A",
            transit_days=3,
            max_units=80,
        ),
        TransitLink(
            link_id="LNK-C-B",
            from_facility_id="FAC-C",
            to_facility_id="FAC-B",
            transit_days=2,
            max_units=80,
        ),
        TransitLink(
            link_id="LNK-B-C",
            from_facility_id="FAC-B",
            to_facility_id="FAC-C",
            transit_days=2,
            max_units=80,
        ),
        TransitLink(
            link_id="LNK-A-D",
            from_facility_id="FAC-A",
            to_facility_id="FAC-D",
            transit_days=4,
            max_units=60,
        ),
    )

    suppliers = (
        SupplierOption(
            supplier_id="SUP-BETA",
            supplier_name="BetaCare Generics Ltd",
            medicine_id="MED-X",
            lead_time_days=5,
            minimum_order_quantity=20,
            order_multiple=5,
            maximum_order_quantity=400,
            minimum_shelf_life_on_delivery=120,
        ),
        SupplierOption(
            supplier_id="SUP-ALPHA",
            supplier_name="AlphaMed Cold-Chain Pharma",
            medicine_id="MED-Y",
            lead_time_days=7,
            minimum_order_quantity=15,
            order_multiple=5,
            maximum_order_quantity=300,
            minimum_shelf_life_on_delivery=180,
        ),
        SupplierOption(
            supplier_id="SUP-GAMMA",
            supplier_name="GammaCare Essential Supplies",
            medicine_id="MED-Z",
            lead_time_days=4,
            minimum_order_quantity=20,
            order_multiple=10,
            maximum_order_quantity=500,
            minimum_shelf_life_on_delivery=150,
        ),
    )

    inbound_shipments = (
        InboundShipment(
            inbound_id="INB-CX-PO1",
            facility_id="FAC-C",
            medicine_id="MED-X",
            quantity=90,
            expected_arrival_date=as_of + datetime.timedelta(days=4),
            status=InboundStatus.CONFIRMED,
            source_type=InboundSourceType.SUPPLIER_PO,
            expected_batch_expiry_date=as_of + datetime.timedelta(days=200),
            minimum_shelf_life_on_delivery=120,
        ),
        InboundShipment(
            inbound_id="INB-DY-PO1",
            facility_id="FAC-D",
            medicine_id="MED-Y",
            quantity=30,
            expected_arrival_date=as_of + datetime.timedelta(days=6),
            status=InboundStatus.CONFIRMED,
            source_type=InboundSourceType.SUPPLIER_PO,
            expected_batch_expiry_date=as_of + datetime.timedelta(days=210),
            minimum_shelf_life_on_delivery=180,
        ),
    )

    # Historical observations powering Module 08 & Module 09 recurring vulnerability detection
    hist_inventory_obs = (
        HistoricalInventoryObservation(
            observation_id="HOBS-BX-1",
            facility_id="FAC-B",
            medicine_id="MED-X",
            observation_date=as_of - datetime.timedelta(days=18),
            usable_stock=0,
            stockout_status=True,
            unmet_demand_units=12.0,
            source_record_id="SRC-HIST-BX-1",
        ),
        HistoricalInventoryObservation(
            observation_id="HOBS-BX-2",
            facility_id="FAC-B",
            medicine_id="MED-X",
            observation_date=as_of - datetime.timedelta(days=9),
            usable_stock=0,
            stockout_status=True,
            unmet_demand_units=9.0,
            source_record_id="SRC-HIST-BX-2",
        ),
        HistoricalInventoryObservation(
            observation_id="HOBS-CY-1",
            facility_id="FAC-C",
            medicine_id="MED-Y",
            observation_date=as_of - datetime.timedelta(days=14),
            usable_stock=0,
            stockout_status=True,
            unmet_demand_units=7.0,
            source_record_id="SRC-HIST-CY-1",
        ),
        HistoricalInventoryObservation(
            observation_id="HOBS-CY-2",
            facility_id="FAC-C",
            medicine_id="MED-Y",
            observation_date=as_of - datetime.timedelta(days=5),
            usable_stock=0,
            stockout_status=True,
            unmet_demand_units=8.0,
            source_record_id="SRC-HIST-CY-2",
        ),
    )

    supplier_deliveries = (
        SupplierDeliveryObservation(
            observation_id="SDEL-ALPHA-1",
            supplier_id="SUP-ALPHA",
            medicine_id="MED-Y",
            facility_id="FAC-C",
            expected_date=as_of - datetime.timedelta(days=25),
            actual_date=as_of - datetime.timedelta(days=21),
            delay_days=4,
            quantity_delivered=120,
            source_record_id="PO-HIST-101",
        ),
        SupplierDeliveryObservation(
            observation_id="SDEL-ALPHA-2",
            supplier_id="SUP-ALPHA",
            medicine_id="MED-Y",
            facility_id="FAC-C",
            expected_date=as_of - datetime.timedelta(days=10),
            actual_date=as_of - datetime.timedelta(days=7),
            delay_days=3,
            quantity_delivered=110,
            source_record_id="PO-HIST-102",
        ),
        SupplierDeliveryObservation(
            observation_id="SDEL-BETA-1",
            supplier_id="SUP-BETA",
            medicine_id="MED-X",
            facility_id="FAC-A",
            expected_date=as_of - datetime.timedelta(days=15),
            actual_date=as_of - datetime.timedelta(days=15),
            delay_days=0,
            quantity_delivered=350,
            source_record_id="PO-HIST-103",
        ),
    )

    supplier_shares = (
        SupplierSupplyShareRecord(
            share_id="SHR-MEDX-BETA",
            supplier_id="SUP-BETA",
            medicine_id="MED-X",
            supply_share=1.0,
            total_units_supplied=350,
            observation_start_date=as_of - datetime.timedelta(days=60),
            observation_end_date=as_of - datetime.timedelta(days=1),
            source_record_id="SRC-SHR-X",
        ),
        SupplierSupplyShareRecord(
            share_id="SHR-MEDY-ALPHA",
            supplier_id="SUP-ALPHA",
            medicine_id="MED-Y",
            supply_share=1.0,
            total_units_supplied=230,
            observation_start_date=as_of - datetime.timedelta(days=60),
            observation_end_date=as_of - datetime.timedelta(days=1),
            source_record_id="SRC-SHR-Y",
        ),
        SupplierSupplyShareRecord(
            share_id="SHR-MEDZ-GAMMA",
            supplier_id="SUP-GAMMA",
            medicine_id="MED-Z",
            supply_share=1.0,
            total_units_supplied=500,
            observation_start_date=as_of - datetime.timedelta(days=60),
            observation_end_date=as_of - datetime.timedelta(days=1),
            source_record_id="SRC-SHR-Z",
        ),
    )

    route_disruptions = (
        RouteDisruptionObservation(
            observation_id="RDIS-AD-1",
            transit_link_id="LNK-A-D",
            disruption_date=as_of - datetime.timedelta(days=20),
            route_blocked=True,
            delay_days=2,
            effective_capacity_units=0,
            source_record_id="TRN-LOG-201",
        ),
        RouteDisruptionObservation(
            observation_id="RDIS-AD-2",
            transit_link_id="LNK-A-D",
            disruption_date=as_of - datetime.timedelta(days=8),
            route_blocked=False,
            delay_days=2,
            effective_capacity_units=40,
            source_record_id="TRN-LOG-202",
        ),
    )

    expiry_observations = (
        ExpiryObservationRecord(
            observation_id="EOBS-BX-1",
            facility_id="FAC-B",
            medicine_id="MED-X",
            batch_id="B-BX-EXP",
            observation_date=as_of - datetime.timedelta(days=3),
            observed_wastage_units=8.0,
            source_record_id="EXP-LOG-01",
        ),
        ExpiryObservationRecord(
            observation_id="EOBS-BX-2",
            facility_id="FAC-B",
            medicine_id="MED-X",
            batch_id="B-BX-OLD",
            observation_date=as_of - datetime.timedelta(days=24),
            observed_wastage_units=11.0,
            source_record_id="EXP-LOG-00",
        ),
    )

    return RegionalWorldData(
        seed=seed,
        as_of_date=as_of,
        facilities=facilities,
        medicines=medicines,
        batches=batches,
        consumption_histories=histories,
        transit_links=transit_links,
        suppliers=suppliers,
        inbound_shipments=inbound_shipments,
        safety_stock_overrides=(),
        historical_inventory_observations=hist_inventory_obs,
        supplier_deliveries=supplier_deliveries,
        supplier_shares=supplier_shares,
        route_disruption_observations=route_disruptions,
        expiry_observations=expiry_observations,
    )


def ensure_regional_state_seeded(session: Session) -> RegionalStateRecord:
    """Return existing persisted RegionalStateRecord or initialize deterministic baseline."""
    existing = session.get(RegionalStateRecord, REGIONAL_STATE_KEY)
    if existing is not None:
        return existing

    world = build_seeded_regional_world(seed=DEMO_SEED)
    settings = PlatformSettingsConfig()
    record = RegionalStateRecord(
        state_key=REGIONAL_STATE_KEY,
        seed=world.seed,
        as_of_date=world.as_of_date,
        snapshot_json=world.model_dump_json(),
        settings_json=settings.model_dump_json(),
        version=1,
    )
    session.add(record)
    session.flush()
    sync_operational_state_and_seed_workflows(
        session, world=world, settings=settings, seed_workflows=True
    )
    session.commit()
    return record


def sync_operational_state_and_seed_workflows(
    session: Session,
    *,
    world: RegionalWorldData,
    settings: PlatformSettingsConfig,
    seed_workflows: bool = False,
) -> int:
    """Sync Module 06 approval-revalidation table and optionally seed M03/M04 workflows."""
    as_of = world.as_of_date
    batches_by_pair: dict[tuple[str, str], list[ExpiryBatch]] = {}
    for b in world.batches:
        batches_by_pair.setdefault((b.facility_id, b.medicine_id), []).append(b)
    hist_by_pair = {(h.facility_id, h.medicine_id): h.records for h in world.consumption_histories}
    fac_map = {f.facility_id: f for f in world.facilities}
    med_map = {m.medicine_id: m for m in world.medicines}

    forecasts: list[ForecastResponse] = []
    fc_by_pair: dict[tuple[str, str], ForecastResponse] = {}
    horizon_days = max(settings.forecast_horizon_days, settings.expiry_window_days + 1)
    for fid, fac in sorted(fac_map.items()):
        for mid, med in sorted(med_map.items()):
            pair_batches = tuple(batches_by_pair.get((fid, mid), ()))
            inv_batches = tuple(
                InventoryBatch(
                    batch_id=b.batch_id,
                    quantity=b.quantity,
                    expiry_date=b.expiry_date,
                )
                for b in pair_batches
            )
            fc = forecast_facility_medicine(
                ForecastInput(
                    facility=fac,
                    medicine=med,
                    as_of_date=as_of,
                    inventory_batches=inv_batches,
                    consumption_history=hist_by_pair.get((fid, mid), ()),
                    forecast_horizon_days=horizon_days,
                    alpha=settings.smoothing_alpha,
                )
            )
            forecasts.append(fc)
            fc_by_pair[(fid, mid)] = fc

    # Run real Module 02 & Module 03 to derive authoritative empirical safety stock
    expiry_cfg = ExpiryConfig(expiry_window_days=settings.expiry_window_days)
    expiry_requests = tuple(
        ExpiryInput(
            facility=fac_map[fc.facility_id],
            medicine=med_map[fc.medicine_id],
            batches=tuple(batches_by_pair.get((fc.facility_id, fc.medicine_id), ())),
            forecast=fc,
            config=expiry_cfg,
        )
        for fc in forecasts
    )
    expiry_summaries = analyze_expiry_batch(expiry_requests)
    redist_cfg = RedistributionConfig(
        target_cover_days=settings.target_cover_days,
        donor_protection_horizon_days=settings.donor_protection_horizon_days,
        safety_stock_z_score=settings.safety_stock_z_score,
    )
    redist_summary = plan_redistribution(
        RedistributionInput(
            as_of_date=as_of,
            facilities=world.facilities,
            medicines=world.medicines,
            batches=world.batches,
            forecasts=tuple(forecasts),
            expiry_summaries=expiry_summaries,
            consumption_histories=world.consumption_histories,
            transit_links=world.transit_links,
            safety_stock_overrides=world.safety_stock_overrides,
            config=redist_cfg,
        )
    )
    safety_by_pair: dict[tuple[str, str], int] = {
        (d.facility_id, d.medicine_id): (
            d.safety_stock_units if d.safety_stock_units is not None else 0
        )
        for d in redist_summary.donor_assessments
    }

    sup_lists: dict[str, list[SupplierOption]] = {}
    for s in world.suppliers:
        sup_lists.setdefault(s.medicine_id, []).append(s)
    sup_by_med: dict[str, tuple[SupplierOption, ...]] = {k: tuple(v) for k, v in sup_lists.items()}
    inb_by_pair: dict[tuple[str, str], list[InboundShipment]] = {}
    for inb in world.inbound_shipments:
        inb_by_pair.setdefault((inb.facility_id, inb.medicine_id), []).append(inb)

    proc_cfg = ProcurementConfig(
        target_cover_days=settings.procurement_target_cover_days,
        default_z_score=settings.safety_stock_z_score,
    )
    proc_items: list[ProcurementFacilityMedicineInput] = []
    for fc in forecasts:
        med_sups = sup_by_med.get(fc.medicine_id, ())
        if not med_sups:
            continue
        trf_props = extract_proposals_for_facility_medicine(
            redistribution_summary=redist_summary,
            facility_id=fc.facility_id,
            medicine_id=fc.medicine_id,
        )
        proc_items.append(
            ProcurementFacilityMedicineInput(
                facility=fac_map[fc.facility_id],
                medicine=med_map[fc.medicine_id],
                forecast=fc,
                batches=tuple(batches_by_pair.get((fc.facility_id, fc.medicine_id), ())),
                historical_records=hist_by_pair.get((fc.facility_id, fc.medicine_id), ()),
                suppliers=med_sups,
                inbound_shipments=tuple(inb_by_pair.get((fc.facility_id, fc.medicine_id), ())),
                transfer_proposals=trf_props,
                config=proc_cfg,
            )
        )
    proc_summary = plan_network_procurement(
        ProcurementNetworkInput(as_of_date=as_of, items=tuple(proc_items))
    )
    for sug in proc_summary.suggestions:
        if (
            sug.safety_stock is not None
            and (sug.facility_id, sug.medicine_id) not in safety_by_pair
        ):
            safety_by_pair[(sug.facility_id, sug.medicine_id)] = sug.safety_stock

    # Sync Module 06 SimulatedOperationalState rows for approval revalidation
    for (fid, mid), fc in sorted(fc_by_pair.items()):
        med = med_map[mid]
        pair_batches = tuple(batches_by_pair.get((fid, mid), ()))
        daily_d = fc.forecast_daily_demand if fc.forecast_daily_demand is not None else 5.0
        safety_u = safety_by_pair.get((fid, mid), max(5, round(daily_d * 2)))
        for b in pair_batches:
            sid = f"SIM-{fid}-{mid}-{b.batch_id}"
            existing_state = session.get(SimulatedOperationalState, sid)
            if existing_state is None:
                session.add(
                    SimulatedOperationalState(
                        state_id=sid,
                        facility_id=fid,
                        medicine_id=mid,
                        batch_id=b.batch_id,
                        quantity=b.quantity,
                        expiry_date=b.expiry_date,
                        as_of_date=as_of,
                        daily_demand=float(daily_d),
                        safety_stock_units=safety_u,
                        protection_horizon_days=settings.donor_protection_horizon_days,
                        target_cover_days=settings.target_cover_days,
                        min_shelf_life_days=med.minimum_remaining_shelf_life_for_transfer,
                    )
                )
            else:
                existing_state.quantity = b.quantity
                existing_state.expiry_date = b.expiry_date
                existing_state.as_of_date = as_of
                existing_state.daily_demand = float(daily_d)
                existing_state.safety_stock_units = safety_u
                existing_state.protection_horizon_days = settings.donor_protection_horizon_days
                existing_state.target_cover_days = settings.target_cover_days
                existing_state.min_shelf_life_days = med.minimum_remaining_shelf_life_for_transfer

    if not seed_workflows:
        session.flush()
        return 0

    existing_wf_count = len(session.scalars(select(WorkflowRecord.workflow_id)).all())
    if existing_wf_count > 0:
        session.flush()
        return 0

    link_cap = {
        (lnk.from_facility_id, lnk.to_facility_id): lnk.max_units for lnk in world.transit_links
    }
    seeded_count = 0
    snapshot_fp = _compute_snapshot_hash(world.model_dump_json())

    for prop in redist_summary.proposals[:6]:
        med_obj = med_map[prop.medicine_id]
        register_transfer_proposal_workflow(
            session,
            proposal=prop,
            link_max_units=link_cap.get((prop.from_facility_id, prop.to_facility_id), 1000),
            min_shelf_life_days=med_obj.minimum_remaining_shelf_life_for_transfer,
            snapshot_fingerprint=snapshot_fp,
        )
        seeded_count += 1
    for sug in proc_summary.suggestions:
        committed = sug.scenarios.committed_order_quantity
        if sug.final_order_quantity is None or sug.final_order_quantity <= 0:
            continue
        if committed is None or committed != sug.final_order_quantity:
            continue
        med_sups = sup_by_med.get(sug.medicine_id, ())
        if not med_sups:
            continue
        register_procurement_suggestion_workflow(
            session,
            suggestion=sug,
            supplier=med_sups[0],
            snapshot_fingerprint=snapshot_fp,
        )
        seeded_count += 1

    session.flush()
    return seeded_count
