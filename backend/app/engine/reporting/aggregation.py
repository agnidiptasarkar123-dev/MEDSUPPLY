from collections import defaultdict
from dataclasses import dataclass

from app.engine.decision_intelligence.domain import DecisionExplanation
from app.engine.expiry.domain import (
    ExpiryBatch,
    ExpiryMedicineInfo,
    FacilityMedicineExpirySummary,
)
from app.engine.forecasting.domain import FacilityInfo, ForecastResponse, MedicineInfo
from app.engine.network_intelligence.domain import (
    ExpiryObservationRecord,
    HistoricalInventoryObservation,
    SupplierDeliveryObservation,
    SupplierSupplyShareRecord,
)
from app.engine.procurement.domain import (
    InboundShipment,
    ProcurementSuggestion,
    SupplierOption,
)
from app.engine.redistribution.domain import (
    HistoricalConsumptionSeries,
    RedistributionFacility,
    RejectedCandidate,
    TransferProposal,
    TransitLink,
)
from app.engine.reporting.domain import (
    ReportSnapshot,
    SanitisedDecisionSummaryRecord,
    SanitisedWorkflowSummaryRecord,
)


@dataclass(frozen=True, slots=True)
class ReportAggregationIndex:
    """Read-only O(N) sorted lookup index built once per ReportSnapshot."""

    facility_by_id: dict[str, RedistributionFacility | FacilityInfo]
    medicine_by_id: dict[str, ExpiryMedicineInfo | MedicineInfo]
    unit_by_medicine: dict[str, str]
    forecasts_by_pair: dict[tuple[str, str], ForecastResponse]
    forecasts_by_facility: dict[str, tuple[ForecastResponse, ...]]
    forecasts_by_medicine: dict[str, tuple[ForecastResponse, ...]]
    batches_by_facility: dict[str, tuple[ExpiryBatch, ...]]
    batches_by_medicine: dict[str, tuple[ExpiryBatch, ...]]
    expiry_summaries_by_pair: dict[tuple[str, str], FacilityMedicineExpirySummary]
    expiry_obs_by_facility: dict[str, tuple[ExpiryObservationRecord, ...]]
    expiry_obs_by_medicine: dict[str, tuple[ExpiryObservationRecord, ...]]
    inventory_obs_by_pair: dict[tuple[str, str], tuple[HistoricalInventoryObservation, ...]]
    consumption_by_pair: dict[tuple[str, str], HistoricalConsumptionSeries]
    dedup_proposals: tuple[TransferProposal, ...]
    dedup_rejected_candidates: tuple[RejectedCandidate, ...]
    proposals_by_from_facility: dict[str, tuple[TransferProposal, ...]]
    proposals_by_to_facility: dict[str, tuple[TransferProposal, ...]]
    proposals_by_medicine: dict[str, tuple[TransferProposal, ...]]
    procurement_suggestions: tuple[ProcurementSuggestion, ...]
    suggestions_by_facility: dict[str, tuple[ProcurementSuggestion, ...]]
    suggestions_by_medicine: dict[str, tuple[ProcurementSuggestion, ...]]
    suppliers_by_id: dict[str, tuple[SupplierOption, ...]]
    suppliers_by_medicine: dict[str, tuple[SupplierOption, ...]]
    deliveries_by_supplier: dict[str, tuple[SupplierDeliveryObservation, ...]]
    shares_by_medicine: dict[str, tuple[SupplierSupplyShareRecord, ...]]
    inbound_by_facility: dict[str, tuple[InboundShipment, ...]]
    inbound_by_medicine: dict[str, tuple[InboundShipment, ...]]
    links_by_id: dict[str, TransitLink]
    workflows_by_id: dict[str, SanitisedWorkflowSummaryRecord]
    workflows_by_source_rec: dict[str, SanitisedWorkflowSummaryRecord]
    workflows_by_facility: dict[str, tuple[SanitisedWorkflowSummaryRecord, ...]]
    decisions_by_workflow: dict[str, tuple[SanitisedDecisionSummaryRecord, ...]]
    explanations_by_rec_id: dict[str, DecisionExplanation]


