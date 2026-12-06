"""Scoring maths checked against hand calculations."""

import numpy as np
import pytest

from datapulse.checks.base import Issue, Ledger
from datapulse.recommendations import classify
from datapulse.scoring import band_for, compute


def _ledger(entries):
    lg = Ledger(max(n for _, _, n, _ in entries))
    for dim, unit, n, failed_rows in entries:
        ev = np.ones(n, dtype=bool)
        fl = np.zeros(n, dtype=bool)
        fl[list(failed_rows)] = True
        lg.record(dim, unit, ev, fl)
    return lg


def test_pass_rate_and_weighted_mean_by_hand():
    lg = _ledger(
        [
            ("completeness", "a", 100, range(10)),  # 90.00
            ("validity", "a", 100, range(2)),  # 98.00
            ("uniqueness", "__rows__", 100, []),
        ]
    )  # 100.00
    sc = compute(
        lg,
        weights={
            "completeness": 0.5,
            "validity": 0.25,
            "uniqueness": 0.25,
            "consistency": 0,
            "accuracy": 0,
            "timeliness": 0,
        },
    )
    assert sc.dimensions["completeness"].score == 90.0
    assert sc.overall == pytest.approx(0.5 * 90 + 0.25 * 98 + 0.25 * 100)  # 94.5


def test_unassessed_dimensions_are_renormalised():
    lg = _ledger([("completeness", "a", 10, [0])])  # only one dimension measured: 90
    sc = compute(lg)
    assert sc.overall == 90.0
    assert sc.dimensions["accuracy"].score is None
    assert sc.dimensions["completeness"].effective_weight == pytest.approx(1.0)


def test_failures_in_same_unit_are_not_double_counted():
    lg = Ledger(10)
    ev = np.ones(10, dtype=bool)
    f1 = np.zeros(10, dtype=bool)
    f1[[0, 1]] = True
    f2 = np.zeros(10, dtype=bool)
    f2[[1, 2]] = True
    lg.record("validity", "email", ev, f1)
    lg.record("validity", "email", ev, f2)
    assert lg.totals("validity") == (3, 10)


@pytest.mark.parametrize(
    "score,band",
    [
        (100, "Excellent"),
        (99.0, "Excellent"),
        (98.99, "Good"),
        (95, "Good"),
        (94.9, "Fair"),
        (90, "Fair"),
        (89.99, "Poor"),
        (None, "Not assessed"),
    ],
)
def test_bands(score, band):
    assert band_for(score) == band


def test_critical_gate_caps_band():
    lg = _ledger([("completeness", "a", 1000, [])])
    sc = compute(lg, n_critical=1)
    assert sc.overall == 100.0 and sc.raw_band == "Excellent" and sc.band == "Fair" and sc.gated


def test_no_data_gives_no_score():
    sc = compute(Ledger(0))
    assert sc.overall is None and sc.band == "Not assessed"


def test_severity_scales_with_prevalence_and_confirmation():
    small = classify(Issue("missing_values", "t", "completeness", "c", 1, 10_000))
    large = classify(Issue("missing_values", "t", "completeness", "c", 4_000, 10_000))
    assert ["Low", "Medium", "High", "Critical"].index(large.severity) > [
        "Low",
        "Medium",
        "High",
        "Critical",
    ].index(small.severity)
    unconfirmed = classify(
        Issue(
            "duplicate_key",
            "t",
            "uniqueness",
            "c",
            5_000,
            10_000,
            needs_business_context=True,
            criticality="high",
        )
    )
    assert unconfirmed.severity != "Critical"


def test_sample_score_is_reproducible(configured):
    _, res = configured["customers"]
    sc = res.scorecard
    manual = sum(d.effective_weight * d.score for d in sc.dimensions.values() if d.assessed)
    assert sc.overall == pytest.approx(manual, abs=0.01)


def test_assessment_is_deterministic_across_processes():
    """Same file + rules must give byte-identical rules and issue lists in fresh interpreters with different
    hash seeds; otherwise history de-duplication fails and reruns create fake trend points (regression)."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    code = (
        "import sys, hashlib; sys.path.insert(0, '.');"
        "from datapulse.catalog import load_sample; from datapulse.engine import assess;"
        "ds, r, refs = load_sample('customers'); res = assess(ds.df, 'customers', r, refs, enable_ml=False);"
        "print(hashlib.sha256((res.rules.to_yaml() + '|'.join(i.id for i in res.issues)).encode()).hexdigest())"
    )
    root = Path(__file__).resolve().parents[1]
    outs = set()
    for seed in ("1", "2", "3"):
        env = {**os.environ, "PYTHONHASHSEED": seed}
        out = subprocess.run(
            [sys.executable, "-c", code], cwd=root, env=env, capture_output=True, text=True, timeout=300
        )
        assert out.returncode == 0, out.stderr[-500:]
        outs.add(out.stdout.strip().splitlines()[-1])
    assert len(outs) == 1
