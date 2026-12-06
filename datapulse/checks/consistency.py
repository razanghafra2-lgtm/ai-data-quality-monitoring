"""Consistency: is the same fact represented the same way, and do related facts agree?

Covers
* formatting consistency - stray whitespace, mixed date formats, category spelling variants;
* intra-record consistency - cross-column business rules (``ship_date >= order_date``);
* cross-dataset consistency - referential integrity (every ``customer_id`` exists in the
  customer master).

Metric: consistency = 1 - inconsistent units / evaluated units, where a unit is a cell
(formatting checks) or a row (rule checks).
"""

from __future__ import annotations

import difflib

import numpy as np

from ..expressions import UnsafeExpressionError, evaluate, referenced_columns, uses_null_functions
from ..profiling import missing_masks
from .base import CheckContext, Issue
from .validity import normalize_label

TEXTUAL = {"categorical", "text", "person_name", "identifier", "email", "phone", "national_id"}


def _category_variants(ctx: CheckContext, col: str, present: np.ndarray) -> None:
    raw = ctx.raw[col].astype("string").str.strip()
    vals = raw[present]
    norm = normalize_label(vals)
    canon = {}
    variant = np.zeros(len(ctx.raw), dtype=bool)
    mapping = {}
    for key, grp in vals.groupby(norm):
        vc = grp.value_counts()
        canon[key] = vc.index[0]
        for v in vc.index[1:]:
            mapping[str(v)] = str(vc.index[0])
    if mapping:
        variant = present & raw.isin(list(mapping)).fillna(False).to_numpy()
        ctx.ledger.record("consistency", col, present, variant)
        ctx.add(
            Issue(
                "category_variants",
                f"Same category written in different ways in '{col}'",
                "consistency",
                col,
                -1,
                int(present.sum()),
                detection="automatic",
                description=(
                    f"{int(variant.sum()):,} values differ from the dominant spelling only by case, "
                    f"spacing or punctuation (e.g. {', '.join(repr(k) for k in list(mapping)[:3])})."
                ),
                evidence={"suggested_mapping": dict(list(mapping.items())[:20])},
            ),
            variant,
        )
    # suspected typos: a rare label very similar to a frequent one
    norm_counts = norm.value_counts()
    total = int(present.sum())
    frequent = [k for k, c in norm_counts.items() if c >= 0.05 * total]
    typo_map = {}
    for k, c in norm_counts.items():
        if c < 0.02 * total and k not in frequent:
            m = difflib.get_close_matches(k, frequent, n=1, cutoff=0.8)
            if m and norm_counts[m[0]] >= 5 * c:
                typo_map[canon[k]] = canon[m[0]]
    if typo_map:
        rx = raw.isin([k for k in typo_map]).fillna(False).to_numpy()
        typo = present & rx
        ctx.add(
            Issue(
                "suspected_typo",
                f"Possible misspelled categories in '{col}'",
                "consistency",
                col,
                -1,
                int(present.sum()),
                detection="heuristic",
                scored=False,
                needs_business_context=True,
                description=(
                    f"{int(typo.sum()):,} rare values look like misspellings of frequent ones "
                    f"(e.g. {', '.join(f'{a!r}→{b!r}' for a, b in list(typo_map.items())[:3])}). "
                    "Confirm before merging."
                ),
                evidence={"suggested_mapping": typo_map},
            ),
            typo,
        )


