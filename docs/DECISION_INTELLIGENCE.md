# MedSupply Module 05 — Explainable AI Decision Intelligence & Evidence Engine

> **Advisory & Scope Disclaimer:** Module 05 (`app.engine.decision_intelligence`) converts the structured outputs of Modules 01–04 into provenance-backed, deterministic explanations using simulated operational healthcare inventory data only. It does **not** make patient clinical recommendations, execute purchase orders or transfers, override upstream calculations, or enforce user authentication/permissions (reserved for Module 06).

---

## 1. Module Purpose

MedSupply coordinators and technical reviewers must understand *what* recommendation was produced, *why* the intelligence engines flagged it, *which* inputs/thresholds were applied, *what* alternatives were rejected, and *what* uncertainties remain. Module 05 delivers a deterministic, evidence-grounded explanation engine with an optional, strictly constrained LLM rephrasing boundary.

## 2. Architecture

```text
Modules 01–04 Structured Outputs
        │
        ▼
[ evidence.py + normalisation.py + provenance.py ]
        │  extracts canonical EvidenceFacts, checks conflicts & missing data
        ▼
[ fact_registry.py ]  ── deterministic SHA-256 FACT-... IDs, zero duplicates
        │
        ├──► [ uncertainty.py ]        (8 distinct UncertaintyKinds, no blended score)
        ├──► [ templates.py ]          (Coordinator + Technical views)
        └──► [ contextualisation.py ]  (STANDARD / DETAILED / TECHNICAL depth)
        │
        ▼
[ explanation_builder.py ] ── DecisionExplanation (DETERMINISTIC)
        │
        ├── llm_enabled=False (default) ──► return deterministic explanation
        └── llm_enabled=True  ──► [ llm_rephrasing.py ] ──► [ llm_provider.py ]
                                         │
                                         ▼
                               [ claim_validation.py ]
                                 ├── Pass ──► LLM_REPHRASED (facts untouched)
                                 └── Fail/Error ──► DETERMINISTIC_FALLBACK
```

## 3. Integration Across Modules 01–04

Module 05 imports and inspects upstream domain contracts read-only without re-computing forecasts, FEFO curves, redistribution allocations, or order quantities:
- **Module 01:** `ForecastResponse`, `ReasoningTrace`, `ConfidenceStatus`, `RiskTier`.
- **Module 02:** `BatchExpiryResult`, `FacilityMedicineExpirySummary`, `RecommendationType`, `ExpiryRiskTier`.
- **Module 03:** `TransferProposal`, `RejectedCandidate`, `RedistributionSummary`, `ProposalStatus`.
- **Module 04:** `ProcurementSuggestion`, `ProcurementNetworkSummary`, `ProcurementAction`, `PostArrivalExpiryRisk`.

## 4. Canonical Evidence Model (`EvidenceFact` & `EvidenceBundle`)

Every numerical metric, classification, date, and recommendation is registered inside `EvidenceBundle` using frozen `EvidenceFact` records identified deterministically via SHA-256 (`FACT-<12 hex>`), never random UUIDs. Conflicting values for the same `(module, record_id, facility_id, medicine_id, batch_id, metric_name)` raise `ExplanationValidationError`.

## 5. Provenance & Epistemic Separation

`FactProvenance` records exact `source_module`, `source_entity_type`, `source_record_id`, `facility_id`, `medicine_id`, `batch_id`, `metric_name`, `source_path`, `formula_or_rule`, `as_of_date`, `source_version`, and original `confidence_status`. Every fact carries a strict `EpistemicCategory` that cannot be upgraded during normalisation:
- `OBSERVED`: Recorded stock or observation counts.
- `CALCULATED`: Deterministic formula outputs (`days_until_expiry`, `donor_protected_reserve`, `reorder_point`, `inventory_position`).
- `PROJECTED`: Future demand, coverage, FEFO depletion, or conditional order estimates.
- `PROPOSED`: Unapproved advisory actions (`TransferProposal`, `ProcurementSuggestion` quantities).
- `CONFIRMED`: Inbound supplies backed by `CONFIRMED` / `APPROVED` / `IN_TRANSIT` commitment status.

## 6. Consistency Validation (`DATA_CONFLICT` & `INSUFFICIENT_EVIDENCE`)

Before assembling prose, `evidence.py` cross-checks:
1. Snapshot `as_of_date` alignment across coupled Module 01–04 objects.
2. Consistent `facility_id`, `medicine_id`, and `batch_id`.
3. Cross-module stock parity (e.g., `ForecastResponse.usable_stock` vs `FacilityMedicineExpirySummary.opening_usable_inventory` and `ProcurementSuggestion.usable_stock`).
4. Completeness of required safety stock, supplier, or forecast horizon data.

Conflicts yield `ExplanationStatus.DATA_CONFLICT`; omitted inputs or `INSUFFICIENT_DATA` / `UNKNOWN` upstream outputs yield `ExplanationStatus.INSUFFICIENT_EVIDENCE` with `None` fields reported transparently rather than zero-filled.

## 7. Supported Explanation Types

1. **Type A — `STOCKOUT`:** Explains usable vs expired inventory, SES + weekday projected daily demand, days of cover, predicted stockout date, risk tier, and historical data completeness.
2. **Type B — `EXPIRY`:** Explains batch quantity, expiry date, remaining shelf life, FEFO consumption vs projected unused wastage, expiry risk tier, and transfer/usage recommendation.
3. **Type C — `REDISTRIBUTION`:** Explains receiver shortage, donor projected stock and protected safety stock, greedy allocation quantity (`PROPOSED`, not globally optimal), transit duration, remaining arrival shelf life, passed constraints, and actual rejected alternatives.
4. **Type D — `PROCUREMENT`:** Explains committed inventory position vs reorder point, lead-time demand, empirical ($\text{ddof}=1$) safety stock, supplier packaging constraints, and side-by-side Scenario A (Baseline), Scenario B (Committed), and Scenario C (Conditional) quantities.
5. **Type E — `NETWORK`:** Summarizes affected facilities, transfer proposals, unresolved shortages, committed vs conditional procurement, projected network wastage, and per-source uncertainties.

