# Architecture

## 1. Principles

1. **A pure engine with a thin UI.** `datapulse.engine.assess(DataFrame, rules, references) → AssessmentResult` has no Streamlit, database or network dependency. The UI, reports, assistant, CLI scripts and tests all call this one function, so the batch-job path and the UI path are the same code.
2. **Evidence before judgement.** Each check records *which units it evaluated and which failed* in a ledger. Scores, severities, the assistant and the reports are all derived from that ledger and the issue list, so every number can be traced back to rows.
3. **Never mutate the input.** Ingestion keeps the raw text. Cleaning works on a copy. Persistence stores metadata and statistics, not the data itself.
4. **Fail soft.** Each group of checks runs in its own `try/except`. If one fails, the error is recorded in `result.notes` and the rest of the assessment still completes.

## 2. Component view

```mermaid
flowchart LR
  subgraph UI[Streamlit UI · datapulse/ui]
    P1[Data Sources] --> P2[Dashboard]
    P2 --> P3[Profile / Issues]
    P4[Rules & Scoring]; P5[Cleaning Studio]; P6[AI Assistant]; P7[Reports]; P8[History]
  end
  subgraph Core[Engine · datapulse]
    SEC[security] --> ING[ingestion]
    ING --> PROF[profiling]
    PROF --> RUL[rules: suggest + merge]
    RUL --> CHK[checks: completeness · validity · uniqueness · consistency · accuracy · timeliness]
    CHK --> ANO[anomaly · monitoring]
    ANO --> SCO[scoring]
    SCO --> REC[recommendations]
  end
  REC --> RES[(AssessmentResult)]
  RES --> CLN[cleaning]
  RES --> AST[assistant]
  RES --> REP[reporting PDF/XLSX]
  RES --> DB[(SQLite / PostgreSQL)]
  AST -. optional .-> LLM[Claude API]
  UI --> Core
```

| Module | Responsibility | Key types |
|---|---|---|
| `config.py` | Settings from environment variables (frozen dataclass); dimension weights; bands | `Settings`, `DEFAULT_WEIGHTS` |
| `security.py` | Extension whitelist, size limit, XLSX magic bytes and zip-bomb guard, binary-CSV rejection, safe file names, formula neutralisation | `FileValidationError` |
| `ingestion.py` | Decode (utf-8-sig → utf-8 → cp1256 → latin-1), sniff the delimiter, read everything as text, clean headers, hash the content | `LoadedDataset` |
| `profiling.py` | Missing/disguised-missing masks, numeric coercion, multi-format date parsing with day/month resolution, semantic type inference, per-column statistics and drift baselines | `ColumnProfile`, `DatasetProfile` |
| `rules.py` / `expressions.py` | Rule model and YAML I/O, rule suggestion from the profile, user-overrides-auto merge, AST-whitelisted expression evaluator | `RuleSet`, `ColumnRule`, `RowRule` |
| `checks/` | One module per dimension; each adds `Issue`s and records evaluated/failed masks in the `Ledger` | `Issue`, `Ledger`, `CheckContext` |
| `anomaly.py` | Sentinel spikes, Tukey fences (log scale when skewed), Isolation Forest, distribution-shape notes (unscored) | — |
| `monitoring.py` | PSI against the previous assessment's stored decile edges / category counts; null-rate change | — |
| `scoring.py` | Pass rates, renormalised weighted mean, bands, critical gate, explanation text | `ScoreCard` |
| `recommendations.py` | Severity points, priority, remediation knowledge base | — |
| `engine.py` | Orchestration, timings, the clean-record rate | `AssessmentResult` |
| `cleaning.py` | Plan from issues, phase-ordered application to a copy, flags, log | `CleaningOp`, `OpResult` |
| `assistant.py` | Context builder (PII-masked), LLM call, refusal/error fallback, grounding verifier, offline assistant | `DataQualityAssistant` |
| `reporting/` | PDF (ReportLab, DejaVu font for Unicode), Excel (XlsxWriter, formulas neutralised) | — |
| `storage/` | SQLAlchemy 2.0 models and a repository whose every function is scoped by `workspace_id` | — |

## 3. Assessment sequence

```mermaid
sequenceDiagram
  actor U as User
  participant UI as Streamlit page
  participant S as security/ingestion
  participant E as engine.assess
  participant DB as repository
  U->>UI: upload file (+ optional rules YAML, reference files)
  UI->>S: validate_upload(name, bytes)
  S-->>UI: FileValidationError (shown to the user) or LoadedDataset
  UI->>DB: previous_column_profiles(workspace, dataset)
  UI->>E: assess(df, rules, refs, weights, previous)
  E->>E: profile → suggest+merge rules → checks → anomalies → drift → score → prioritise
  E-->>UI: AssessmentResult
  UI->>DB: save_assessment (idempotent)
  UI-->>U: dashboard, issues, cleaning plan, reports, assistant
```

