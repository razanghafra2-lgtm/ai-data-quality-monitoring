# Scoring Methodology

The score has to be something a business user can recompute by hand from the counts on screen. The formulas below are implemented in `datapulse/scoring.py` and `datapulse/recommendations.py` and unit-tested against hand calculations in `tests/test_scoring.py`.

## 1. Dimension scores: pass rates

For each dimension *d*:

$$S_d = 100 \times \left(1 - \frac{F_d}{E_d}\right)$$

*E_d* is the number of **units evaluated** and *F_d* the number that **failed**. A unit is a cell for column-level checks and a row for row-level checks (duplicates, row rules, referential integrity, freshness). Failures are de-duplicated per unit: a cell that fails two validity checks counts once.

| Dimension | Units evaluated | A unit fails when… | Needs |
|---|---|---|---|
| Completeness | rows × scored columns (optional columns excluded) | null, empty, or a placeholder token ("N/A", "-", "null", "unknown", …) | nothing |
| Validity | non-missing cells in columns with a type/format/range/domain rule | wrong type, bad e-mail/phone/pattern, out of range, future date, value not in the allowed list or reference domain | auto rules; better with configured rules |
| Uniqueness | rows | the row is a redundant copy (exact duplicate beyond the first) or repeats a key | key candidates are auto-detected; better with a declared key |
| Consistency | cells (formats, variants, whitespace) or rows (row rules, foreign keys) | casing/spelling variant of a valid category, mixed date format, stray spaces, a violated cross-column rule, an orphan reference | auto for formats; rules/reference data for the rest |
| Accuracy | values that could be matched to a trusted reference | the value differs from the reference beyond the tolerance | **reference data** — otherwise *Not assessed* |
| Timeliness | rows with a valid timestamp | older than the freshness SLA | a freshness rule — otherwise *Not assessed* |

**Why pass rates?** They follow the ratio measures of ISO/IEC 25024 and the DAMA-DMBOK dimension definitions, and they read as "*x* % of what we could check passed". That is a sentence a data owner can verify, and they need no tuning. Alternatives considered: penalty-point systems are arbitrary and hard to explain; scores that compress counts (e.g. log) hide magnitude.

**Why "Not assessed" rather than 100?** If no reference data exists, nobody has shown the values are accurate. Reporting 100 would claim something that was never measured.

## 2. Overall score: renormalised weighted mean

$$\text{Overall} = \frac{\sum_{d \in A} w_d \, S_d}{\sum_{d \in A} w_d}$$

*A* is the set of **assessed** dimensions. Default weights (configurable on the *Rules & Scoring* page and stored with each assessment): completeness 0.25, validity 0.25, uniqueness 0.15, consistency 0.15, accuracy 0.10, timeliness 0.10. These defaults are a documented judgement, not a standard; see assumption 5 in `BUSINESS_REQUIREMENTS.md`.

### Worked example: `customers.csv` (5,100 rows, business rules configured, no accuracy reference)

| Dimension | Passed / evaluated | Score | Weight | Effective weight | Points |
|---|---|---|---|---|---|
| Completeness | 60,386 / 61,200 | 98.67 | 0.25 | 0.25 / 0.90 = 0.278 | 27.41 |
| Validity | 44,781 / 45,241 | 98.98 | 0.25 | 0.278 | 27.49 |
| Uniqueness | 4,902 / 5,100 | 96.12 | 0.15 | 0.167 | 16.02 |
| Consistency | 69,801 / 70,534 | 98.96 | 0.15 | 0.167 | 16.49 |
| Accuracy | — | Not assessed | 0.10 | 0 | — |
| Timeliness | 4,845 / 5,100 | 95.00 | 0.10 | 0.111 | 10.56 |
| **Overall** | | | | | **97.97** |

The uniqueness failures are 198 rows: 100 exact copies beyond the first plus 98 rows that repeat a customer ID or e-mail. Every figure in the table is shown on the Methodology page and in the PDF report.

## 3. Bands and the critical-issue gate

