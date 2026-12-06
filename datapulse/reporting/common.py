"""Shared report content: the executive narrative is generated from computed results only."""

from __future__ import annotations

from ..engine import AssessmentResult

SEVERITY_COLORS = {"Critical": "#dc3c3d", "High": "#f18a59", "Medium": "#fbb315", "Low": "#9c9c9c"}
BRAND = "#1b64be"


def executive_summary(result: AssessmentResult) -> list[str]:
    sc = result.scorecard
    sev = result.severity_counts()
    assessed = {d: ds for d, ds in sc.dimensions.items() if ds.assessed}
    weakest = sorted(assessed.values(), key=lambda d: d.score)[:2]
    not_assessed = [d for d, ds in sc.dimensions.items() if not ds.assessed]
    scored = [i for i in result.issues if i.scored]
    paras = [
        f"The dataset '{result.dataset_name}' ({result.n_rows:,} records, {result.n_cols} columns) achieved an overall "
        f"data quality score of {sc.overall:.2f} out of 100, rated {sc.band}."
        + (
            f" The score alone corresponds to '{sc.raw_band}', but the rating is capped because "
            f"{sev['Critical']} critical issue(s) make the data unfit for use until resolved."
            if sc.gated
            else ""
        ),
        f"{result.clean_record_rate:.2f}% of records have no confirmed quality issue. The assessment produced "
        f"{len(result.issues)} findings: {sev['Critical']} critical, {sev['High']} high, {sev['Medium']} medium and "
        f"{sev['Low']} low; {len(result.issues) - len(scored)} of them are suspected anomalies or informational notes "
        "that do not affect the score.",
        "The weakest dimensions are "
        + " and ".join(f"{d.dimension} ({d.score:.2f})" for d in weakest)
        + "."
        + (
            f" {', '.join(n.title() for n in not_assessed)} could not be assessed because no reference data or "
            "rule was configured; this is reported as 'not assessed', not as a pass."
            if not_assessed
            else ""
        ),
    ]
    if scored:
        top = scored[:3]
        paras.append(
            "Priority actions: "
            + "; ".join(
                f"({n}) {i.title} - {i.affected_count:,} rows ({i.affected_pct:.2f}%)"
                for n, i in enumerate(top, 1)
            )
            + "."
        )
    return paras


METHODOLOGY = [
    "Each dimension score is a pass rate: 100 x (1 - failed units / evaluated units). Units are cells or rows; a unit "
    "failing several checks of the same dimension counts once.",
    "Overall score = weighted mean of assessed dimension scores; weights of dimensions that could not be assessed "
    "are redistributed proportionally.",
    "Bands: Excellent >= 99, Good >= 95, Fair >= 90, Poor < 90 (tolerated defect rates of 1%, 5% and 10%). If any "
    "Critical issue exists, the band is capped at Fair (critical-issue gate).",
    "Severity points = defect base (0-5) + column criticality (-1..+1) + prevalence (-1..+2); Critical >= 6, "
    "High 4-5, Medium 2-3, Low <= 1. Unconfirmed findings are capped at High.",
    "Anomalies (Tukey far-out fences, sentinel detection, Isolation Forest) and drift alerts (PSI) are suspected "
    "issues: they are reported for review but do not reduce the score.",
    "Accuracy is only measured against trusted reference data; timeliness only when a freshness rule exists.",
]