**The ledger and double counting.** For each dimension, every *unit* (a column, a row rule, or `__rows__`) holds two boolean masks: evaluated and failed. A second check on the same unit is OR-ed into the existing masks. A cell that is both badly formatted and outside the allowed list therefore counts as one validity failure. The dimension score is `1 − Σ failed / Σ evaluated`.

## 4. Data model

```mermaid
erDiagram
  datasets ||--o{ assessments : "has"
  assessments ||--o{ issues : "found"
  assessments ||--o{ column_profiles : "profiled"
  assessments ||--o{ cleaning_runs : "source of"
  datasets { int id PK; string workspace_id; string name; string sha256; int n_rows; int n_cols }
  assessments { int id PK; int dataset_id FK; string workspace_id; string label; datetime created_at; float overall_score; string band; bool gated; json dimension_scores; json weights; text rules_yaml }
  issues { int id PK; int assessment_id FK; string check; string dimension; string column_name; string severity; int affected_count; float affected_pct; bool scored; json evidence }
  column_profiles { int id PK; int assessment_id FK; string column_name; string semantic_type; float missing_pct; json stats }
  cleaning_runs { int id PK; string workspace_id; int source_assessment_id FK; int result_assessment_id FK; json operations; int rows_before; int rows_after; float score_before; float score_after }
```

- **The data itself is never stored.** Only metadata, issue summaries (with masked examples) and column statistics are persisted. That keeps the database small and limits how much personal data it holds.
- `column_profiles.stats` holds numeric decile edges with the observed bin shares, plus the top 30 categories and an `__other__` bucket. That is everything PSI needs for the next run.
- `save_assessment` is **idempotent**: rerunning the same file (by SHA-256) with the same rules and score returns the existing id, so reloading a page cannot create fake trend points. Rule YAML is serialised in a deterministic order, which `test_assessment_is_deterministic_across_processes` checks.
- Indexes: `(workspace_id, name)` on datasets, `(workspace_id, dataset_name, created_at)` on assessments, plus `check`, `dimension` and `severity` on issues. Full DDL is in `docs/sql/schema_sqlite.sql` and `schema_postgresql.sql`. Example governance queries (window functions, Pareto, pivot) are in `docs/sql/analytics_queries.sql`, with their output on the demo data in `docs/results/sql_check.txt`.

## 5. Security architecture (summary)

| Threat | Control |
|---|---|
| Malicious or oversized upload | extension whitelist; size limit (also Streamlit `maxUploadSize`); XLSX magic bytes + `[Content_Types].xml` + uncompressed-size cap (zip bomb); NUL-byte check for CSV; row/column caps |
| Path traversal | uploads are processed in memory; `safe_filename` for any derived name |
| Code injection via rules | expressions are parsed to an AST and only whitelisted node types and functions are evaluated; no `eval`; YAML via `safe_load` |
| CSV/formula injection in exports | `=`/`@` always neutralised; `+ - \t \r` only when followed by something callable (phones and negatives stay intact; regression-tested) |
| Secret leakage | API key only from the environment; log filter redacts keys and e-mails; Streamlit `showErrorDetails=false` |
| PII in LLM prompts | context is aggregates only; examples for PII-typed columns are masked (`j***@gmail.com`, `+•-•••-•••-••97`) |
| Cross-user data access | per-session random workspace id; every repository query filters on it |

Details: `SECURITY.md`.

## 6. Deployment

**Single node (as built):** `streamlit run app.py` behind a reverse proxy (TLS, authentication — e.g. an OAuth2 proxy), with SQLite on a persistent volume. Configuration comes from environment variables (`.env.example`).

**Production path:**

1. **Container.** A `python:3.12-slim` image with `requirements.txt`, running as a non-root user with a read-only root filesystem. Mount a volume for `storage/`, or use PostgreSQL.
2. **PostgreSQL.** Set `DATAPULSE_DATABASE_URL`. The models use portable types (JSON, timezone-aware DateTime). Use Alembic for migrations once the schema starts to change.
3. **Separate engine and UI for large or scheduled jobs.** `assess()` is pure, so it can run as a batch job (Airflow/Prefect task, or a CLI over files in object storage) that writes to the same database. The UI then only reads history.
4. **Scale-out.** Polars or DuckDB can replace pandas for out-of-core files. Checks are column-independent and parallelise per column group. Isolation Forest already fits on a ≤ 50k-row sample.
5. **Secrets** in the platform's secret store (Kubernetes secrets, Vault) and injected as environment variables.
6. **Observability.** Structured logs (already redacted). Export the stage timings from `result.timings` as metrics, and alert on score drops or drift findings.

## 7. Scalability (measured)

| Rows | Total (s) | Peak RSS |
|---|---|---|
| 100,000 | 5.6 | 0.43 GB |
| 500,000 | 21.7 | 1.0 GB |
| 1,000,000 | 44.6 | 1.75 GB |

Time grows roughly linearly. Profiling (type inference and date parsing over text) is the largest stage. Memory is about 14× the CSV size because every value is held as a Python string object, which is the price of raw-text fidelity. The main levers are Arrow-backed string dtypes or Polars. See `docs/results/benchmark.md`.
