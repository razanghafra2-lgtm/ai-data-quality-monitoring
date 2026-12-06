"""Shared fixtures. Sample assessments are computed once per test session (they take ~4 s in total)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DATAPULSE_DISABLE_LLM", "1")  # tests never call a paid API

from datapulse.catalog import load_sample  # noqa: E402
from datapulse.engine import assess  # noqa: E402


@pytest.fixture(scope="session")
def ground_truth():
    return {
        k: json.loads((ROOT / "data" / "ground_truth" / f"{k}.json").read_text())
        for k in ("customers", "sales_transactions", "employees", "product_inventory")
    }


@pytest.fixture(scope="session")
def configured():
    """{dataset: (LoadedDataset, AssessmentResult)} with business rules + reference data."""
    out = {}
    for k in ("customers", "sales_transactions", "employees", "product_inventory"):
        ds, rules, refs = load_sample(k)
        out[k] = (ds, assess(ds.df, k, rules, refs))
    return out


@pytest.fixture(scope="session")
def customers_auto():
    ds, _, _ = load_sample("customers")
    return assess(ds.df, "customers", None, {}, as_of="2026-12-01")


@pytest.fixture
def small_df():
    return pd.DataFrame(
        {
            "id": ["A1", "A2", "A3", "A3", "A5", "A6"],
            "email": ["a@x.com", "bad-email", "c@x.com", "c@x.com", "", "f@x.com"],
            "age": ["34", "29", "41", "41", "-5", "38"],
            "tier": ["Gold", "gold", "Silver", "Silver", "Gold", "Bronze"],
        }
    )


@pytest.fixture
def db_url(tmp_path):
    return f"sqlite:///{tmp_path / 'test.db'}"
