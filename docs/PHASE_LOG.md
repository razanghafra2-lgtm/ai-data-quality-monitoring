# Roadmap and Phase Log

The platform was built in ten phases. Each phase ended with execution, not just code: run it, measure it, fix what broke. The "Found and fixed" column records real defects discovered during development. Those discoveries are the main evidence that each phase was tested rather than assumed to work.

| # | Phase | Delivered | Verified by | Found and fixed |
|---|---|---|---|---|
| 1 | **Requirements & design** | BRD, architecture, stack, repo layout, scoring design | Review against the brief | Accuracy cannot be measured without reference data → "Not assessed" state and weight renormalisation added to the design |
| 2 | **Synthetic data** | 4 business datasets, 62 labelled defect types, reference masters, monthly snapshots | Ground-truth labels index real rows (`test_synthetic.py`); the engine's own rules exposed generator bugs | `np.arange(10**9, 10**10)` for national IDs → MemoryError (sampled instead). Generator produced `last_updated < signup_date` and under-age customers by accident → found by the platform's heuristic rules, fixed in the generator. `_retotal` overwrote a corrupted total → missing ground-truth rows |
| 3 | **Ingestion & profiling** | Validation, encoding/delimiter detection, raw-text load, semantic types, date families | `test_security_ingestion.py`, `test_profiling_expressions.py` | ISO dates matched the phone pattern → date checked before phone. Day/month order misread because invalid `31/31/2020` counted as evidence → only values with exactly one part > 12 count. FK columns not seen as identifiers → name hint alone is enough |
| 4 | **Quality checks** | Six dimensions, rule model, sandboxed expressions, ledger | Precision/recall vs ground truth (`evaluate_detection.py`) | Regex braces broke `str.format` in messages → placeholder replace. Optional columns produced "High missing" issues → skipped. Column-level findings showed "100 % affected" → `column_level` flag. Email-duplicate "false positives" turned out to be genuinely colliding placeholder e-mails → kept and documented |
| 5 | **Scoring & severity** | Pass rates, weights, bands, gate, severity points, priority | Hand calculations (`test_scoring.py`) | All samples scored about 98 and showed as "Excellent" under 90/75/60 bands → bands re-based on defect rates (99/95/90) with a written justification; duplicate/orphan keys raised to base 5 |
| 6 | **Anomalies & monitoring** | Sentinels, Tukey (log-scale), Isolation Forest, PSI drift, null-rate drift | Drift test with a controlled income shift; stable data raises no alert | NumPy "assignment destination is read-only" → explicit copies. False drift alarms (city PSI 2.05, quantity 0.67) from nominal 10 % bins and top-k mismatch → baseline *observed* bin shares + top-30/`__other__`; only the intended drift (PSI 0.33) remains |
| 7 | **Cleaning** | Plan from issues, review flags, preview, apply to a copy, `_dq_flags`, log, downloads | No-mutation test, score/clean-rate improvement, CSV round-trip | **The cleaned-CSV download corrupted phone numbers**: formula neutralisation prefixed every `+1-…` with `'`, so the exported file scored 95.76 instead of 98.66 → neutralise `+`/`-` only when followed by callable text; regression test added |
| 8 | **AI assistant** | Grounded context (PII masked), Claude call with caching and fallback, refusal handling, number verifier, offline EN/AR assistant | Mocked-client tests for success, refusal and connection error; grounding tests | The verifier flagged a legitimate derived number (points lost) → `points_lost` added to the context. My own test picked a number the verifier legitimately matched within tolerance → test fixed, tolerance documented |
| 9 | **UI, reports, persistence** | 10 pages, EN/AR, filters, PDF/Excel, history, SQLAlchemy store, workspaces | AppTest renders every page and runs the cleaning, assistant and rule-error flows; Playwright screenshots; SQL queries executed on the demo DB | Rule-file typos were silently ignored → strict validation with clear errors. **Reloading the demo created duplicate history points**: rule column order came from a set, so it varied between processes and broke dedupe → deterministic order plus a cross-process test (fails on the old code, passes on the new). Cleaning-save errors were swallowed with a bare `pass` → logged. KPI labels truncated, Arabic subtitle bidi → layout fixes |
| 10 | **Hardening, scale, docs** | Benchmark to 1M rows, sample reports, docs, interview material | `benchmark.py` | Benchmark caption claimed Isolation Forest ran, but customers has one numeric column (it needs two) → benchmark switched to sales and now records whether it ran. Isolation Forest scored every row twice (`score_samples` + `predict`) → single pass; anomaly stage at 1M rows 20.0 s → 10.2 s, total 53.7 s → 44.6 s |
| 11 | **First real file** (Arabic municipal reports, 112k rows) | Header-row detection; Unicode-safe label normalisation; Arabic shaping in the PDF | Regression tests (2 of 3 fail on the old code); re-assessment of the file | Title row read as header. All Arabic labels collapsed to `''` (RE2 `\w` is ASCII-only under pandas 3), so consistency read 61.75 instead of 100. Arabic printed as reversed, isolated letters in the PDF |

## Limitations remaining after phase 11

See `RESULTS.md` §7.

## Next phases (not built)

| Phase | Content |
|---|---|
| 12 | Connectors (SQL databases, S3/ADLS, warehouses) and scheduled runs with alerting |
| 13 | Authentication (OIDC) with workspace ↔ team mapping; audit log |
| 14 | Issue workflow (assign, comment, resolve) and SLA tracking |
| 15 | Export rules as Great Expectations suites / dbt tests (data contracts) |
| 16 | Polars/DuckDB engine for out-of-core files; per-column parallelism |
