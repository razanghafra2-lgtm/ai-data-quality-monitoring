"""File handling: validation, decoding, delimiter detection, formula neutralisation."""

import io
import zipfile

import pandas as pd
import pytest

from datapulse.config import settings
from datapulse.ingestion import load_bytes
from datapulse.security import FileValidationError, neutralize_formulas, safe_filename, validate_upload


@pytest.mark.parametrize("name", ["data.exe", "data.csv.exe", "report.pdf", "noext", "data.xls"])
def test_rejects_disallowed_extensions(name):
    with pytest.raises(FileValidationError):
        validate_upload(name, b"a,b\n1,2\n")


def test_rejects_empty_file():
    with pytest.raises(FileValidationError, match="empty"):
        validate_upload("x.csv", b"")


def _limit(monkeypatch, **kw):
    import dataclasses

    from datapulse import security

    monkeypatch.setattr(security, "settings", dataclasses.replace(settings, **kw))


def test_rejects_oversize(monkeypatch):
    _limit(monkeypatch, max_upload_mb=1)
    with pytest.raises(FileValidationError, match="limit"):
        validate_upload("x.csv", b"a" * (1024 * 1024 + 1))


def test_rejects_binary_csv():
    with pytest.raises(FileValidationError, match="binary"):
        validate_upload("x.csv", b"MZ\x90\x00\x03\x00\x00\x00")


def test_rejects_fake_xlsx():
    with pytest.raises(FileValidationError):
        validate_upload("x.xlsx", b"a,b\n1,2\n")


def test_rejects_zip_without_workbook_structure():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("hello.txt", "hi")
    with pytest.raises(FileValidationError, match="structure"):
        validate_upload("x.xlsx", buf.getvalue())


def test_rejects_zip_bomb(monkeypatch):
    _limit(monkeypatch, max_xlsx_uncompressed_mb=1)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<x/>")
        zf.writestr("xl/big.xml", b"0" * (3 * 1024 * 1024))  # compresses to a few KB
    data = buf.getvalue()
    assert len(data) < 100_000
    with pytest.raises(FileValidationError, match="unsafe size"):
        validate_upload("x.xlsx", data)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("../../etc/passwd", "passwd"),
        ("C:\\Users\\me\\data.csv", "data.csv"),
        (".hidden.csv", "hidden.csv"),
        ("my file (1).csv", "my_file_1_.csv"),
        ("", "dataset"),
    ],
)
def test_safe_filename(raw, expected):
    assert safe_filename(raw) == expected


def test_formula_neutralisation_keeps_numbers():
    df = pd.DataFrame(
        {
            "a": [
                '=HYPERLINK("x")',
                "+cmd|' /C calc'!A0",
                "@SUM(A1)",
                "normal",
                "-5",
                "+1-715-555-6397",
                "-12.50",
                "\t=1+1",
                "-2+3+cmd|x",
            ],
            "n": [1, -2, 3, 4, 5, 6, 7, 8, 9],
        }
    )
    out = neutralize_formulas(df)
    assert out["a"].tolist() == [
        '\'=HYPERLINK("x")',
        "'+cmd|' /C calc'!A0",
        "'@SUM(A1)",
        "normal",
        "-5",
        "+1-715-555-6397",
        "-12.50",
        "'\t=1+1",
        "'-2+3+cmd|x",
    ]
    assert out["n"].tolist() == [1, -2, 3, 4, 5, 6, 7, 8, 9]
    assert df["a"][0] == '=HYPERLINK("x")'  # input untouched


def test_csv_loaded_as_raw_text_preserves_defects():
    data = b"id,amount,date\n001,1.50,2024-01-02\n002, 3 ,02/01/2024\n"
    ds = load_bytes("t.csv", data)
    assert ds.df["id"].tolist() == ["001", "002"]  # leading zeros kept
    assert ds.df["amount"].tolist()[1] == " 3 "  # whitespace kept
    assert ds.sha256 and ds.size_bytes == len(data)


def test_semicolon_delimiter_and_cp1256_encoding():
    text = "الاسم;المدينة\nأحمد;الرياض\nسارة;جدة\n"
    ds = load_bytes("ar.csv", text.encode("cp1256"))
    assert ds.delimiter == ";"
    assert ds.df.shape == (2, 2)
    assert ds.df.iloc[0, 1] == "الرياض"


def test_utf8_bom_header_is_clean():
    ds = load_bytes("b.csv", "\ufeffname,city\nA,B\n".encode("utf-8"))
    assert list(ds.df.columns) == ["name", "city"]


def test_excel_roundtrip():
    buf = io.BytesIO()
    pd.DataFrame({"id": [1, 2], "d": pd.to_datetime(["2024-01-01", "2024-02-01"])}).to_excel(buf, index=False)
    ds = load_bytes("x.xlsx", buf.getvalue())
    assert ds.df.shape == (2, 2)
    assert ds.df["id"].tolist() == ["1", "2"]


def test_corrupted_xlsx_is_rejected_cleanly():
    with pytest.raises(FileValidationError):
        load_bytes("x.xlsx", b"PK\x03\x04garbage-not-a-zip")


def test_title_rows_above_header_are_skipped_csv():
    data = "تقرير شهري\n\nالفئة,المدينة,القيمة\nأ,الرياض,8\nب,جدة,32\n".encode()
    ds = load_bytes("r.csv", data)
    assert ds.header_row == 2 and list(ds.df.columns) == ["الفئة", "المدينة", "القيمة"] and len(ds.df) == 2


def test_title_row_above_header_is_skipped_xlsx():
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Monthly report"])
    ws.append(["type", "site", "hours"])
    ws.append(["light", "A", 8])
    ws.append(["park", "B", 32])
    buf = io.BytesIO()
    wb.save(buf)
    ds = load_bytes("r.xlsx", buf.getvalue())
    assert ds.header_row == 1 and list(ds.df.columns) == ["type", "site", "hours"] and len(ds.df) == 2


def test_normal_header_with_blank_name_is_not_shifted():
    ds = load_bytes("n.csv", b"id,,amount\n1,x,3\n2,y,4\n")
    assert ds.header_row == 0 and ds.df.columns[0] == "id" and len(ds.df) == 2
