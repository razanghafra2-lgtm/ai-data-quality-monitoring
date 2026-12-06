"""Generate the sample deliverables in reports/samples/ from the real pipeline.

For every sample dataset: PDF + Excel quality report (before cleaning). For customers and
sales additionally: the cleaned CSV, the transformation log and the post-cleaning report.
Usage:  python scripts/build_sample_reports.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from datapulse.catalog import SAMPLES, load_sample  # noqa: E402
from datapulse.cleaning import FLAG_COL, apply_plan, log_frame, suggest_plan  # noqa: E402
from datapulse.engine import assess  # noqa: E402
from datapulse.reporting.excel_report import build_excel  # noqa: E402
from datapulse.reporting.pdf_report import build_pdf  # noqa: E402
from datapulse.security import neutralize_formulas  # noqa: E402

OUT = ROOT / "reports" / "samples"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    summary = []
    for key in SAMPLES:
        ds, rules, refs = load_sample(key)
        res = assess(ds.df, key, rules, refs)
        (OUT / f"{key}_quality_report.pdf").write_bytes(build_pdf(res))
        (OUT / f"{key}_quality_report.xlsx").write_bytes(build_excel(res))
        row = {
            "dataset": key,
            "rows": res.n_rows,
            "score": res.scorecard.overall,
            "band": res.scorecard.band,
            "issues": len(res.issues),
            "clean_record_rate": res.clean_record_rate,
        }
        if key in ("customers", "sales_transactions"):
            cleaned, log = apply_plan(ds.df, suggest_plan(res), res)
            lf = log_frame(log)
            neutralize_formulas(cleaned).to_csv(OUT / f"{key}_cleaned.csv", index=False)
            lf.to_csv(OUT / f"{key}_cleaning_log.csv", index=False)
            data_cols = [c for c in cleaned.columns if c != FLAG_COL]
            after = assess(cleaned[data_cols], key, res.rules, refs)
            (OUT / f"{key}_after_cleaning_report.pdf").write_bytes(build_pdf(after, lf))
            row.update(
                {
                    "rows_after_cleaning": after.n_rows,
                    "score_after_cleaning": after.scorecard.overall,
                    "band_after_cleaning": after.scorecard.band,
                    "clean_record_rate_after": after.clean_record_rate,
                    "cells_changed": int(lf["cells_changed"].sum()),
                    "rows_flagged": int(cleaned[FLAG_COL].notna().sum()) if FLAG_COL in cleaned else 0,
                }
            )
        summary.append(row)
        print(row)
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
