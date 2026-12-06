# Testing

```bash
pip install -r requirements-dev.txt
pytest                         # 117 tests
pytest --cov=datapulse         # coverage
```

The last full run's verbatim output is in `docs/results/test_report.txt`: **117 passed, 89 % line coverage** (Python 3.13, pandas 3.0, Streamlit 1.68). Tests set `DATAPULSE_DISABLE_LLM=1`, never call a paid API, and use a temporary SQLite database.

## Test map

| File | Tests | What it proves |
|---|---|---|
| `test_security_ingestion.py` | 25 | Rejects bad extensions, empty, oversize, binary-as-CSV, fake XLSX, a zip without workbook structure, and a zip bomb (3 MB → a few KB); safe file names (path traversal, Windows paths, hidden files); formula neutralisation that keeps phones/negatives; raw-text fidelity (leading zeros, spaces); cp1256 Arabic + `;` delimiter; BOM headers; Excel round trip; title rows above the header skipped (CSV and XLSX) without shifting normal headers |
| `test_profiling_expressions.py` | 11 | Semantic type inference; disguised-missing tokens; day-first resolution; vectorised rule evaluation; 7 unsafe expressions rejected (`__import__`, attribute access, `open`, comprehension, lambda, statements, `exec`) |
| `test_checks_detection.py` | 16 | Precision/recall vs ground truth on all four datasets; every customer defect type found; no false alarms in auto mode; small hand-built cases (duplicates, formats, range, casing); cross-column rule; reference-based accuracy; accuracy "not assessed" without a reference; hostile input (all-null column, blank header); PII masking in examples; rule-file typos rejected; unsafe rule rejected at load; shipped rule files round-trip; Arabic labels are not collapsed (regression) |
| `test_scoring.py` | 16 | Pass rate and weighted mean = hand calculation; renormalisation; no double counting within a unit; band thresholds; critical gate; empty ledger; severity grows with prevalence; unconfirmed findings never Critical; overall = Σ effective weight × score; **determinism across processes with different hash seeds** |
| `test_cleaning.py` | 6 | Original never modified; score and clean-record rate improve; exact duplicates removed; risky operations off by default; imputation + flags; quarantine; **exported CSV scores the same as in memory** (regression) |
| `test_assistant.py` | 13 | No raw e-mails in the LLM context; offline answers to six questions (incl. Arabic) contain no unverifiable numbers; the verifier catches invented numbers; offline mode without a key; LLM path with a mocked client sends the grounded context, model and question; refusal → fallback; connection error → fallback; log redaction of keys and e-mails |
| `test_storage_monitoring.py` | 7 | Workspace isolation, idempotent saves, workspace deletion; SQL trend aggregation; PSI properties; stable vs shifted distribution; end-to-end drift detection via the repository; Isolation Forest threshold ≡ `predict`; ML anomalies are unscored |
| `test_reports_ui.py` | 5 | PDF is a valid PDF; Arabic text is shaped for the PDF; Excel sheets and issue count; formulas neutralised in Excel; full `app.py` smoke run with `?demo=` |
| `test_ui_pages.py` | 15 | Every one of the 10 pages renders (AppTest); 2 pages in Arabic; cleaning *Apply* flow improves the score; offline assistant answers a chat message; the rules editor shows an error instead of crashing on a typo |
| `test_synthetic.py` | 3 | Generator is deterministic; labels point at existing rows; **defect-free data scores 100 with no scored issues** (false-alarm baseline) |

## Other verification

| Script | Purpose | Output |
|---|---|---|
| `scripts/evaluate_detection.py` | Per-label precision/recall in auto and configured mode | `docs/results/detection_metrics.{md,json}` |
| `scripts/benchmark.py` | Ingestion + assessment at 100k / 500k / 1M rows, each in a fresh process | `docs/results/benchmark.{md,json}` |
| `scripts/check_sql.py` | Runs every analytics query on the demo database | `docs/results/sql_check.txt` |
| `scripts/take_screenshots.js` | Drives the running app in Chromium, including a rejected binary upload; fails on console errors | `screenshots/` |

## Continuous integration

`.github/workflows/ci.yml` runs on every push to `main` and on every pull request:

| Job | What it does |
|---|---|
| `lint` | `ruff check` (pyflakes, pycodestyle, import order, bugbear, pyupgrade, bandit security rules) and `ruff format --check` |
| `test` | the full pytest suite with coverage on Python 3.11 and 3.13 |
| `docker` | builds the image, starts it, and waits for the health endpoint |

Two lint rules are switched off after review, with the reason in `pyproject.toml`: `B905` (`zip` over columns of the same DataFrame) and `B023` (closures that are called inside the loop iteration that defines them).

## Not covered by automated tests

- **The live LLM call.** No API key was available during development, so the request shape is tested against a mock and only the offline path has run end to end. The first live run should check response quality and the grounding warnings.
- Visual layout is checked by screenshots and human review, not pixel assertions.
- Concurrency with many simultaneous users on SQLite.