## 8. Coordinator & Technical Views + Depth Levels

- **Coordinator View (`plain_language_explanation`):** Clear, jargon-free English preserving uncertainty qualifiers (`estimated`, `projected`, `proposed`, `conditional`).
- **Technical View (`technical_explanation`):** Exact source paths, formulas, numerical inputs/outputs, algorithm notices, thresholds, and confidence statuses.
- **Contextual Depth (`ExplanationDepth`):** `STANDARD` omits intermediate formula lists; `DETAILED` and `TECHNICAL` expose structured `CalculationStep`s and `ConstraintEvaluation`s while maintaining identical authoritative facts, decisions, and quantities.

## 9. Uncertainty Separation (`uncertainty.py`)

Uncertainty is decomposed across 8 distinct `UncertaintyKind` values (`FORECAST_UNCERTAINTY`, `HISTORICAL_DATA_INSUFFICIENCY`, `MISSING_INVENTORY_RECORDS`, `MISSING_EXPIRY_INFORMATION`, `UNCONFIRMED_TRANSPORT_DATA`, `PENDING_TRANSFER_APPROVALS`, `SUPPLIER_DELIVERY_UNCERTAINTY`, `CONFLICTING_DATA_SNAPSHOTS`). Each upstream record keeps its own categorical `ConfidenceStatus`; top-level `confidence_status` uses the conservative minimum category without fabricating blended numeric probabilities.

## 10. Optional LLM Rephrasing, Prompt-Injection Defence & Claim Validation

- **Default Offline Operation:** `ExplanationContext.llm_enabled` defaults to `False`, calling zero network endpoints (`DisabledLLMProvider`).
- **Prompt Injection Defence (`llm_provider.py`):** Only sanitized, allowlisted `LLMSanitizedFact` items and canonical templates are serialized into `LLMSanitizedPayload`. Free-text entity fields have control characters stripped (`sanitize_untrusted_text`), and the adapter holds zero filesystem, DB, secret, or execution tools.
- **Strict Output Contract & Claim Validator (`claim_validation.py`):** Any JSON returned by an optional `LLMProviderProtocol` must parse as `LLMStructuredResponse` matching `explanation_id` and pass 15 validation gates: bounded lengths (`<= 12` segments, `<= 600` chars/segment, `<= 4000` chars total), HTML/script/prompt-injection rejection, forbidden certainty/clinical/execution phrase blocking, known entity & `fact_ref` existence checks, numeric+unit verification tied to cited `fact_refs`, cross-facility association validation, ISO date checks, action/risk preservation, proposed/conditional non-escalation rules, protected uncertainty qualifiers, and negation protection.
- **Deterministic Fallback (`llm_rephrasing.py`):** Any provider error, malformed JSON, schema failure, or claim violation cleanly discards the LLM output, sets `GenerationMethod.DETERMINISTIC_FALLBACK`, attaches a sanitized `LLMFailureRecord`, and returns the authoritative deterministic explanation verbatim.
- **Known Semantic Validation Limitation:** Rule-based validators cannot mathematically prove full semantic equivalence of arbitrary natural-language paraphrases; therefore `claim_validation.py` adopts a conservative fail-closed policy that preserves authoritative numeric facts, calculations, thresholds, and decisions untouched.

## 11. Synthetic Worked Examples (Deterministic Outputs)

- **Stockout:** Facility `FAC-1` with 30 tablets, 10.0 units/day projected demand $\rightarrow$ `days_of_cover = 3.0`, `CRITICAL` risk, `EXPLANATION_STATUS = COMPLETE`.
- **Expiry:** Batch `BATCH-1` (100 tablets, 10d remaining, 60.0 consumed under FEFO, 40.0 projected wastage) $\rightarrow$ `REVIEW_TRANSFER_OUT`, explicitly stating wastage is projected under FEFO rather than physically observed.
- **Redistribution:** Proposal `RED-1` (`40` units, `FAC-DONOR -> FAC-RECV`) protecting `100` units donor reserve (`status=PROPOSED`, explicitly documented as greedy feasible heuristic).
- **Procurement:** Facility `FAC-RECV` recommending `REVIEW_TRANSFERS_BEFORE_ORDER`, distinguishing Scenario B (Committed order) from Scenario C (Conditional order if pending `PROPOSED` transfer is approved).

## 12. Performance & Verification Strategy

Covered across unit, edge-case, adversarial security, Modules 01–05 integration, and 20 Hypothesis property suites (targeting 500 examples per property under `HYPOTHESIS_PROFILE=extended`), achieving 100% branch coverage on `app.engine.decision_intelligence` and sub-200ms deterministic network explanation generation on a 6-facility × 24-medicine network. See the completion summary for exact measured metrics from this environment.

## 13. Module 06 API Integration Contract

Future FastAPI services can call `generate_decision_explanation(request, llm_provider=...)`, index results with `index_explanations_by_recommendation_id`, and serve `get_explanation_for_recommendation(index, recommendation_id)` for `GET /api/v1/explanations/{recommendation_id}` across stockout alerts, expiry alerts, transfer proposals, procurement suggestions, and network summaries, applying authorization checks in Module 06 prior to context construction.
