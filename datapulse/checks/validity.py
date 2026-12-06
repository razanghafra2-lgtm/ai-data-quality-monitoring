"""Validity: do present values conform to the expected type, format, range and domain?

Metric (per column with at least one validity rule):
    validity = 1 - invalid_cells / non-missing cells
Missing values are *not* re-counted here - that is completeness' job. This keeps
dimensions independent so a single defect is never penalised twice.
"""

from __future__ import annotations

import difflib
import re

import numpy as np
import pandas as pd

from ..profiling import EMAIL_RE, PHONE_ALLOWED_RE, missing_masks
from .base import CheckContext, Issue

_PUNCT = re.compile(r"[^\w\s]")  # Python re: \w is Unicode-aware (Arabic, accented letters, digits)
_SPACES = re.compile(r"\s+")


def _norm_one(v: str) -> str:
    return _SPACES.sub(" ", _PUNCT.sub(" ", v.casefold())).strip()


def normalize_label(s: pd.Series) -> pd.Series:
    r"""Canonical comparison key for categories: case-, space- and punctuation-insensitive.

    Deliberately uses Python's ``re`` on distinct values, not ``Series.str.replace``: with
    pandas' Arrow-backed string dtype the regex engine is RE2, where ``\w`` is ASCII-only,
    so every Arabic letter would be stripped and all Arabic labels would collapse to ''.
    """
    s = pd.Series(s)
    uniq = pd.unique(s.dropna())
    mapping = {u: _norm_one(str(u)) for u in uniq}
    return pd.Series(
        [
            mapping.get(v) if v is not None and not (isinstance(v, float) and pd.isna(v)) else pd.NA
            for v in s.astype(object)
        ],
        index=s.index,
        dtype=object,
    )


def _domain_from_reference(ctx: CheckContext, ref: dict) -> tuple[set[str], dict[str, str]] | None:
    df = ctx.references.get(ref.get("dataset"))
    if df is None or ref.get("column") not in df.columns:
        return None
    values = set(df[ref["column"]].dropna().astype(str).str.strip())
    aliases: dict[str, str] = {}
    if "aliases" in df.columns:
        for canon, al in zip(df[ref["column"]], df["aliases"]):
            for a in str(al or "").split("|"):
                if a.strip():
                    aliases[a.strip().lower()] = str(canon)
    return values, aliases


def check_domain(
    ctx: CheckContext,
    col: str,
    allowed: set[str],
    aliases: dict[str, str],
    present: np.ndarray,
    crit: str,
    source: str,
) -> np.ndarray:
    """Return the validity-failure mask; variants of valid values are logged as consistency issues."""
    raw = ctx.raw[col].astype("string").str.strip()
    exact_ok = raw.isin(allowed).fillna(False).to_numpy()
    norm_allowed = {normalize_label(pd.Series([a])).iloc[0]: a for a in allowed}
    norm = normalize_label(raw)
    variant = present & ~exact_ok & norm.isin(list(norm_allowed)).fillna(False).to_numpy()
    invalid = present & ~exact_ok & ~variant
    ctx.ledger.record("consistency", col, present, variant)
    if variant.any():
        vc = raw[variant].value_counts().head(10)
        ctx.add(
            Issue(
                "category_variants",
                f"Inconsistent spelling/casing of valid values in '{col}'",
                "consistency",
                col,
                -1,
                int(present.sum()),
                detection="rule" if source == "user" else "automatic",
                criticality=crit,
                description=(
                    f"{int(variant.sum()):,} values are valid categories written differently "
                    f"(e.g. {', '.join(repr(v) for v in vc.index[:3])})."
                ),
                evidence={
                    "variants": {
                        str(k): norm_allowed.get(normalize_label(pd.Series([k])).iloc[0], "")
                        for k in vc.index
                    }
                },
            ),
            variant,
        )
    if invalid.any():
        vc = raw[invalid].value_counts().head(10)
        suggestions = {}
        for v in vc.index:
            key = str(v).lower()
            if key in aliases:
                suggestions[str(v)] = aliases[key] + " (alias from reference data)"
            else:
                m = difflib.get_close_matches(str(v), list(allowed), n=1, cutoff=0.6)
                suggestions[str(v)] = (m[0] + " (closest match - confirm)") if m else "no close match"
        ctx.add(
            Issue(
                "invalid_domain",
                f"Values outside the allowed list in '{col}'",
                "validity",
                col,
                -1,
                int(present.sum()),
                detection="reference" if source == "reference" else "rule",
                criticality=crit,
                needs_business_context=True,
                description=(
                    f"{int(invalid.sum()):,} values are not in the {len(allowed)} permitted values "
                    f"(e.g. {', '.join(repr(v) for v in vc.index[:3])})."
                ),
                evidence={
                    "top_invalid": {str(k): int(c) for k, c in vc.items()},
                    "suggested_mapping": suggestions,
                },
            ),
            invalid,
        )
    return invalid


