# Interview Preparation

Answers refer to this project's actual design and measured results. Numbers come from `RESULTS.md`.

## Part A: 30 technical questions with answers

### Data engineering

**1. Why load everything as strings?**
Typed loading destroys evidence: `"001"` becomes 1, `" 3 "` becomes 3, `"N/A"` becomes NaN, and `31/02/2024` raises or becomes NaT. A quality tool has to see the defect to report it. I keep the raw text, build a separate typed view for numeric and date checks, and use the difference between the two (values that fail to parse) as a validity signal.

**2. How do you detect the encoding and delimiter?**
I try decoders in order: `utf-8-sig` (handles a BOM), `utf-8`, `cp1256` (Arabic Windows), then `latin-1`, which never fails. The delimiter comes from `csv.Sniffer` over the first 20 KB, restricted to `, ; \t |`. A test covers a cp1256 Arabic file with semicolons.

**3. How do you protect against malicious uploads?**
An extension whitelist and a size limit enforced twice (Streamlit and code). XLSX files must have the ZIP magic bytes and a `[Content_Types].xml`, and I sum the uncompressed member sizes before openpyxl opens anything (zip-bomb guard). CSVs with NUL bytes are rejected as binary. Files are processed in memory, so a user-supplied name never touches the filesystem. Each case has a test.

**4. What is CSV/formula injection, and how did you handle it without corrupting data?**
A cell starting with `=`, `+`, `-` or `@` can be executed by Excel (CWE-1236). The usual fix prefixes all of them with `'`, but that corrupted every phone number (`+1-…`) in my cleaned export: the re-imported file scored 95.76 instead of 98.66. Now I always neutralise `=`/`@`, and neutralise `+`/`-`/tab/CR only when followed by callable text (letters, `|`, `!`). There is a round-trip regression test.

**5. How does the system scale, and where is the bottleneck?**
Measured: 1M rows × 13 columns in 44.6 s, peak memory 1.75 GB, roughly linear. Profiling (string pattern matching and date parsing) is the largest stage at about 15 s. Memory is about 14× the CSV size because of Python string objects. Next steps would be Arrow string dtypes or Polars, plus per-column parallelism. Isolation Forest already fits on a 50k sample.

**6. Describe the data model.**
Five tables: datasets, assessments, issues, column_profiles, cleaning_runs. Every row carries a `workspace_id` and every query filters on it. I store metadata, masked examples and column statistics, never raw data. `column_profiles.stats` holds the PSI baseline. SQLite by default, PostgreSQL by URL, and DDL for both is generated from the models.

**7. How do you prevent duplicate history entries?**
`save_assessment` is idempotent: same workspace, file SHA-256, label, rules YAML and score returns the existing id. That exposed a bug: the merged rule set built its column order from a Python `set`, which is hash-randomised per process, so the YAML differed between runs and dedupe failed. I fixed the ordering and added a test that runs the assessment in three interpreters with different `PYTHONHASHSEED` values. The test fails on the old code.

**8. Show a useful SQL query on the store.**
Latest score per dataset with change vs previous: `ROW_NUMBER() OVER (PARTITION BY dataset_name ORDER BY created_at DESC)` to pick the latest, and `LAG(overall_score)` for the delta. Others: a Pareto of checks by affected rows, a severity pivot with `SUM(CASE…)`, persistent defects via `HAVING COUNT(DISTINCT id) = total`. All are executed on the demo DB by `scripts/check_sql.py`.

### Data quality and statistics

**9. What are the six dimensions and how do you measure each?**
Completeness, validity, uniqueness, consistency, accuracy and timeliness (DAMA). Each is a pass rate over evaluated units: cells for column checks, rows for duplicates, row rules, foreign keys and freshness. Accuracy needs trusted reference data and timeliness needs an SLA; without them the dimension is "Not assessed".

**10. Why is accuracy "Not assessed" instead of 100?**
Without a trusted reference nobody can show a value is correct. A plausible-looking wrong price passes every format check. Reporting 100 would claim something never measured, so I exclude the dimension and renormalise the weights.

**11. How is the overall score calculated?**
A weighted mean over the assessed dimensions only: `Σ w·S / Σ w`. For customers that gives 27.41 + 27.49 + 16.02 + 16.49 + 10.56 = 97.97. Accuracy is excluded, so the effective weights are w/0.90.

