# Learning Guide: How DataPulse Works

For each major component this guide answers eight questions: **What** was built · **Why** it was needed · **Problem** it solves · **Algorithm** · **How the code works** · **Alternatives** · **Limitations** · **In a real deployment**. Section 0 follows one file end to end. File references point to the code.

---

## 0. End-to-end walkthrough: one upload

1. The user drops `customers.csv` on **Data Sources** (`ui/pages_analyze.py::_handle_upload`).
2. `ingestion.load_bytes` calls `security.validate_upload` (type, size, magic bytes, binary check). It then decodes the bytes, sniffs the delimiter, reads **everything as text**, cleans the headers and hashes the content (SHA-256).
3. `ui/state.run_assessment` asks the repository for the **previous column profiles** of this dataset in this workspace (the drift baseline), then calls `engine.assess`.
4. `engine.assess` runs:
   1. `profiling.profile_dataset` infers semantic types and statistics;
   2. `rules.suggest_rules` + `rules.merge` combine the auto rules with the user's YAML;
   3. a `CheckContext` with a `Ledger` is created;
   4. the six check modules run, each adding `Issue`s and ledger entries;
   5. `anomaly.run` and `monitoring.run` add unscored findings;
   6. `scoring.compute` turns the ledger into a `ScoreCard`;
   7. `recommendations.prioritise` assigns severity, priority and remediation.
5. The `AssessmentResult` is stored in `st.session_state` (private to the browser session) and persisted by `repository.save_assessment` (idempotent).
6. Every page reads that single result: dashboard KPIs, the issue list, the cleaning plan (`cleaning.suggest_plan`), the assistant context (`assistant.build_context`), and the reports.

---

## 1. Secure ingestion (`security.py`, `ingestion.py`)

- **What:** an upload gate plus a loader that keeps values exactly as they arrived.
- **Why:** this is the system boundary: everything after it trusts the DataFrame. And a quality tool that "fixes" values while loading destroys its own evidence.
- **Problem:** malicious or broken files (renamed binaries, zip bombs, huge files), mixed encodings (Arabic cp1256, BOM), unknown delimiters, and silent type coercion (`"001"` → 1).
- **Algorithm:** a whitelist of extensions → size check → for XLSX, ZIP magic bytes, required `[Content_Types].xml` and the sum of uncompressed member sizes (zip-bomb guard); for CSV, a NUL-byte test. Decoding tries `utf-8-sig → utf-8 → cp1256 → latin-1`. `csv.Sniffer` on the first 20 KB picks the delimiter. `read_csv(dtype=str, keep_default_na=False)` keeps the text.
- **How the code works:** `validate_upload` raises `FileValidationError`, whose message is safe to show to users; the UI catches it and shows "File rejected. …". Excel cells are converted with `_stringify`, so dates and numbers become text consistently.
- **Alternatives:** `python-magic` for MIME sniffing (extra system dependency); a streaming reader for very large files.
- **Limitations:** `.xls` and `.json` aren't supported; the whole file is loaded into memory.
- **Real deployment:** virus scanning at the gateway, object storage instead of memory, per-tenant quotas.

## 2. Profiling and semantic type inference (`profiling.py`)

- **What:** per-column statistics and a *semantic* type (email, phone, date, identifier, categorical, …).
- **Why:** checks depend on meaning, not storage type. A text column can hold e-mails that need format checks.
- **Problem:** dirty columns still need to be recognised by their intended type (90 % valid dates, 10 % garbage).
- **Algorithm:** evidence scores (the share of present values matching each pattern) combined with name hints, evaluated in a fixed order: e-mail → date → phone → national ID → identifier → numeric → boolean → person name → categorical → text. Dates are grouped into **format families** (`YYYY-MM-DD`, `NN/NN/YYYY`, …). Day-first vs month-first is decided only by values where exactly one part is > 12, so an invalid `31/31/2020` cannot bias the vote. The profile also stores the PSI baseline: numeric decile edges with *observed* shares, and the top-30 category counts plus `__other__`.
- **How the code works:** `missing_masks` separates true nulls from disguised ones; `to_numeric` strips currency symbols and thousands separators; `parse_dates` returns the values, the family per row, the dominant family and `dayfirst`.
- **Alternatives:** ML type detectors such as Sherlock/Sato (need training data, less explainable); `pandas.api.types.infer_dtype` (physical types only).
- **Limitations:** thresholds are heuristic; free-text columns that look categorical can be mis-typed. The user can override any type in the rules.
- **Real deployment:** persist the chosen types as a data contract after the first review.

## 3. Rules and the safe expression language (`rules.py`, `expressions.py`)

