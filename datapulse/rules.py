"""Configurable validation rules.

A ``RuleSet`` combines two sources:

* **auto** rules, suggested from the profile (e.g. "this column looks like an e-mail,
  so validate e-mail format"; "``*_id`` column is 100 % unique, so treat it as a key");
* **user** rules, from a YAML file or the in-app rule editor, which always win.

Every rule records its ``source`` so reports can state whether a finding came from
automatic detection or from business configuration. This is how the platform
separates "detectable from the data alone" from "requires business context".
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

from .expressions import UnsafeExpressionError, parse_rule
from .profiling import HINTS, DatasetProfile

NON_NEGATIVE_HINT = re.compile(
    r"qty|quantity|price|cost|amount|salary|income|revenue|age$|stock|count|total", re.I
)
NO_FUTURE_HINT = re.compile(
    r"birth|dob|signup|created|hire|order|registered|joined|restock|updated|transaction", re.I
)


@dataclass
class ColumnRule:
    column: str
    type: str | None = None  # integer|float|date|email|phone|string|categorical|identifier
    required: bool = False  # missing values count as completeness failures (default for all)
    optional: bool = False  # nulls are expected (e.g. termination_date) -> not penalised
    unique: bool = False
    unique_case_insensitive: bool = False
    pattern: str | None = None
    min: float | None = None
    max: float | None = None
    min_date: str | None = None
    max_date: str | None = None
    no_future: bool = False
    allowed_values: list[str] | None = None
    reference: dict | None = None  # {"dataset": name, "column": col} -> domain / FK check
    reference_kind: str = "foreign_key"  # foreign_key (consistency) | domain (validity)
    dayfirst: bool | None = None
    criticality: str = "medium"  # high | medium | low
    source: str = "auto"
    notes: str = ""


@dataclass
class RowRule:
    name: str
    expression: str
    description: str = ""
    dimension: str = "consistency"
    criticality: str = "medium"
    source: str = "user"


@dataclass
class AccuracyRule:
    """Compare a column with a trusted reference value looked up by key."""

    name: str
    column: str
    key: str
    reference_dataset: str
    reference_key: str
    reference_column: str
    tolerance: float = 0.0  # absolute tolerance for numbers
    relative_tolerance: float = 0.0
    criticality: str = "high"
    source: str = "user"


@dataclass
class FreshnessRule:
    column: str
    max_age_days: int
    as_of: str | None = None  # ISO date; None = today
    source: str = "user"


_TOP_LEVEL_KEYS = {
    "dataset",
    "as_of",
    "primary_key",
    "columns",
    "row_rules",
    "accuracy_rules",
    "freshness",
    "disable_auto",
}


@dataclass
class RuleSet:
    dataset: str = "dataset"
    primary_key: list[str] = field(default_factory=list)
    columns: dict[str, ColumnRule] = field(default_factory=dict)
    row_rules: list[RowRule] = field(default_factory=list)
    accuracy_rules: list[AccuracyRule] = field(default_factory=list)
    freshness: list[FreshnessRule] = field(default_factory=list)
    as_of: str | None = None
    disable_auto: bool = False

    # ---------------------------------------------------------------- I/O ---
    def to_dict(self) -> dict:
        return {
            "dataset": self.dataset,
            "as_of": self.as_of,
            "primary_key": self.primary_key,
            "columns": {
                k: {
                    kk: vv
                    for kk, vv in asdict(v).items()
                    if vv not in (None, False, "", []) and kk != "column"
                }
                for k, v in self.columns.items()
            },
            "row_rules": [asdict(r) for r in self.row_rules],
            "accuracy_rules": [asdict(r) for r in self.accuracy_rules],
            "freshness": [asdict(r) for r in self.freshness],
        }

    def to_yaml(self) -> str:
        return yaml.safe_dump(self.to_dict(), sort_keys=False, allow_unicode=True)

    @classmethod
    def from_dict(cls, d: dict) -> RuleSet:
        d = d or {}
        if not isinstance(d, dict):
            raise ValueError("A rules file must be a YAML mapping (key: value).")
        unknown = set(d) - _TOP_LEVEL_KEYS
        if unknown:  # a typo must not silently switch a rule off
            raise ValueError(
                f"Unknown rules section(s): {', '.join(sorted(unknown))}. "
                f"Allowed: {', '.join(sorted(_TOP_LEVEL_KEYS))}."
            )
        rs = cls(
            dataset=d.get("dataset", "dataset"),
            primary_key=list(d.get("primary_key") or []),
            as_of=d.get("as_of"),
            disable_auto=bool(d.get("disable_auto", False)),
        )
        known = set(ColumnRule.__dataclass_fields__)
        for col, spec in (d.get("columns") or {}).items():
            bad = set(spec or {}) - known
            if bad:
                raise ValueError(f"Column '{col}': unknown rule key(s) {', '.join(sorted(bad))}.")
            spec = dict(spec or {})
            spec.setdefault("source", "user")
            rs.columns[col] = ColumnRule(column=col, **spec)
        for r in d.get("row_rules") or []:
            r.setdefault("source", "user")
            parse_rule(r["expression"])  # validate early: fail on unsafe rules at load time
            rs.row_rules.append(RowRule(**r))
        for r in d.get("accuracy_rules") or []:
            r.setdefault("source", "user")
            rs.accuracy_rules.append(AccuracyRule(**r))
        for r in d.get("freshness") or []:
            r.setdefault("source", "user")
            rs.freshness.append(FreshnessRule(**r))
        return rs

    @classmethod
    def from_yaml(cls, text: str) -> RuleSet:
        data = yaml.safe_load(text)  # safe_load: never constructs arbitrary Python objects
        if data is not None and not isinstance(data, dict):
            raise ValueError("Rule file must be a YAML mapping.")
        return cls.from_dict(data or {})

    @classmethod
    def from_file(cls, path) -> RuleSet:
        return cls.from_yaml(Path(path).read_text(encoding="utf-8"))

    def referenced_datasets(self) -> set[str]:
        out = {c.reference["dataset"] for c in self.columns.values() if c.reference}
        out |= {a.reference_dataset for a in self.accuracy_rules}
        return out - {"__self__"}


def suggest_rules(profile: DatasetProfile, dataset: str = "dataset") -> RuleSet:
    """Derive conservative rules from the profile alone (source='auto')."""
    rs = RuleSet(dataset=dataset)
    for name, cp in profile.columns.items():
        r = ColumnRule(column=name, source="auto")
        t = cp.semantic_type
        if t in ("integer", "float"):
            r.type = t
            if NON_NEGATIVE_HINT.search(name) and cp.numeric and cp.numeric.get("p01", 0) >= 0:
                r.min = 0.0
                r.notes = "Non-negative assumed from column name (heuristic: confirm with the business)."
        elif t in ("date", "datetime"):
            r.type = "date"
            if NO_FUTURE_HINT.search(name):
                r.no_future = True
            r.min_date = "1900-01-01"
        elif t in ("email", "phone"):
            r.type = t
        elif t == "categorical":
            r.type = "categorical"
        elif t in ("identifier", "national_id"):
            r.type = "identifier"
        if cp.key_candidate:
            r.unique = True
            r.required = True
            r.criticality = "high"
            if not rs.primary_key and HINTS["identifier"].search(name) and t == "identifier":
                rs.primary_key = [name]
        if t == "national_id" and cp.unique_ratio > 0.95:
            r.unique, r.criticality = True, "high"
        rs.columns[name] = r
    # temporal ordering between paired date columns, e.g. order_date <= ship_date
    dates = [c for c, cp in profile.columns.items() if cp.semantic_type in ("date", "datetime")]
    pairs = [
        ("start", "end"),
        ("order", "ship"),
        ("hire", "termination"),
        ("birth", "hire"),
        ("created", "updated"),
        ("signup", "last_updated"),
        ("from", "to"),
    ]
    for a_kw, b_kw in pairs:
        for a in dates:
            for b in dates:
                if a != b and a_kw in a.lower() and b_kw in b.lower():
                    rs.row_rules.append(
                        RowRule(
                            name=f"{b}_after_{a}",
                            expression=f"{b} >= {a}",
                            source="auto",
                            description=f"'{b}' should not be earlier than '{a}' (inferred from column names).",
                        )
                    )
    return rs


def merge(auto: RuleSet, user: RuleSet | None) -> RuleSet:
    """User rules override auto rules field-by-field; auto rules fill the gaps."""
    if user is None:
        return auto
    out = RuleSet(
        dataset=user.dataset or auto.dataset,
        primary_key=user.primary_key or auto.primary_key,
        as_of=user.as_of,
        disable_auto=user.disable_auto,
    )
    # dataset order first, then user-only columns: deterministic across processes (sets are hash-randomised)
    cols = list(auto.columns) + [c for c in user.columns if c not in auto.columns]
    for c in cols:
        a, u = auto.columns.get(c), user.columns.get(c)
        if u is None:
            out.columns[c] = a
        elif a is None or user.disable_auto:
            out.columns[c] = u
        else:
            merged = ColumnRule(**asdict(a))
            defaults = ColumnRule(column=c)
            for k, v in asdict(u).items():
                if k in ("column",):
                    continue
                if v != getattr(defaults, k) or k == "source":
                    setattr(merged, k, v)
            merged.source = "user"
            out.columns[c] = merged
    user_names = {r.name for r in user.row_rules}
    user_exprs = {r.expression.replace(" ", "") for r in user.row_rules}
    out.row_rules = list(user.row_rules) + [
        r
        for r in auto.row_rules
        if r.name not in user_names
        and r.expression.replace(" ", "") not in user_exprs
        and not user.disable_auto
    ]
    out.accuracy_rules = list(user.accuracy_rules) + list(auto.accuracy_rules)
    out.freshness = list(user.freshness) or list(auto.freshness)
    return out


def validate_ruleset(rs: RuleSet, columns: list[str]) -> list[str]:
    """Return human-readable problems with a rule set (unknown columns, bad regex, unsafe rules)."""
    problems = []
    for c, r in rs.columns.items():
        if c not in columns:
            problems.append(f"Rule for unknown column '{c}' will be ignored.")
        if r.pattern:
            try:
                re.compile(r.pattern)
            except re.error as e:
                problems.append(f"Invalid regex for '{c}': {e}")
    for rr in rs.row_rules:
        try:
            parse_rule(rr.expression)
        except UnsafeExpressionError as e:
            problems.append(f"Rule '{rr.name}' rejected: {e}")
    for k in rs.primary_key:
        if k not in columns:
            problems.append(f"Primary key column '{k}' does not exist.")
    return problems