**12. Why did you choose 99/95/90 bands instead of 90/75/60?**
Pass rates cluster near 100 because most cells are fine. With school-grade bands every sample scored "Excellent", which told users nothing. The bands are now defect-rate tolerances (≤ 1 %, ≤ 5 %, ≤ 10 %), the way SLAs are written.

**13. What is the critical-issue gate?**
An average can hide a show-stopper: 1 % duplicate keys still averages to about 99 % but breaks joins. Any confirmed Critical issue caps the band at Fair. The number stays unchanged and the reason is printed, so it stays auditable.

**14. How do you avoid double counting?**
A ledger of boolean masks per dimension and unit. A second check on the same unit is OR-ed in, so a cell failing two validity checks counts once. Counting units rather than issues also means splitting a problem into more issues can't move the score.

**15. How does severity work?**
`points = base(check, 0–5) + criticality(−1..+1) + prevalence(−1..+2)`, giving Critical ≥ 6, High 4–5, Medium 2–3, Low ≤ 1. Unconfirmed findings are capped at High. Example: 58 duplicate e-mails (1.14 %) = 5 + 1 + 0 = 6 → Critical. Priority = rank × 1000 + affected %.

**16. How do you distinguish disguised missing values?**
A token list ("N/A", "null", "-", "unknown", "?", "none", empty or whitespace) is matched case-insensitively after stripping. These count as missing for completeness and are reported separately from true nulls, because the fix differs: convert to null at source.

**17. How do you detect inconsistent category spellings?**
Values that normalise (lower-case, collapse spaces/punctuation) to a valid label are *variants* (consistency), each with a suggested mapping. Others are checked against reference aliases ("USA" → "United States") and then `difflib` similarity. Without an allowed list, a rare value (< 2 %) that is ≥ 0.8 similar to a frequent one (≥ 5 %) is a *suspected typo*, marked as needing confirmation.

**18. How do you handle mixed date formats like 03/04/2024?**
Values are grouped into format families. Day vs month order is decided only by values where exactly one part is > 12, so an invalid `31/31/2020` can't vote. Non-dominant families are reported as a consistency issue, and cleaning converts everything to ISO 8601.

**19. Explain Tukey's fences and why you used a log scale.**
Fences at Q1 − k·IQR and Q3 + k·IQR, with k = 3 for "far out". Income and prices are right-skewed, so on the raw scale their natural tail would be flagged. When the data is positive and skewness > 1, I compute the fences on log(x). The trade-off: a price 60× too high stayed inside the log fences, so one injected outlier was missed. That is documented.

**20. How does Isolation Forest work, and how did you configure it?**
Random trees split on random features at random thresholds. Anomalies get isolated in fewer splits, so they have shorter average paths. It needs no labels and costs about O(n log n). Configuration: RobustScaler, sentinels removed first, fitted on ≤ 50k sampled rows, 200 trees, contamination 1 %. I also replaced the separate `predict` call with `score_samples < offset_`, which is mathematically the same and halved the stage time at 1M rows.

**21. Why don't anomalies lower the score?**
An extreme value can be real. Measured on defect-free data: the score is 100 with no scored issues, yet Isolation Forest still flags its 1 % contamination share. Scoring those would penalise clean data, so anomalies are listed as "review" items only.

**22. What is PSI and what went wrong at first?**
Population Stability Index: `Σ (a − e) ln(a / e)` over bins, with < 0.10 stable and > 0.25 significant. At first I assumed each decile held 10 % of the baseline. Discrete columns such as quantity don't split evenly, which produced false alarms (PSI 0.67). Storing the baseline's *observed* bin shares, and top-30 + `__other__` for categories, removed them. Only the intended income drift (0.33) remains.

**23. How did you measure detection quality?**
I wrote a generator that injects 62 defect types and records the exact row positions. Precision and recall are computed per label, comparing those rows with the rows the engine flagged for the same check and column. Configured: precision 0.996–1.0, recall 0.992–1.0. Auto mode: precision 1.0, recall 0.46–0.80. Limitation: I designed both the defects and the checks, so this is an upper bound.

### AI and software engineering

**24. How do you stop the LLM from inventing numbers?**
Three layers. (1) It only receives a JSON of computed results, and the system prompt requires answering from that alone. (2) I pre-compute derived values it might need, such as points lost per dimension. (3) After the answer, every number is extracted and checked against the context within tolerance, and unverifiable numbers are shown to the user as a warning. A test checks that invented numbers are caught.

