"""Accuracy and timeliness.

**Accuracy** means "the value matches the real-world truth". The truth is not in
the dataset, so accuracy can only be *measured* against a trusted reference (a
product master, a CRM golden record, an ISO code list). Without one, this
dimension is reported as **Not assessed** rather than guessed - plausibility
problems (outliers) are surfaced as *suspected* anomalies instead.

    accuracy = 1 - mismatching values / values that could be matched to the reference

**Timeliness** needs a timestamp and a freshness expectation (an SLA such as
"customer records must be reviewed every 730 days").

    timeliness = 1 - stale records / records with a valid timestamp
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..profiling import to_numeric
from .base import CheckContext, Issue


def run_accuracy(ctx: CheckContext) -> None:
    for ar in ctx.rules.accuracy_rules:
        ref = ctx.references.get(ar.reference_dataset)
        if ref is None or ar.column not in ctx.raw.columns or ar.key not in ctx.raw.columns:
            ctx.errors.append(
                f"Accuracy rule '{ar.name}' skipped: reference '{ar.reference_dataset}' "
                "or required columns not available."
            )
            continue
        lookup = (
            ref.assign(_k=ref[ar.reference_key].astype(str).str.strip())
            .drop_duplicates("_k")
            .set_index("_k")[ar.reference_column]
        )
        keys = ctx.raw[ar.key].astype("string").str.strip()
        expected_raw = keys.map(lookup)
        actual = ctx.typed[ar.column] if ar.column in ctx.typed else ctx.raw[ar.column]
        actual_num, expected_num = (
            to_numeric(actual.astype("string")),
            to_numeric(expected_raw.astype("string")),
        )
        numeric = expected_num.notna().mean() > 0.9
        if numeric:
            evaluated = (actual_num.notna() & expected_num.notna()).to_numpy()
            tol = ar.tolerance + ar.relative_tolerance * expected_num.abs()
            mismatch = evaluated & ((actual_num - expected_num).abs() > tol).fillna(False).to_numpy()
        else:
            a = actual.astype("string").str.strip().str.lower()
            e = expected_raw.astype("string").str.strip().str.lower()
            evaluated = (a.notna() & e.notna()).to_numpy()
            mismatch = evaluated & (a != e).fillna(False).to_numpy()
        ctx.ledger.record("accuracy", f"{ar.column}", evaluated, mismatch)
        if mismatch.any():
            idx = np.flatnonzero(mismatch)[:5]
            examples = [
                {
                    "key": str(keys.iloc[i]),
                    "actual": str(ctx.raw[ar.column].iloc[i]),
                    "expected": str(expected_raw.iloc[i]),
                }
                for i in idx
            ]
            ctx.add(
                Issue(
                    "reference_mismatch",
                    f"'{ar.column}' disagrees with trusted reference",
                    "accuracy",
                    ar.column,
                    -1,
                    int(evaluated.sum()),
                    detection="reference",
                    criticality=ar.criticality,
                    description=(
                        f"{int(mismatch.sum()):,} of {int(evaluated.sum()):,} matched values differ from "
                        f"{ar.reference_dataset}.{ar.reference_column} (looked up by {ar.key})."
                    ),
                    evidence={
                        "rule": ar.name,
                        "examples": examples,
                        "tolerance": ar.tolerance,
                        "relative_tolerance": ar.relative_tolerance,
                    },
                ),
                mismatch,
            )


def run_timeliness(ctx: CheckContext) -> None:
    for fr in ctx.rules.freshness:
        if fr.column not in ctx.typed:
            ctx.errors.append(f"Freshness rule skipped: column '{fr.column}' not found or not a date.")
            continue
        as_of = pd.Timestamp(fr.as_of) if fr.as_of else ctx.as_of
        dt = pd.to_datetime(ctx.typed[fr.column], errors="coerce")
        evaluated = dt.notna().to_numpy()
        age = (as_of - dt).dt.days
        stale = evaluated & (age > fr.max_age_days).fillna(False).to_numpy()
        ctx.ledger.record("timeliness", fr.column, evaluated, stale)
        if stale.any():
            ctx.add(
                Issue(
                    "stale_record",
                    f"Out-of-date records ('{fr.column}' older than {fr.max_age_days} days)",
                    "timeliness",
                    fr.column,
                    -1,
                    int(evaluated.sum()),
                    detection="rule" if fr.source == "user" else "heuristic",
                    criticality="medium",
                    description=(
                        f"{int(stale.sum()):,} records were last refreshed more than "
                        f"{fr.max_age_days} days before {as_of.date().isoformat()} "
                        f"(oldest: {dt[stale].min().date().isoformat()})."
                    ),
                    evidence={
                        "max_age_days": fr.max_age_days,
                        "as_of": as_of.date().isoformat(),
                        "median_age_days": float(np.nanmedian(age[evaluated])) if evaluated.any() else None,
                    },
                ),
                stale,
            )
