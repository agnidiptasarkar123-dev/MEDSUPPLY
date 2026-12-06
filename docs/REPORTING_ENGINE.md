# MedSupply Module 09 — Reports, Analytics & Regional Operational Intelligence

> **Synthetic Data & Read-Only Reporting Disclaimer:** Module 09 (`app.engine.reporting`) is a deterministic, read-only reporting layer operating exclusively on simulated/synthetic outputs from Modules 01–08. No real patient information, live stock transfers, supplier orders, or financial transactions are represented, and executing reports performs zero operational, workflow, or audit state mutations.

---

## 1. Module Purpose
Module 09 transforms structured analytical outputs from Modules 01–08 into reconciled, unit-safe, filterable, paginated, provenance-backed, and safely exportable operational reports for the Regional Healthcare Supply Coordinator.

## 2. Package Architecture (`backend/app/engine/reporting/`)
```text
Modules 01–08 Authoritative Contracts + Sanitised M06 Read-Only DB Adapter
        │
        ▼
[ validation.py + constants.py + domain.py + snapshot.py ]
        │  RBAC scope (AuthorisedReportScope) + filter guard + SHA-256 fingerprint
        ▼
[ aggregation.py + filters.py ]  ── O(N) sorted read-only index + zero-duplication paging
        │
        ├──► [ facility_reports.py / medicine_reports.py ]
        ├──► [ stockout_reports.py / expiry_reports.py ]
        ├──► [ redistribution_reports.py / procurement_reports.py / supplier_reports.py ]
        ├──► [ scenario_reports.py / network_reports.py / governance_reports.py / data_quality.py ]
        │
        ▼
[ executive.py + provenance.py + comparisons.py ]
        │  Sections A–H KPIs, 9-question grounded narrative, historical deltas
        ▼
[ service.py + export/{json_export.py, csv_export.py, pdf_export.py} ]
```

## 3. Authoritative Upstream Sources
Module 09 consumes existing domain contracts directly without recalculating upstream models:
- **Module 01:** `FacilityInfo`, `MedicineInfo`, `ForecastResponse`, `RiskTier`, `ConfidenceStatus`.
- **Module 02:** `ExpiryBatch`, `ExpiryMedicineInfo`, `FacilityMedicineExpirySummary`, `BatchExpiryResult`, `ExpiryRiskTier`, `RecommendationType`.
- **Module 03:** `RedistributionFacility`, `TransitLink`, `TransferProposal`, `RejectedCandidate`, `RedistributionSummary`, `RejectionReason`.
- **Module 04:** `SupplierOption`, `InboundShipment`, `ProcurementSuggestion`, `ProcurementNetworkSummary`, `ProcurementAction`, `PostArrivalExpiryRisk`.
- **Module 05:** `DecisionExplanation`, `ExplanationStatus`.
- **Module 06:** Read-only sanitised DTOs (`SanitisedWorkflowSummaryRecord`, `SanitisedDecisionSummaryRecord`, `SanitisedAuditSummaryRecord`, `AuditVerificationSnapshot`) via `read_sanitised_governance_from_db(...)` preserving `enforce_facility_access`.
- **Module 07:** `DigitalTwinSimulationResult`, `MultiScenarioComparisonResult`.
- **Module 08:** `NetworkIntelligenceReport`, `BottleneckFinding`, `HistoricalInventoryObservation`, `SupplierDeliveryObservation`, `SupplierSupplyShareRecord`, `ExpiryObservationRecord`, `RouteDisruptionObservation`.

## 4. `ReportSnapshot` Contract
`ReportSnapshot` binds immutable `ReportSnapshotMetadata` (`report_snapshot_id`, `as_of_date`, `reporting_period_start`, `reporting_period_end`, `source_fingerprints`, `source_contract_versions`, `generated_from_module_versions`, `report_configuration_fingerprint`, SHA-256 `RSNAP-...` `snapshot_fingerprint`, `data_quality_summary`) with cross-validated Modules 01–08 snapshots, rejecting conflicting `as_of_date`s, future observation dates, unknown entities, duplicate IDs, and incompatible Digital Twin fingerprints.

## 5. Epistemic Classifications
Every KPI and detail row retains its classification from `EpistemicClassification`:
`OBSERVED` | `CALCULATED` | `PROJECTED` | `PROPOSED` | `CONFIRMED` | `HYPOTHETICAL` | `UNKNOWN`.

