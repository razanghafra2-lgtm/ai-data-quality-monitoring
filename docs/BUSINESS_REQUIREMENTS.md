# Business Requirements Document — DataPulse

| | |
|---|---|
| Version | 1.0 |
| Status | Implemented (see acceptance results in §9) |
| Reference date of sample data | 2026-12-01 |

## 1. Problem statement

Teams make decisions on CSV and Excel extracts from CRM, ERP, HR and inventory systems, and nobody checks those extracts in a systematic way. Duplicate customers inflate counts. Missing e-mails break campaigns. Orders that ship before they were placed, or prices that differ from the master list, reach reports unnoticed. The usual quality check is someone scrolling through a spreadsheet. It doesn't repeat the same way twice, nobody can audit it, and it never measures whether quality is getting better.

**Goal:** a self-service platform that measures data quality transparently and repeatably. It should explain each defect in business terms, suggest safe fixes, and track quality over time, so that both a data engineer and a business manager can trust the result.

## 2. Stakeholders and personas

| Persona | Needs | Primary pages |
|---|---|---|
| **Data steward / analyst** | Find and fix defects quickly; understand why a row was flagged | Issues & Insights, Cleaning Studio, Data Profile |
| **Data engineer** | Encode business rules once, rerun on every load, monitor drift | Rules & Scoring, History & Trends |
| **Business manager / data owner** | One number with a clear meaning; know whether the data is fit for use | Executive Dashboard, PDF report, AI Assistant |
| **Governance / compliance** | Auditability, privacy, evidence of improvement | Methodology, Excel report, history store |

## 3. Scope

**In scope:** tabular CSV/XLSX files, single-dataset assessment with optional reference datasets, the six DAMA dimensions, anomaly detection, drift between assessments, cleaning to a copy, reporting, an English/Arabic UI and an LLM assistant.

**Out of scope (v1):** direct database or warehouse connectors, scheduled or streaming runs, user accounts with SSO/RBAC, multi-table relationship discovery, write-back to source systems. §8 sets out the path to each.

## 4. Functional requirements

Priority: **M** = must, **S** = should, **C** = could.

| ID | Requirement | Pri | Implemented in |
|---|---|---|---|
| FR-1 | Upload CSV/XLSX; validate type, size and structure before parsing; reject unsafe files with a clear message | M | `security.py`, `ingestion.py` |
| FR-2 | Preview the data; detect encoding and delimiter; keep raw values so formatting defects stay visible | M | `ingestion.py`, Data Sources page |
| FR-3 | Profile every column: missing %, distinct, top values, numeric stats, inferred semantic type | M | `profiling.py`, Data Profile page |
| FR-4 | Completeness: nulls and placeholder tokens ("N/A", "-", "null") | M | `checks/completeness.py` |
| FR-5 | Validity: types, e-mail/phone formats, regex patterns, ranges, future dates, allowed values | M | `checks/validity.py` |
| FR-6 | Uniqueness: exact duplicate rows, duplicate keys (case/space-insensitive option) | M | `checks/uniqueness.py` |
| FR-7 | Consistency: category variants, suspected typos, mixed date formats, whitespace, cross-column row rules, referential integrity | M | `checks/consistency.py` |
| FR-8 | Accuracy against trusted reference data (with tolerance) — **only** when such data is provided | M | `checks/accuracy_timeliness.py` |
| FR-9 | Timeliness against a freshness SLA | M | same |
| FR-10 | Mark each finding as automatic, rule-based, reference-based or statistical/ML, and say whether it needs business confirmation | M | `Issue.detection`, `needs_business_context` |
| FR-11 | Configurable rules (YAML + editor); auto-suggested rules that user rules override | M | `rules.py`, Rules & Scoring page |
| FR-12 | Dimension scores, overall 0–100, configurable weights, bands, an explanation of the calculation | M | `scoring.py`, Methodology page |
| FR-13 | Severity (Critical/High/Medium/Low), priority order, why it matters, remediation | M | `recommendations.py` |
| FR-14 | Statistical and ML anomaly detection that does **not** lower the score on its own | S | `anomaly.py` |
| FR-15 | Assessment history, trend charts, drift detection | S | `storage/`, `monitoring.py`, History page |
| FR-16 | Cleaning plan, preview, apply to a copy, flags column, download cleaned data + log | M | `cleaning.py`, Cleaning Studio |
| FR-17 | Executive dashboard with KPIs and filters (dimension, severity, detection, confirmed only) | M | Executive Dashboard |
| FR-18 | PDF and Excel reports (summary, scores, issues, recommendations, cleaning, timestamp) | M | `reporting/` |
| FR-19 | AI assistant grounded on computed results; never invents statistics; works without an API key | M | `assistant.py` |
| FR-20 | English and Arabic UI | C | `ui/i18n.py` (UI + offline assistant intents) |

## 5. Non-functional requirements

