# Executive Summary and Business Case

## Executive summary

**Problem.** Business decisions run on spreadsheet and CSV extracts that nobody checks systematically. Duplicate customers, orders shipped before they were placed, and prices that differ from the master list reach dashboards unnoticed. Today's quality checks are manual and inconsistent, nobody can audit them, and they cannot show whether things are improving.

**Solution.** DataPulse turns a file into an auditable quality assessment in seconds:

- one **0–100 score** with a clear meaning ("97.97 % of checked units passed"), broken down into six standard dimensions;
- a **prioritised issue list** that says which rows, why it matters, and how to fix it;
- **safe cleaning**: nothing is deleted silently, and the original is never changed;
- **monitoring** of score trends and distribution drift;
- **reports** for management and an **AI assistant** that answers only from the computed facts.

**Evidence (measured, not projected).** With business rules configured, DataPulse found 61 of 62 injected defect types across four business datasets, with precision ≥ 0.995 and recall ≥ 0.99. Without any configuration it raised no false alarms on those labelled defects (precision 1.0), and it scored defect-free data at exactly 100. It assessed 1 million rows in 45 seconds. Cleaning the customer file raised the share of directly usable records from 59 % to 75 % while leaving the decisions that need judgement to people. Details: `RESULTS.md`.

**Ask.** Pilot on two real operational extracts (e.g. CRM customers and ERP order lines) with their data owners. Success criteria are listed below.

## Value drivers

| Driver | Mechanism in DataPulse | How to measure it in a pilot |
|---|---|---|
| Less analyst time on manual checks | Automated profiling, checks and reports replace ad-hoc spreadsheet review | Hours per extract before vs after (time study) |
| Fewer wrong decisions and reports | Duplicates, orphan references and rule violations are caught before publication | Number of report corrections or restatements per quarter |
| Faster root-cause fixes | Each issue names the column, rows, reason and fix; the Pareto query shows which checks cause most defects | Days from detection to fix in the source system |
| Lower operational cost | Valid contacts (e-mail/phone), correct prices, no double shipments | Bounce rate, billing disputes, duplicate shipments |
| Governance and audit | Stored history, documented formulas, rule files under version control | Audit findings related to data quality |
| Early warning | PSI drift and null-rate alerts between loads | Incidents caught before vs after reaching consumers |

## Cost-benefit framework

DataPulse does not claim a monetary ROI. That depends on an organisation's volumes and costs, and inventing them would contradict the platform's own rule against unsupported numbers. Use this model with your own inputs:

```
Annual benefit ≈ (hours saved per extract × extracts per year × loaded hourly cost)
               + (defects prevented per year × average cost per defect reaching production)
Annual cost    ≈ hosting + LLM usage (optional) + admin time to maintain rules
```

The pilot (below) produces the missing inputs: hours saved and defects caught.

## Pilot plan (6 weeks)

| Week | Activity | Output |
|---|---|---|
| 1 | Select 2 extracts with data owners; collect existing business rules | Rule files (YAML) and reference lists |
| 2 | Baseline assessment; owners label a sample of 200 flagged rows as true/false | Real-data precision; baseline score |
| 3–4 | Fix the top 5 issues at source; re-assess each load | Score and clean-record trend |
| 5 | Time study: manual check vs DataPulse | Hours saved per extract |
| 6 | Review and decision | Go/no-go against the success criteria |

**Success criteria:** precision ≥ 0.90 on owner-labelled flags · ≥ 50 % reduction in manual checking time · at least one critical issue found that the existing process missed · no data owner disputes the score calculation.

## Risks

| Risk | Mitigation |
|---|---|
| Scores are misread as a guarantee | "Not assessed" dimensions, the critical gate and the methodology page show what was and wasn't measured |
| Rules go stale | Rules are versioned files; the history shows when a rule change moves the score |
| Privacy (LLM) | Aggregates only, PII masked, offline mode available, `DATAPULSE_DISABLE_LLM=1` |
| Adoption | The executive view needs no training; the rules editor starts from auto-suggested rules |
