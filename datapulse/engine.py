"""Assessment orchestration: raw data -> profile -> rules -> checks -> scores -> prioritised issues.

┌────────┐   ┌─────────┐   ┌───────┐   ┌────────┐   ┌──────────┐   ┌──────────┐
│ ingest ├──►│ profile ├──►│ rules ├──►│ checks ├──►│ severity ├──►│ scoring  │
└────────┘   └─────────┘   └───────┘   └────────┘   └──────────┘   └──────────┘
                               ▲             │ anomalies (stats + ML), drift
                        user YAML / UI       ▼
                                         Issue list + Ledger
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

import pandas as pd

from . import anomaly, monitoring
from .checks import accuracy_timeliness, completeness, consistency, uniqueness, validity
from .checks.base import CheckContext, Issue, Ledger
from .logging_setup import get_logger
from .profiling import DatasetProfile, profile_dataset
from .recommendations import prioritise
from .rules import RuleSet, merge, suggest_rules, validate_ruleset
from .scoring import ScoreCard, compute

log = get_logger("engine")


@dataclass
class AssessmentResult:
    dataset_name: str
    n_rows: int
    n_cols: int
    profile: DatasetProfile
    rules: RuleSet
    issues: list[Issue]
    scorecard: ScoreCard
    as_of: pd.Timestamp
    created_at: datetime
    timings: dict[str, float] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)  # skipped checks, rule problems
    references_used: list[str] = field(default_factory=list)

    @property
    def scored_issues(self) -> list[Issue]:
        return [i for i in self.issues if i.scored]

    @property
    def clean_record_rate(self) -> float:
        """% of rows not touched by any *scored* issue - "records usable as-is"."""
        import numpy as np

        touched = np.zeros(self.n_rows, dtype=bool)
        for i in self.scored_issues:
            touched[i.row_index] = True
        return round(100.0 * (1 - touched.mean()), 2) if self.n_rows else 0.0

    def severity_counts(self) -> dict[str, int]:
        out = {"Critical": 0, "High": 0, "Medium": 0, "Low": 0}
        for i in self.issues:
            out[i.severity] = out.get(i.severity, 0) + 1
        return out

    def column_summary(self) -> pd.DataFrame:
        """One row per column: type, missing %, number of issues, worst severity, affected cells."""
        rank = {"Critical": 4, "High": 3, "Medium": 2, "Low": 1, "": 0}
        rows = []
        for col, cp in self.profile.columns.items():
            col_issues = [i for i in self.issues if i.column == col]
            worst = max((i.severity for i in col_issues), key=lambda s: rank[s], default="")
            affected = sum(i.affected_count for i in col_issues if i.scored)
            rows.append(
                {
                    "column": col,
                    "type": cp.semantic_type,
                    "missing_pct": round(cp.missing_pct, 2),
                    "unique_values": cp.n_unique,
                    "issues": len(col_issues),
                    "worst_severity": worst or "None",
                    "affected_cells": affected,
                    "problem_score": round(
                        sum(rank[i.severity] * (1 + i.affected_pct / 10) for i in col_issues), 2
                    ),
                }
            )
        return pd.DataFrame(rows).sort_values("problem_score", ascending=False, ignore_index=True)

    def issues_frame(self) -> pd.DataFrame:
        cols = [
            "severity",
            "title",
            "dimension",
            "column",
            "affected_count",
            "affected_pct",
            "detection",
            "scored",
            "needs_business_context",
            "description",
            "recommendation",
            "check",
            "id",
        ]
        if not self.issues:
            return pd.DataFrame(columns=cols)
        return pd.DataFrame([i.to_dict() for i in self.issues])[cols]


def assess(
    raw: pd.DataFrame,
    dataset_name: str = "dataset",
    user_rules: RuleSet | None = None,
    references: dict[str, pd.DataFrame] | None = None,
    as_of: str | pd.Timestamp | None = None,
    weights: dict[str, float] | None = None,
    previous_columns: dict | None = None,
    enable_ml: bool = True,
) -> AssessmentResult:
    t0 = time.perf_counter()
    timings: dict[str, float] = {}
    references = references or {}
    raw = raw.reset_index(drop=True)

    type_overrides, date_opts = {}, {}
    if user_rules:
        for c, r in user_rules.columns.items():
            if r.type in ("integer", "float", "date", "email", "phone", "categorical"):
                type_overrides[c] = r.type
            if r.dayfirst is not None:
                date_opts[c] = r.dayfirst
    profile = profile_dataset(raw, type_overrides, date_opts)
    timings["profile"] = time.perf_counter() - t0

    rules = merge(suggest_rules(profile, dataset_name), user_rules)
    notes = validate_ruleset(rules, list(raw.columns))
    as_of_ts = pd.Timestamp(
        as_of
        or (user_rules.as_of if user_rules and user_rules.as_of else None)
        or pd.Timestamp.now().normalize()
    )

    ctx = CheckContext(
        raw=raw, profile=profile, rules=rules, references=references, as_of=as_of_ts, ledger=Ledger(len(raw))
    )
    for name, fn in [
        ("completeness", completeness.run),
        ("uniqueness", uniqueness.run),
        ("validity", validity.run),
        ("consistency", consistency.run),
        ("accuracy", accuracy_timeliness.run_accuracy),
        ("timeliness", accuracy_timeliness.run_timeliness),
    ]:
        t = time.perf_counter()
        try:
            fn(ctx)
        except Exception as exc:  # one failing check must not kill the assessment
            log.exception("Check group %s failed", name)
            ctx.errors.append(f"{name.title()} checks failed: {type(exc).__name__}: {exc}")
        timings[name] = time.perf_counter() - t
    t = time.perf_counter()
    try:
        if enable_ml:
            anomaly.run(ctx)
        monitoring.run(ctx, previous_columns)
    except Exception as exc:
        log.exception("Anomaly detection failed")
        ctx.errors.append(f"Anomaly detection failed: {type(exc).__name__}: {exc}")
    timings["anomaly"] = time.perf_counter() - t

    issues = prioritise(ctx.issues)
    n_critical = sum(1 for i in issues if i.severity == "Critical")
    scorecard = compute(ctx.ledger, n_critical, weights)
    timings["total"] = time.perf_counter() - t0
    log.info(
        "Assessed '%s' rows=%d issues=%d score=%s in %.2fs",
        dataset_name,
        len(raw),
        len(issues),
        scorecard.overall,
        timings["total"],
    )
    return AssessmentResult(
        dataset_name=dataset_name,
        n_rows=len(raw),
        n_cols=raw.shape[1],
        profile=profile,
        rules=rules,
        issues=issues,
        scorecard=scorecard,
        as_of=as_of_ts,
        created_at=datetime.now(UTC),
        timings=timings,
        notes=notes + ctx.errors,
        references_used=sorted(k for k in references if k in rules.referenced_datasets()),
    )
