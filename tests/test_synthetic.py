"""The synthetic data generator is deterministic and its labels point at real rows."""

from datapulse.synthetic import generate_customers, generate_employees


def test_generator_is_deterministic():
    a, ta = generate_customers(n=400, seed=1)
    b, tb = generate_customers(n=400, seed=1)
    assert a.equals(b) and ta == tb


def test_labels_reference_existing_rows():
    df, truth = generate_employees(n=300, seed=3)
    assert truth
    for key, rows in truth.items():
        assert rows, key
        assert max(rows) < len(df) and min(rows) >= 0


def test_clean_data_scores_100_with_no_findings():
    """False-alarm baseline: with no injected defects the platform must report nothing."""
    from datapulse.catalog import load_sample
    from datapulse.engine import assess
    from datapulse.synthetic import generate_products

    df, truth, _ = generate_products(error_scale=0)
    assert not any(truth.values())
    raw = df.astype(str).where(df.notna(), None)
    _, rules, refs = load_sample("product_inventory")
    res = assess(raw, "product_inventory", rules, refs)
    assert res.scorecard.overall == 100.0 and res.scored_issues == []