def run(ctx: CheckContext) -> None:
    raw, typed = ctx.raw, ctx.typed
    as_of = ctx.as_of
    for col in raw.columns:
        rule = ctx.rules.columns.get(col)
        if rule is None:
            continue
        null, disguised = missing_masks(raw[col])
        present = (~(null | disguised)).to_numpy()
        n_present = int(present.sum())
        if n_present == 0:
            continue
        crit, det = rule.criticality, ("rule" if rule.source == "user" else "automatic")
        text = raw[col].astype("string").str.strip()
        invalid_total = np.zeros(len(raw), dtype=bool)
        has_rule = False
        t = rule.type

        def add(check, title, mask, desc, detection=det, **kw):
            nonlocal invalid_total
            invalid_total |= mask
            if mask.any():
                ex = ctx.examples(col, mask)
                ctx.add(
                    Issue(
                        check,
                        title,
                        "validity",
                        col,
                        -1,
                        n_present,
                        detection=detection,
                        criticality=crit,
                        description=desc.replace("{n:,}", f"{int(mask.sum()):,}").replace(
                            "{ex}", ", ".join(repr(e) for e in ex[:3])
                        ),
                        evidence={"examples": ex, **kw.pop("evidence", {})},
                        **kw,
                    ),
                    mask,
                )

        if t in ("integer", "float") and col in typed:
            has_rule = True
            num = typed[col]
            bad = present & num.isna().to_numpy()
            add(
                "invalid_type",
                f"Non-numeric values in numeric column '{col}'",
                bad,
                "{n:,} values cannot be read as numbers (e.g. {ex}).",
            )
            if t == "integer":
                frac = present & num.notna().to_numpy() & (num != np.round(num)).fillna(False).to_numpy()
                add(
                    "invalid_type",
                    f"Fractional values in integer column '{col}'",
                    frac,
                    "{n:,} values have decimals where whole numbers are expected (e.g. {ex}).",
                )
            vals = num.to_numpy()
            heuristic = bool(rule.notes) and rule.source == "auto"
            if rule.min is not None:
                m = present & (vals < rule.min)
                add(
                    "out_of_range",
                    f"Values below minimum ({rule.min:g}) in '{col}'",
                    m,
                    "{n:,} values are below the allowed minimum " + f"{rule.min:g}" + " (e.g. {ex}).",
                    detection="heuristic" if heuristic else det,
                    needs_business_context=heuristic,
                    evidence={"min": rule.min},
                )
            if rule.max is not None:
                m = present & (vals > rule.max)
                add(
                    "out_of_range",
                    f"Values above maximum ({rule.max:g}) in '{col}'",
                    m,
                    "{n:,} values exceed the allowed maximum " + f"{rule.max:g}" + " (e.g. {ex}).",
                    evidence={"max": rule.max},
                )
        elif t == "date" and col in typed:
            has_rule = True
            dt = pd.to_datetime(typed[col], errors="coerce")
            bad = present & dt.isna().to_numpy()
            add(
                "invalid_type",
                f"Unparseable or impossible dates in '{col}'",
                bad,
                "{n:,} values are not valid calendar dates (e.g. {ex}).",
            )
            if rule.min_date:
                m = present & (dt < pd.Timestamp(rule.min_date)).fillna(False).to_numpy()
                add(
                    "out_of_range",
                    f"Dates before {rule.min_date} in '{col}'",
                    m,
                    "{n:,} dates are earlier than " + rule.min_date + " (e.g. {ex}).",
                )
            if rule.max_date:
                m = present & (dt > pd.Timestamp(rule.max_date)).fillna(False).to_numpy()
                add(
                    "out_of_range",
                    f"Dates after {rule.max_date} in '{col}'",
                    m,
                    "{n:,} dates are later than " + rule.max_date + " (e.g. {ex}).",
                )
            if rule.no_future:
                m = present & (dt > as_of).fillna(False).to_numpy()
                add(
                    "future_date",
                    f"Future dates in '{col}'",
                    m,
                    "{n:,} dates are after the assessment date " + as_of.date().isoformat() + " (e.g. {ex}).",
                )
        elif t == "email":
            has_rule = True
            m = present & ~text.str.match(EMAIL_RE).fillna(False).to_numpy()
            add(
                "invalid_format",
                f"Invalid e-mail addresses in '{col}'",
                m,
                "{n:,} values are not syntactically valid e-mail addresses (e.g. {ex}).",
            )
        elif t == "phone":
            has_rule = True
            digits = text.str.count(r"\d").fillna(0).to_numpy()
            ok = text.str.match(PHONE_ALLOWED_RE).fillna(False).to_numpy() & (digits >= 7) & (digits <= 15)
            add(
                "invalid_format",
                f"Invalid phone numbers in '{col}'",
                present & ~ok,
                "{n:,} values are not plausible phone numbers (7-15 digits, only + ( ) - . and spaces) (e.g. {ex}).",
            )
        if rule.pattern:
            has_rule = True
            rx = re.compile(rule.pattern)
            m = (
                present
                & ~text.map(lambda v: bool(rx.fullmatch(v)) if isinstance(v, str) else True)
                .astype(bool)
                .to_numpy()
            )
            add(
                "invalid_format",
                f"Values not matching the required pattern in '{col}'",
                m,
                "{n:,} values do not match the pattern " + f"`{rule.pattern}`" + " (e.g. {ex}).",
                evidence={"pattern": rule.pattern},
            )
        domain = None
        if rule.allowed_values:
            domain = ({str(v) for v in rule.allowed_values}, {}, rule.source)
        elif rule.reference and rule.reference_kind == "domain":
            got = _domain_from_reference(ctx, rule.reference)
            if got is None:
                ctx.errors.append(
                    f"Domain check for '{col}' skipped: reference dataset "
                    f"'{rule.reference.get('dataset')}' was not provided."
                )
            else:
                domain = (got[0], got[1], "reference")
        if domain:
            has_rule = True
            invalid_total |= check_domain(ctx, col, domain[0], domain[1], present, crit, domain[2])
        if has_rule:
            ctx.ledger.record("validity", col, present, invalid_total)
