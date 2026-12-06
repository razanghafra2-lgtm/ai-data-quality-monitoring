"""Report generation and an end-to-end UI smoke test."""

import io
from pathlib import Path

import pandas as pd

from datapulse.cleaning import apply_plan, log_frame, suggest_plan
from datapulse.reporting.excel_report import build_excel
from datapulse.reporting.pdf_report import build_pdf

ROOT = Path(__file__).resolve().parents[1]


def test_pdf_report(configured):
    ds, res = configured["customers"]
    _, log = apply_plan(ds.df, suggest_plan(res), res)
    pdf = build_pdf(res, log_frame(log))
    assert pdf[:4] == b"%PDF" and len(pdf) > 20_000


def test_excel_report_sheets(configured):
    _, res = configured["sales_transactions"]
    xl = build_excel(res)
    sheets = pd.read_excel(io.BytesIO(xl), sheet_name=None)
    assert {"Executive Summary", "Dimension Scores", "Issues", "Methodology"} <= set(sheets)
    issues = sheets["Issues"]
    assert len(issues) == len(res.issues)


def test_excel_report_neutralises_formulas():
    from datapulse.engine import assess

    df = pd.DataFrame({"name": ["=cmd|' /C calc'!A0", "ok", "ok"], "v": ["1", "2", "x"]})
    res = assess(df, "evil", as_of="2026-12-01", enable_ml=False)
    xl = build_excel(res)
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(xl))
    for ws in wb.worksheets:
        for row in ws.iter_rows(values_only=True):
            for v in row:
                assert not (isinstance(v, str) and v.startswith("=cmd"))


def test_streamlit_app_smoke(monkeypatch, tmp_path):
    import dataclasses

    from streamlit.testing.v1 import AppTest

    from datapulse.config import settings
    from datapulse.storage import repository

    # isolate the UI test from the real database
    monkeypatch.setattr(
        repository, "settings", dataclasses.replace(settings, database_url=f"sqlite:///{tmp_path / 'ui.db'}")
    )
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    at.query_params["demo"] = "employees"
    at.run()
    assert not at.exception
    assert at.session_state["result"] is not None
    assert at.session_state["result"].scorecard.overall > 0


def test_pdf_shapes_arabic_text():
    """Regression: Arabic column names printed as isolated letters in reverse order."""
    from datapulse.reporting.pdf_report import _shape

    out = _shape("Missing values in 'زمن المعالجة'")
    assert out.startswith("Missing values in '")
    assert "زمن" not in out  # raw isolated letters replaced ...
    assert any("ﹰ" <= ch <= "﻿" for ch in out)  # ... by joined presentation forms
    assert _shape("plain English") == "plain English"
