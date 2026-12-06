"""Dataset profiling and semantic type inference.

The profiler answers "what is this column *supposed* to be?" from two signals:

1. **Value evidence** - the share of values that parse as a number, a date,
   an e-mail, a phone number, etc.
2. **Name evidence** - column-name hints such as ``*_date``, ``email`` or ``*_id``.

Name hints lower the evidence threshold but never override strong contrary
evidence. Each column ends up with a *semantic type* that later drives which
validity checks apply. The profiler also builds a ``typed`` frame (numbers as
float, dates as datetime64) that the checks operate on.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

DISGUISED_MISSING = {
    "na",
    "n/a",
    "n.a.",
    "nan",
    "null",
    "none",
    "nil",
    "-",
    "--",
    "---",
    "?",
    "??",
    "unknown",
    "not available",
    "missing",
    "#n/a",
    "undefined",
    "tbd",
    "empty",
    "blank",
    "no data",
}

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}$")
PHONE_ALLOWED_RE = re.compile(r"^\+?[\d\s().\-]+$")

HINTS = {
    "email": re.compile(r"(^|_)e?-?mail", re.I),
    "phone": re.compile(r"phone|mobile|(^|_)tel($|_)|cell|fax", re.I),
    "date": re.compile(r"date|_at$|_on$|dob|birth|time|timestamp|updated|created|modified|period", re.I),
    "identifier": re.compile(r"(^id$|_id$|^id_|code$|^sku$|_no$|number$|uuid|_key$|^key$)", re.I),
    "national_id": re.compile(r"national_?id|ssn|passport|(^|_)nid($|_)", re.I),
    "person_name": re.compile(r"(first|last|middle|full|sur|given|family)_?name|^name$", re.I),
}

# (family label, regex, strptime format or None if resolved later)
DATE_FAMILIES: list[tuple[str, re.Pattern, str | None]] = [
    ("YYYY-MM-DD", re.compile(r"^\d{4}-\d{1,2}-\d{1,2}$"), "%Y-%m-%d"),
    (
        "YYYY-MM-DD hh:mm",
        re.compile(r"^\d{4}-\d{2}-\d{2}[ T]\d{1,2}:\d{2}(:\d{2})?(\.\d+)?(Z|[+-]\d{2}:?\d{2})?$"),
        "ISO8601",
    ),
    ("YYYY/MM/DD", re.compile(r"^\d{4}/\d{1,2}/\d{1,2}$"), "%Y/%m/%d"),
    ("NN/NN/YYYY", re.compile(r"^\d{1,2}/\d{1,2}/\d{4}$"), None),
    ("NN-NN-YYYY", re.compile(r"^\d{1,2}-\d{1,2}-\d{4}$"), None),
    ("NN.NN.YYYY", re.compile(r"^\d{1,2}\.\d{1,2}\.\d{4}$"), None),
    ("Mon DD YYYY", re.compile(r"^[A-Za-z]{3,9}\.? \d{1,2},? \d{4}$"), "MONTHNAME"),
    ("DD Mon YYYY", re.compile(r"^\d{1,2} [A-Za-z]{3,9},? \d{4}$"), "%d %b %Y"),
    ("YYYYMMDD", re.compile(r"^(19|20)\d{6}$"), "%Y%m%d"),
]
_NUM_CLEAN = re.compile(r"[\s$€£¥,%]")


def is_missing_token(v) -> bool:
    return isinstance(v, str) and v.strip().lower() in DISGUISED_MISSING


def missing_masks(s: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Return (true_null_mask, disguised_missing_mask)."""
    null = s.isna()
    stripped = s.where(~null, "").astype(str).str.strip()
    disguised = (~null) & (stripped.str.lower().isin(DISGUISED_MISSING) | (stripped == ""))
    return null, disguised


def to_numeric(s: pd.Series) -> pd.Series:
    """Parse text to float. Strips currency symbols, spaces, thousands separators and %."""
    txt = s.astype("string").str.strip()
    cleaned = txt.str.replace(_NUM_CLEAN, "", regex=True)
    # "(123)" accounting negatives
    cleaned = cleaned.str.replace(r"^\((.*)\)$", r"-\1", regex=True)
    return pd.to_numeric(cleaned, errors="coerce").astype(float)


