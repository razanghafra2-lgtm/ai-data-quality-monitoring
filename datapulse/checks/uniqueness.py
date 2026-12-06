"""Uniqueness: does each real-world entity appear exactly once?

Two kinds of duplication are distinguished:

* **Exact duplicate rows** - every field identical (typical of double loads / retries).
* **Duplicate keys** - the same identifier on rows whose other fields differ
  (conflicting versions of a record, or an ID reused for a different entity).

Metric:  uniqueness = 1 - redundant_rows / rows, where a row is *redundant* if it is
an extra copy of an earlier row or carries an already-used key value. All members of
a duplicate group are listed as affected (they all need review); only the extra
copies count against the score (one copy is legitimately needed).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .base import CheckContext, Issue


def _key_series(ctx: CheckContext, cols: list[str], case_insensitive: bool) -> pd.Series:
    parts = []
    for c in cols:
        s = ctx.raw[c].astype("string").str.strip()
        if case_insensitive:
            s = s.str.lower()
        parts.append(s)
    if len(parts) == 1:
        return parts[0]
    key = parts[0].fillna("<NA>")
    for p in parts[1:]:
        key = key + "␟" + p.fillna("<NA>")
    return key.where(pd.concat(parts, axis=1).notna().all(axis=1))


def run(ctx: CheckContext) -> None:
    raw, n = ctx.raw, len(ctx.raw)
    all_rows = np.ones(n, dtype=bool)
    dup_all = raw.duplicated(keep=False).to_numpy()
    extra = raw.duplicated(keep="first").to_numpy()
    ctx.exact_dup_extra = extra
    redundant = extra.copy()
    if dup_all.any():
        groups = int(raw[dup_all].drop_duplicates().shape[0])
        ctx.add(
            Issue(
                "duplicate_rows",
                "Exact duplicate records",
                "uniqueness",
                None,
                int(extra.sum()),
                n,
                criticality="high",
                description=(
                    f"{int(extra.sum()):,} rows are exact copies of another row "
                    f"({groups:,} duplicate groups, {int(dup_all.sum()):,} rows involved)."
                ),
                evidence={
                    "duplicate_groups": groups,
                    "rows_involved": int(dup_all.sum()),
                    "redundant_rows": int(extra.sum()),
                },
            ),
            dup_all,
        )

    keys: list[tuple[list[str], bool, str]] = []
    if ctx.rules.primary_key:
        keys.append((list(ctx.rules.primary_key), False, "high"))
    for col, r in ctx.rules.columns.items():
        if r.unique and col in raw.columns and [col] != list(ctx.rules.primary_key):
            keys.append(([col], r.unique_case_insensitive, r.criticality))
    for cols, ci, crit in keys:
        if any(c not in raw.columns for c in cols):
            continue
        key = _key_series(ctx, cols, ci)
        considered = (~extra) & key.notna().to_numpy()
        sub = key[considered]
        dup_keys = set(sub[sub.duplicated(keep=False)].unique())
        if not dup_keys:
            continue
        involved = key.isin(dup_keys).to_numpy()
        redundant_here = np.zeros(n, dtype=bool)
        redundant_here[np.flatnonzero(considered)[sub.duplicated(keep="first").to_numpy()]] = True
        redundant |= redundant_here
        label = " + ".join(cols)
        ex = list(sorted(dup_keys))[:5]
        col_name = cols[0] if len(cols) == 1 else label
        st = ctx.stype(cols[0]) if len(cols) == 1 else None
        ctx.add(
            Issue(
                "duplicate_key",
                f"Duplicate values in key '{label}'",
                "uniqueness",
                col_name,
                int(redundant_here.sum()),
                n,
                detection="rule"
                if ctx.rules.columns.get(cols[0]) and ctx.rules.columns[cols[0]].source == "user"
                else "automatic",
                criticality=crit,
                description=(
                    f"{len(dup_keys):,} '{label}' values are shared by more than one *different* "
                    f"record ({int(involved.sum()):,} rows involved)"
                    + (" (compared case-insensitively)" if ci else "")
                    + "."
                ),
                evidence={
                    "duplicate_values": len(dup_keys),
                    "rows_involved": int(involved.sum()),
                    "examples": [
                        ctx.examples(cols[0], key.isin([k]).to_numpy(), 1)[0] if st else k for k in ex
                    ]
                    if len(cols) == 1
                    else ex,
                },
            ),
            involved,
        )
    ctx.ledger.record("uniqueness", "__rows__", all_rows, redundant)
