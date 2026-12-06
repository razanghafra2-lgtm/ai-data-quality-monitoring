# Measured Results

Every number here was produced by a script in this repository on the final code (Python 3.13, 4 vCPU, x86_64). Raw outputs are in `docs/results/`. Nothing here is estimated or projected.

## 1. Detection accuracy vs injected ground truth

`python scripts/evaluate_detection.py`. Each of the 62 labelled defect types is compared row by row with what the engine flagged for the same check and column.

| Dataset | Rows | Mode | Defect types | Fully detected | Micro precision | Micro recall | Score | Band | Runtime (s) |
|---|---|---|---|---|---|---|---|---|---|
| customers | 5,100 | configured | 26 | 26 | 0.9955 | 1.0000 | 97.97 | Fair (gated; raw Good) | 0.68 |
| sales_transactions | 20,300 | configured | 15 | 15 | 1.0000 | 1.0000 | 99.21 | Fair (gated; raw Excellent) | 2.64 |
| employees | 1,212 | configured | 12 | 12 | 1.0000 | 1.0000 | 99.49 | Excellent | 0.40 |
| product_inventory | 500 | configured | 9 | 8 | 1.0000 | 0.9919 | 98.78 | Fair (gated) | 0.52 |
| customers | 5,100 | auto | 26 | 22 | 1.0000 | 0.7981 | 98.57 | Good | 0.56 |
| sales_transactions | 20,300 | auto | 15 | 9 | 1.0000 | 0.6803 | 99.37 | Excellent | 1.97 |
| employees | 1,212 | auto | 12 | 7 | 1.0000 | 0.6311 | 97.56 | Good | 0.44 |
| product_inventory | 500 | auto | 9 | 3 | 1.0000 | 0.4634 | 99.60 | Fair | 0.44 |

**Reading it.**
- *Configured* (business rules + reference data): 61 of 62 defect types fully detected. The two imperfections are explained in §7 (limitations 3 and 4).
- *Auto* (a raw upload with no rules) never raised a false alarm on a labelled type (precision 1.0). The defects it misses can't be detected without business knowledge: whether a ship date may precede an order date, which customer IDs exist, what the master price is. This is the measured value of configuring rules: +20 to +53 recall points.
- Auto-mode scores are *higher* for three datasets: the platform cannot penalise what it cannot check. That is the reason accuracy and timeliness show "Not assessed" instead of 100.

## 2. False-alarm baseline on defect-free data

The same generators with `error_scale=0`, assessed with the full business rules and reference data:

| Dataset | Rows | Score | Scored issues | Unscored review items |
|---|---|---|---|---|
| customers | 5,000 | 100.00 | 0 | 0 |
| employees | 1,200 | 100.00 | 0 | 0 |
| product_inventory | 500 | 100.00 | 0 | 1 (Isolation Forest, 1 % by construction) |
| sales_transactions | 20,000 | 100.00 | 0 | 3 (Isolation Forest 200 rows; Tukey far-out on total_amount 5 and quantity 3) |

Clean data scores 100 with no scored issues. The unscored items show that the anomaly layer always proposes the most unusual records for review. That is why it never affects the score (see §7, limitation 5).

## 3. Cleaning effect

`python scripts/build_sample_reports.py` → `reports/samples/summary.json`. The default plan was used: risky operations (key de-duplication, typo merges) left off.

| Dataset | Score before → after | Clean-record rate | Rows | Cells changed | Rows flagged |
|---|---|---|---|---|---|
| customers | 97.97 → 98.66 | 59.1 % → 75.0 % | 5,100 → 5,000 | 6,114 | 725 |
| sales_transactions | 99.21 → 99.52 | 80.18 % → 87.74 % | 20,300 → 20,000 | 1,566 | 1,571 |

The band stays **Fair** after cleaning because the gate still finds one Critical issue in each dataset. Customers still has 50 duplicate e-mails and sales still has 200 orphan customer references. Fixing them needs a human decision (which customer record survives, or a correction in the source system). The platform will not make that decision automatically. The exported cleaned CSV, read back from disk, scores the same as the in-memory result (98.66). This is covered by a regression test.

## 4. Performance

`python scripts/benchmark.py 100000 500000 1000000`. The sales dataset (13 columns, business rules, reference data, Isolation Forest) is tiled to N rows, and each size runs in a fresh process.

| Rows | CSV (MB) | Load (s) | Assess (s) | Total (s) | Rows/s | Peak RSS (MB) |
|---|---|---|---|---|---|---|
| 100,000 | 12.4 | 0.42 | 5.15 | 5.57 | 17,961 | 428 |
| 500,000 | 62.1 | 1.92 | 19.77 | 21.69 | 23,052 | 1,006 |
| 1,000,000 | 124.1 | 4.39 | 40.16 | 44.55 | 22,445 | 1,754 |

At 1M rows the stages take: profiling about 15 s, anomaly 10 s, validity 5 s, others under 4 s each. An optimisation found while benchmarking (Isolation Forest was scoring every row twice) cut the anomaly stage from 20.0 s to 10.2 s and the total from 53.7 s to 44.6 s.

