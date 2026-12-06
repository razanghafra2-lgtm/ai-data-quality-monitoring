"""Monitoring: compare the current profile with the previous assessment of the same dataset.

Population Stability Index (PSI)
--------------------------------
PSI measures how much a distribution shifted between a baseline (previous run) and
the current data, using the baseline's decile bins::

    PSI = Σ_i (a_i - e_i) · ln(a_i / e_i)

where e_i / a_i are the expected (baseline) and actual (current) shares in bin i.
Common credit-risk rules of thumb: < 0.10 stable, 0.10-0.25 moderate shift,
> 0.25 significant shift. For categorical columns the bins are the categories.
Drift is not necessarily an error (a promotion changes sales mix), so findings are
reported as unscored monitoring alerts.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .checks.base import CheckContext, Issue

EPS = 1e-4


def psi(expected: np.ndarray, actual: np.ndarray) -> float:
    e = np.clip(np.asarray(expected, float), EPS, None)
    a = np.clip(np.asarray(actual, float), EPS, None)
    e, a = e / e.sum(), a / a.sum()
    return float(np.sum((a - e) * np.log(a / e)))


def numeric_psi(bins: dict, current: pd.Series) -> float | None:
    """PSI over the baseline's decile bins, using the baseline's *observed* share per bin."""
    inner = np.asarray(bins.get("edges", []), float)
    expected = np.asarray(bins.get("props", []), float)
    cur = current.dropna().to_numpy(float)
    if len(expected) < 2 or len(cur) == 0 or len(expected) != len(inner) + 1:
        return None
    actual = np.bincount(np.searchsorted(inner, cur, side="right"), minlength=len(inner) + 1)
    return psi(expected, actual)


def categorical_psi(prev_counts: dict, cur_counts: dict) -> float | None:
    """PSI over categories. Categories outside either side's stored top-30 fall into '__other__'."""
    keys = (set(prev_counts) & set(cur_counts)) - {"__other__"}
    if len(keys) < 2:
        return None

    def vec(counts):
        known = [counts.get(k, 0) for k in sorted(keys)]
        return np.array(known + [sum(counts.values()) - sum(known)], float)

    return psi(vec(prev_counts), vec(cur_counts))


def run(ctx: CheckContext, previous_columns: dict | None) -> None:
    if not previous_columns:
        return
    n = len(ctx.raw)
    for col, cp in ctx.profile.columns.items():
        prev = previous_columns.get(col)
        if not prev:
            continue
        dm = cp.missing_pct - float(prev.get("missing_pct", 0))
        if abs(dm) >= 5:
            ctx.add(
                Issue(
                    "drift_null_rate",
                    f"Missing-value rate changed in '{col}'",
                    "monitoring",
                    col,
                    n,
                    n,
                    detection="monitoring",
                    scored=False,
                    description=(
                        f"Missing values went from {prev.get('missing_pct', 0):.1f}% to "
                        f"{cp.missing_pct:.1f}% since the previous assessment ({dm:+.1f} pts). "
                        "A sudden change usually signals a broken upstream feed or a mapping change."
                    ),
                    evidence={"previous": prev.get("missing_pct"), "current": round(cp.missing_pct, 3)},
                ),
                column_level=True,
            )
        value = kind = None
        if (
            cp.semantic_type in ("integer", "float")
            and prev.get("numeric", {}).get("psi_bins")
            and col in ctx.typed
        ):
            value, kind = numeric_psi(prev["numeric"]["psi_bins"], ctx.typed[col]), "numeric"
        elif cp.semantic_type == "categorical" and prev.get("category_counts") and cp.category_counts:
            value, kind = categorical_psi(prev["category_counts"], cp.category_counts), "categorical"
        if value is not None and value >= 0.10:
            level = "significant" if value >= 0.25 else "moderate"
            ctx.add(
                Issue(
                    "drift_distribution",
                    f"Distribution shift in '{col}' (PSI {value:.2f})",
                    "monitoring",
                    col,
                    n,
                    n,
                    detection="monitoring",
                    scored=False,
                    needs_business_context=True,
                    description=(
                        f"The {kind} distribution of '{col}' shows a {level} shift versus the previous "
                        f"assessment (PSI = {value:.3f}; >0.25 is significant)."
                    ),
                    evidence={"psi": round(value, 4), "level": level},
                ),
                column_level=True,
            )