def run(ctx: CheckContext) -> None:
    raw, n = ctx.raw, len(ctx.raw)
    for col in raw.columns:
        null, disguised = missing_masks(raw[col])
        present = (~(null | disguised)).to_numpy()
        if not present.any():
            continue
        st = ctx.stype(col)
        rule = ctx.rules.columns.get(col)
        s = raw[col].astype("string")
        ws = present & (s != s.str.strip()).fillna(False).to_numpy()
        ctx.ledger.record("consistency", col, present, ws)
        if ws.any():
            ctx.add(
                Issue(
                    "whitespace",
                    f"Leading/trailing spaces in '{col}'",
                    "consistency",
                    col,
                    -1,
                    int(present.sum()),
                    description=f"{int(ws.sum()):,} values have leading or trailing spaces, which breaks "
                    "joins, grouping and exact matching.",
                    evidence={"examples": [repr(v) for v in ctx.examples(col, ws, 3)]},
                ),
                ws,
            )
        if st == "categorical" and not (
            rule and (rule.allowed_values or (rule.reference and rule.reference_kind == "domain"))
        ):
            _category_variants(ctx, col, present)
        dp = ctx.profile.date_parses.get(col)
        if dp is not None and dp.dominant:
            ok = dp.values.notna().to_numpy()
            mixed = present & ok & (dp.family != dp.dominant).fillna(False).to_numpy()
            ctx.ledger.record("consistency", col, present, mixed)
            if mixed.any():
                fams = dp.family[mixed].value_counts().to_dict()
                ctx.add(
                    Issue(
                        "mixed_date_format",
                        f"Mixed date formats in '{col}'",
                        "consistency",
                        col,
                        -1,
                        int(present.sum()),
                        needs_business_context=dp.ambiguous,
                        description=(
                            f"{int(mixed.sum()):,} dates use a format other than the dominant "
                            f"'{dp.dominant}' ({', '.join(f'{k}: {v}' for k, v in fams.items())})."
                            + (
                                " Day/month order is ambiguous and was assumed month-first; confirm."
                                if dp.ambiguous
                                else f" Day/month order inferred as {'day' if dp.dayfirst else 'month'}-first."
                            )
                        ),
                        evidence={
                            "formats": {str(k): int(v) for k, v in fams.items()},
                            "dominant": dp.dominant,
                            "examples": ctx.examples(col, mixed),
                        },
                    ),
                    mixed,
                )

    # ---- cross-column business rules ---------------------------------------
    for rr in ctx.rules.row_rules:
        try:
            cols = referenced_columns(rr.expression)
            if not cols <= set(ctx.typed.columns):
                ctx.errors.append(
                    f"Rule '{rr.name}' skipped: column(s) "
                    f"{', '.join(sorted(cols - set(ctx.typed.columns)))} not found."
                )
                continue
            passed = evaluate(rr.expression, ctx.typed).to_numpy()
        except (UnsafeExpressionError, TypeError, ValueError) as exc:
            ctx.errors.append(f"Rule '{rr.name}' could not be evaluated: {exc}")
            continue
        if uses_null_functions(rr.expression):
            evaluated = np.ones(n, dtype=bool)
        else:
            evaluated = ctx.typed[list(cols)].notna().all(axis=1).to_numpy()
        failed = evaluated & ~passed
        ctx.ledger.record(rr.dimension, f"__rule__{rr.name}", evaluated, failed)
        if failed.any():
            ctx.add(
                Issue(
                    "rule_violation",
                    f"Business rule violated: {rr.name}",
                    rr.dimension,
                    rr.name,
                    -1,
                    int(evaluated.sum()),
                    detection="rule" if rr.source == "user" else "heuristic",
                    criticality=rr.criticality,
                    needs_business_context=rr.source != "user",
                    description=(
                        f"{int(failed.sum()):,} of {int(evaluated.sum()):,} evaluated rows break the rule "
                        f"`{rr.expression}`. {rr.description}"
                    ).strip(),
                    evidence={"expression": rr.expression, "columns": sorted(cols)},
                ),
                failed,
            )

    # ---- referential integrity ---------------------------------------------
    for col, rule in ctx.rules.columns.items():
        if not rule.reference or rule.reference_kind != "foreign_key" or col not in raw.columns:
            continue
        ref_name, ref_col = rule.reference.get("dataset"), rule.reference.get("column")
        ref_df = raw if ref_name == "__self__" else ctx.references.get(ref_name)
        if ref_df is None or ref_col not in ref_df.columns:
            ctx.errors.append(
                f"Referential check for '{col}' skipped: reference '{ref_name}.{ref_col}' not provided."
            )
            continue
        keys = set(ref_df[ref_col].dropna().astype(str).str.strip())
        null, disguised = missing_masks(raw[col])
        present = (~(null | disguised)).to_numpy()
        vals = raw[col].astype("string").str.strip()
        orphan = present & ~vals.isin(keys).fillna(False).to_numpy()
        ctx.ledger.record("consistency", f"__fk__{col}", present, orphan)
        if orphan.any():
            target = "this dataset" if ref_name == "__self__" else f"'{ref_name}'"
            ctx.add(
                Issue(
                    "referential_integrity",
                    f"Orphan references in '{col}'",
                    "consistency",
                    col,
                    -1,
                    int(present.sum()),
                    detection="reference",
                    criticality=rule.criticality,
                    description=(
                        f"{int(orphan.sum()):,} '{col}' values do not exist in {target}.{ref_col} "
                        "(orphan records)."
                    ),
                    evidence={"reference": f"{ref_name}.{ref_col}", "examples": ctx.examples(col, orphan)},
                ),
                orphan,
            )
