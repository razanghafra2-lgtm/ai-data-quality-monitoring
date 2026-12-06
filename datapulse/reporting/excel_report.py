"""Excel report (xlsxwriter): one workbook, one sheet per audience need."""

from __future__ import annotations

import io

import pandas as pd

from ..engine import AssessmentResult
from ..security import neutralize_formulas
from .common import BRAND, METHODOLOGY, SEVERITY_COLORS, executive_summary


def build_excel(
    result: AssessmentResult, cleaning_log: pd.DataFrame | None = None, history: pd.DataFrame | None = None
) -> bytes:
    buf = io.BytesIO()
    sc = result.scorecard
    with pd.ExcelWriter(buf, engine="xlsxwriter") as xw:
        wb = xw.book
        title = wb.add_format({"bold": True, "font_size": 18, "font_color": BRAND})
        h2 = wb.add_format({"bold": True, "font_size": 12, "font_color": "#191919"})
        wrap = wb.add_format({"text_wrap": True, "valign": "top"})
        label = wb.add_format({"bold": True, "font_color": "#666666"})
        big = wb.add_format({"bold": True, "font_size": 16})
        header = wb.add_format({"bold": True, "bg_color": BRAND, "font_color": "white", "border": 0})

        ws = wb.add_worksheet("Executive Summary")
        ws.set_column("A:A", 30)
        ws.set_column("B:B", 22)
        ws.set_column("C:H", 16)
        ws.write("A1", "DataPulse — Data Quality Report", title)
        ws.write("A3", "Dataset", label)
        ws.write("B3", result.dataset_name)
        ws.write("A4", "Assessment timestamp (UTC)", label)
        ws.write("B4", result.created_at.strftime("%Y-%m-%d %H:%M"))
        ws.write("A5", "Reference date", label)
        ws.write("B5", result.as_of.date().isoformat())
        ws.write("A6", "Records / columns", label)
        ws.write("B6", f"{result.n_rows:,} / {result.n_cols}")
        ws.write("A8", "Overall score", label)
        ws.write("B8", sc.overall, big)
        ws.write("A9", "Rating", label)
        ws.write("B9", sc.band, big)
        ws.write("A10", "Records without issues (%)", label)
        ws.write("B10", result.clean_record_rate)
        sev = result.severity_counts()
        for r, (k, v) in enumerate(sev.items(), 11):
            ws.write(r, 0, f"{k} issues", label)
            ws.write(r, 1, v, wb.add_format({"bold": True, "font_color": SEVERITY_COLORS[k]}))
        ws.write("A16", "Executive summary", h2)
        for r, p in enumerate(executive_summary(result), 16):
            ws.merge_range(r, 0, r, 7, p, wrap)
            ws.set_row(r, 48)

        dims = pd.DataFrame(
            [
                {
                    "Dimension": d.title(),
                    "Score": ds.score,
                    "Failed units": ds.failed,
                    "Evaluated units": ds.evaluated,
                    "Weight": ds.weight,
                    "Effective weight": round(ds.effective_weight, 4),
                    "Contribution (pts)": round(ds.contribution, 2),
                    "Assessed": "Yes" if ds.assessed else "No (no rule / reference)",
                    "Formula": ds.formula,
                }
                for d, ds in sc.dimensions.items()
            ]
        )
        dims.to_excel(xw, sheet_name="Dimension Scores", index=False)
        wsd = xw.sheets["Dimension Scores"]
        wsd.set_column("A:A", 16)
        wsd.set_column("B:H", 14)
        wsd.set_column("I:I", 80)
        for c, name in enumerate(dims.columns):
            wsd.write(0, c, name, header)
        chart = wb.add_chart({"type": "bar"})
        n_ass = len(dims)
        chart.add_series(
            {
                "name": "Score",
                "categories": ["Dimension Scores", 1, 0, n_ass, 0],
                "values": ["Dimension Scores", 1, 1, n_ass, 1],
                "fill": {"color": BRAND},
                "data_labels": {"value": True, "num_format": "0.0"},
                "gap": 80,
            }
        )
        chart.set_x_axis(
            {"min": 80, "max": 100, "major_gridlines": {"visible": True, "line": {"color": "#e6e6e6"}}}
        )
        chart.set_legend({"none": True})
        chart.set_title({"name": "Dimension scores (axis starts at 80)"})
        chart.set_size({"width": 620, "height": 300})
        ws.insert_chart("D3", chart)

        issues = result.issues_frame()
        issues = issues.rename(columns=lambda c: c.replace("_", " ").title())
        neutralize_formulas(issues).to_excel(xw, sheet_name="Issues", index=False)
        wsi = xw.sheets["Issues"]
        widths = [10, 50, 14, 22, 12, 11, 14, 8, 12, 70, 70, 20, 12]
        for c, w in enumerate(widths[: len(issues.columns)]):
            wsi.set_column(c, c, w, wrap if w >= 50 else None)
            wsi.write(0, c, issues.columns[c], header)
        for sev_name, color in SEVERITY_COLORS.items():
            wsi.conditional_format(
                1,
                0,
                max(len(issues), 1),
                0,
                {
                    "type": "cell",
                    "criteria": "==",
                    "value": f'"{sev_name}"',
                    "format": wb.add_format({"bg_color": color, "font_color": "white", "bold": True}),
                },
            )
        wsi.autofilter(0, 0, max(len(issues), 1), len(issues.columns) - 1)
        wsi.freeze_panes(1, 0)

        recs = pd.DataFrame(
            [
                {
                    "Priority": n,
                    "Severity": i.severity,
                    "Issue": i.title,
                    "Rows affected": i.affected_count,
                    "Why it matters": i.why_it_matters,
                    "Recommended action": i.recommendation,
                    "Confirmed": "Yes" if i.scored and not i.needs_business_context else "Needs review",
                }
                for n, i in enumerate(result.issues, 1)
            ]
        )
        if len(recs):
            neutralize_formulas(recs).to_excel(xw, sheet_name="Recommendations", index=False)
            wsr = xw.sheets["Recommendations"]
            for c, w in enumerate([8, 10, 45, 12, 60, 70, 14]):
                wsr.set_column(c, c, w, wrap)
                wsr.write(0, c, recs.columns[c], header)

        prof = result.column_summary()
        extra = pd.DataFrame(
            [
                {
                    "column": c,
                    "n_missing": cp.n_missing,
                    "n_placeholder_missing": cp.n_disguised_missing,
                    "unique_ratio": round(cp.unique_ratio, 4),
                    "min": cp.numeric.get("min", cp.dates.get("min") if cp.dates else None),
                    "max": cp.numeric.get("max", cp.dates.get("max") if cp.dates else None),
                    "mean": cp.numeric.get("mean"),
                    "median": cp.numeric.get("median"),
                    "std": cp.numeric.get("std"),
                    "skew": cp.numeric.get("skew"),
                }
                for c, cp in result.profile.columns.items()
            ]
        )
        prof = prof.merge(extra, on="column", how="left")
        prof.to_excel(xw, sheet_name="Column Profile", index=False)
        wsp = xw.sheets["Column Profile"]
        wsp.set_column(0, 0, 24)
        wsp.set_column(1, len(prof.columns), 14)
        for c, name in enumerate(prof.columns):
            wsp.write(0, c, name, header)

        if cleaning_log is not None and len(cleaning_log):
            neutralize_formulas(cleaning_log).to_excel(xw, sheet_name="Cleaning Log", index=False)
            wsc = xw.sheets["Cleaning Log"]
            wsc.set_column(0, len(cleaning_log.columns), 20)
            for c, name in enumerate(cleaning_log.columns):
                wsc.write(0, c, name, header)
        if history is not None and len(history) > 0:
            history.to_excel(xw, sheet_name="Score History", index=False)

        wsm = wb.add_worksheet("Methodology")
        wsm.set_column("A:A", 120, wrap)
        wsm.write("A1", "Scoring methodology", title)
        for r, line in enumerate(METHODOLOGY, 2):
            wsm.write(r, 0, line)
        wsm.write(len(METHODOLOGY) + 3, 0, "Notes / skipped checks", h2)
        for r, n in enumerate(result.notes or ["None"], len(METHODOLOGY) + 4):
            wsm.write(r, 0, n)
    return buf.getvalue()
