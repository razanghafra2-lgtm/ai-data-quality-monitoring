"""Completeness: are the values that should be present actually present?

Metric (per column):   completeness = 1 - (null + disguised-null cells) / rows
Columns marked ``optional`` (nulls are legitimate, e.g. ``termination_date`` for
active employees) are reported for information but excluded from the score.
"""

from __future__ import annotations

import numpy as np

from ..profiling import missing_masks
from .base import CheckContext, Issue


def run(ctx: CheckContext) -> None:
    n = len(ctx.raw)
    all_rows = np.ones(n, dtype=bool)
    missing_by_row = np.zeros(n, dtype=int)
    for col in ctx.raw.columns:
        rule = ctx.rules.columns.get(col)
        optional = bool(rule and rule.optional)
        crit = rule.criticality if rule else "medium"
        if rule and (rule.required or col in ctx.rules.primary_key):
            crit = "high"
        null, disguised = missing_masks(ctx.raw[col])
        null, disguised = null.to_numpy(), disguised.to_numpy()
        missing_by_row += null | disguised
        ctx.ledger.record("completeness", col, all_rows if not optional else ~all_rows, null | disguised)
        scored = not optional
        if null.all():
            ctx.add(
                Issue(
                    "empty_column",
                    f"Column '{col}' is completely empty",
                    "completeness",
                    col,
                    -1,
                    n,
                    scored=scored,
                    criticality=crit,
                    description=f"All {n:,} values in '{col}' are missing.",
                ),
                null,
            )
            continue
        if optional:  # nulls are expected; the profile still shows the missing rate
            continue
        if null.any():
            note = ""
            ctx.add(
                Issue(
                    "missing_values",
                    f"Missing values in '{col}'",
                    "completeness",
                    col,
                    -1,
                    n,
                    detection="automatic",
                    scored=scored,
                    criticality=crit,
                    description=f"{int(null.sum()):,} of {n:,} rows ({100 * null.mean():.2f}%) have no value{note}.",
                    evidence={"missing_pct": round(100 * float(null.mean()), 3)},
                ),
                null,
            )
        if disguised.any():
            tokens = ctx.raw.loc[disguised, col].astype(str).str.strip().value_counts().head(8)
            ctx.add(
                Issue(
                    "disguised_missing",
                    f"Placeholder values used as missing in '{col}'",
                    "completeness",
                    col,
                    -1,
                    n,
                    detection="automatic",
                    scored=scored,
                    criticality=crit,
                    description=(
                        f"{int(disguised.sum()):,} values are placeholders such as "
                        + ", ".join(f"'{t}'" for t in tokens.index[:5])
                        + " that represent missing data but are stored as text."
                    ),
                    evidence={"tokens": {str(k): int(v) for k, v in tokens.items()}},
                ),
                disguised,
            )
    # rows that are mostly empty are usually junk / partial loads
    sparse = missing_by_row > 0.5 * ctx.raw.shape[1]
    if sparse.any():
        ctx.add(
            Issue(
                "sparse_rows",
                "Records with more than half of their fields missing",
                "completeness",
                None,
                -1,
                n,
                scored=False,
                description=f"{int(sparse.sum()):,} rows are more than 50% empty.",
            ),
            sparse,
        )
