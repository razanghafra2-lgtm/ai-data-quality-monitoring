"""Statistical and machine-learning anomaly detection.

Anomalies are *suspicious*, not proven errors: an income of 2.2 M may be a typo or a
genuinely wealthy customer. They are therefore reported with ``scored=False`` and
``needs_business_context=True`` - they appear in the issue list and the prioritisation,
but they never lower the quality score on their own.

Techniques
----------
1. **Sentinel values** - placeholder numbers such as 999999 or -1 that systems use for
   "unknown". Detected as a suspicious *spike*: a round extreme value that is far more
   frequent than its neighbours.
2. **Univariate outliers - Tukey's fences** on the IQR, with k = 3 ("far out" values).
   For strongly right-skewed positive variables (incomes, prices) the fences are
   computed on log(x), because on the raw scale a skewed distribution's natural tail
   would be flagged as outliers.
3. **Multivariate outliers - Isolation Forest** (Liu, Ting & Zhou, 2008). Random
   trees isolate points with random splits; anomalies are isolated in fewer splits
   (shorter average path length). It finds records whose *combination* of values is
   unusual even if each value alone is normal, needs no labels and scales ~linearly.
4. **Distribution shape** - constant columns, dominant values, extreme skewness.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import RobustScaler

from .checks.base import CheckContext, Issue
from .config import settings

SENTINELS = [-1, -9, -99, -999, -9999, 999, 9999, 99999, 999999, 9999999, 99999999]


def _numeric_columns(ctx: CheckContext) -> list[str]:
    cols = []
    for c, cp in ctx.profile.columns.items():
        if cp.semantic_type in ("integer", "float") and c in ctx.typed and cp.n_unique > 10:
            cols.append(c)
    return cols


def _valid_mask(ctx: CheckContext, col: str) -> np.ndarray:
    """Rows whose value is present and not already flagged invalid by validity checks."""
    valid = ctx.typed[col].notna().to_numpy(copy=True)
    for iss in ctx.issues:
        if iss.column == col and iss.dimension == "validity":
            valid[iss.row_index] = False
    return valid


def run(ctx: CheckContext) -> None:
    numeric_cols = _numeric_columns(ctx)
    sentinel_masks: dict[str, np.ndarray] = {}
    for col in numeric_cols:
        x = ctx.typed[col].to_numpy(dtype=float)
        valid = _valid_mask(ctx, col)
        n_valid = int(valid.sum())
        if n_valid < 30:
            continue
        # ---- sentinel values --------------------------------------------------
        smask = np.zeros(len(x), dtype=bool)
        found = {}
        p99, p01 = np.nanpercentile(x[valid], 99), np.nanpercentile(x[valid], 1)
        for sv in SENTINELS:
            m = valid & (x == sv)
            c = int(m.sum())
            if c >= 3 and c >= 0.001 * n_valid and (sv > p99 or sv < p01 or c > 0.01 * n_valid):
                if sv >= 0 or (x[valid] >= 0).mean() > 0.95:
                    smask |= m
                    found[str(sv)] = c
        if found:
            sentinel_masks[col] = smask
            ctx.add(
                Issue(
                    "sentinel_value",
                    f"Placeholder numbers in '{col}'",
                    "anomaly",
                    col,
                    -1,
                    n_valid,
                    detection="statistical",
                    scored=False,
                    needs_business_context=True,
                    description=(
                        f"{int(smask.sum()):,} values are suspicious placeholders "
                        f"({', '.join(f'{k} ×{v}' for k, v in found.items())}) that usually mean "
                        "'unknown' and distort averages."
                    ),
                    evidence={"sentinels": found},
                ),
                smask,
            )
        # ---- Tukey fences (log scale for skewed positive data) ----------------
        use = valid & ~smask
        v = x[use]
        log_scale = bool(np.all(v > 0) and pd.Series(v).skew() > 1.0)
        z = np.log(v) if log_scale else v
        q1, q3 = np.percentile(z, [25, 75])
        iqr = q3 - q1
        if iqr <= 0:
            continue
        lo, hi = q1 - 3 * iqr, q3 + 3 * iqr
        zz = np.full(len(x), np.nan)
        zz[use] = np.log(x[use]) if log_scale else x[use]
        out = use & ((zz < lo) | (zz > hi))
        if out.any():
            fence = (np.exp(lo), np.exp(hi)) if log_scale else (lo, hi)
            mild = use & ((zz < q1 - 1.5 * iqr) | (zz > q3 + 1.5 * iqr))
            ctx.add(
                Issue(
                    "outlier_univariate",
                    f"Extreme outliers in '{col}'",
                    "anomaly",
                    col,
                    -1,
                    n_valid,
                    detection="statistical",
                    scored=False,
                    needs_business_context=True,
                    description=(
                        f"{int(out.sum()):,} values fall outside Tukey's far-out fences "
                        f"[{fence[0]:,.2f}, {fence[1]:,.2f}]"
                        + (
                            " (computed on the log scale because the data is right-skewed)"
                            if log_scale
                            else ""
                        )
                        + f". Median is {np.median(v):,.2f}."
                    ),
                    evidence={
                        "method": "Tukey k=3" + (" on log(x)" if log_scale else ""),
                        "lower_fence": round(float(fence[0]), 4),
                        "upper_fence": round(float(fence[1]), 4),
                        "mild_outliers_k1_5": int(mild.sum()),
                        "examples": [f"{val:,.2f}" for val in np.sort(x[out])[-5:]],
                    },
                ),
                out,
            )
        # ---- distribution shape ---------------------------------------------
        cp = ctx.profile.columns[col]
        sk = cp.numeric.get("skew", 0.0)
        if abs(sk) > 3:
            ctx.add(
                Issue(
                    "skewed_distribution",
                    f"Highly skewed distribution in '{col}'",
                    "anomaly",
                    col,
                    n_valid,
                    n_valid,
                    detection="statistical",
                    scored=False,
                    description=(
                        f"Skewness is {sk:.1f}; mean ({cp.numeric['mean']:,.2f}) and median "
                        f"({cp.numeric['median']:,.2f}) diverge. Use the median for imputation and "
                        "reporting, or a log transform for modelling."
                    ),
                    evidence={"skew": round(sk, 3)},
                ),
                column_level=True,
            )
    _constant_and_dominant(ctx)
    _isolation_forest(ctx, numeric_cols, sentinel_masks)


def _constant_and_dominant(ctx: CheckContext) -> None:
    for col, cp in ctx.profile.columns.items():
        if cp.n_present == 0:
            continue
        if cp.n_unique == 1 and cp.n_rows > 1:
            ctx.add(
                Issue(
                    "constant_column",
                    f"Column '{col}' has a single value",
                    "anomaly",
                    col,
                    cp.n_present,
                    cp.n_rows,
                    detection="statistical",
                    scored=False,
                    description=f"Every present value is '{cp.top_values[0][0]}'. The column carries no information "
                    "or was populated by a default.",
                ),
                column_level=True,
            )
        elif (
            cp.semantic_type == "categorical"
            and cp.top_values
            and cp.top_values[0][1] / cp.n_present > 0.95
            and cp.n_unique > 1
        ):
            share = 100 * cp.top_values[0][1] / cp.n_present
            ctx.add(
                Issue(
                    "dominant_value",
                    f"One value dominates '{col}'",
                    "anomaly",
                    col,
                    cp.top_values[0][1],
                    cp.n_present,
                    detection="statistical",
                    scored=False,
                    description=f"'{cp.top_values[0][0]}' accounts for {share:.1f}% of values; check whether it "
                    "is a default that hides missing information.",
                ),
                column_level=True,
            )


def _isolation_forest(
    ctx: CheckContext, cols: list[str], sentinel_masks: dict[str, np.ndarray], contamination: float = 0.01
) -> None:
    n = len(ctx.raw)
    if len(cols) < 2 or n < 200:
        return
    X = ctx.typed[cols].astype(float).copy()
    for c in cols:
        if c in sentinel_masks:
            X.loc[sentinel_masks[c], c] = np.nan
    X = X.fillna(X.median())
    Xs = RobustScaler().fit_transform(X.to_numpy())
    Xs = np.clip(Xs, -50, 50)
    rng = np.random.default_rng(settings.random_seed)
    fit_idx = rng.choice(n, size=min(n, settings.ml_sample_rows), replace=False)
    model = IsolationForest(n_estimators=200, contamination=contamination, random_state=settings.random_seed)
    model.fit(Xs[fit_idx])
    raw_scores = model.score_samples(Xs)
    flagged = raw_scores < model.offset_  # identical to predict(X) == -1, without scoring every row twice
    scores = -raw_scores  # higher = more anomalous
    if not flagged.any():
        return
    # explanation: the feature with the largest robust |z| in each flagged row
    drivers = pd.Series(np.array(cols)[np.abs(Xs[flagged]).argmax(axis=1)]).value_counts()
    top_rows = np.argsort(-scores)[:5]
    ctx.add(
        Issue(
            "multivariate_anomaly",
            "Unusual records (Isolation Forest)",
            "anomaly",
            None,
            -1,
            n,
            detection="ml",
            scored=False,
            needs_business_context=True,
            description=(
                f"{int(flagged.sum()):,} records (the top {contamination:.0%} most isolated) have an unusual "
                f"combination of {', '.join(cols)}. Main drivers: "
                + ", ".join(f"{k} ({v})" for k, v in drivers.head(3).items())
                + "."
            ),
            evidence={
                "features": cols,
                "contamination": contamination,
                "drivers": drivers.to_dict(),
                "top_rows": [int(i) for i in top_rows],
                "score_threshold": round(float(np.min(scores[flagged])), 4),
                "fit_rows": int(len(fit_idx)),
            },
        ),
        flagged,
    )