## 6–16. Implemented Report Categories
- **Category 01 (`ExecutiveOverviewReport` & `ExecutiveNarrative`):** Reconciles Sections A–H (`usable_stock_by_unit`, `expired_stock_by_unit`, stockout counts, expiry projections vs observed wastage, redistribution funnel, procurement scenarios, Module 08 bottlenecks, Module 06 governance) plus 9 evidence-grounded coordinator Q&A sections.
- **Category 02 (`FacilityPerformanceReport`):** Facility profiles, risk distributions, unit-consistent `average_days_of_cover_same_unit` (omitted across mixed units), transfers, procurement, warnings, and optional normalised `FacilityComparisonIndex`.
- **Category 03 (`MedicinePerformanceReport`):** Unit-preserving supply, consumption (`OBSERVED` vs `UNKNOWN`), risk distribution (never risk averaging), batches, redistribution, procurement, supplier lead times, HHI.
- **Category 04 (`StockoutExpiryReport`):** Forecast rows + batch-level expiry rows strictly separating `already_expired_stock_by_unit`, `approaching_expiry_stock_by_unit`, `projected_wastage_by_unit`, and `observed_wastage_by_unit`.
- **Category 05 (`RedistributionPerformanceReport`):** Deduplicated proposals separated across pending/proposed, approved, in-transit, completed simulated, and rejected states, keeping `hypothetical_wastage_avoided_by_unit` distinct from realised transfers.
- **Category 06 (`ProcurementPerformanceReport`):** Scenario A (Baseline), Scenario B (Committed), Scenario C (Conditional) separated cleanly; financial spend/savings/ROI explicitly marked `UNAVAILABLE_NO_COST_DATA`.
- **Category 07 (`SupplierPerformanceReport`):** Separates contractual lead time, recorded deliveries/delays, projected lead time, and Digital Twin hypothetical delays. Single delayed delivery is labelled `SINGLE_DELAY_OBSERVED_NOT_UNRELIABLE`.
- **Category 08 (`ScenarioOperationalReport`):** Strictly marked `HYPOTHETICAL SIMULATION`; enforces compatible baseline `snapshot_fingerprint` and horizons.
- **Category 09 (`NetworkVulnerabilityReport`):** Directly surfaces Module 08 findings, severity/type counts, and `ScoreDimensions` without inventing alternative bottleneck scores.
- **Category 10 (`GovernanceAuditReport`):** Sanitised workflow/decision/audit counts; strips all secret/credential/user ID fields; reports `NOT_VERIFIED` unless cryptographic audit chain verification explicitly ran.
- **Category 11 (`DataQualityReport`):** Surfaces every confidence gap, missing record, unknown lead time, expiry unknown, and unverified audit state across Modules 01–08.

## 17. Filtering & Pagination
`ReportFilter` supports date bounds, `facility_ids`, `medicine_ids`, `supplier_ids`, `risk_tiers`, `workflow_statuses`, `recommendation_types`, `evidence_classifications`, `severities`, `source_modules`, and `confidence_statuses`. `AuthorisedReportScope` enforces facility restrictions before filtering (`validate_filter_against_scope` + `scope_report_snapshot`). `PaginationSpec` (`default_page_size=25`, `max_page_size=100`) guarantees non-overlapping, deterministically sorted pages.

## 18. Historical Comparison (`comparisons.py`)
`compare_historical_snapshots` and `compare_reports` validate matching contract versions, configurations, period durations, and compatible medicine units before computing `ABSOLUTE_DELTA`, zero-denominator-safe `PERCENTAGE_DELTA`, and polarity-aware `DeltaAssessment` (`LOWER_IS_BETTER`, `HIGHER_IS_BETTER`, `CONTEXTUAL`).

## 19. Metric Provenance (`provenance.py`)
Every `ReportMetric` carries deterministic `MET-<16 hex>` ID, value, unit, `EpistemicClassification`, `ReportSourceModule`, `source_record_references`, `source_fingerprint`, `as_of_date`, `observation_period`, warnings, and `formula_or_aggregation_rule`.

## 20–22. Exports (`export/`)
- **JSON (`json_export.py`):** Deterministic `sort_keys=True`, ISO-8601 dates, `schema_version="1.0.0"`, recursive secret-key check; `validate_and_import_report_json` strictly rejects missing/unsupported versions or forbidden secrets.
- **CSV (`csv_export.py`):** Supports all 10 tables (`CsvTableType`), UTF-8 output, formula-injection escaping (`'` prefix on text starting with `=`, `+`, `-`, `@`, `\t`, `\r` including leading spaces) while preserving numeric negative values (`-42`, `-3.14`).
- **PDF (`pdf_export.py`):** Isolated `PdfRendererProtocol` + structured `PrintReadyReportDocument`. No heavy PDF package is installed in `.venv` (`PdfCapabilityStatus.UNAVAILABLE_NO_DEPENDENCY`), so `export_report_pdf` degrades cleanly without blocking JSON/CSV exports.

## 23. Representative Synthetic Report Example
On a two-facility synthetic network (`FAC-DONOR` holding `600` tablets `MED-1` and `50` vials `MED-2`, `FAC-RECV` holding `80` tablets `MED-1` and `5` vials `MED-2`), `ExecutiveOverviewReport.usable_stock_by_unit` reports `{"tablets": 680, "vials": 55}`, keeps `FacilityPerformanceRow.average_days_of_cover_same_unit = None` across mixed units, isolates Digital Twin disruptions inside `ScenarioOperationalReport` under `HYPOTHETICAL SIMULATION`, marks procurement financial cost `UNAVAILABLE_NO_COST_DATA`, and retains explicit `NOT_VERIFIED` audit status unless verification ran.

## 24–27. Performance, Security, Limitations, & API Integration Contract
- **Benchmark (`6 facilities x 24 medicines x 90 days`):** Complete cold regional report runs in `7.37 ms`; warm median `5.23 ms` (`min=5.13 ms`, `max=5.37 ms`), well within the `< 500 ms` target.
- **Known Limitations:** Upstream snapshots contain no unit pricing data (monetary spend/ROI marked unavailable); optional PDF binary rendering requires plugging a lightweight backend into `PdfRendererProtocol`.
- **API / Frontend Integration:** FastAPI routes must call `resolve_authorised_scope(...)` and `read_sanitised_governance_from_db(db, actor=...)` prior to invoking `generate_operational_report(...)`; frontend visualizations must display textual `evidence_classification` labels and units directly from `ReportMetric` / tabular rows to satisfy WCAG 2.2 AA without relying on color alone.