| ID | Requirement | Target | Measured |
|---|---|---|---|
| NFR-1 | Performance | 1M rows × 13 columns assessed in < 2 min on a 4-vCPU machine | 44.6 s (`docs/results/benchmark.md`) |
| NFR-2 | Detection quality (configured) | precision ≥ 0.95 and recall ≥ 0.95 on injected defects | precision 0.996–1.000, recall 0.992–1.000 |
| NFR-3 | No false alarms without rules | auto-mode precision ≥ 0.95 | 1.000 on all four datasets |
| NFR-4 | Explainability | every score can be recomputed by hand from the displayed counts | yes; unit-tested (`test_scoring.py`) |
| NFR-5 | Security & privacy | see `SECURITY.md`; no raw PII in logs or LLM prompts | tested (`test_assistant.py`, `test_security_ingestion.py`) |
| NFR-6 | Reliability | one failing check never aborts the assessment; it is recorded in the notes | per-check-group `try/except` in `engine.py` |
| NFR-7 | Reproducibility | the same input + rules give the same result in any process | tested across hash seeds (`test_scoring.py`) |
| NFR-8 | Portability | SQLite by default, PostgreSQL by configuration | SQLAlchemy 2.0; DDL for both in `docs/sql/` |

## 6. Assumptions (documented decisions)

These are the decisions taken where the brief left room. Each one is visible and can be changed.

1. **Data is loaded as raw text.** Type coercion would hide defects (`"001"` → `1`, `" 3 "` → `3`, `"N/A"` → NaN). Types are inferred and checked; they are never imposed.
2. **Empty strings and placeholder tokens count as missing** (disguised missing). The token list is in `profiling.DISGUISED_MISSING`.
3. **Accuracy is only measured with reference data.** Without a trusted source, nobody can prove a value is wrong, so accuracy shows "Not assessed" rather than 100.
4. **Unmeasured dimensions are excluded from the overall score**, and the remaining weights are renormalised. They are not counted as perfect.
5. **Default weights** — completeness 0.25, validity 0.25, uniqueness 0.15, consistency 0.15, accuracy 0.10, timeliness 0.10. This is a judgement: incomplete or invalid data breaks the most downstream uses, while accuracy and timeliness often can't be assessed. The weights can be changed in the UI and are stored with every assessment.
6. **Bands are defect-rate tolerances**: Excellent ≥ 99, Good ≥ 95, Fair ≥ 90, Poor < 90. Pass-rate scores cluster near 100, so 90/75/60 bands would not tell datasets apart. See `SCORING_METHODOLOGY.md`.
7. **Critical-issue gate**: any confirmed Critical issue caps the band at Fair. The number itself is left unchanged.
8. **Anomalies and drift are not scored.** An extreme value can be genuine, so these findings are listed for review only.
9. **Cleaning never deletes silently.** Exact duplicates are removed. Invalid values are blanked and flagged in `_dq_flags`. Key de-duplication and typo merges are off by default because they need human judgement.
10. **Identifiers, e-mails, phones, names and dates are never imputed.** A made-up identity is worse than an honest blank.
11. **Reference date**: rules can pin `as_of` (the samples use 2026-12-01) so results are reproducible. Otherwise "today" is used.
12. **Workspaces instead of user accounts.** Each browser session gets a random private workspace. The "Demo" workspace holds the shared sample history. Authentication is out of scope for v1.
13. **Sample data is synthetic** and labelled with injected defects, which is the only way to measure precision and recall honestly.

## 7. Business rules shipped with the samples

| Dataset | Rule examples |
|---|---|
| Customers | ID pattern `CUST-######`; e-mail unique (case-insensitive); country must exist in the country reference; loyalty tier ∈ {Bronze, Silver, Gold, Platinum}; `last_updated ≥ signup_date`; customer at least 16 at sign-up; record updated within 730 days |
| Sales | `ship_date ≥ order_date`; `total = qty × price × (1 − discount)` ± 0.05; customer and product must exist in the masters; unit price matches the product master ± 0.01 |
| Employees | `termination_date ≥ hire_date`; terminated ⇔ has a termination date; at least 18 at hire; manager must be an existing employee; national ID unique, 10 digits |
| Inventory | `unit_cost < list_price`; SKU pattern; stock ≥ 0; restocked within 365 days |

Full syntax is in `RULES_REFERENCE.md`; the files are in `config/rules/`.

## 8. Future scope

Database/warehouse connectors (SQLAlchemy URL or Snowflake/BigQuery) · scheduled runs with alerting on score drops or drift · SSO and role-based access mapped to workspaces · data contracts exported to Great Expectations / dbt tests · issue workflow (assign, resolve, comment) · column-level lineage.

## 9. Acceptance criteria and results

| Criterion | Result |
|---|---|
| All M requirements implemented and reachable in the UI | Yes — each page is rendered and exercised in `tests/test_ui_pages.py` |
| Detection meets NFR-2/NFR-3 on all four sample datasets | Yes — `docs/results/detection_metrics.md` |
| Original data unchanged after cleaning | Yes — `test_original_is_never_modified` |
| Unsafe uploads rejected (wrong type, empty, oversize, binary, fake/bomb XLSX) | Yes — `tests/test_security_ingestion.py` |
| The assistant answers without a key; with a key, numbers are verified | Yes — `tests/test_assistant.py` (LLM path tested with a mocked client; no live API call was made, see `RESULTS.md`) |
