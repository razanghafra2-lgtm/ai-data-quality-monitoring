"""Severity classification, prioritisation and remediation guidance.

Severity model (additive points - simple, explainable, tunable)
---------------------------------------------------------------
    points = base(check) + criticality(column) + prevalence(affected %)

    base:        how harmful the defect type is, 0 (informational) .. 5 (breaks identity/joins)
    criticality: +1 high (keys / required / configured as high), 0 medium, -1 low
    prevalence:  +2 if ≥ 20 %, +1 if ≥ 5 %, 0 if ≥ 1 %, -1 if < 1 %

    Critical ≥ 6   High 4-5   Medium 2-3   Low ≤ 1

Unconfirmed findings (anomalies, heuristics, monitoring) are capped at **High**:
the system should not declare a "critical" problem it cannot prove.

Priority (fix order) = severity rank × 1000 + affected % - a critical issue on 1 % of
rows is fixed before a medium issue on 30 % of rows; within a level, broader first.
"""
from __future__ import annotations

from .checks.base import Issue

BASE = {
    "duplicate_key": 5, "referential_integrity": 5, "empty_column": 3, "duplicate_rows": 3,
    "reference_mismatch": 3, "rule_violation": 3, "invalid_type": 3, "future_date": 2, "out_of_range": 3,
    "invalid_format": 2, "invalid_domain": 2, "missing_values": 2, "disguised_missing": 2,
    "mixed_date_format": 2, "category_variants": 1, "stale_record": 2, "whitespace": 1, "suspected_typo": 1,
    "sentinel_value": 3, "outlier_univariate": 2, "multivariate_anomaly": 1, "drift_distribution": 2,
    "drift_null_rate": 3, "sparse_rows": 1, "skewed_distribution": 0, "constant_column": 1, "dominant_value": 0,
}
INFORMATIONAL = {"skewed_distribution", "constant_column", "dominant_value"}
SEV_RANK = {"Critical": 4, "High": 3, "Medium": 2, "Low": 1}

