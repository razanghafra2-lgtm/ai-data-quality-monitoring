# CV and LinkedIn Text

All figures are measured results from this repository (`docs/RESULTS.md`). Keep the "synthetic data" qualifier when quoting detection numbers.

## CV entry (project section)

**DataPulse — AI-Powered Data Quality Monitoring Platform** · Python, pandas, scikit-learn, Streamlit, SQLAlchemy, Claude API
- Built an end-to-end data-quality platform: secure CSV/Excel ingestion, semantic profiling, 25+ checks across six DAMA dimensions, a YAML rule engine with an AST-sandboxed expression language, transparent scoring, and severity-based prioritisation.
- Detected 61 of 62 injected defect types (precision ≥ 0.99, recall ≥ 0.99) on four synthetic business datasets with ground-truth labels; with no configuration, zero false alarms on labelled defects (precision 1.0).
- Added statistical and ML anomaly detection (log-scale Tukey fences, Isolation Forest) and PSI drift monitoring; removed false drift alarms by storing the baseline's observed bin shares.
- Designed a grounded LLM assistant: PII-masked JSON context, a post-hoc numeric verifier, and a deterministic English/Arabic fallback when the API is unavailable.
- Validated on a real public dataset (112,260 Arabic municipal service reports, Saudi Open Data Portal): exposed and fixed three defects synthetic data could not reveal (title-row headers, Arabic labels collapsed by an ASCII-only regex engine, unshaped Arabic in PDFs), and flagged a mismatch between the catalogue's metadata and the data's actual period.
- Processed 1M rows in 45 s (4 vCPU); halved anomaly-stage time by removing a redundant model pass. 117 automated tests, 89 % coverage; PDF/Excel reporting; SQLite/PostgreSQL history with SQL analytics.

## Short version (one line)

Built an AI-powered data-quality platform (Python/Streamlit/scikit-learn/Claude) that found 61/62 injected defect types with ≥ 0.99 precision and recall, scales to 1M rows in 45 s, and explains every score; validated on 112k real Arabic open-data records.

## LinkedIn "Projects" description

**DataPulse — data quality you can trace.**
I built a platform that turns a raw CSV or Excel file into an auditable quality assessment: a 0–100 score across six standard dimensions, a prioritised list of issues with business explanations and fixes, safe cleaning on a copy, trend and drift monitoring, PDF/Excel reports, and an AI assistant (English/Arabic) that only answers from computed facts.

What I'm most proud of is measuring it honestly rather than demoing it. On four synthetic business datasets with 62 injected defect types, it detected 61 with precision and recall above 0.99. It raised zero false alarms without any configuration, scored defect-free data at exactly 100, and processed a million rows in 45 seconds. The measurements also exposed real bugs (an export that corrupted phone numbers, non-deterministic history), each now fixed and covered by a test.

Then I ran it on a real public file: 112,260 Riyadh Municipality service reports from the Saudi Open Data Portal. It assessed the file in under two seconds and, more usefully, broke in three ways my synthetic data never could: a title row above the header, Arabic category labels that collapsed to empty strings because of an ASCII-only regex engine, and Arabic printed backwards in the PDF. All three are fixed and tested. It also showed that the catalogue's stated time period didn't match the dates in the file.

Stack: Python · pandas · NumPy · scikit-learn · Streamlit · Plotly · SQLAlchemy · SQLite/PostgreSQL · ReportLab · Anthropic Claude API · pytest · Playwright.

## LinkedIn headline / skills to tag

Data Quality · Data Governance · Data Engineering · Anomaly Detection · Python · pandas · scikit-learn · Streamlit · SQL · LLM Applications · Data Profiling