@dataclass
class DateParse:
    values: pd.Series  # datetime64 (NaT where not parsed)
    family: pd.Series  # format family label per row (None where not a date pattern)
    dominant: str | None
    dayfirst: bool | None  # resolution for NN/NN/YYYY families
    ambiguous: bool  # day/month order could not be determined from the data


def parse_dates(s: pd.Series, dayfirst: bool | None = None) -> DateParse:
    txt = s.astype("string").str.strip()
    family = pd.Series(pd.NA, index=s.index, dtype="string")
    out = pd.Series(pd.NaT, index=s.index, dtype="datetime64[ns]")
    present = txt.notna()
    for label, rx, _ in DATE_FAMILIES:
        m = present & family.isna() & txt.str.match(rx).fillna(False)
        family[m] = label
    # resolve day/month order for numeric families using values > 12
    ambiguous = False
    num_fams = family.isin(["NN/NN/YYYY", "NN-NN-YYYY", "NN.NN.YYYY"]).fillna(False)
    if dayfirst is None and num_fams.any():
        parts = txt[num_fams].str.extract(r"^(\d{1,2})\D(\d{1,2})\D")
        a, b = parts[0].astype(int), parts[1].astype(int)
        # only values where exactly one part exceeds 12 are evidence ("31/31/2020" is just invalid)
        first_gt = int(((a > 12) & (b <= 12)).sum())
        second_gt = int(((b > 12) & (a <= 12)).sum())
        if first_gt or second_gt:
            dayfirst = first_gt >= second_gt
            ambiguous = bool(first_gt and second_gt)  # both orders observed: needs review
        else:
            dayfirst, ambiguous = False, True  # no evidence: default to month-first, flag for review
    for label, _, fmt in DATE_FAMILIES:
        m = (family == label).fillna(False)
        if not m.any():
            continue
        vals = txt[m]
        if fmt is None:
            sep = label[2]
            fmt = f"%d{sep}%m{sep}%Y" if dayfirst else f"%m{sep}%d{sep}%Y"
            parsed = pd.to_datetime(vals, format=fmt, errors="coerce")
        elif fmt == "ISO8601":
            parsed = pd.to_datetime(vals, format="ISO8601", errors="coerce", utc=True).dt.tz_localize(None)
        elif fmt == "MONTHNAME":
            norm = vals.str.replace(".", "", regex=False).str.replace(",", "", regex=False)
            parsed = pd.to_datetime(norm, format="%b %d %Y", errors="coerce")
            miss = parsed.isna()
            if miss.any():
                parsed[miss] = pd.to_datetime(norm[miss], format="%B %d %Y", errors="coerce")
        else:
            parsed = pd.to_datetime(vals, format=fmt, errors="coerce")
        out[m] = parsed.astype("datetime64[ns]")
    counts = family.value_counts()
    dominant = str(counts.index[0]) if len(counts) else None
    return DateParse(out, family, dominant, dayfirst, ambiguous)


@dataclass
class ColumnProfile:
    name: str
    semantic_type: str
    n_rows: int
    n_missing: int
    n_disguised_missing: int
    n_present: int
    n_unique: int
    unique_ratio: float
    top_values: list = field(default_factory=list)
    numeric: dict = field(default_factory=dict)
    dates: dict = field(default_factory=dict)
    text: dict = field(default_factory=dict)
    conformity: float | None = None
    whitespace_count: int = 0
    key_candidate: bool = False
    pii: bool = False
    type_evidence: dict = field(default_factory=dict)
    category_counts: dict = field(default_factory=dict)  # top 30 + "__other__" (non-PII only), for drift

    @property
    def missing_pct(self) -> float:
        return 100.0 * (self.n_missing + self.n_disguised_missing) / max(self.n_rows, 1)

    def to_dict(self, include_values: bool = True) -> dict:
        d = asdict(self)
        d["missing_pct"] = round(self.missing_pct, 3)
        if not include_values or self.pii:
            d["top_values"] = [("<masked>", c) for _, c in self.top_values] if self.pii else d["top_values"]
        return d


