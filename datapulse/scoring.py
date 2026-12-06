"""Transparent data-quality scoring.

Dimension score
---------------
Each dimension is a *pass rate* over the units it evaluated (cells or rows):

    S_d = 100 × (1 - F_d / E_d)

F_d = failed units, E_d = evaluated units (failures are de-duplicated per unit). This
follows the ratio-style measures of ISO/IEC 25024 (measurement of data quality) and
the DAMA-DMBOK dimension definitions: every score reads as "x % of the things we
could check passed", which a business user can verify by hand.

A dimension with E_d = 0 (e.g. accuracy without reference data) is **not assessed**;
it is shown as N/A instead of being assumed perfect.

Overall score
-------------
A weighted arithmetic mean over the *assessed* dimensions, with weights renormalised:

    Overall = Σ_d w_d · S_d / Σ_d w_d       (d ∈ assessed dimensions)

Renormalising prevents unmeasured dimensions from silently inflating or deflating the
result. Weights are configurable (defaults in ``config.DEFAULT_WEIGHTS``).

Bands and the critical-issue gate
---------------------------------
Because every score is a pass rate, bands are defined as tolerated defect rates:
Excellent ≥ 99 (≤ 1 % defective units), Good ≥ 95 (≤ 5 %), Fair ≥ 90 (≤ 10 %),
Poor < 90. Pass-rate scores cluster near 100 (most cells of most columns are fine),
so the familiar 90/75/60 "school grade" bands would label almost any dataset
Excellent and would not discriminate. A pure average can hide a single
show-stopper (e.g. duplicate primary keys in 1 % of rows still averages to ~99 %).
Therefore, if any *Critical* issue exists, the band is capped at **Fair** -
"the data may look clean on average, but it is not fit for use until the critical
issue is fixed". The numeric score is not altered, so the calculation stays auditable.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .checks.base import Ledger
from .config import DEFAULT_WEIGHTS, DIMENSIONS, QUALITY_BANDS

FORMULAS = {
    "completeness": "1 − (missing + placeholder cells) / (rows × scored columns)",
    "validity": "1 − invalid cells / non-missing cells in columns with validity rules",
    "uniqueness": "1 − redundant rows (exact copies + repeated keys) / rows",
    "consistency": "1 − inconsistent units / evaluated units (cells for formats, rows for rules & references)",
    "accuracy": "1 − values differing from trusted reference / values matched to the reference",
    "timeliness": "1 − records older than the freshness SLA / records with a valid timestamp",
}
GATE_CAP_BAND = "Fair"


@dataclass
class DimensionScore:
    dimension: str
    score: float | None
    failed: int
    evaluated: int
    weight: float
    effective_weight: float
    assessed: bool
    formula: str
    contribution: float = 0.0
    units: dict = field(default_factory=dict)


@dataclass
class ScoreCard:
    overall: float | None
    band: str
    raw_band: str
    gated: bool
    dimensions: dict[str, DimensionScore]
    weights: dict[str, float]
    explanation: list[str]

    def to_dict(self) -> dict:
        d = asdict(self)
        return d


def band_for(score: float | None) -> str:
    if score is None:
        return "Not assessed"
    for threshold, name in QUALITY_BANDS:
        if score >= threshold:
            return name
    return "Poor"


def compute(ledger: Ledger, n_critical: int = 0, weights: dict[str, float] | None = None) -> ScoreCard:
    weights = {**DEFAULT_WEIGHTS, **(weights or {})}
    dims: dict[str, DimensionScore] = {}
    for d in DIMENSIONS:
        failed, evaluated = ledger.totals(d)
        assessed = evaluated > 0
        score = round(100.0 * (1 - failed / evaluated), 2) if assessed else None
        dims[d] = DimensionScore(
            d,
            score,
            failed,
            evaluated,
            float(weights.get(d, 0)),
            0.0,
            assessed,
            FORMULAS[d],
            units=ledger.by_unit(d),
        )
    total_w = sum(ds.weight for ds in dims.values() if ds.assessed and ds.weight > 0)
    overall = None
    explanation: list[str] = []
    if total_w > 0:
        overall = 0.0
        for ds in dims.values():
            if ds.assessed and ds.weight > 0:
                ds.effective_weight = ds.weight / total_w
                ds.contribution = ds.effective_weight * ds.score
                overall += ds.contribution
        overall = round(overall, 2)
    for ds in dims.values():
        if ds.assessed:
            explanation.append(
                f"{ds.dimension.title()}: {ds.evaluated - ds.failed:,}/{ds.evaluated:,} units passed "
                f"→ {ds.score:.2f}; weight {ds.weight:.2f} (effective {ds.effective_weight:.3f}) "
                f"→ contributes {ds.contribution:.2f} points."
            )
        else:
            explanation.append(
                f"{ds.dimension.title()}: not assessed (no applicable rule or reference data); "
                "its weight is redistributed."
            )
    raw_band = band_for(overall)
    band, gated = raw_band, False
    order = [b for _, b in QUALITY_BANDS]
    if n_critical > 0 and overall is not None and order.index(raw_band) < order.index(GATE_CAP_BAND):
        band, gated = GATE_CAP_BAND, True
        explanation.append(
            f"Critical-issue gate: {n_critical} critical issue(s) found, so the band is capped at "
            f"'{GATE_CAP_BAND}' although the score alone would be '{raw_band}'."
        )
    return ScoreCard(overall, band, raw_band, gated, dims, weights, explanation)
