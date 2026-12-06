"""Detection accuracy against the injected ground truth, plus targeted unit cases."""

import pandas as pd
import pytest

from datapulse.engine import assess
from datapulse.rules import RuleSet


def _detected(result):
    out = {}
    for i in result.issues:
        key = f"{i.check}|{i.column if i.column is not None else '__all__'}"
        out.setdefault(key, set()).update(int(x) for x in i.row_index)
    return out


@pytest.mark.parametrize(
    "dataset,min_precision,min_recall",
    [
        ("customers", 0.99, 1.0),
        ("sales_transactions", 0.99, 1.0),
        ("employees", 0.99, 1.0),
        ("product_inventory", 0.99, 0.99),
    ],
)
def test_configured_detection_matches_ground_truth(
    configured, ground_truth, dataset, min_precision, min_recall
):
    _, result = configured[dataset]
    det = _detected(result)
    tp = fp = fn = 0
    for key, rows in ground_truth[dataset].items():
        t, d = set(rows), det.get(key, set())
        tp += len(t & d)
        fp += len(d - t)
        fn += len(t - d)
    assert tp / (tp + fp) >= min_precision
    assert tp / (tp + fn) >= min_recall


def test_every_customer_defect_type_is_found(configured, ground_truth):
    det = _detected(configured["customers"][1])
    missed = [k for k, rows in ground_truth["customers"].items() if not set(rows) <= det.get(k, set())]
    assert missed == []


def test_auto_mode_has_no_false_alarms_on_labelled_types(customers_auto, ground_truth):
    det = _detected(customers_auto)
    for key, rows in ground_truth["customers"].items():
        d = det.get(key, set())
        assert d - set(rows) == set() or key.startswith("duplicate_key|email"), key


def test_small_frame_checks(small_df):
    rules = RuleSet.from_dict(
        {
            "dataset": "t",
            "primary_key": ["id"],
            "columns": {
                "age": {"type": "integer", "min": 0, "max": 120},
                "tier": {"type": "categorical", "allowed_values": ["Gold", "Silver", "Bronze"]},
            },
        }
    )
    res = assess(small_df, "t", rules, as_of="2026-12-01", enable_ml=False)
    checks = {(i.check, i.column) for i in res.issues}
    assert ("duplicate_rows", None) in checks
    assert ("invalid_format", "email") in checks
    assert ("out_of_range", "age") in checks
    assert ("disguised_missing", "email") in checks  # "" in raw text is a blank, not a NaN
    assert any(c == "tier" for _, c in checks)  # 'gold' casing variant


def test_cross_column_row_rule():
    df = pd.DataFrame({"start": ["2024-01-01", "2024-03-01"], "end": ["2024-02-01", "2024-02-01"]})
    rules = RuleSet.from_dict(
        {"dataset": "t", "row_rules": [{"name": "end_after_start", "expression": "end >= start"}]}
    )
    res = assess(df, "t", rules, as_of="2026-12-01", enable_ml=False)
    hits = [i for i in res.issues if i.check == "rule_violation"]
    assert len(hits) == 1 and hits[0].row_index.tolist() == [1]


def test_reference_data_drives_accuracy():
    df = pd.DataFrame({"sku": ["A", "B", "C"], "price": ["10.00", "20.00", "31.00"]})
    ref = pd.DataFrame({"sku": ["A", "B", "C"], "price": ["10.00", "20.00", "30.00"]})
    rules = RuleSet.from_dict(
        {
            "dataset": "t",
            "accuracy_rules": [
                {
                    "name": "price_ok",
                    "column": "price",
                    "key": "sku",
                    "reference_dataset": "master",
                    "reference_key": "sku",
                    "reference_column": "price",
                    "tolerance": 0.01,
                }
            ],
        }
    )
    res = assess(df, "t", rules, {"master": ref}, as_of="2026-12-01", enable_ml=False)
    acc = res.scorecard.dimensions["accuracy"]
    assert acc.assessed and acc.failed == 1 and acc.evaluated == 3


def test_accuracy_not_assessed_without_reference(customers_auto):
    assert customers_auto.scorecard.dimensions["accuracy"].assessed is False


def test_engine_survives_hostile_input():
    df = pd.DataFrame({"a": [None] * 5, "b": ["x"] * 5, "": ["1", "2", "3", "4", "5"]})
    res = assess(df, "weird", enable_ml=True, as_of="2026-12-01")
    assert res.scorecard.overall is not None


def test_pii_is_masked_in_examples(configured):
    _, res = configured["customers"]
    for i in res.issues:
        if i.column == "email":
            for ex in i.evidence.get("examples", []):
                assert "@" not in ex or "*" in ex


def test_rules_file_typos_are_rejected():
    with pytest.raises(ValueError, match="Unknown rules section"):
        RuleSet.from_dict({"dataset": "t", "accuracy": []})
    with pytest.raises(ValueError, match="unknown rule key"):
        RuleSet.from_dict({"columns": {"age": {"minimum": 0}}})


def test_unsafe_rule_rejected_at_load_time():
    with pytest.raises(Exception):
        RuleSet.from_yaml("row_rules:\n  - name: x\n    expression: \"__import__('os')\"\n")


def test_shipped_rule_files_roundtrip():
    from pathlib import Path

    for f in (Path(__file__).resolve().parents[1] / "config" / "rules").glob("*.yaml"):
        rs = RuleSet.from_file(f)
        assert RuleSet.from_yaml(rs.to_yaml()).to_dict() == rs.to_dict()


def test_arabic_categories_are_not_collapsed():
    """Regression: with Arrow-backed strings, RE2's ASCII-only \\w turned every Arabic label into ''."""
    from datapulse.checks.validity import normalize_label

    s = pd.Series(["نعم", "لا يوجد", "الرياض", "Gold", "gold ", "Café", None])
    out = normalize_label(s).tolist()
    assert out[:6] == ["نعم", "لا يوجد", "الرياض", "gold", "gold", "café"] and pd.isna(out[6])

    df = pd.DataFrame({"flag": ["نعم", "لا يوجد"] * 50, "city": ["الرياض", "جدة", "الدمام", "مكة"] * 25})
    res = assess(df, "ar", as_of="2026-12-01", enable_ml=False)
    assert not [i for i in res.issues if i.check in ("category_variants", "suspected_typo")]