@dataclass
class DatasetProfile:
    n_rows: int
    n_cols: int
    memory_mb: float
    columns: dict[str, ColumnProfile]
    typed: pd.DataFrame = field(repr=False)
    date_parses: dict[str, DateParse] = field(repr=False, default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "n_rows": self.n_rows,
            "n_cols": self.n_cols,
            "memory_mb": self.memory_mb,
            "columns": {k: v.to_dict() for k, v in self.columns.items()},
        }


PII_TYPES = {"email", "phone", "person_name", "national_id"}


def infer_semantic_type(name: str, s: pd.Series, present_mask: pd.Series) -> tuple[str, dict]:
    vals = s[present_mask].astype(str).str.strip()
    n = len(vals)
    if n == 0:
        return "empty", {}
    sample = vals if n <= 20_000 else vals.sample(20_000, random_state=0)
    m = len(sample)
    ev = {
        "email": float(sample.str.match(EMAIL_RE).mean()),
        "numeric": float(to_numeric(sample).notna().mean()),
    }
    digits = sample.str.count(r"\d")
    ev["phone"] = float((sample.str.match(PHONE_ALLOWED_RE) & digits.between(7, 15)).mean())
    dp = parse_dates(sample)
    ev["date"] = float(dp.values.notna().mean())
    ev["date_pattern"] = float(dp.family.notna().mean())
    nunique = vals.nunique()
    ev["unique_ratio"] = nunique / n
    hint = {k: bool(rx.search(name)) for k, rx in HINTS.items()}

    if hint["email"] and ev["email"] >= 0.3 or ev["email"] >= 0.6:
        return "email", ev
    if ev["date_pattern"] >= 0.8 or (hint["date"] and ev["date_pattern"] >= 0.3):
        return ("datetime" if (dp.family == "YYYY-MM-DD hh:mm").mean() > 0.5 else "date"), ev
    if hint["phone"] and ev["phone"] >= 0.3 or (ev["phone"] >= 0.8 and ev["numeric"] < 0.5):
        return "phone", ev
    if hint["national_id"]:
        return "national_id", ev
    if hint["identifier"]:  # primary or foreign key; uniqueness is checked separately
        return "identifier", ev
    if ev["numeric"] >= 0.9:
        nums = to_numeric(sample).dropna()
        if set(nums.unique()).issubset({0.0, 1.0}) and nunique <= 2 and m > 10:
            return "boolean", ev
        return ("integer" if (nums == np.round(nums)).all() else "float"), ev
    if set(sample.str.lower().unique()).issubset({"true", "false", "yes", "no", "y", "n", "t", "f"}):
        return "boolean", ev
    if hint["person_name"]:
        return "person_name", ev
    if nunique <= 50 or (ev["unique_ratio"] <= 0.05 and nunique < 1000):
        return "categorical", ev
    return "text", ev


