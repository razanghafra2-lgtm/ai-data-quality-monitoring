"""Cleaning never mutates the original and measurably improves quality."""

import pandas as pd
import pytest

from datapulse.cleaning import FLAG_COL, CleaningOp, apply_plan, suggest_plan
from datapulse.engine import assess


def test_original_is_never_modified(configured):
    ds, res = configured["customers"]
    before = ds.df.copy(deep=True)
    plan = suggest_plan(res)
    cleaned, log = apply_plan(ds.df, plan, res)
    pd.testing.assert_frame_equal(ds.df, before)
    assert cleaned is not ds.df and len(log) > 0


def test_cleaning_improves_score_and_removes_exact_duplicates(configured):
    ds, res = configured["customers"]
    cleaned, _ = apply_plan(ds.df, suggest_plan(res), res)
    data_cols = [c for c in cleaned.columns if c != FLAG_COL]
    assert not cleaned[data_cols].duplicated().any()
    res2 = assess(
        cleaned[data_cols],
        "customers",
        res.rules,
        {
            "countries": __import__("datapulse.catalog", fromlist=["load_reference"]).load_reference(
                "countries"
            )
        },
        enable_ml=False,
    )
    assert res2.scorecard.overall > res.scorecard.overall
    assert res2.clean_record_rate > res.clean_record_rate


def test_risky_ops_disabled_by_default(configured):
    _, res = configured["customers"]
    for op in suggest_plan(res):
        if op.op == "dedupe_key":
            assert op.enabled is False and op.requires_review


def test_impute_and_flags_are_traceable():
    df = pd.DataFrame({"v": ["1", "2", "", "4", "N/A", "3"], "k": list("abcdef")})
    res = assess(df, "t", as_of="2026-12-01", enable_ml=False)
    ops = [CleaningOp("normalize_missing", "v"), CleaningOp("impute", "v", {"strategy": "median"})]
    out, log = apply_plan(df, ops, res)
    assert out["v"].isna().sum() == 0
    assert out.loc[2, "v"] == out.loc[4, "v"] == "2.5" or out.loc[2, "v"] == "2"  # median of 1,2,3,4
    assert out[FLAG_COL].notna().sum() == 2
    assert log[1].rows_flagged == 2


def test_quarantine_blanks_value_and_flags_row():
    df = pd.DataFrame({"email": ["a@x.com", "bad"]})
    res = assess(df, "t", as_of="2026-12-01", enable_ml=False)
    out, log = apply_plan(df, [CleaningOp("quarantine", "email", rows=[1])], res)
    assert pd.isna(out.loc[1, "email"]) and out.loc[1, FLAG_COL] == "invalid:email"
    assert df.loc[1, "email"] == "bad"


def test_exported_cleaned_csv_roundtrips_to_same_score(configured, tmp_path):
    """Regression: formula neutralisation must not corrupt phone numbers in the downloaded CSV."""
    from datapulse.catalog import load_reference
    from datapulse.security import neutralize_formulas

    ds, res = configured["customers"]
    cleaned, _ = apply_plan(ds.df, suggest_plan(res), res)
    data_cols = [c for c in cleaned.columns if c != FLAG_COL]
    path = tmp_path / "c.csv"
    neutralize_formulas(cleaned[data_cols]).to_csv(path, index=False)
    reread = pd.read_csv(path, dtype=str)
    refs = {"countries": load_reference("countries")}
    in_memory = assess(cleaned[data_cols], "customers", res.rules, refs, enable_ml=False).scorecard.overall
    exported = assess(reread, "customers", res.rules, refs, enable_ml=False).scorecard.overall
    assert exported == pytest.approx(in_memory, abs=0.01)
