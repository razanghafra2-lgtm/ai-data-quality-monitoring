"""Catalogue of the bundled demo datasets, their rule files and reference data."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import pandas as pd

from .config import PROJECT_ROOT
from .ingestion import LoadedDataset, load_path
from .rules import RuleSet

DATA = PROJECT_ROOT / "data"
RULES = PROJECT_ROOT / "config" / "rules"


@dataclass(frozen=True)
class SampleDataset:
    key: str
    label: str
    file: str
    description: str
    references: tuple[str, ...] = ()


SAMPLES: dict[str, SampleDataset] = {
    "customers": SampleDataset("customers", "Customer master (CRM)", "raw/customers.csv",
                               "5,100 customer records with contact details, segments and income.", ("countries",)),
    "sales_transactions": SampleDataset("sales_transactions", "Sales transactions", "raw/sales_transactions.csv",
                                        "20,300 order lines linked to customers and products.",
                                        ("customer_master", "product_master")),
    "employees": SampleDataset("employees", "Employee records (HR)", "raw/employees.xlsx",
                               "1,212 employees with hierarchy, salary and employment dates."),
    "product_inventory": SampleDataset("product_inventory", "Product inventory", "raw/product_inventory.xlsx",
                                       "500 products with pricing, stock and restock dates."),
}
REFERENCE_FILES = {
    "countries": "reference/countries.csv",
    "customer_master": "reference/customer_master.csv",
    "product_master": "reference/product_master.csv",
}


@lru_cache(maxsize=8)
def _load_reference_cached(name: str) -> pd.DataFrame:
    return pd.read_csv(DATA / REFERENCE_FILES[name], dtype=str, keep_default_na=False, na_values=[""])


def load_reference(name: str) -> pd.DataFrame:
    return _load_reference_cached(name).copy()


def load_sample(key: str) -> tuple[LoadedDataset, RuleSet | None, dict[str, pd.DataFrame]]:
    meta = SAMPLES[key]
    ds = load_path(DATA / meta.file)
    ds.name = key
    rules_file = RULES / f"{key}.yaml"
    rules = RuleSet.from_file(rules_file) if rules_file.exists() else None
    refs = {r: load_reference(r) for r in meta.references}
    return ds, rules, refs
