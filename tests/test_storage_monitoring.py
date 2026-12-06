"""Persistence (workspace isolation, idempotency, history) and drift monitoring."""

import numpy as np
import pandas as pd

from datapulse.engine import assess
from datapulse.monitoring import categorical_psi, numeric_psi, psi
from datapulse.storage import repository as repo


def test_workspace_isolation_and_dedupe(configured, db_url):
    ds, res = configured["employees"]
    a1 = repo.save_assessment(res, "ws_a", ds.filename, ds.sha256, url=db_url)
    a2 = repo.save_assessment(res, "ws_a", ds.filename, ds.sha256, url=db_url)  # identical re-run
    repo.save_assessment(res, "ws_b", ds.filename, ds.sha256, url=db_url)
    assert a1 == a2
    assert len(repo.history("ws_a", url=db_url)) == 1
    assert len(repo.history("ws_b", url=db_url)) == 1
    assert repo.history("ws_c", url=db_url).empty
    repo.delete_workspace("ws_a", url=db_url)
    assert repo.history("ws_a", url=db_url).empty and len(repo.history("ws_b", url=db_url)) == 1


def test_issue_trend_sql_aggregation(configured, db_url):
    ds, res = configured["employees"]
    repo.save_assessment(res, "w", ds.filename, ds.sha256, url=db_url)
    tr = repo.issue_trend_by_dimension("w", "employees", url=db_url)
    assert set(tr.columns) == {"created_at", "dimension", "issues", "affected"} and len(tr) > 0


def test_psi_basics():
    assert psi(np.array([0.5, 0.5]), np.array([0.5, 0.5])) == 0
    assert psi(np.array([0.9, 0.1]), np.array([0.1, 0.9])) > 1
    assert categorical_psi({"a": 50, "b": 50}, {"a": 50, "b": 50}) == 0


def test_numeric_psi_stable_vs_shifted():
    rng = np.random.default_rng(0)
    base = pd.Series(rng.normal(100, 10, 5000))
    inner = np.quantile(base, np.linspace(0.1, 0.9, 9))
    counts = np.bincount(np.searchsorted(inner, base, side="right"), minlength=10)
    bins = {"edges": inner.tolist(), "props": (counts / counts.sum()).tolist()}
    same = numeric_psi(bins, pd.Series(rng.normal(100, 10, 5000)))
    shifted = numeric_psi(bins, pd.Series(rng.normal(115, 10, 5000)))
    assert same < 0.1 < 0.25 < shifted


def test_drift_detected_end_to_end(configured, db_url):
    ds, res = configured["customers"]
    repo.save_assessment(res, "d", ds.filename, ds.sha256, url=db_url)
    prev = repo.previous_column_profiles("d", "customers", url=db_url)
    df = ds.df.copy()
    inc = pd.to_numeric(df["annual_income"], errors="coerce")
    df["annual_income"] = np.where(inc.notna(), (inc * 1.6).round(2).astype(str), df["annual_income"])
    res2 = assess(df, "customers", res.rules, {}, previous_columns=prev, enable_ml=False)
    drift = [i for i in res2.issues if i.dimension == "monitoring" and i.column == "annual_income"]
    assert drift, "income shift should be reported"
    stable = assess(ds.df, "customers", res.rules, {}, previous_columns=prev, enable_ml=False)
    assert not [i for i in stable.issues if i.dimension == "monitoring"]


def test_isolation_forest_threshold_equals_predict():
    from sklearn.ensemble import IsolationForest

    X = np.random.default_rng(1).normal(size=(2000, 3))
    m = IsolationForest(n_estimators=50, contamination=0.01, random_state=0).fit(X)
    assert ((m.score_samples(X) < m.offset_) == (m.predict(X) == -1)).all()


def test_ml_anomalies_found_on_sales(configured):
    _, res = configured["sales_transactions"]
    ml = [i for i in res.issues if i.check == "multivariate_anomaly"]
    assert ml and ml[0].scored is False and ml[0].needs_business_context
