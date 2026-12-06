"""Type inference, date parsing and the sandboxed rule-expression evaluator."""

import pandas as pd
import pytest

from datapulse.expressions import UnsafeExpressionError, evaluate, parse_rule, referenced_columns
from datapulse.profiling import missing_masks, parse_dates, profile_dataset


def test_semantic_type_inference():
    df = pd.DataFrame(
        {
            "customer_id": [f"C-{i:04d}" for i in range(50)],
            "email": [f"user{i}@mail.com" for i in range(50)],
            "phone": [f"+1-555-{i:03d}-1234" for i in range(50)],
            "signup_date": [f"2024-01-{(i % 28) + 1:02d}" for i in range(50)],
            "amount": [str(i * 1.5) for i in range(50)],
            "tier": ["Gold", "Silver", "Bronze"] * 16 + ["Gold", "Gold"],
        }
    )
    p = profile_dataset(df)
    types = {c: p.columns[c].semantic_type for c in df.columns}
    assert types["email"] == "email"
    assert types["phone"] == "phone"
    assert types["signup_date"] == "date"
    assert types["amount"] in ("float", "numeric", "integer")
    assert types["tier"] == "categorical"
    assert types["customer_id"] == "identifier"


def test_disguised_missing_tokens():
    null, disg = missing_masks(pd.Series(["a", "", None, "N/A", "null", "-", "ok"]))
    assert null.tolist() == [False, False, True, False, False, False, False]
    assert disg.tolist() == [False, True, False, True, True, True, False]


def test_dayfirst_resolved_from_unambiguous_values():
    s = pd.Series(["03/04/2024", "25/12/2023", "13/01/2024", "01/02/2024"])
    r = parse_dates(s)
    assert r.dayfirst is True
    assert r.values[0] == pd.Timestamp("2024-04-03")


def test_expression_evaluates_rowwise():
    df = pd.DataFrame({"a": [1, 5, None], "b": [2, 3, 4]})
    out = evaluate("a < b", df)
    assert out.tolist()[:2] == [True, False]
    assert referenced_columns("abs(a - b) <= 0.01 and notnull(a)") == {"a", "b"}


@pytest.mark.parametrize(
    "expr",
    [
        "__import__('os').system('ls')",
        "a.__class__",
        "open('x')",
        "[x for x in a]",
        "lambda: 1",
        "a; b",
        "exec('1')",
    ],
)
def test_unsafe_expressions_rejected(expr):
    with pytest.raises((UnsafeExpressionError, SyntaxError)):
        parse_rule(expr)
