# DataPulse — AI-Powered Data Quality Monitoring Platform

[![CI](https://github.com/razanghafra2-lgtm/ai-data-quality-monitoring/actions/workflows/ci.yml/badge.svg)](https://github.com/razanghafra2-lgtm/ai-data-quality-monitoring/actions/workflows/ci.yml) ![Python](https://img.shields.io/badge/python-3.11%20%7C%203.13-blue) ![License: MIT](https://img.shields.io/badge/license-MIT-green)

DataPulse checks a CSV or Excel dataset against six data-quality dimensions. It gives a transparent 0–100 score, explains every issue it finds, suggests safe cleaning steps and lets you review them before they run, tracks quality over time, and answers questions in English or Arabic through an assistant that only uses the computed results.

![Executive dashboard](screenshots/02_executive_dashboard.png)

| | |
|---|---|
| **Upload & profile** | CSV/XLSX up to 200 MB, validated before parsing; encoding and delimiter detection; semantic type inference (email, phone, date, identifier, categorical, …) |
| **Checks** | Completeness, validity, uniqueness, consistency, accuracy, timeliness. Plus statistical/ML anomalies (Tukey fences, sentinel spikes, Isolation Forest) and drift (PSI) |
| **Scoring** | Pass-rate per dimension, weighted mean over the *assessed* dimensions, configurable weights, Excellent / Good / Fair / Poor bands, critical-issue gate |
| **Rules** | Auto-suggested rules plus your own YAML business rules: patterns, ranges, allowed values, uniqueness, reference data, cross-column row rules (sandboxed expressions), freshness SLAs |
| **Cleaning** | Plan generated from the detected issues; you choose which steps run and preview them first; changes go to a copy and the original is never touched; every changed row is flagged; download as CSV, Excel or a transformation log |
| **Assistant** | LLM over a PII-masked JSON of the results. Every number in an answer is checked against the computed results. If there is no API key, a deterministic offline mode answers instead |
| **Reporting** | Executive PDF and multi-sheet Excel report; history and trend charts; SQL analytics on the assessment store |
| **Governance** | Each browser session gets a private workspace; secrets come from environment variables only; logs are redacted; spreadsheet formula injection is neutralised |

## Measured results

All numbers below come from scripts in this repository. Re-run them to reproduce.

| What | Result | Source |
|---|---|---|
| Detection on 4 synthetic datasets with 62 injected defect types (business rules configured) | micro precision **0.996–1.000**, micro recall **0.992–1.000**; 61 of 62 defect types fully detected | `scripts/evaluate_detection.py` → `docs/results/detection_metrics.md` |
| Same, auto mode (no rules or reference data) | precision **1.000** on every dataset, recall **0.46–0.80** | same |
| Automated tests | **117 passed**, 89 % line coverage | `pytest` → `docs/results/test_report.txt` |
| Scale (13 columns, rules + reference data + Isolation Forest) | 1,000,000 rows (124 MB CSV) in **44.6 s**, peak RSS 1.75 GB, 4 vCPU | `scripts/benchmark.py` → `docs/results/benchmark.md` |
| Real public file: Riyadh Municipality service reports, Saudi Open Data Portal (112,260 rows, Arabic) | assessed in 1.7 s; exposed 3 defects the synthetic data could not (title-row headers, Arabic labels collapsed by an ASCII-only regex engine, unshaped Arabic in PDFs), all fixed with regression tests; score 91.88 → 99.05 once the platform was corrected | `docs/RESULTS.md` §6 |
| Cleaning (customers sample) | score 97.97 → 98.66; records with no confirmed issue 59.1 % → 75.0 %; 100 exact duplicates removed | `scripts/build_sample_reports.py` → `reports/samples/summary.json` |

See [docs/RESULTS.md](docs/RESULTS.md) for the full numbers and what they do *not* show.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python scripts/seed_demo.py        # optional: 4 months of demo history for the trend pages
streamlit run app.py               # http://localhost:8501
```

The app opens with four sample business datasets (customers, sales, employees, inventory). Start one directly with `http://localhost:8501/?demo=customers`.

**With Docker.**

```bash
docker build -t datapulse .
docker run -p 8501:8501 -e ANTHROPIC_API_KEY datapulse    # the key is optional
```

The image runs as a non-root user and has a health check on `/_stcore/health`. Add `-v datapulse-data:/app/storage` to keep the history between runs.

**Optional AI assistant.** Copy `.env.example` to `.env` and set `ANTHROPIC_API_KEY`. Without a key, the assistant runs in offline mode and still answers from the computed results. The key is never written to disk, the database or the logs.

**PostgreSQL.** Set `DATAPULSE_DATABASE_URL=postgresql+psycopg://user:pass@host/db` and install the `psycopg` driver. The tables are created on first run. DDL for both databases is in `docs/sql/`.

## Deploy on Streamlit Community Cloud

1. Sign in at share.streamlit.io with GitHub and choose **Create app**.
2. Pick this repository, branch `main`, main file `app.py`. Under *Advanced settings*, choose Python 3.13.
3. Optional: under *Secrets*, add `ANTHROPIC_API_KEY = "..."`. Top-level secrets are exposed as environment variables, which is where DataPulse reads them.

`packages.txt` installs the DejaVu fonts the PDF report needs for Arabic. The SQLite history is reset whenever the app restarts, which is fine for a demo.

## Development

```bash
pip install -r requirements-dev.txt
pytest                                   # 117 tests, ~50 s
ruff check . && ruff format --check .   # lint + formatting (also run in CI)
python scripts/evaluate_detection.py     # precision/recall vs. injected ground truth
python scripts/benchmark.py 100000 1000000
python scripts/build_sample_reports.py   # regenerate reports/samples/
python scripts/check_sql.py              # run docs/sql/analytics_queries.sql on the demo DB
node scripts/take_screenshots.js         # needs the app running and Node Playwright
```

To regenerate the synthetic data (deterministic seeds): `python -c "from pathlib import Path; from datapulse.synthetic import write_all; write_all(Path('data'))"`.

## Repository layout

```
app.py                      Streamlit entry point (navigation, language, sidebar)
datapulse/
  config.py                 settings from environment variables; weights; bands
  security.py               upload validation, safe file names, formula neutralisation
  ingestion.py              CSV/XLSX → raw-text DataFrame (encoding/delimiter detection)
  profiling.py              column profiles, semantic type inference, date parsing
  rules.py, expressions.py  rule model (YAML), rule suggestion, sandboxed expression evaluator
  checks/                   completeness, validity, uniqueness, consistency, accuracy/timeliness
  anomaly.py, monitoring.py statistical + ML anomalies; drift (PSI)
  scoring.py                dimension scores, weighted overall score, bands, gate
  recommendations.py        severity model, prioritisation, remediation knowledge base
  engine.py                 orchestrates one assessment → AssessmentResult
  cleaning.py               cleaning plan, safe application to a copy, transformation log
  assistant.py              grounded LLM assistant + deterministic fallback + number verification
  reporting/                PDF (ReportLab) and Excel (XlsxWriter) reports
  storage/                  SQLAlchemy models + repository (workspace-scoped)
  ui/                       pages, components, theme, English/Arabic strings
config/rules/*.yaml         business rules for the sample datasets
data/raw, reference, ground_truth, snapshots   synthetic datasets + injected-defect labels
docs/                       requirements, architecture, methodology, results, learning material
reports/samples/            generated PDF/Excel reports, cleaned data, cleaning logs
screenshots/                UI screenshots (Playwright)
scripts/                    evaluation, benchmark, seeding, sample reports, SQL check, screenshots
tests/                      pytest suite
```

## Documentation

| Document | Contents |
|---|---|
| [BUSINESS_REQUIREMENTS.md](docs/BUSINESS_REQUIREMENTS.md) | BRD: problem, stakeholders, requirements, assumptions, acceptance criteria |
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | components, data flow, ERD, security, deployment, scaling |
| [TECH_STACK.md](docs/TECH_STACK.md) | each technology choice, the alternatives and trade-offs |
| [SCORING_METHODOLOGY.md](docs/SCORING_METHODOLOGY.md) | formulas, worked example, bands, gate, severity model |
| [RULES_REFERENCE.md](docs/RULES_REFERENCE.md) | YAML rule syntax and expression language |
| [DATA_DICTIONARY.md](docs/DATA_DICTIONARY.md) | sample datasets, injected defects, database tables |
| [PHASE_LOG.md](docs/PHASE_LOG.md) | roadmap and the 11 delivery phases: what was built, tested, learned |
| [TESTING.md](docs/TESTING.md) · [SECURITY.md](docs/SECURITY.md) | test strategy · threat model and controls |
| [RESULTS.md](docs/RESULTS.md) | measured outcomes and limitations |
| [BUSINESS_CASE.md](docs/BUSINESS_CASE.md) | executive summary and business case |
| [LEARNING_GUIDE.md](docs/LEARNING_GUIDE.md) | technical walkthrough of every component |
| [INTERVIEW_PREP.md](docs/INTERVIEW_PREP.md) · [PRESENTATION_SCRIPT.md](docs/PRESENTATION_SCRIPT.md) · [CV_LINKEDIN.md](docs/CV_LINKEDIN.md) | career material |

## Licence

MIT. All datasets are synthetic: names, e-mails and IDs are generated and do not describe real people.
