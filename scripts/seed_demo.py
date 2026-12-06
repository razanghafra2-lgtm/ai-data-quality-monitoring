"""Seed the shared 'demo' workspace with a realistic assessment history.

Simulates a data-quality programme: three earlier monthly loads of each sample
dataset with higher defect rates (error_scale 2.0 -> 1.6 -> 1.25), followed by the
current files (error_scale 1.0). The November customer snapshot also contains a
simulated upstream change in `annual_income` so the current run raises a drift alert.

Snapshots are written to data/snapshots/ so every history point is reproducible.
Usage:  python scripts/seed_demo.py
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from datapulse import synthetic as syn  # noqa: E402
from datapulse.catalog import SAMPLES, load_sample  # noqa: E402
from datapulse.cleaning import FLAG_COL, apply_plan, log_frame, suggest_plan  # noqa: E402
from datapulse.engine import assess  # noqa: E402
from datapulse.storage import repository as repo  # noqa: E402

WS = "demo"
MONTHS = [
    (datetime(2026, 9, 1, 9, tzinfo=UTC), 2.0, 101),
    (datetime(2026, 10, 1, 9, tzinfo=UTC), 1.6, 102),
    (datetime(2026, 11, 1, 9, tzinfo=UTC), 1.25, 103),
]


def snapshot(key: str, scale: float, seed: int) -> pd.DataFrame:
    if key == "customers":
        df, _ = syn.generate_customers(seed=seed, error_scale=scale)
    elif key == "employees":
        df, _ = syn.generate_employees(seed=seed, error_scale=scale)
    elif key == "product_inventory":
        df, _, _ = syn.generate_products(seed=seed, error_scale=scale)
    else:
        _, _, master = syn.generate_products()
        ids = [f"CUST-{i:06d}" for i in range(1, 5001)]
        df, _ = syn.generate_sales(ids, master, seed=seed, error_scale=scale)
    return df


def main() -> None:
    removed = repo.delete_workspace(WS)
    print(f"cleared demo workspace ({removed} datasets)")
    out = ROOT / "data" / "snapshots"
    out.mkdir(parents=True, exist_ok=True)
    for key in SAMPLES:
        _, rules, refs = load_sample(key)
        prev = None
        for when, scale, seed in MONTHS:
            df = snapshot(key, scale, seed)
            if key == "customers" and when.month == 11:
                inc = pd.to_numeric(df["annual_income"], errors="coerce")
                df["annual_income"] = (inc * 0.75).round(-2).where(inc.notna(), None)
            path = out / f"{key}_{when:%Y_%m}.csv"
            df.to_csv(path, index=False)
            raw = pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""]).astype(object)
            raw = raw.where(raw.notna(), None)
            res = assess(raw, key, rules, refs, previous_columns=prev)
            repo.save_assessment(res, WS, path.name, f"snapshot-{key}-{when:%Y%m}", created_at=when)
            prev = repo.previous_column_profiles(WS, key)
            print(f"{key:20} {when:%Y-%m}  score={res.scorecard.overall}  band={res.scorecard.band}")
        ds, rules, refs = load_sample(key)
        res = assess(ds.df, key, rules, refs, previous_columns=prev)
        aid = repo.save_assessment(
            res, WS, ds.filename, ds.sha256, ds.size_bytes, created_at=datetime(2026, 12, 1, 9, tzinfo=UTC)
        )
        if key in (
            "customers",
            "sales_transactions",
        ):  # one recorded cleaning run, exactly as the UI stores it
            plan = suggest_plan(res)
            cleaned, log = apply_plan(ds.df, plan, res)
            data_cols = [c for c in cleaned.columns if c != FLAG_COL]
            after = assess(cleaned[data_cols], key, rules, refs)  # same call as the Cleaning Studio
            cid = repo.save_assessment(
                after,
                WS,
                ds.filename + " (cleaned)",
                ds.sha256 + "-c",
                label="cleaned",
                created_at=datetime(2026, 12, 1, 9, 5, tzinfo=UTC),
            )
            repo.save_cleaning_run(
                WS,
                aid,
                cid,
                [o.to_dict() for o in plan if o.enabled],
                len(ds.df),
                len(cleaned),
                int(log_frame(log)["cells_changed"].sum()),
                res.scorecard.overall,
                after.scorecard.overall,
            )
            print(f"{key:20} cleaned  score={after.scorecard.overall}")
        drift = [i.title for i in res.issues if i.dimension == "monitoring"]
        print(f"{key:20} 2026-12  score={res.scorecard.overall}  band={res.scorecard.band}  drift={drift}")


if __name__ == "__main__":
    main()