KB: dict[str, dict] = {
    "missing_values": {
        "why": "Missing values bias aggregates (averages are computed on a subset), break mandatory processes "
               "(no e-mail = no campaign) and make ML models drop or mis-handle records.",
        "fix": "Fix at source first (make the field mandatory in the entry form / pipeline). For analysis: "
               "impute numeric fields with the median if skewed or the mean if symmetric, categorical fields with "
               "the mode or an explicit 'Unknown'; never impute identifiers or dates - flag them instead.",
        "op": "impute"},
    "disguised_missing": {
        "why": "Placeholders such as 'N/A' look like data, so they are counted as valid values, inflate category "
               "counts and evade null checks.",
        "fix": "Convert placeholder tokens to real nulls, then treat them as missing values.",
        "op": "normalize_missing"},
    "empty_column": {"why": "An empty column suggests a broken extraction or a deprecated field.",
                     "fix": "Confirm with the data owner; remove the column or repair the upstream mapping.",
                     "op": None},
    "duplicate_rows": {
        "why": "Exact duplicates double-count revenue, customers or events and inflate every KPI built on them.",
        "fix": "Remove exact copies (keep the first) and add an idempotent load / unique constraint upstream.",
        "op": "drop_duplicates"},
    "duplicate_key": {
        "why": "An identifier that maps to several different records breaks joins (row explosion), makes "
               "look-ups non-deterministic and usually means conflicting versions of the truth.",
        "fix": "Investigate each group; keep the most complete / most recent version (survivorship rule) and "
               "enforce a primary-key constraint in the source system.",
        "op": "dedupe_key"},
    "invalid_type": {
        "why": "Values of the wrong type are silently dropped or turned into nulls by downstream tools, so totals "
               "and date logic become wrong without any error.",
        "fix": "Convert values that can be parsed; set the rest to null and send them back to the data owner.",
        "op": "coerce_types"},
    "invalid_format": {
        "why": "Malformed contact details cause failed deliveries and bounce costs; malformed codes break "
               "matching with other systems.",
        "fix": "Standardise what can be repaired (case, separators); quarantine values that cannot, and add "
               "format validation at the point of entry.",
        "op": "standardize_format"},
    "out_of_range": {
        "why": "Impossible values (negative quantities, births before 1900) corrupt totals and indicate "
               "data-entry or unit errors.",
        "fix": "Confirm the business range with the owner; correct from source documents or null the value and "
               "flag the record.",
        "op": "quarantine"},
    "future_date": {"why": "Future-dated events are logically impossible and distort time-series analysis.",
                    "fix": "Check for year typos or wrong day/month order; correct or null and flag.",
                    "op": "quarantine"},
    "invalid_domain": {
        "why": "Values outside the agreed code list cannot be grouped or reported consistently.",
        "fix": "Map known aliases/typos to the official value (review the suggested mapping) and restrict the "
               "input to a drop-down list.",
        "op": "map_categories"},
    "category_variants": {
        "why": "'Gold', 'gold' and 'GOLD' are counted as three groups, fragmenting reports and segment sizes.",
        "fix": "Standardise to the canonical spelling using the suggested mapping.",
        "op": "map_categories"},
    "suspected_typo": {"why": "Rare near-identical labels are usually typos that split a category.",
                       "fix": "Review the suggested mapping with a domain expert before applying it.",
                       "op": "map_categories"},
    "whitespace": {"why": "Invisible spaces make 'Smith' ≠ 'Smith ', breaking joins, filters and de-duplication.",
                   "fix": "Trim leading/trailing whitespace on load.", "op": "trim"},
    "mixed_date_format": {
        "why": "Mixed formats are parsed inconsistently (03/04 = March 4 or April 3?), shifting events by months.",
        "fix": "Convert all dates to ISO 8601 (YYYY-MM-DD); confirm the day/month convention with the source.",
        "op": "standardize_dates"},
    "rule_violation": {
        "why": "Records that break business logic (shipping before ordering, totals that do not add up) "
               "indicate process failures and produce misleading KPIs.",
        "fix": "Route violating records to the data owner for correction; add the rule as a validation in the "
               "source application.",
        "op": "flag_rows"},
    "referential_integrity": {
        "why": "Orphan references point to entities that do not exist, so they disappear from joined reports "
               "(e.g. sales without a customer).",
        "fix": "Restore the missing master records or correct the foreign keys; enforce FK constraints.",
        "op": "flag_rows"},
    "reference_mismatch": {
        "why": "Values that disagree with the system of record (e.g. price vs. product master) directly cause "
               "financial misstatements.",
        "fix": "Reconcile against the reference; determine which system is authoritative and correct the other.",
        "op": "flag_rows"},
    "stale_record": {"why": "Outdated records lead to decisions based on information that is no longer true.",
                     "fix": "Trigger a re-verification campaign and set an update SLA monitored by this platform.",
                     "op": "flag_rows"},
    "sentinel_value": {"why": "Placeholder numbers like 999999 are treated as real values and wreck averages.",
                       "fix": "Replace sentinels with nulls (then impute or leave missing).",
                       "op": "replace_sentinels"},
    "outlier_univariate": {
        "why": "Extreme values may be data-entry errors (extra zeros, unit mix-ups) and dominate means and models.",
        "fix": "Verify against source. If erroneous, correct; if genuine, keep but use robust statistics. "
               "The platform flags rather than deletes them by default.",
        "op": "flag_outliers"},
    "multivariate_anomaly": {"why": "Unusual combinations can reveal fraud, process errors or data-entry mistakes.",
                             "fix": "Review the highest-scoring records manually; they are a ranked worklist, "
                                    "not confirmed errors.", "op": None},
    "skewed_distribution": {"why": "Means are misleading for skewed data.",
                            "fix": "Report medians; use log transforms for modelling.", "op": None},
    "constant_column": {"why": "A column with one value adds no information.",
                        "fix": "Confirm whether it is a default; drop it from analysis.", "op": None},
    "dominant_value": {"why": "A dominant value is often a system default masking missing data.",
                       "fix": "Check whether the dominant value is a default.", "op": None},
    "drift_null_rate": {"why": "A sudden change in missing values usually signals a pipeline break.",
                        "fix": "Check the upstream extraction and field mappings for the affected load.", "op": None},
    "drift_distribution": {"why": "Distribution shift can break models and dashboards calibrated on past data.",
                           "fix": "Confirm whether the shift has a business cause; otherwise investigate the feed.",
                           "op": None},
    "sparse_rows": {"why": "Mostly empty records are usually partial loads or test entries.",
                    "fix": "Review and remove junk records.", "op": None},
}


def _prevalence_points(pct: float) -> int:
    if pct >= 20:
        return 2
    if pct >= 5:
        return 1
    if pct >= 1:
        return 0
    return -1


def classify(issue: Issue) -> Issue:
    crit = {"high": 1, "medium": 0, "low": -1}.get(issue.criticality, 0)
    pts = BASE.get(issue.check, 1) + crit + _prevalence_points(issue.affected_pct)
    if issue.check in INFORMATIONAL:
        sev = "Low"
    elif pts >= 6:
        sev = "Critical"
    elif pts >= 4:
        sev = "High"
    elif pts >= 2:
        sev = "Medium"
    else:
        sev = "Low"
    if sev == "Critical" and (not issue.scored or issue.needs_business_context):
        sev = "High"
    issue.severity, issue.severity_points = sev, pts
    issue.priority = SEV_RANK[sev] * 1000 + min(issue.affected_pct, 100) + (5 if issue.scored else 0)
    kb = KB.get(issue.check, {})
    issue.why_it_matters = kb.get("why", "")
    issue.recommendation = kb.get("fix", "")
    issue.fix_operation = kb.get("op")
    return issue


def prioritise(issues: list[Issue]) -> list[Issue]:
    for i in issues:
        classify(i)
    return sorted(issues, key=lambda i: (-i.priority, -i.affected_count))