Other timings: PDF + Excel report about 0.1 s each; demo seeding (16 assessments + 2 cleaning runs) a few seconds.

## 5. Tests

`pytest`: **117 passed** in about 50 s, **89 %** line coverage (`docs/results/test_report.txt`). Per-file breakdown in `TESTING.md`.

## 6. First real-world file (municipal service reports, Arabic)

An Excel export of 112,260 municipal service reports (July–September 2026; report type, neighbourhood, processing hours, peak-time window, date, repeat flag; no personal data), assessed in automatic mode without business rules.

**Source (public open data):** Riyadh Municipality (أمانة منطقة الرياض), *Predictive alerts movement for the Third quarter of 2026* (حركة البلاغات التنبؤية الربع الثالث من العام 2026م), Saudi Open Data Portal, dataset `fc801b78-2d35-496a-a334-bdcbd2ef3f12`, resource `Reports.xlsx` (v1, published 2026-10-19). <https://open.data.gov.sa>

**Metadata checks (by hand, against the portal's API record):**
- The catalogue's `timePeriod` is `2026-10-01 – 2026-10-31`, but every report date in the file falls between 2026-07-01 and 2026-09-30, which matches the title ("third quarter"). The metadata period is inconsistent with the data.
- The catalogue lists a column `الموقع`, while the file's column is `اسم الموقع`. All column names in the file end with a trailing space.

| | Before fixes | After fixes |
|---|---|---|
| Header detected | No: the title row "مجموعة حركة البلاغات التنبؤية" was read as the header | Yes: title row skipped automatically |
| Consistency | 61.75: every Arabic label in a column was treated as a "spelling variant" of every other | 100.00 |
| Overall | 91.88 (Fair) | **99.05 (Excellent)**, clean-record rate 91.16 %, runtime 1.7 s |

Remaining findings: 5,405 exact duplicate rows (4.81 %), 980 missing processing times (0.87 %), and review items (6,743 far-out processing times, maximum 2,336 h; skewness 5.1; 361 possible typos in report types).

**What the real file taught (three defects that synthetic English data could not reveal):**
1. **Title rows above the header**, which are common in government and ERP exports. Added automatic header-row detection for CSV and XLSX.
2. **Arabic category labels all collapsed to the same key.** pandas 3 runs `.str` regexes on PyArrow's RE2 engine, where `\w` is ASCII-only, so every Arabic letter was stripped. Normalisation now uses Python's Unicode-aware `re`.
3. **Arabic in the PDF printed as disconnected letters in reverse order.** Text is now shaped with `arabic-reshaper` + `python-bidi`.

Each has a regression test, and the tests for 2 and 3 fail on the previous code.

**Interpretation caveat:** the file has no report ID. Two genuinely separate reports with the same type, neighbourhood, hours, time window and date are indistinguishable from a duplicate, so the 5,405 "exact duplicates" need confirmation from the data owner before anything is removed.

## 7. Limitations (honest list)

| # | Limitation | Evidence / impact | Mitigation or next step |
|---|---|---|---|
| 1 | **The live LLM path has not been run against the API** (no key during development) | Request construction, refusal handling and error fallback are tested with a mocked client only | Run a small evaluation with a key: the grounding-warning rate and answer quality on the standard questions |
| 2 | Results come from **synthetic data whose defects were designed by the same author as the checks** | Precision and recall are therefore an upper bound for these defect types, not a claim about arbitrary real data | Validate on a real, manually labelled extract |
| 3 | One injected outlier missed: a `list_price` 60× too high stays inside the log-scale Tukey fences | product_inventory recall 4/5 for that label | A cross-column ratio rule (`list_price / unit_cost`) or a reference price catches it; univariate methods cannot |
| 4 | 12 e-mail duplicates counted as false positives | They are placeholder e-mails that genuinely collide after injection, so they are real duplicates the generator did not label | Kept as-is: the platform is right, the label is incomplete |
| 5 | Anomaly findings always appear (Isolation Forest flags its contamination share) | Visible on clean data in §2 | Unscored and labelled "review"; contamination (1 %) is a code-level parameter in `anomaly.py`, not yet exposed in the UI |
| 6 | Isolation Forest needs ≥ 2 numeric columns (customers has 1) | No multivariate check on customers | Univariate checks still run |
| 7 | Memory is about 14× the CSV size (raw strings as Python objects) | 1.75 GB at 1M rows | Arrow string dtype / Polars for larger files |
| 8 | Arabic covers the UI and the offline assistant's intents; **issue titles, descriptions and report templates are in English** (Arabic data values print correctly) | Mixed-language screens in Arabic mode; long lines mixing Arabic and English may wrap imperfectly in the PDF | Translate the remediation knowledge base and report templates |
| 9 | No authentication; workspaces are per browser session | See `SECURITY.md` | SSO in front of the app; workspace = team |
| 10 | SQLite for a single node | Concurrent writers are serialised | PostgreSQL via `DATAPULSE_DATABASE_URL` |
| 11 | Default weights, bands and severity points are documented judgements, not empirically calibrated | They change the headline number | All are configurable and stored with each assessment |