**25. What happens when the API fails or refuses?**
A `refusal` stop reason or empty output raises internally. Typed SDK errors (authentication, rate limit, connection, status) map to a friendly notice, and the deterministic assistant answers from the same JSON instead. Without a key the app runs in offline mode from the start. All three paths are tested with a mocked client.

**26. How do you protect personal data in prompts and logs?**
Prompts contain only aggregates. Examples from e-mail, phone, name and national-ID columns are masked (`j***@gmail.com`), and a test asserts no raw e-mail appears in the context. Logs pass through a redaction filter for API keys and e-mails, and errors are logged by exception type only.

**27. Why build your own rule engine instead of Great Expectations?**
I needed per-unit evaluated/failed masks to drive the score, severity and cleaning, automatic rule suggestion, and raw-text input. GE gives pass/fail expectations per batch. My expression language is sandboxed: the AST is whitelisted and `eval` is never used. Exporting rules to GE is on the roadmap for pipeline use.

**28. How is the expression language made safe?**
`ast.parse(mode="eval")`, then every node is checked against a whitelist: arithmetic, comparisons, boolean operators, names, constants, and calls to six named functions. Attributes, subscripts, lambdas, comprehensions, keyword arguments and dunder names are rejected before any data is touched. Evaluation is vectorised over pandas Series.

**29. How did you test the Streamlit UI?**
Streamlit's AppTest renders all ten pages headlessly, plus two in Arabic. It clicks *Apply* in the Cleaning Studio and asserts the score improves, sends a chat message, and checks that a typo in the rules editor shows an error rather than crashing. Playwright drives the real app for screenshots and fails on console errors. In total: 112 tests, 89 % coverage.

**30. What bugs did your tests or measurements find that you didn't expect?**
(a) The cleaned CSV export corrupted phone numbers, found by re-importing the export. (b) Hash-randomised rule ordering broke history deduplication, found from a duplicate point on the trend chart. (c) The benchmark claimed Isolation Forest ran on a dataset with only one numeric column. (d) The data generator produced under-age customers, which the platform's own rules flagged. Each one now has a fix and, where possible, a test.

## Part B: 15 business questions (with answer guidance)

1. **What business problem does this solve, and for whom?** — Unreliable extracts behind decisions. Personas: steward, engineer, manager, governance.
2. **How would you explain the score to a non-technical executive?** — "Of everything we could check, 97.97 % passed. It is rated Fair, not Good, because one critical problem remains: 58 customers share an e-mail address."
3. **Why should a manager trust the score?** — Every number traces to row counts on the Methodology page; unmeasured dimensions are shown as such; formulas are documented and tested.
4. **What is the ROI?** — Don't invent one. Give the cost-benefit formula and the pilot that measures hours saved and defects caught (`BUSINESS_CASE.md`).
5. **How would you run a pilot, and what are the success criteria?** — 6 weeks, 2 extracts, owner-labelled precision ≥ 0.90, ≥ 50 % less manual checking time.
6. **Who should own data-quality rules?** — Data owners define them, stewards maintain them, engineers automate them; rules live in version control.
7. **What should the business fix first?** — Follow the priority order: critical issues on keys and references, then broad high-severity issues; fix at the source, not in the file.
8. **Why not just clean the data automatically?** — Some fixes need judgement (which duplicate customer survives?). Silent fixes hide process failures; flags and logs keep it auditable.
9. **How do you handle sensitive data such as national IDs?** — Masked in outputs and prompts, raw data not stored, workspace isolation, offline AI mode, SSO for production.
10. **What are the risks of using an LLM here?** — Hallucinated numbers, privacy, cost and availability. Each has a mitigation: grounding plus verification, aggregates only, prompt caching, offline fallback.
11. **How would this fit into existing governance (DAMA, data catalogue)?** — Dimensions follow DAMA; scores and rules can be published per dataset in the catalogue; history serves as audit evidence.
12. **How do you measure improvement over time?** — Score and clean-record trends per dataset, issue Pareto by check, cleaning-run deltas, and the time from detection to fix.
13. **What would you need to make it production-ready?** — SSO, PostgreSQL, scheduled connectors, alerting, issue workflow, and calibrated weights per domain.
14. **What were the main trade-offs you made?** — Explainability over model complexity (additive severity), honesty over flattering numbers ("Not assessed", the gate), Streamlit speed over a custom front end.
15. **What did you learn, and what would you do differently?** — Measurement finds bugs that reading code doesn't. I'd label real data earlier, and plan for Arabic content (not just the UI) from the start.
