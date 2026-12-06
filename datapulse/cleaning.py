"""Data cleaning: suggested plan -> preview -> apply on a copy -> audit log.

Principles
----------
1. **Never overwrite the original.** Every operation works on a copy; the uploaded
   bytes are kept unchanged and the cleaned dataset is a new artefact.
2. **Preview before apply.** The same code path produces both the preview and the
   result, so what you see is exactly what you get.
3. **Prefer flagging to deleting.** Values that cannot be repaired are *quarantined*
   (set to null) with the reason written to a ``_dq_flags`` column; suspicious rows
   are flagged, not dropped. Only exact duplicates are removed by default.
4. **Every change is logged** (operation, column, parameters, cells changed, rows
   removed), so the cleaned file is reproducible and auditable.

Operation phases (applied in this order so row positions stay valid):
    1 normalise   - placeholders -> null, trim, case/format standardisation, mappings
    2 repair      - type coercion, sentinel removal, quarantine invalid values, flags
    3 impute      - fill originally-missing values
    4 de-duplicate - row removal (positions no longer matter afterwards)
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime

import numpy as np
import pandas as pd

from .engine import AssessmentResult
from .profiling import missing_masks, parse_dates, to_numeric

FLAG_COL = "_dq_flags"
PHASE = {
    "normalize_missing": 1,
    "trim": 1,
    "map_categories": 1,
    "standardize_dates": 1,
    "standardize_format": 1,
    "coerce_types": 2,
    "replace_sentinels": 2,
    "quarantine": 2,
    "flag_rows": 2,
    "flag_outliers": 2,
    "impute": 3,
    "drop_duplicates": 4,
    "dedupe_key": 4,
}
LABELS = {
    "normalize_missing": "Convert placeholder tokens (N/A, -, null…) to empty",
    "trim": "Trim leading/trailing spaces",
    "map_categories": "Standardise category labels",
    "standardize_dates": "Convert dates to ISO 8601 (YYYY-MM-DD)",
    "standardize_format": "Standardise format",
    "coerce_types": "Convert to the expected type; quarantine unconvertible values",
    "replace_sentinels": "Replace placeholder numbers with empty",
    "quarantine": "Quarantine invalid values (set empty + flag)",
    "flag_rows": "Flag rows for review",
    "flag_outliers": "Flag outliers for review (values kept)",
    "impute": "Fill missing values",
    "drop_duplicates": "Remove exact duplicate rows (keep first)",
    "dedupe_key": "Resolve duplicate keys (keep most complete record)",
}


@dataclass
class CleaningOp:
    op: str
    column: str | None = None
    params: dict = field(default_factory=dict)
    reason: str = ""
    enabled: bool = True
    requires_review: bool = False
    rows: list[int] = field(default_factory=list)  # target rows (positions in the original frame)

    @property
    def label(self) -> str:
        return LABELS.get(self.op, self.op)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["rows"] = len(self.rows)
        return d


@dataclass
class OpResult:
    step: int
    op: str
    column: str | None
    description: str
    cells_changed: int = 0
    rows_removed: int = 0
    rows_flagged: int = 0
    samples: list[dict] = field(default_factory=list)
    params: dict = field(default_factory=dict)


def _fmt_num(v: float, integer: bool) -> str:
    return str(int(round(v))) if integer else f"{v:.2f}".rstrip("0").rstrip(".")


def suggest_plan(result: AssessmentResult) -> list[CleaningOp]:
    """Derive a cleaning plan from the detected issues. Risky operations default to off."""
    plan: list[CleaningOp] = []
    seen: set[tuple] = set()
    cols = result.profile.columns

    def add(op: CleaningOp):
        key = (op.op, op.column, str(sorted(op.params.items())) if op.op != "flag_rows" else op.reason)
        if key not in seen:
            seen.add(key)
            plan.append(op)

    for iss in result.issues:
        c, st = iss.column, (cols[iss.column].semantic_type if iss.column in cols else None)
        rows = [int(x) for x in iss.row_index]
        if iss.check == "disguised_missing":
            add(CleaningOp("normalize_missing", c, reason=iss.title))
        elif iss.check == "whitespace":
            add(CleaningOp("trim", c, reason=iss.title))
        elif iss.check == "category_variants":
            mapping = {
                k: v
                for k, v in iss.evidence.get("variants", iss.evidence.get("suggested_mapping", {})).items()
                if v
            }
            add(CleaningOp("map_categories", c, {"mapping": mapping}, reason=iss.title))
        elif iss.check == "invalid_domain":
            mapping = {
                k: v.split(" (")[0]
                for k, v in iss.evidence.get("suggested_mapping", {}).items()
                if "alias" in v or "closest" in v
            }
            if mapping:
                add(
                    CleaningOp(
                        "map_categories",
                        c,
                        {"mapping": mapping},
                        reason=iss.title,
                        requires_review=True,
                        enabled="alias" in " ".join(iss.evidence.get("suggested_mapping", {}).values()),
                    )
                )
        elif iss.check == "suspected_typo":
            add(
                CleaningOp(
                    "map_categories",
                    c,
                    {"mapping": iss.evidence.get("suggested_mapping", {})},
                    reason=iss.title,
                    requires_review=True,
                    enabled=False,
                )
            )
        elif iss.check == "mixed_date_format":
            dp = result.profile.date_parses.get(c)
            add(
                CleaningOp(
                    "standardize_dates",
                    c,
                    {"dayfirst": bool(dp.dayfirst) if dp else False},
                    reason=iss.title,
                    requires_review=iss.needs_business_context,
                )
            )
        elif iss.check == "invalid_format" and st == "email":
            add(
                CleaningOp(
                    "standardize_format", c, {"kind": "email"}, reason="Lower-case and trim e-mail addresses"
                )
            )
            add(CleaningOp("quarantine", c, reason=iss.title, rows=rows))
        elif iss.check == "invalid_format" and st == "phone":
            add(CleaningOp("standardize_format", c, {"kind": "phone"}, reason="Normalise phone separators"))
            add(CleaningOp("quarantine", c, reason=iss.title, rows=rows))
        elif iss.check in ("invalid_format", "out_of_range", "future_date", "invalid_type"):
            add(CleaningOp("quarantine", c, reason=iss.title, rows=rows))
        elif iss.check == "sentinel_value":
            add(
                CleaningOp(
                    "replace_sentinels",
                    c,
                    {"values": [float(v) for v in iss.evidence.get("sentinels", {})]},
                    reason=iss.title,
                )
            )
        elif iss.check == "outlier_univariate":
            add(CleaningOp("flag_outliers", c, reason=iss.title, rows=rows))
        elif iss.check in ("rule_violation", "referential_integrity", "reference_mismatch", "stale_record"):
            add(CleaningOp("flag_rows", c, {"flag": f"{iss.check}:{c}"}, reason=iss.title, rows=rows))
        elif iss.check == "duplicate_rows":
            add(CleaningOp("drop_duplicates", None, reason=iss.title))
        elif iss.check == "duplicate_key":
            add(
                CleaningOp(
                    "dedupe_key",
                    c,
                    {"keep": "most_complete"},
                    reason=iss.title,
                    requires_review=True,
                    enabled=False,
                )
            )
        elif iss.check == "missing_values" and c in cols:
            strat = _impute_strategy(result, c)
            if strat:
                add(
                    CleaningOp(
                        "impute",
                        c,
                        {"strategy": strat[0]},
                        reason=f"{iss.title} — {strat[1]}",
                        enabled=strat[0] != "constant",
                    )
                )
    plan.sort(key=lambda o: PHASE[o.op])
    return plan


def _impute_strategy(result: AssessmentResult, col: str) -> tuple[str, str] | None:
    """Recommend an imputation method, or None when imputing would be inappropriate."""
    cp = result.profile.columns[col]
    rule = result.rules.columns.get(col)
    if cp.semantic_type in (
        "identifier",
        "email",
        "phone",
        "person_name",
        "national_id",
        "date",
        "datetime",
        "text",
    ):
        return None  # fabricated identities/dates are worse than an honest blank
    if rule is not None and (rule.unique or col in result.rules.primary_key):
        return None
    if cp.missing_pct > 40:
        return None  # too much to impute credibly; fix at source or drop the column
    if cp.semantic_type in ("integer", "float"):
        skew = abs(cp.numeric.get("skew", 0))
        return (
            ("median", f"median, robust because skewness is {skew:.1f}")
            if skew > 1
            else ("mean", f"mean, distribution is roughly symmetric (skew {skew:.1f})")
        )
    if cp.semantic_type in ("categorical", "boolean"):
        top_share = cp.top_values[0][1] / max(cp.n_present, 1) if cp.top_values else 0
        return (
            ("mode", f"most frequent value covers {top_share:.0%}")
            if top_share >= 0.5
            else ("constant", "no dominant value, so an explicit 'Unknown' label is safer than the mode")
        )
    return None


def _add_flag(df: pd.DataFrame, rows, flag: str) -> int:
    rows = [r for r in rows if r in df.index]
    if not rows:
        return 0
    cur = df.loc[rows, FLAG_COL].fillna("")
    df.loc[rows, FLAG_COL] = np.where(cur == "", flag, cur + ";" + flag)
    return len(rows)


def apply_plan(
    raw: pd.DataFrame, ops: list[CleaningOp], result: AssessmentResult, sample_size: int = 8
) -> tuple[pd.DataFrame, list[OpResult]]:
    """Apply enabled operations to a *copy* of ``raw``. ``raw`` is never modified."""
    original = raw
    df = raw.copy(deep=True)
    df[FLAG_COL] = None
    log: list[OpResult] = []
    ordered = sorted([o for o in ops if o.enabled], key=lambda o: PHASE[o.op])
    for step, o in enumerate(ordered, 1):
        c = o.column
        before = df[c].copy() if c and c in df else None
        res = OpResult(step, o.op, c, o.label, params=dict(o.params))
        if o.op == "normalize_missing":
            null, disg = missing_masks(df[c])
            df.loc[disg, c] = None
        elif o.op == "trim":
            df[c] = df[c].map(lambda v: v.strip() if isinstance(v, str) else v)
        elif o.op == "map_categories":
            mapping = o.params.get("mapping", {})
            df[c] = df[c].map(lambda v: mapping.get(v.strip(), v.strip()) if isinstance(v, str) else v)
        elif o.op == "standardize_dates":
            dp = parse_dates(df[c], dayfirst=o.params.get("dayfirst"))
            ok = dp.values.notna()
            df.loc[ok, c] = dp.values[ok].dt.strftime("%Y-%m-%d")
        elif o.op == "standardize_format":
            if o.params.get("kind") == "email":
                df[c] = df[c].map(lambda v: v.strip().lower() if isinstance(v, str) else v)
            elif o.params.get("kind") == "phone":

                def norm_phone(v):
                    if not isinstance(v, str):
                        return v
                    digits = "".join(ch for ch in v if ch.isdigit())
                    if 10 <= len(digits) <= 15 and v.strip().startswith("+"):
                        return "+" + digits
                    return v.strip()

                df[c] = df[c].map(norm_phone)
        elif o.op == "quarantine":
            rows = [r for r in o.rows if r in df.index]
            res.rows_flagged = _add_flag(df, rows, f"invalid:{c}")
            df.loc[rows, c] = None
        elif o.op == "coerce_types":
            num = to_numeric(df[c])
            df[c] = np.where(num.notna(), num.astype(str), None)
        elif o.op == "replace_sentinels":
            num = to_numeric(df[c])
            m = num.isin(o.params.get("values", []))
            res.rows_flagged = _add_flag(df, list(df.index[m]), f"sentinel:{c}")
            df.loc[m, c] = None
        elif o.op in ("flag_rows", "flag_outliers"):
            res.rows_flagged = _add_flag(df, o.rows, o.params.get("flag", f"outlier:{c}"))
        elif o.op == "impute":
            null0, disg0 = missing_masks(original[c])
            target = (null0 | disg0) & df[c].isna()
            strat = o.params.get("strategy")
            cp = result.profile.columns[c]
            if strat in ("median", "mean"):
                vals = to_numeric(df[c]).dropna()
                fill = vals.median() if strat == "median" else vals.mean()
                fill_s = _fmt_num(float(fill), cp.semantic_type == "integer")
            elif strat == "mode":
                fill_s = df[c].dropna().astype(str).str.strip().mode().iloc[0]
            else:
                fill_s = o.params.get("value", "Unknown")
            df.loc[target, c] = fill_s
            res.params["fill_value"] = fill_s
            res.rows_flagged = _add_flag(df, list(df.index[target]), f"imputed:{c}")
        elif o.op == "drop_duplicates":
            data_cols = [x for x in df.columns if x != FLAG_COL]
            dup = df.duplicated(subset=data_cols, keep="first")
            res.rows_removed = int(dup.sum())
            df = df[~dup]
        elif o.op == "dedupe_key":
            key = df[c].astype("string").str.strip().str.lower()
            completeness = df.drop(columns=[FLAG_COL]).notna().sum(axis=1)
            order = completeness.sort_values(ascending=False, kind="stable").index
            keep = ~key.loc[order].duplicated(keep="first") | key.loc[order].isna()
            kept_idx = order[keep.to_numpy()]
            res.rows_removed = int(len(df) - len(kept_idx))
            df = df.loc[sorted(kept_idx)]
        if before is not None and c in df:
            after = df[c].reindex(before.index)
            changed = ~((before == after) | (before.isna() & after.isna())).fillna(False)
            changed &= before.index.isin(df.index)
            res.cells_changed = int(changed.sum())
            for idx in list(before.index[changed])[:sample_size]:
                res.samples.append(
                    {
                        "row": int(idx),
                        "before": None if pd.isna(before[idx]) else str(before[idx]),
                        "after": None if pd.isna(after[idx]) else str(after[idx]),
                    }
                )
        log.append(res)
    df = df.reset_index(drop=True)
    if df[FLAG_COL].isna().all():
        df = df.drop(columns=[FLAG_COL])
    return df, log


def log_frame(log: list[OpResult]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "step": r.step,
                "operation": r.op,
                "column": r.column,
                "description": r.description,
                "cells_changed": r.cells_changed,
                "rows_removed": r.rows_removed,
                "rows_flagged": r.rows_flagged,
                "parameters": ", ".join(f"{k}={v}" for k, v in r.params.items() if k != "mapping")
                + (f"mapping={len(r.params['mapping'])} labels" if "mapping" in r.params else ""),
                "applied_at": datetime.now(UTC).isoformat(timespec="seconds"),
            }
            for r in log
        ]
    )
