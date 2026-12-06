"""Synthetic business datasets with *labelled* data-quality defects.

Every defect injected here is recorded in a ground-truth dictionary keyed by
``"<check_id>|<column>"`` -> list of row positions. Because we know exactly which
cells are wrong, we can measure the detection engine's precision and recall
(see ``scripts/evaluate_detection.py``) instead of claiming it "works".

Design notes
------------
* A seeded ``numpy.random.Generator`` makes every dataset reproducible.
* Each column keeps a pool of still-clean rows, so two defects never land in the
  same cell (otherwise ground truth would be ambiguous).
* Exact-duplicate rows are appended *after* cell-level defects, and ground truth
  is extended so that a copied defective row is labelled in the copy too.
* ``error_scale`` multiplies all defect rates; the demo uses it to simulate a data
  quality programme improving a dataset over successive months.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

FIRST_NAMES = [
    "James",
    "Mary",
    "Robert",
    "Patricia",
    "John",
    "Jennifer",
    "Michael",
    "Linda",
    "David",
    "Elizabeth",
    "Omar",
    "Fatima",
    "Ahmed",
    "Layla",
    "Yusuf",
    "Noor",
    "Hassan",
    "Sara",
    "Wei",
    "Mei",
    "Raj",
    "Priya",
    "Lucas",
    "Emma",
    "Noah",
    "Olivia",
    "Liam",
    "Sofia",
    "Mateo",
    "Chloe",
    "Ali",
    "Huda",
    "Karim",
    "Rania",
    "Daniel",
    "Grace",
    "Samuel",
    "Leila",
]
LAST_NAMES = [
    "Smith",
    "Johnson",
    "Williams",
    "Brown",
    "Jones",
    "Garcia",
    "Miller",
    "Davis",
    "Haddad",
    "Khalil",
    "Mansour",
    "Nasser",
    "Saleh",
    "Chen",
    "Wang",
    "Patel",
    "Sharma",
    "Martin",
    "Bernard",
    "Muller",
    "Schmidt",
    "Rossi",
    "Silva",
    "Kim",
    "Lee",
    "Nguyen",
    "Hughes",
    "Taylor",
    "Wilson",
    "Anderson",
    "Thomas",
    "Moore",
    "Jackson",
    "White",
    "Harris",
]
COUNTRY_CITIES = {
    "United States": ["New York", "Chicago", "Austin", "Seattle", "Boston"],
    "Canada": ["Toronto", "Vancouver", "Montreal"],
    "United Kingdom": ["London", "Manchester", "Leeds"],
    "Germany": ["Berlin", "Munich", "Hamburg"],
    "France": ["Paris", "Lyon", "Marseille"],
    "Saudi Arabia": ["Riyadh", "Jeddah", "Dammam"],
    "United Arab Emirates": ["Dubai", "Abu Dhabi", "Sharjah"],
    "Egypt": ["Cairo", "Alexandria", "Giza"],
    "Jordan": ["Amman", "Irbid", "Zarqa"],
    "India": ["Mumbai", "Delhi", "Bangalore"],
}
COUNTRY_REFERENCE = [
    # name, iso2, iso3, aliases (pipe separated) -- trusted reference list
    ("United States", "US", "USA", "USA|U.S.|U.S.A.|United States of America|America"),
    ("Canada", "CA", "CAN", "CAN"),
    ("United Kingdom", "GB", "GBR", "UK|U.K.|Great Britain|England"),
    ("Germany", "DE", "DEU", "Deutschland|GER"),
    ("France", "FR", "FRA", "FRA"),
    ("Saudi Arabia", "SA", "SAU", "KSA|Kingdom of Saudi Arabia"),
    ("United Arab Emirates", "AE", "ARE", "UAE|Emirates"),
    ("Egypt", "EG", "EGY", "Arab Republic of Egypt"),
    ("Jordan", "JO", "JOR", "Hashemite Kingdom of Jordan"),
    ("India", "IN", "IND", "Bharat"),
]
TIERS = ["Bronze", "Silver", "Gold", "Platinum"]
CATEGORIES = ["Electronics", "Home & Kitchen", "Sports", "Books", "Clothing", "Beauty"]
DEPARTMENTS = {
    "Engineering": (
        85_000,
        160_000,
        ["Software Engineer", "Data Engineer", "QA Engineer", "Engineering Manager"],
    ),
    "Sales": (45_000, 110_000, ["Account Executive", "Sales Manager", "Sales Associate"]),
    "Marketing": (50_000, 115_000, ["Marketing Specialist", "Content Strategist", "Marketing Manager"]),
    "Finance": (60_000, 130_000, ["Financial Analyst", "Accountant", "Finance Manager"]),
    "HR": (45_000, 100_000, ["HR Generalist", "Recruiter", "HR Manager"]),
    "Operations": (40_000, 105_000, ["Operations Analyst", "Logistics Coordinator", "Operations Manager"]),
}
AS_OF = date(2026, 12, 1)  # the "today" used by the synthetic data and its freshness rules


@dataclass
class Injector:
    """Tracks clean-cell pools and ground-truth labels while injecting defects."""

    df: pd.DataFrame
    rng: np.random.Generator
    scale: float = 1.0
    truth: dict[str, list[int]] = field(default_factory=dict)
    _pools: dict[str, set[int]] = field(default_factory=dict)

    def pick(self, column: str, rate: float, eligible: np.ndarray | None = None) -> np.ndarray:
        pool = self._pools.setdefault(column, set(range(len(self.df))))
        candidates = np.array(sorted(pool if eligible is None else pool & set(eligible.tolist())))
        n = int(round(len(self.df) * rate * self.scale))
        n = min(n, len(candidates))
        if n <= 0:
            return np.array([], dtype=int)
        rows = self.rng.choice(candidates, size=n, replace=False)
        pool.difference_update(rows.tolist())
        return np.sort(rows)

    def reserve(self, column: str, rows) -> None:
        self._pools.setdefault(column, set(range(len(self.df)))).difference_update(list(rows))

    def label(self, check: str, column: str, rows) -> None:
        self.truth.setdefault(f"{check}|{column}", []).extend(int(r) for r in rows)

    def set(self, column: str, rows, values, check: str, label_column: str | None = None) -> None:
        if len(rows) == 0:
            return
        col_idx = self.df.columns.get_loc(column)
        self.df.iloc[rows, col_idx] = values
        self.label(check, label_column or column, rows)

    def append_exact_duplicates(self, rate: float) -> None:
        n = int(round(len(self.df) * rate * self.scale))
        if n <= 0:
            return
        src = np.sort(self.rng.choice(len(self.df), size=n, replace=False))
        start = len(self.df)
        copies = self.df.iloc[src].copy()
        self.df = pd.concat([self.df, copies], ignore_index=True)
        mapping = {int(s): start + i for i, s in enumerate(src)}
        for key, rows in list(self.truth.items()):
            extra = [mapping[r] for r in rows if r in mapping]
            self.truth[key] = rows + extra
        self.label("duplicate_rows", "__all__", list(src) + list(range(start, start + n)))

    def shuffle(self) -> None:
        """Shuffle rows so duplicates are not trivially at the bottom; remap labels."""
        perm = self.rng.permutation(len(self.df))
        inverse = np.empty_like(perm)
        inverse[perm] = np.arange(len(perm))
        self.df = self.df.iloc[perm].reset_index(drop=True)
        self.truth = {k: sorted(int(inverse[r]) for r in set(v)) for k, v in self.truth.items()}


def _fmt_dates(days: np.ndarray, base: date) -> list[str]:
    return [(base + timedelta(days=int(d))).isoformat() for d in days]


def _phone(rng, n) -> list[str]:
    return [f"+1-{rng.integers(200, 999)}-555-{rng.integers(0, 10000):04d}" for _ in range(n)]


def _alt_date_format(iso_values, fmt: str) -> list[str]:
    return [pd.Timestamp(v).strftime(fmt) for v in iso_values]


# --------------------------------------------------------------------------------------
def generate_customers(n: int = 5000, seed: int = 7, error_scale: float = 1.0):
    rng = np.random.default_rng(seed)
    first = rng.choice(FIRST_NAMES, n)
    last = rng.choice(LAST_NAMES, n)
    countries = rng.choice(
        list(COUNTRY_CITIES), n, p=[0.3, 0.08, 0.1, 0.08, 0.07, 0.12, 0.1, 0.06, 0.04, 0.05]
    )
    cities = [rng.choice(COUNTRY_CITIES[c]) for c in countries]
    domains = rng.choice(["gmail.com", "outlook.com", "yahoo.com", "company.org", "mail.net"], n)
    df = pd.DataFrame(
        {
            "customer_id": [f"CUST-{i:06d}" for i in range(1, n + 1)],
            "first_name": first,
            "last_name": last,
            "email": [
                f"{f.lower()}.{ln.lower()}{i}@{d}" for i, (f, ln, d) in enumerate(zip(first, last, domains))
            ],
            "phone": _phone(rng, n),
            "country": countries,
            "city": cities,
            "signup_date": _fmt_dates(rng.integers(0, 6 * 365, n), date(2019, 1, 1)),
            "date_of_birth": _fmt_dates(rng.integers(0, 45 * 365, n), date(1955, 1, 1)),
            "loyalty_tier": rng.choice(TIERS, n, p=[0.45, 0.3, 0.18, 0.07]),
            "annual_income": np.round(rng.lognormal(10.9, 0.45, n), -2),
            "last_updated": _fmt_dates(rng.integers(0, 700, n), AS_OF - timedelta(days=700)),
        }
    )
    # a record cannot be updated before the customer signed up
    df["last_updated"] = np.maximum(
        pd.to_datetime(df["last_updated"]), pd.to_datetime(df["signup_date"])
    ).dt.strftime("%Y-%m-%d")
    df = df.astype(object)
    inj = Injector(df, rng, error_scale)

    # same person registered twice (different id, same e-mail in different case)
    rows = inj.pick("email", 0.01, eligible=None)
    donors = rng.choice(np.array(sorted(inj._pools["email"])), len(rows), replace=False)
    inj.reserve("email", donors)
    for c in ("first_name", "last_name", "date_of_birth", "customer_id"):
        inj.reserve(c, rows)
        inj.reserve(c, donors)
    for r, d in zip(rows, donors):
        for c in ("first_name", "last_name", "date_of_birth"):
            df.at[r, c] = df.at[d, c]
    inj.set("email", rows, [str(v).upper() for v in df.loc[donors, "email"]], "duplicate_key")
    inj.label("duplicate_key", "email", donors)  # both sides of the pair share the key

    # --- completeness --------------------------------------------------------------
    for col, rate in [("email", 0.03), ("phone", 0.05), ("annual_income", 0.04), ("city", 0.02)]:
        inj.set(col, inj.pick(col, rate), np.nan, "missing_values")
    for col, rate in [("phone", 0.01), ("city", 0.01)]:
        rows = inj.pick(col, rate)
        inj.set(
            col, rows, rng.choice(["N/A", "unknown", "-", "null", "NULL"], len(rows)), "disguised_missing"
        )

    # --- validity ------------------------------------------------------------------
    rows = inj.pick("email", 0.02)
    bad = []
    for r in rows:
        e = df.at[r, "email"]
        bad.append(
            rng.choice(
                [
                    e.replace("@", ""),
                    e.replace("@", "@@"),
                    e.split(".")[0] + "@nodomain",
                    e.replace("@", " @ "),
                ]
            )
        )
    inj.set("email", rows, bad, "invalid_format")
    rows = inj.pick("phone", 0.015)
    inj.set("phone", rows, rng.choice(["12345", "555-CALL-NOW", "000", "phone"], len(rows)), "invalid_format")
    rows = inj.pick("signup_date", 0.005)
    inj.set(
        "signup_date",
        rows,
        rng.choice(["2023-02-30", "31/31/2020", "not a date", "2022-13-01"], len(rows)),
        "invalid_type",
    )
    rows = inj.pick("signup_date", 0.005)
    inj.set("signup_date", rows, _fmt_dates(rng.integers(30, 400, len(rows)), AS_OF), "future_date")
    rows = inj.pick("date_of_birth", 0.004)
    inj.set(
        "date_of_birth", rows, _fmt_dates(rng.integers(0, 3000, len(rows)), date(1880, 1, 1)), "out_of_range"
    )
    rows = inj.pick("date_of_birth", 0.003)
    inj.set("date_of_birth", rows, _fmt_dates(rng.integers(30, 900, len(rows)), AS_OF), "future_date")
    rows = inj.pick("annual_income", 0.003)
    inj.set(
        "annual_income", rows, -np.abs(df.loc[rows, "annual_income"].astype(float)).values, "out_of_range"
    )

    # --- consistency ---------------------------------------------------------------
    rows = inj.pick("signup_date", 0.04)
    inj.set(
        "signup_date", rows, _alt_date_format(df.loc[rows, "signup_date"], "%d/%m/%Y"), "mixed_date_format"
    )
    rows = inj.pick("signup_date", 0.02)
    inj.set(
        "signup_date", rows, _alt_date_format(df.loc[rows, "signup_date"], "%b %d %Y"), "mixed_date_format"
    )
    rows = inj.pick("loyalty_tier", 0.04)
    inj.set(
        "loyalty_tier",
        rows,
        [rng.choice([t.lower(), t.upper()]) for t in df.loc[rows, "loyalty_tier"]],
        "category_variants",
    )
    rows = inj.pick("loyalty_tier", 0.015, eligible=np.where(df["loyalty_tier"].isin(["Gold", "Silver"]))[0])
    inj.set(
        "loyalty_tier",
        rows,
        [{"Gold": "Gld", "Silver": "Silvr"}[t] for t in df.loc[rows, "loyalty_tier"]],
        "invalid_domain",
    )
    rows = inj.pick(
        "country",
        0.02,
        eligible=np.where(df["country"].isin(["United States", "United Kingdom", "Saudi Arabia"]))[0],
    )
    inj.set(
        "country",
        rows,
        [
            {"United States": "USA", "United Kingdom": "UK", "Saudi Arabia": "KSA"}[c]
            for c in df.loc[rows, "country"]
        ],
        "invalid_domain",
    )
    rows = inj.pick("country", 0.015)
    inj.set(
        "country",
        rows,
        [c.lower() if i % 2 else c.upper() for i, c in enumerate(df.loc[rows, "country"])],
        "category_variants",
    )
    for col in ("first_name", "last_name"):
        rows = inj.pick(col, 0.01)
        inj.set(
            col,
            rows,
            [f"  {v} " if i % 2 else f"{v}  " for i, v in enumerate(df.loc[rows, col])],
            "whitespace",
        )

    # --- anomalies (statistical, unconfirmed) --------------------------------------
    rows = inj.pick("annual_income", 0.005)
    inj.set(
        "annual_income", rows, (df.loc[rows, "annual_income"].astype(float) * 40).values, "outlier_univariate"
    )
    rows = inj.pick("annual_income", 0.004)
    inj.set("annual_income", rows, 999999.0, "sentinel_value")

    # --- timeliness: records not updated within 2 years ----------------------------
    early = np.where(pd.to_datetime(df["signup_date"], errors="coerce") < pd.Timestamp("2022-01-01"))[0]
    rows = inj.pick("last_updated", 0.05, eligible=early)
    inj.set(
        "last_updated",
        rows,
        _fmt_dates(rng.integers(0, 880, len(rows)), date(2022, 1, 2)),
        "stale_record",
        label_column="last_updated",
    )

    # --- uniqueness ----------------------------------------------------------------
    rows = inj.pick("customer_id", 0.008)
    donors = rng.choice(np.setdiff1d(np.arange(n), rows), len(rows), replace=False)
    inj.reserve("customer_id", donors)
    inj.set("customer_id", rows, df.loc[donors, "customer_id"].values, "duplicate_key")
    inj.label("duplicate_key", "customer_id", donors)

    inj.append_exact_duplicates(0.02)
    inj.shuffle()
    return inj.df, inj.truth


def generate_products(n: int = 500, seed: int = 11, error_scale: float = 1.0):
    rng = np.random.default_rng(seed)
    cats = rng.choice(CATEGORIES, n)
    cost = np.round(rng.uniform(3, 400, n), 2)
    price = np.round(cost * rng.uniform(1.25, 2.4, n), 2)
    letters = np.array(list("ABCDEFGHJKLMNPRSTUVWXYZ"))
    df = pd.DataFrame(
        {
            "product_id": [f"PRD-{i:04d}" for i in range(1, n + 1)],
            "sku": [f"SKU-{''.join(rng.choice(letters, 3))}-{rng.integers(1000, 9999)}" for _ in range(n)],
            "product_name": [f"{c.split()[0]} Item {i}" for i, c in enumerate(cats, 1)],
            "category": cats,
            "unit_cost": cost,
            "list_price": price,
            "stock_qty": rng.integers(0, 800, n),
            "reorder_level": rng.integers(10, 80, n),
            "supplier": rng.choice(
                [
                    "Acme Supply",
                    "Global Traders",
                    "Nile Distribution",
                    "Desert Logistics",
                    "Northwind",
                    "Contoso Ltd",
                ],
                n,
            ),
            "last_restock_date": _fmt_dates(rng.integers(0, 300, n), AS_OF - timedelta(days=300)),
        }
    ).astype(object)
    master = df[["product_id", "sku", "list_price", "unit_cost", "category"]].copy()
    inj = Injector(df, rng, error_scale)
    rows = inj.pick("sku", 0.03)
    inj.set(
        "sku",
        rows,
        [
            s.replace("SKU-", "SK").lower() if i % 2 else s.replace("-", "")
            for i, s in enumerate(df.loc[rows, "sku"])
        ],
        "invalid_format",
    )
    rows = inj.pick("unit_cost", 0.02)
    inj.reserve("list_price", rows)
    inj.set(
        "unit_cost",
        rows,
        (df.loc[rows, "list_price"].astype(float) * 1.3).round(2).values,
        "rule_violation",
        label_column="cost_below_price",
    )
    rows = inj.pick("stock_qty", 0.015)
    inj.set("stock_qty", rows, -rng.integers(1, 50, len(rows)), "out_of_range")
    rows = inj.pick("category", 0.05)
    variants = {
        "Electronics": ["electronics", "ELECTRONICS"],
        "Home & Kitchen": ["Home and Kitchen", "home & kitchen"],
        "Sports": ["sports", "SPORTS"],
        "Books": ["books", "BOOKS"],
        "Clothing": ["clothing", "CLOTHING"],
        "Beauty": ["beauty", "BEAUTY"],
    }
    vals = [rng.choice(variants[c]) for c in df.loc[rows, "category"]]
    inj.set("category", rows, vals, "category_variants")
    # "Home and Kitchen" does not normalise to "home & kitchen" -> it is a domain violation
    hk = [int(r) for r, v in zip(rows, vals) if v == "Home and Kitchen"]
    if "category_variants|category" in inj.truth:  # absent when error_scale=0 (nothing injected)
        inj.truth["category_variants|category"] = [
            r for r in inj.truth["category_variants|category"] if r not in hk
        ]
    inj.label("invalid_domain", "category", hk)
    inj.set("supplier", inj.pick("supplier", 0.04), np.nan, "missing_values")
    rows = inj.pick("last_restock_date", 0.06)
    inj.set(
        "last_restock_date",
        rows,
        _fmt_dates(rng.integers(0, 400, len(rows)), date(2024, 6, 1)),
        "stale_record",
    )
    rows = inj.pick("list_price", 0.01)
    inj.set(
        "list_price",
        rows,
        (df.loc[rows, "list_price"].astype(float) * 60).round(2).values,
        "outlier_univariate",
    )
    rows = inj.pick("product_id", 0.01)
    donors = rng.choice(np.setdiff1d(np.arange(n), rows), len(rows), replace=False)
    inj.reserve("product_id", donors)
    inj.set("product_id", rows, df.loc[donors, "product_id"].values, "duplicate_key")
    inj.label("duplicate_key", "product_id", donors)
    inj.shuffle()
    return inj.df, inj.truth, master


def _retotal(df: pd.DataFrame, rows) -> None:
    """Recompute total_amount so a defect in one input does not also break the total rule."""
    q = df.loc[rows, "quantity"].astype(float).values
    p = df.loc[rows, "unit_price"].astype(float).values
    d = df.loc[rows, "discount_pct"].astype(float).values
    df.loc[rows, "total_amount"] = np.round(q * p * (1 - d / 100), 2)


def generate_sales(
    customer_ids,
    master: pd.DataFrame,
    n: int = 20000,
    seed: int = 13,
    error_scale: float = 1.0,
    start: date = date(2025, 1, 1),
    days: int = 699,
):
    rng = np.random.default_rng(seed)
    pidx = rng.integers(0, len(master), n)
    qty = rng.poisson(2.2, n) + 1
    price = master["list_price"].astype(float).values[pidx]
    disc = rng.choice([0, 0, 0, 5, 10, 15, 20], n)
    order_offsets = rng.integers(0, days, n)
    order = np.array([start + timedelta(days=int(d)) for d in order_offsets])
    ship = [o + timedelta(days=int(k)) for o, k in zip(order, rng.integers(0, 8, n))]
    df = pd.DataFrame(
        {
            "transaction_id": [f"TXN-{i:07d}" for i in range(1, n + 1)],
            "order_date": [o.isoformat() for o in order],
            "ship_date": [s.isoformat() for s in ship],
            "customer_id": rng.choice(customer_ids, n),
            "product_id": master["product_id"].values[pidx],
            "quantity": qty,
            "unit_price": price,
            "discount_pct": disc,
            "total_amount": np.round(qty * price * (1 - disc / 100), 2),
            "payment_method": rng.choice(
                ["Credit Card", "Debit Card", "PayPal", "Bank Transfer", "Cash"],
                n,
                p=[0.4, 0.2, 0.2, 0.1, 0.1],
            ),
            "channel": rng.choice(["Online", "Retail", "Phone"], n, p=[0.6, 0.3, 0.1]),
            "region": rng.choice(["North", "South", "East", "West", "Central"], n),
            "sales_rep_email": rng.choice([f"rep{i}@datapulse-retail.com" for i in range(1, 41)], n),
        }
    ).astype(object)
    inj = Injector(df, rng, error_scale)
    # each of these touches derived totals, so reserve the total cell to keep labels unambiguous
    rows = inj.pick("ship_date", 0.015)
    inj.set(
        "ship_date",
        rows,
        [
            (date.fromisoformat(o) - timedelta(days=int(k))).isoformat()
            for o, k in zip(df.loc[rows, "order_date"], rng.integers(1, 20, len(rows)))
        ],
        "rule_violation",
        label_column="ship_after_order",
    )
    rows = inj.pick("customer_id", 0.01)
    inj.set(
        "customer_id",
        rows,
        [f"CUST-{x:06d}" for x in rng.integers(900000, 999999, len(rows))],
        "referential_integrity",
    )
    inj.set("customer_id", inj.pick("customer_id", 0.01), np.nan, "missing_values")
    rows = inj.pick("product_id", 0.008)
    inj.reserve("unit_price", rows)
    inj.set(
        "product_id",
        rows,
        [f"PRD-{x:04d}" for x in rng.integers(8000, 9999, len(rows))],
        "referential_integrity",
    )
    rows = inj.pick("unit_price", 0.02)
    inj.reserve("total_amount", rows)
    newp = (df.loc[rows, "unit_price"].astype(float) * rng.uniform(1.1, 1.6, len(rows))).round(2).values
    df.loc[rows, "total_amount"] = np.round(
        df.loc[rows, "quantity"].astype(float).values
        * newp
        * (1 - df.loc[rows, "discount_pct"].astype(float).values / 100),
        2,
    )
    inj.set("unit_price", rows, newp, "reference_mismatch")
    rows = inj.pick("total_amount", 0.015)
    inj.set(
        "total_amount",
        rows,
        (df.loc[rows, "total_amount"].astype(float) * rng.choice([0.1, 10, 1.5], len(rows))).round(2).values,
        "rule_violation",
        label_column="total_matches_lines",
    )
    rows = inj.pick("quantity", 0.005, eligible=np.array(sorted(inj._pools["total_amount"])))
    inj.reserve("total_amount", rows)
    inj.set("quantity", rows, -df.loc[rows, "quantity"].astype(int).values, "out_of_range")
    _retotal(df, rows)
    rows = inj.pick("quantity", 0.002, eligible=np.array(sorted(inj._pools["total_amount"])))
    inj.reserve("total_amount", rows)
    inj.set("quantity", rows, rng.integers(400, 900, len(rows)), "outlier_univariate")
    _retotal(df, rows)
    rows = inj.pick("discount_pct", 0.002, eligible=np.array(sorted(inj._pools["total_amount"])))
    inj.reserve("total_amount", rows)
    inj.set("discount_pct", rows, rng.choice([150, 250, 500], len(rows)), "out_of_range")
    _retotal(df, rows)
    rows = inj.pick("payment_method", 0.04)
    pm_var = {
        "Credit Card": "credit card",
        "Debit Card": "DEBIT CARD",
        "PayPal": "Paypal",
        "Bank Transfer": "bank transfer",
        "Cash": "CASH",
    }
    inj.set("payment_method", rows, [pm_var[p] for p in df.loc[rows, "payment_method"]], "category_variants")
    inj.set("region", inj.pick("region", 0.03), np.nan, "missing_values")
    rows = inj.pick("order_date", 0.003, eligible=np.array(sorted(inj._pools["ship_date"])))
    inj.reserve("ship_date", rows)
    fut = _fmt_dates(rng.integers(10, 300, len(rows)), AS_OF)
    df.loc[rows, "ship_date"] = fut
    inj.set("order_date", rows, fut, "future_date")
    rows = inj.pick("order_date", 0.02)
    inj.set("order_date", rows, _alt_date_format(df.loc[rows, "order_date"], "%m/%d/%Y"), "mixed_date_format")
    rows = inj.pick("transaction_id", 0.005)
    donors = rng.choice(np.setdiff1d(np.arange(n), rows), len(rows), replace=False)
    inj.reserve("transaction_id", donors)
    inj.set("transaction_id", rows, df.loc[donors, "transaction_id"].values, "duplicate_key")
    inj.label("duplicate_key", "transaction_id", donors)
    inj.append_exact_duplicates(0.015)
    inj.shuffle()
    return inj.df, inj.truth


def generate_employees(n: int = 1200, seed: int = 17, error_scale: float = 1.0):
    rng = np.random.default_rng(seed)
    depts = rng.choice(list(DEPARTMENTS), n, p=[0.3, 0.2, 0.12, 0.12, 0.08, 0.18])
    first = rng.choice(FIRST_NAMES, n)
    last = rng.choice(LAST_NAMES, n)
    birth = np.array([date(1960, 1, 1) + timedelta(days=int(d)) for d in rng.integers(0, 38 * 365, n)])
    hire = [
        max(b + timedelta(days=22 * 365), date(2008, 1, 1)) + timedelta(days=int(d))
        for b, d in zip(birth, rng.integers(0, 3500, n))
    ]
    hire = [min(h, AS_OF - timedelta(days=30)) for h in hire]
    terminated = rng.random(n) < 0.15
    term = [
        (h + timedelta(days=int(rng.integers(60, 1500)))).isoformat() if t else np.nan
        for h, t in zip(hire, terminated)
    ]
    term = [t if (isinstance(t, float) or date.fromisoformat(t) < AS_OF) else np.nan for t in term]
    status = ["Terminated" if isinstance(t, str) else "Active" for t in term]
    ids = [f"E{10000 + i}" for i in range(1, n + 1)]
    managers = [np.nan if i < 12 else ids[int(rng.integers(0, 12 if i < 150 else 150))] for i in range(n)]
    df = pd.DataFrame(
        {
            "employee_id": ids,
            "first_name": first,
            "last_name": last,
            "email": [
                f"{f.lower()}.{ln.lower()}.{i}@datapulse-corp.com"
                for i, (f, ln) in enumerate(zip(first, last))
            ],
            "phone": _phone(rng, n),
            "department": depts,
            "job_title": [rng.choice(DEPARTMENTS[d][2]) for d in depts],
            "salary": [round(float(rng.uniform(*DEPARTMENTS[d][:2])), -2) for d in depts],
            "hire_date": [h.isoformat() for h in hire],
            "termination_date": term,
            "status": status,
            "manager_id": managers,
            "birth_date": [b.isoformat() for b in birth],
            "national_id": [str(10**9 + x) for x in rng.choice(9 * 10**8, n, replace=False)],
        }
    ).astype(object)
    inj = Injector(df, rng, error_scale)
    term_rows = np.where(df["status"] == "Terminated")[0]
    active_rows = np.where(df["status"] == "Active")[0]
    rows = inj.pick("termination_date", 0.01, eligible=term_rows)
    inj.reserve("status", rows)
    inj.reserve("hire_date", rows)
    inj.set(
        "termination_date",
        rows,
        [
            (date.fromisoformat(h) - timedelta(days=int(k))).isoformat()
            for h, k in zip(df.loc[rows, "hire_date"], rng.integers(5, 200, len(rows)))
        ],
        "rule_violation",
        label_column="termination_after_hire",
    )
    rows = inj.pick("termination_date", 0.015, eligible=term_rows)
    inj.reserve("status", rows)
    inj.set("termination_date", rows, np.nan, "rule_violation", label_column="terminated_has_date")
    rows = inj.pick("status", 0.01, eligible=active_rows)
    inj.reserve("termination_date", rows)
    inj.set("status", rows, "Terminated", "rule_violation", label_column="terminated_has_date")
    rows = inj.pick("manager_id", 0.01, eligible=np.arange(12, n))
    inj.set(
        "manager_id", rows, [f"E{x}" for x in rng.integers(90000, 99999, len(rows))], "referential_integrity"
    )
    rows = inj.pick("salary", 0.005)
    inj.set("salary", rows, (df.loc[rows, "salary"].astype(float) * 25).values, "outlier_univariate")
    rows = inj.pick("salary", 0.003)
    inj.set("salary", rows, -df.loc[rows, "salary"].astype(float).values, "out_of_range")
    rows = inj.pick("birth_date", 0.005)
    inj.reserve("hire_date", rows)
    inj.set(
        "birth_date",
        rows,
        [
            (date.fromisoformat(h) - timedelta(days=int(k))).isoformat()
            for h, k in zip(df.loc[rows, "hire_date"], rng.integers(4 * 365, 15 * 365, len(rows)))
        ],
        "rule_violation",
        label_column="adult_at_hire",
    )
    rows = inj.pick("national_id", 0.005)
    donors = rng.choice(np.setdiff1d(np.arange(n), rows), len(rows), replace=False)
    inj.reserve("national_id", donors)
    inj.set("national_id", rows, df.loc[donors, "national_id"].values, "duplicate_key")
    inj.label("duplicate_key", "national_id", donors)
    rows = inj.pick("department", 0.04)
    dv = {
        "Engineering": "engineering",
        "Sales": "SALES",
        "Marketing": "marketing",
        "Finance": "FINANCE",
        "HR": "hr",
        "Operations": "operations",
    }
    inj.set("department", rows, [dv[d] for d in df.loc[rows, "department"]], "category_variants")
    rows = inj.pick(
        "department", 0.01, eligible=np.where(df["department"].isin(["Engineering", "Operations"]))[0]
    )
    inj.set(
        "department",
        rows,
        [{"Engineering": "Engneering", "Operations": "Operatons"}[d] for d in df.loc[rows, "department"]],
        "invalid_domain",
    )
    inj.set("email", inj.pick("email", 0.02), np.nan, "missing_values")
    rows = inj.pick("email", 0.01)
    inj.set("email", rows, [e.replace("@", "#") for e in df.loc[rows, "email"]], "invalid_format")
    inj.append_exact_duplicates(0.01)
    # the copies of the first 12 rows have no manager; that is legitimate
    inj.shuffle()
    return inj.df, inj.truth


def country_reference() -> pd.DataFrame:
    return pd.DataFrame(COUNTRY_REFERENCE, columns=["country_name", "iso2", "iso3", "aliases"])


def write_all(out_dir: Path, scale: float = 1.0) -> dict[str, dict]:
    """Generate every dataset and write CSV/XLSX files plus ground truth JSON."""
    raw, ref, gt = out_dir / "raw", out_dir / "reference", out_dir / "ground_truth"
    for p in (raw, ref, gt):
        p.mkdir(parents=True, exist_ok=True)
    customers, t_c = generate_customers(error_scale=scale)
    products, t_p, master = generate_products(error_scale=scale)
    # sales references the *clean* customer list (some ids then get corrupted)
    clean_ids = [f"CUST-{i:06d}" for i in range(1, 5001)]
    sales, t_s = generate_sales(clean_ids, master, error_scale=scale)
    employees, t_e = generate_employees(error_scale=scale)

    customers.to_csv(raw / "customers.csv", index=False)
    sales.to_csv(raw / "sales_transactions.csv", index=False)
    employees.to_excel(raw / "employees.xlsx", index=False)
    products.to_excel(raw / "product_inventory.xlsx", index=False)
    master.to_csv(ref / "product_master.csv", index=False)
    country_reference().to_csv(ref / "countries.csv", index=False)
    pd.DataFrame({"customer_id": clean_ids}).to_csv(ref / "customer_master.csv", index=False)

    truths = {"customers": t_c, "sales_transactions": t_s, "employees": t_e, "product_inventory": t_p}
    for name, t in truths.items():
        (gt / f"{name}.json").write_text(json.dumps(t, indent=1))
    return truths
