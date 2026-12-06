"""Shared structures for all checks.

``Issue``  - one finding (what, where, how many, evidence).
``Ledger`` - per-dimension bookkeeping of *evaluated* and *failed* units, used by the
             scoring engine. Failures are stored as boolean masks and OR-ed together,
             so a cell that fails two validity checks (e.g. bad format *and* out of
             range) is counted once, not twice.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..config import settings
from ..profiling import DatasetProfile
from ..rules import RuleSet

DETECTION_LABELS = {
    "automatic": "Automatic (data alone)",
    "rule": "Business rule (configured)",
    "heuristic": "Heuristic (needs confirmation)",
    "reference": "Reference data",
    "statistical": "Statistical",
    "ml": "Machine learning",
    "monitoring": "Monitoring (vs. previous run)",
}


@dataclass
class Issue:
    check: str
    title: str
    dimension: str  # completeness/validity/... or "anomaly"/"monitoring"
    column: str | None
    affected_count: int
    evaluated_count: int
    detection: str = "automatic"
    scored: bool = True  # contributes to the quality score
    needs_business_context: bool = False
    description: str = ""
    evidence: dict = field(default_factory=dict)
    criticality: str = "medium"
    column_level: bool = False  # describes the column as a whole, not specific rows
    row_index: np.ndarray = field(default_factory=lambda: np.array([], dtype=int), repr=False)
    # filled by the severity / recommendation stage
    severity: str = ""
    severity_points: int = 0
    priority: float = 0.0
    why_it_matters: str = ""
    recommendation: str = ""
    fix_operation: str | None = None

    @property
    def affected_pct(self) -> float:
        return 100.0 * self.affected_count / max(self.evaluated_count, 1)

    @property
    def id(self) -> str:
        return hashlib.md5(
            f"{self.check}|{self.column}|{self.title}".encode(), usedforsecurity=False
        ).hexdigest()[:10]

    def to_dict(self, max_rows: int = 200) -> dict:
        return {
            "id": self.id,
            "check": self.check,
            "title": self.title,
            "dimension": self.dimension,
            "column": self.column,
            "affected_count": int(self.affected_count),
            "evaluated_count": int(self.evaluated_count),
            "affected_pct": round(self.affected_pct, 3),
            "detection": self.detection,
            "scored": self.scored,
            "needs_business_context": self.needs_business_context,
            "description": self.description,
            "evidence": self.evidence,
            "criticality": self.criticality,
            "severity": self.severity,
            "severity_points": self.severity_points,
            "priority": round(self.priority, 3),
            "why_it_matters": self.why_it_matters,
            "recommendation": self.recommendation,
            "fix_operation": self.fix_operation,
            "column_level": self.column_level,
            "row_index_sample": [int(i) for i in self.row_index[:max_rows]],
        }


class Ledger:
    def __init__(self, n_rows: int):
        self.n = n_rows
        self._units: dict[str, dict[str, tuple[np.ndarray, np.ndarray]]] = {}

    def record(self, dimension: str, unit: str, evaluated, failed) -> None:
        ev = np.asarray(evaluated, dtype=bool)
        fl = np.asarray(failed, dtype=bool) & ev
        dim = self._units.setdefault(dimension, {})
        if unit in dim:
            e0, f0 = dim[unit]
            dim[unit] = (e0 | ev, f0 | fl)
        else:
            dim[unit] = (ev, fl)

    def totals(self, dimension: str) -> tuple[int, int]:
        """Return (failed_units, evaluated_units) for a dimension."""
        units = self._units.get(dimension, {})
        evaluated = sum(int(e.sum()) for e, _ in units.values())
        failed = sum(int((f & e).sum()) for e, f in units.values())
        return failed, evaluated

    def by_unit(self, dimension: str) -> dict[str, tuple[int, int]]:
        return {u: (int((f & e).sum()), int(e.sum())) for u, (e, f) in self._units.get(dimension, {}).items()}

    def failed_cells_by_column(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for units in self._units.values():
            for u, (e, f) in units.items():
                if not u.startswith("__"):
                    out[u] = out.get(u, 0) + int((f & e).sum())
        return out


def mask_value(v, semantic_type: str | None) -> str:
    """Mask PII so it can be shown as evidence without exposing the full value."""
    s = str(v)
    if semantic_type == "email" and "@" in s:
        user, _, dom = s.partition("@")
        return (user[:1] + "***@" + dom) if user else "***@" + dom
    if semantic_type in ("phone", "national_id"):
        return re.sub(r"\d", "•", s[:-2]) + s[-2:] if len(s) > 2 else "••"
    if semantic_type == "person_name":
        return s[:1] + "***"
    return s


@dataclass
class CheckContext:
    raw: pd.DataFrame
    profile: DatasetProfile
    rules: RuleSet
    references: dict[str, pd.DataFrame]
    as_of: pd.Timestamp
    ledger: Ledger
    issues: list[Issue] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    exact_dup_extra: np.ndarray | None = None  # rows that are redundant exact copies

    @property
    def typed(self) -> pd.DataFrame:
        return self.profile.typed

    def stype(self, col: str) -> str | None:
        cp = self.profile.columns.get(col)
        return cp.semantic_type if cp else None

    def examples(self, col: str, mask, k: int = 5) -> list[str]:
        vals = self.raw.loc[np.asarray(mask, dtype=bool), col] if col in self.raw else pd.Series(dtype=object)
        st = self.stype(col)
        out = []
        for v in vals.dropna().astype(str).unique()[:k]:
            out.append(mask_value(v, st) if st in settings.pii_semantic_types else v)
        return out

    def add(self, issue: Issue, mask=None, column_level: bool = False) -> Issue | None:
        """Register an issue. Row-level issues need a mask; column-level findings
        (e.g. a skewed distribution) describe the column as a whole."""
        if column_level:
            issue.column_level = True
            issue.row_index = np.array([], dtype=int)
            issue.affected_count = 0
            self.issues.append(issue)
            return issue
        m = np.asarray(mask, dtype=bool)
        issue.row_index = np.flatnonzero(m)
        issue.affected_count = int(m.sum()) if issue.affected_count < 0 else issue.affected_count
        if issue.affected_count <= 0:
            return None
        self.issues.append(issue)
        return issue