- **What:** a YAML rule model (column rules, row rules, accuracy, freshness), automatic rule suggestion, and a sandboxed evaluator for cross-column rules.
- **Why:** most valuable checks are business knowledge ("ship ≥ order"), and users need to write them without being able to run code.
- **Problem:** `eval` would allow `__import__('os').system(...)` from a rules file.
- **Algorithm:** `ast.parse(mode="eval")` → walk every node → reject anything outside a whitelist (BinOp, Compare, BoolOp, Name, Constant, Call to six named functions). Evaluation is a recursive interpreter over **whole pandas Series**, so it is vectorised. Rows where a referenced column is blank are not evaluated unless the rule uses `isnull`/`notnull` (completeness already counts the blank).
- **How the code works:** `suggest_rules` derives types, non-negative constraints (with a note explaining the heuristic), `no_future` for date columns, key candidates (unique, identifier-like), and date-order row rules. `merge` lets user fields override auto fields, in a deterministic column order. `from_dict` rejects unknown keys.
- **Alternatives:** `DataFrame.query` (still exposes attributes); Great Expectations expectations (no cross-column arithmetic DSL); a SQL engine (DuckDB) for rules.
- **Limitations:** no aggregate rules (e.g. "sum per region = control total") and no multi-table joins beyond reference lookups.
- **Real deployment:** rules in Git, reviewed like code; export to GE/dbt for pipelines.

## 4. Quality checks and the ledger (`checks/`)

- **What:** one module per dimension; each records *evaluated* and *failed* boolean masks per unit, plus human-readable `Issue`s.
- **Why:** issues explain; the ledger counts. Keeping them separate means splitting one problem into several issues cannot change the score.
- **Problem:** double counting (a cell that fails two validity checks), and choosing denominators.
- **Algorithm (per dimension):**
  - *Completeness:* null or disguised-missing per cell; optional columns are skipped.
  - *Uniqueness:* `duplicated(keep=False)` shows all members of a duplicate group; only the extras (`keep="first"`) are scored as redundant. Key duplicates are computed on trimmed (optionally lower-cased) keys, excluding rows that are already exact copies.
  - *Validity:* type parse failures, regex/e-mail/phone formats, ranges, future dates, allowed values or reference domains. Values that normalise to a valid label (`gold` → `Gold`) are routed to *consistency* as variants, with a suggested mapping (aliases first, then `difflib` similarity).
  - *Consistency:* whitespace, category variants, suspected typos (a rare value < 2 % that is ≥ 0.8 similar to a frequent one ≥ 5 %), mixed date formats (non-dominant family), row rules, referential integrity (including `__self__`).
  - *Accuracy:* join to the reference on the key and compare within an absolute or relative tolerance.
  - *Timeliness:* `as_of − timestamp > max_age_days`.
- **How the code works:** `CheckContext.add(issue, mask)` stores the row index and masked examples; `Ledger.record` ORs masks into existing units.
- **Alternatives:** Deequ (Spark, metric-based), Soda (SQL checks).
- **Limitations:** suspected typos and inferred keys are heuristics and are marked "needs business context".
- **Real deployment:** the same checks run as a pipeline step that fails a load when the gate trips.

## 5. Scoring and severity (`scoring.py`, `recommendations.py`)

See `SCORING_METHODOLOGY.md` for the formulas and a worked example.
- **Why:** a single, explainable number for managers, without hiding show-stoppers.
- **Algorithm:** pass rates → renormalised weighted mean over assessed dimensions → defect-rate bands → critical gate. Severity = base + criticality + prevalence points.
- **Alternatives:** penalty-based scores, geometric means (punish weak dimensions harder), learned severity (no labels exist).
- **Limitations:** weights and points are judgements; they are configurable and stored with each run.
- **Real deployment:** agree weights per data domain with the data owners; publish them in the data catalogue.

## 6. Anomaly detection (`anomaly.py`)

- **What:** sentinel spikes, univariate far-out values, multivariate outliers, distribution-shape notes.
- **Why:** many real errors break no rule: a typo that multiplies an income by 100, or a default value of 999999.
- **Algorithm:**
  - *Sentinels:* round extreme values (−1, 999, 999999, …) that are over-represented compared with nearby values.
  - *Tukey:* fences `Q1 − 3·IQR`, `Q3 + 3·IQR`. When the data is positive and skewness > 1 they are computed on `log(x)`, otherwise the natural long tail would be flagged.
  - *Isolation Forest:* random axis-aligned splits; anomalies have short average path lengths. Settings: RobustScaler (resistant to the outliers it is looking for), clipping at ±50, sentinels set to NaN and median-filled before fitting, fitted on ≤ 50k sampled rows, 200 trees, contamination 1 %. The flag is `score_samples < offset_`, which equals `predict == −1` and needs one scoring pass instead of two. The main driver per row is the feature with the largest robust |z|.
- **Alternatives:** z-score (assumes normality and is itself distorted by outliers), LOF (O(n²) memory), autoencoders (need tuning and more data).
- **Limitations:** never scored, always "review", and contamination forces about 1 % of rows to be flagged even on clean data (measured in `RESULTS.md` §2).
- **Real deployment:** feedback loop: reviewers mark anomalies as OK or error, and confirmed patterns become rules.

## 7. Drift monitoring (`monitoring.py`)