def profile_dataset(
    df: pd.DataFrame,
    type_overrides: dict[str, str] | None = None,
    date_options: dict[str, bool] | None = None,
) -> DatasetProfile:
    type_overrides = type_overrides or {}
    date_options = date_options or {}
    columns: dict[str, ColumnProfile] = {}
    typed = pd.DataFrame(index=df.index)
    date_parses: dict[str, DateParse] = {}
    n = len(df)
    for col in df.columns:
        s = df[col]
        null, disguised = missing_masks(s)
        present = ~(null | disguised)
        stype, ev = infer_semantic_type(col, s, present)
        stype = type_overrides.get(col, stype)
        vals = s[present].astype(str)
        stripped = vals.str.strip()
        vc = stripped.value_counts()
        cp = ColumnProfile(
            name=col,
            semantic_type=stype,
            n_rows=n,
            n_missing=int(null.sum()),
            n_disguised_missing=int(disguised.sum()),
            n_present=int(present.sum()),
            n_unique=int(vc.size),
            unique_ratio=float(vc.size / max(present.sum(), 1)),
            top_values=[(str(k), int(v)) for k, v in vc.head(10).items()],
            whitespace_count=int((vals != stripped).sum()),
            pii=stype in PII_TYPES,
            type_evidence={k: round(v, 4) for k, v in ev.items()},
        )
        if stype in ("categorical", "boolean") and stype not in PII_TYPES:
            top = vc.head(30)
            cp.category_counts = {str(k): int(v) for k, v in top.items()}
            other = int(vc.iloc[30:].sum()) if vc.size > 30 else 0
            if other:
                cp.category_counts["__other__"] = other
        lens = stripped.str.len()
        if len(lens):
            cp.text = {
                "min_len": int(lens.min()),
                "max_len": int(lens.max()),
                "mean_len": round(float(lens.mean()), 2),
            }
        if stype in ("integer", "float", "boolean"):
            num = to_numeric(s.where(present))
            typed[col] = num
            ok = num[present].dropna()
            cp.conformity = float(len(ok) / max(present.sum(), 1))
            if len(ok):
                q = ok.quantile([0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99]).to_dict()
                cp.numeric = {
                    "min": float(ok.min()),
                    "max": float(ok.max()),
                    "mean": float(ok.mean()),
                    "std": float(ok.std(ddof=1)) if len(ok) > 1 else 0.0,
                    "median": float(q[0.5]),
                    "q1": float(q[0.25]),
                    "q3": float(q[0.75]),
                    "p01": float(q[0.01]),
                    "p99": float(q[0.99]),
                    "skew": float(ok.skew()) if len(ok) > 2 else 0.0,
                    "kurtosis": float(ok.kurt()) if len(ok) > 3 else 0.0,
                    "n_negative": int((ok < 0).sum()),
                    "n_zero": int((ok == 0).sum()),
                    "deciles": [float(x) for x in ok.quantile(np.linspace(0, 1, 11)).values],
                }
                # baseline histogram for drift (PSI): decile edges + the *observed* share per bin.
                # Observed shares matter for discrete data, where tied deciles break the 10 % assumption.
                inner = np.unique(np.asarray(cp.numeric["deciles"][1:-1]))
                counts = np.bincount(
                    np.searchsorted(inner, ok.to_numpy(float), side="right"), minlength=len(inner) + 1
                )
                cp.numeric["psi_bins"] = {
                    "edges": [float(e) for e in inner],
                    "props": [float(c) for c in counts / counts.sum()],
                }
        elif stype in ("date", "datetime"):
            dp = parse_dates(s.where(present), dayfirst=date_options.get(col))
            date_parses[col] = dp
            typed[col] = dp.values
            ok = dp.values[present].dropna()
            cp.conformity = float(len(ok) / max(present.sum(), 1))
            fam = dp.family[present].value_counts()
            cp.dates = {
                "min": ok.min().date().isoformat() if len(ok) else None,
                "max": ok.max().date().isoformat() if len(ok) else None,
                "formats": {str(k): int(v) for k, v in fam.items()},
                "dominant_format": dp.dominant,
                "dayfirst": dp.dayfirst,
                "ambiguous_day_month": dp.ambiguous,
            }
        else:
            typed[col] = s.where(present).astype(object).map(lambda v: v.strip() if isinstance(v, str) else v)
            if stype == "email":
                cp.conformity = float(stripped.str.match(EMAIL_RE).mean()) if len(stripped) else None
        cp.key_candidate = (
            stype in ("identifier", "national_id", "email", "integer")
            and bool(HINTS["identifier"].search(col) or stype in ("identifier", "national_id"))
            and cp.unique_ratio >= 0.95
            and cp.n_present >= 0.9 * n
        )
        columns[col] = cp
    mem = float(df.memory_usage(deep=True).sum() / 1e6)
    return DatasetProfile(
        n_rows=n,
        n_cols=df.shape[1],
        memory_mb=round(mem, 2),
        columns=columns,
        typed=typed,
        date_parses=date_parses,
    )