| Band | Score | Meaning as a defect rate |
|---|---|---|
| Excellent | ≥ 99 | ≤ 1 % of checked units defective |
| Good | ≥ 95 | ≤ 5 % |
| Fair | ≥ 90 | ≤ 10 % |
| Poor | < 90 | > 10 % |

**Why not 90/75/60?** Pass rates cluster near 100 because most cells of most columns are fine. With school-grade bands almost every dataset would be "Excellent" and the band would carry no information. Defect-rate thresholds match how data contracts and SLAs are written ("≤ 1 % invalid").

**Gate.** An average can hide a show-stopper: duplicate keys in 1 % of rows still average to about 99 %, yet they break every join. If any **confirmed Critical** issue exists, the *band* is capped at **Fair** and the reason is printed. The numeric score is not changed, so it stays auditable. In the example, the raw band is Good and the 58 duplicate e-mails (Critical) cap it at Fair.

## 4. Severity and priority

```
points = base(check) + criticality(column) + prevalence(affected %)

base         0 informational … 5 breaks identity/joins (duplicate_key, referential_integrity)
criticality  +1 high (keys, required, configured as high) · 0 medium · −1 low
prevalence   +2 if ≥ 20 % · +1 if ≥ 5 % · 0 if ≥ 1 % · −1 if < 1 %

Critical ≥ 6 · High 4–5 · Medium 2–3 · Low ≤ 1
```

- **Unconfirmed findings** (anomalies, drift, heuristics marked "needs business context") are capped at High. The platform does not call something critical when it cannot prove it.
- **Priority** = severity rank × 1000 + affected %. A Critical issue on 1 % of rows is fixed before a Medium issue on 30 %, and within a severity level the broader issue goes first.

Examples from the customers run:

| Issue | Base | Criticality | Prevalence | Points | Severity |
|---|---|---|---|---|---|
| Duplicate e-mail (58 rows, 1.14 %) | 5 | +1 | 0 | 6 | Critical |
| Duplicate customer_id (40 rows, 0.78 %) | 5 | +1 | −1 | 5 | High |
| Mixed date formats in signup_date (6.04 %) | 2 | 0 | +1 | 3 | Medium |

The additive design was chosen over a learned model because it is explainable in one line, can be tuned per organisation (`BASE` in `recommendations.py`), and there is no labelled "true severity" data to learn from.

## 5. Complementary KPI: clean-record rate

The share of rows that have **no confirmed (scored) issue**: 59.1 % for customers, rising to 75.0 % after cleaning. This is the number a business user feels ("how many records can I use as-is?"). It is much lower than the score because defects spread across different rows.

## 6. What is not scored, and why

| Finding | Reason |
|---|---|
| Univariate outliers, sentinel spikes, Isolation Forest anomalies | An extreme value may be real. They are listed for review and never lower the score on their own |
| Drift (PSI, null-rate change) | A change is not a defect; it may reflect a real business change |
| Skewness, constant or dominant columns | They describe the data's shape, not its quality |

## 7. Anomaly and drift methods (reference)

- **Tukey fences, k = 3** (far-out values), computed on log(x) when the data is positive and skewness > 1. On the raw scale an income distribution's natural tail would be flagged.
- **Sentinel spikes**: round extreme values (−1, 999, 999999, …) whose frequency is out of proportion to their neighbours.
- **Isolation Forest** (200 trees, contamination 1 %, RobustScaler, fitted on ≤ 50k sampled rows, sentinels removed first). It finds unusual *combinations* of values. Requires ≥ 2 numeric columns and ≥ 200 rows.
- **PSI**: $\sum (a_i - e_i)\ln(a_i / e_i)$ over the baseline's decile bins, using the baseline's *observed* bin shares (not the nominal 10 %, which avoids false alarms on discrete columns). Categorical PSI uses the top 30 categories plus `__other__`. Thresholds: < 0.10 stable (no alert), 0.10–0.25 moderate alert, ≥ 0.25 significant alert.