def build_report_aggregation_index(snapshot: ReportSnapshot) -> ReportAggregationIndex:
    """Build deterministic read-only indexes over upstream Modules 01-08 collections."""
    fac_map = {f.facility_id: f for f in sorted(snapshot.facilities, key=lambda x: x.facility_id)}
    med_map = {m.medicine_id: m for m in sorted(snapshot.medicines, key=lambda x: x.medicine_id)}
    unit_map = {m_id: m.unit for m_id, m in med_map.items()}

    fc_pair: dict[tuple[str, str], ForecastResponse] = {}
    fc_fac: dict[str, list[ForecastResponse]] = defaultdict(list)
    fc_med: dict[str, list[ForecastResponse]] = defaultdict(list)
    for fc in sorted(snapshot.forecasts, key=lambda x: (x.facility_id, x.medicine_id)):
        fc_pair[(fc.facility_id, fc.medicine_id)] = fc
        fc_fac[fc.facility_id].append(fc)
        fc_med[fc.medicine_id].append(fc)

    b_fac: dict[str, list[ExpiryBatch]] = defaultdict(list)
    b_med: dict[str, list[ExpiryBatch]] = defaultdict(list)
    for b in sorted(snapshot.batches, key=lambda x: (x.facility_id, x.medicine_id, x.batch_id)):
        b_fac[b.facility_id].append(b)
        b_med[b.medicine_id].append(b)

    exp_pair = {
        (e.facility_id, e.medicine_id): e
        for e in sorted(snapshot.expiry_summaries, key=lambda x: (x.facility_id, x.medicine_id))
    }

    exp_obs_fac: dict[str, list[ExpiryObservationRecord]] = defaultdict(list)
    exp_obs_med: dict[str, list[ExpiryObservationRecord]] = defaultdict(list)
    for eo in sorted(
        snapshot.expiry_observations,
        key=lambda x: (x.observation_date, x.facility_id, x.medicine_id, x.observation_id),
    ):
        exp_obs_fac[eo.facility_id].append(eo)
        exp_obs_med[eo.medicine_id].append(eo)

    inv_obs_pair: dict[tuple[str, str], list[HistoricalInventoryObservation]] = defaultdict(list)
    for io in sorted(
        snapshot.inventory_observations,
        key=lambda x: (x.observation_date, x.facility_id, x.medicine_id, x.observation_id),
    ):
        inv_obs_pair[(io.facility_id, io.medicine_id)].append(io)

    cons_pair = {
        (c.facility_id, c.medicine_id): c
        for c in sorted(
            snapshot.consumption_histories, key=lambda x: (x.facility_id, x.medicine_id)
        )
    }

    prop_by_id: dict[str, TransferProposal] = {}
    rej_map: dict[
        tuple[str | None, str | None, str, str | None, str | None, str], RejectedCandidate
    ] = {}
    for rs in snapshot.redistribution_summaries:
        for prop in rs.proposals:
            prop_by_id.setdefault(prop.proposal_id, prop)
        for rc in rs.rejected_candidates:
            rkey = (
                rc.from_facility_id,
                rc.to_facility_id,
                rc.medicine_id,
                rc.batch_id,
                rc.link_id,
                rc.rejection_reason.value,
            )
            rej_map.setdefault(rkey, rc)

    dedup_props = tuple(prop_by_id[k] for k in sorted(prop_by_id))
    dedup_rejs = tuple(rej_map[k] for k in sorted(rej_map, key=lambda x: tuple(s or "" for s in x)))

    p_from: dict[str, list[TransferProposal]] = defaultdict(list)
    p_to: dict[str, list[TransferProposal]] = defaultdict(list)
    p_med: dict[str, list[TransferProposal]] = defaultdict(list)
    for prop in dedup_props:
        p_from[prop.from_facility_id].append(prop)
        p_to[prop.to_facility_id].append(prop)
        p_med[prop.medicine_id].append(prop)

    sugg_by_id: dict[str, ProcurementSuggestion] = {}
    for ps in snapshot.procurement_summaries:
        for sugg in ps.suggestions:
            sugg_by_id.setdefault(sugg.suggestion_id, sugg)
    dedup_suggs = tuple(sugg_by_id[k] for k in sorted(sugg_by_id))

    s_fac: dict[str, list[ProcurementSuggestion]] = defaultdict(list)
    s_med: dict[str, list[ProcurementSuggestion]] = defaultdict(list)
    for sugg in dedup_suggs:
        s_fac[sugg.facility_id].append(sugg)
        s_med[sugg.medicine_id].append(sugg)

    sup_id_map: dict[str, list[SupplierOption]] = defaultdict(list)
    sup_med_map: dict[str, list[SupplierOption]] = defaultdict(list)
    for sup in sorted(snapshot.suppliers, key=lambda x: (x.supplier_id, x.medicine_id)):
        sup_id_map[sup.supplier_id].append(sup)
        sup_med_map[sup.medicine_id].append(sup)

    deliv_sup: dict[str, list[SupplierDeliveryObservation]] = defaultdict(list)
    for d in sorted(snapshot.supplier_deliveries, key=lambda x: (x.actual_date, x.observation_id)):
        deliv_sup[d.supplier_id].append(d)

    shares_med: dict[str, list[SupplierSupplyShareRecord]] = defaultdict(list)
    for sh in sorted(
        snapshot.supplier_shares, key=lambda x: (x.medicine_id, x.supplier_id, x.share_id)
    ):
        shares_med[sh.medicine_id].append(sh)

    inb_fac: dict[str, list[InboundShipment]] = defaultdict(list)
    inb_med: dict[str, list[InboundShipment]] = defaultdict(list)
    for ship in sorted(snapshot.inbound_shipments, key=lambda x: x.inbound_id):
        inb_fac[ship.facility_id].append(ship)
        inb_med[ship.medicine_id].append(ship)

    wf_by_id: dict[str, SanitisedWorkflowSummaryRecord] = {}
    wf_by_rec: dict[str, SanitisedWorkflowSummaryRecord] = {}
    wf_by_fac: dict[str, list[SanitisedWorkflowSummaryRecord]] = defaultdict(list)
    for wf in sorted(snapshot.workflows, key=lambda x: x.workflow_id):
        wf_by_id[wf.workflow_id] = wf
        wf_by_rec[wf.source_recommendation_id] = wf
        wf_by_fac[wf.facility_id].append(wf)
        if wf.to_facility_id is not None and wf.to_facility_id != wf.facility_id:
            wf_by_fac[wf.to_facility_id].append(wf)

    dec_by_wf: dict[str, list[SanitisedDecisionSummaryRecord]] = defaultdict(list)
    for dec in sorted(snapshot.decisions, key=lambda x: (x.decided_date, x.decision_id)):
        dec_by_wf[dec.workflow_id].append(dec)

    expl_by_rec = {
        e.recommendation_id: e
        for e in sorted(snapshot.explanations, key=lambda x: x.explanation_id)
    }

    return ReportAggregationIndex(
        facility_by_id=fac_map,
        medicine_by_id=med_map,
        unit_by_medicine=unit_map,
        forecasts_by_pair=fc_pair,
        forecasts_by_facility={k: tuple(v) for k, v in fc_fac.items()},
        forecasts_by_medicine={k: tuple(v) for k, v in fc_med.items()},
        batches_by_facility={k: tuple(v) for k, v in b_fac.items()},
        batches_by_medicine={k: tuple(v) for k, v in b_med.items()},
        expiry_summaries_by_pair=exp_pair,
        expiry_obs_by_facility={k: tuple(v) for k, v in exp_obs_fac.items()},
        expiry_obs_by_medicine={k: tuple(v) for k, v in exp_obs_med.items()},
        inventory_obs_by_pair={k: tuple(v) for k, v in inv_obs_pair.items()},
        consumption_by_pair=cons_pair,
        dedup_proposals=dedup_props,
        dedup_rejected_candidates=dedup_rejs,
        proposals_by_from_facility={k: tuple(v) for k, v in p_from.items()},
        proposals_by_to_facility={k: tuple(v) for k, v in p_to.items()},
        proposals_by_medicine={k: tuple(v) for k, v in p_med.items()},
        procurement_suggestions=dedup_suggs,
        suggestions_by_facility={k: tuple(v) for k, v in s_fac.items()},
        suggestions_by_medicine={k: tuple(v) for k, v in s_med.items()},
        suppliers_by_id={k: tuple(v) for k, v in sup_id_map.items()},
        suppliers_by_medicine={k: tuple(v) for k, v in sup_med_map.items()},
        deliveries_by_supplier={k: tuple(v) for k, v in deliv_sup.items()},
        shares_by_medicine={k: tuple(v) for k, v in shares_med.items()},
        inbound_by_facility={k: tuple(v) for k, v in inb_fac.items()},
        inbound_by_medicine={k: tuple(v) for k, v in inb_med.items()},
        links_by_id={t.link_id: t for t in sorted(snapshot.transit_links, key=lambda x: x.link_id)},
        workflows_by_id=wf_by_id,
        workflows_by_source_rec=wf_by_rec,
        workflows_by_facility={k: tuple(v) for k, v in wf_by_fac.items()},
        decisions_by_workflow={k: tuple(v) for k, v in dec_by_wf.items()},
        explanations_by_rec_id=expl_by_rec,
    )