- **What:** PSI per column against the previous assessment, plus null-rate change.
- **Why:** a feed can pass every rule and still be wrong, for example when one region silently disappears.
- **Algorithm:** `PSI = Σ (a − e) · ln(a / e)` over the baseline's decile bins, using the baseline's **observed** shares. Nominal 10 % shares caused false alarms on discrete columns; this fix removed them (PHASE_LOG, phase 6). Categorical PSI uses the top-30 categories plus `__other__`. Alerts are raised at PSI ≥ 0.10 (≥ 0.25 is significant) or a null-rate change ≥ 5 points.
- **Alternatives:** Kolmogorov–Smirnov (very sensitive at large n), Jensen–Shannon distance, Wasserstein distance.
- **Limitations:** compares with the previous run only, not a rolling window or seasonality.
- **Real deployment:** a baseline per season, alerts to the data owner's channel.

## 8. Cleaning (`cleaning.py`)

- **What:** a plan derived from the issues, applied in a fixed phase order to a copy, with a log and row flags.
- **Why:** users want fixed data, but automatic fixes can destroy information or make up values.
- **Algorithm:** phases normalise (placeholders → null, trim, map categories, standardise dates and formats) → repair (quarantine invalid values, coerce types, remove sentinels) → impute → de-duplicate. Imputation: median if |skew| > 1, otherwise mean; mode if one category covers ≥ 50 %, otherwise "Unknown"; never for identifiers, contact data, names or dates, unique columns, or columns more than 40 % missing. Key de-duplication keeps the most complete row and is off by default.
- **How the code works:** `apply_plan` deep-copies the input, adds `_dq_flags`, records cells changed with before/after samples, and returns `(cleaned, log)`. The UI re-assesses the cleaned copy and stores a `cleaning_run`.
- **Alternatives:** OpenRefine-style manual clustering, ML imputation (KNN, MICE) — more accurate, less explainable.
- **Limitations:** no record linkage for near-duplicate customers with different IDs.
- **Real deployment:** fixes belong in the source system; the cleaned file is a stop-gap with an audit trail.

## 9. AI assistant (`assistant.py`)

- **What:** a chat over the assessment results, with an LLM when a key is configured and a deterministic assistant otherwise.
- **Why:** managers ask questions in natural language ("why is my score low?"); the answers must be correct.
- **Problem:** LLMs can invent numbers, and prompts can leak personal data.
- **Algorithm:** retrieval is not needed because the whole result fits as a compact **JSON context**: scores with points lost, severity counts, the top 30 prioritised issues with masked examples, column summary, notes, history and cleaning log. The system prompt requires answers to use only that JSON. The context block is marked for prompt caching, since it repeats across a conversation. After the answer, `verify_grounding` extracts every number and accepts it only if it matches a context number (or 100 − x) within tolerance. Small integers are ignored. Unverified numbers are shown to the user as a warning.
- **How the code works:** `DataQualityAssistant.ask` → `_ask_llm` (Anthropic SDK; a `refusal` stop reason or an empty response raises) → typed SDK errors map to a friendly notice and the `FallbackAssistant` answer. The fallback matches intents with English/Arabic regexes and composes answers from the same JSON.
- **Alternatives:** RAG over documentation (not needed for structured facts); function calling to query the result (more flexible, more round trips); a local model for air-gapped sites.
- **Limitations:** the verifier checks numbers, not reasoning; the live API path is tested only with a mock.
- **Real deployment:** log grounding-warning rates, have humans evaluate a weekly sample, and set usage limits.

## 10. Persistence and governance (`storage/`)

- **What:** SQLAlchemy models for datasets, assessments, issues, column profiles and cleaning runs; every query is workspace-scoped.
- **Why:** trends, drift baselines, audit history, SQL analytics.
- **Design:** no raw data stored; idempotent saves (same SHA-256 + rules + score returns the existing id); deterministic rule YAML makes that idempotency reliable across processes; SQLite pragmas `foreign_keys=ON`, `journal_mode=WAL`.
- **Real deployment:** PostgreSQL, Alembic migrations, row-level security per workspace, retention policy.

## 11. Reporting (`reporting/`)

- **What:** a 4-page PDF (KPIs, executive summary, dimension chart and table, prioritised issues, recommendations, cleaning, methodology) and an Excel workbook (summary, dimensions, issues, recommendations, profile, cleaning log, history, methodology).
- **How:** ReportLab platypus with a registered DejaVu font (Unicode); XlsxWriter with formats; `neutralize_formulas` on every text sheet.
- **Real deployment:** scheduled e-mail of the PDF to data owners after each load.

## 12. UI (`app.py`, `ui/`)

- **What:** ten pages in three sections (Analyze / Act / Govern), an English/Arabic switch with RTL CSS, and a consistent visual system (one sequential blue, reserved status colours always paired with labels).
- **How:** `st.navigation` with `st.Page` callables; all state is in `st.session_state` (per browser session); `?demo=<sample>` loads a sample directly.
- **Testing:** AppTest renders every page; Playwright captures screenshots and checks for console errors.
