"""Loading CSV / Excel files into a *raw* DataFrame.

Key design decision: every column is loaded as **text** (``dtype=object`` of ``str``).
If pandas were allowed to auto-convert, it would silently hide the very defects we
want to find: ``"N/A"`` would become NaN, ``" 42 "`` would become 42, a column with one
``"12,5"`` would become ``object`` while the rest became float, and mixed date
formats would be coerced or rejected. Keeping the raw text lets the profiler decide
the *intended* type and count precisely which values do not conform.

Only truly empty cells are treated as missing at load time; "disguised" missing
tokens such as ``"N/A"`` or ``"-"`` are detected later by the completeness check.
"""
from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import dataclass

import pandas as pd

from .config import settings
from .logging_setup import get_logger
from .security import FileValidationError, safe_filename, validate_upload

log = get_logger("ingestion")

ENCODINGS = ("utf-8-sig", "utf-8", "cp1256", "latin-1")  # cp1256 = Arabic Windows code page


@dataclass
class LoadedDataset:
    name: str
    filename: str
    df: pd.DataFrame
    sha256: str
    size_bytes: int
    encoding: str | None
    delimiter: str | None
    sheet: str | None = None


def _decode(data: bytes) -> tuple[str, str]:
    for enc in ENCODINGS:
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    raise FileValidationError("Could not decode the file. Please save it as UTF-8 CSV.")


def _sniff_delimiter(text: str) -> str:
    sample = text[:20_000]
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        return ","


def _stringify(df: pd.DataFrame) -> pd.DataFrame:
    """Convert every non-null cell to ``str`` (Excel cells arrive typed)."""

    def conv(v):
        if v is None or (isinstance(v, float) and pd.isna(v)) or v is pd.NaT:
            return None
        if isinstance(v, pd.Timestamp) or hasattr(v, "isoformat"):
            ts = pd.Timestamp(v)
            return ts.date().isoformat() if ts == ts.normalize() else ts.isoformat(sep=" ")
        if isinstance(v, float) and v.is_integer():
            return str(int(v)) if abs(v) < 1e15 else str(v)
        return str(v)

    out = df.astype(object).map(conv)
    return out.astype(object).where(out.notna(), None)


def _clean_headers(df: pd.DataFrame) -> pd.DataFrame:
    cols, seen = [], {}
    for i, c in enumerate(df.columns):
        name = str(c).strip() if c is not None and not str(c).startswith("Unnamed:") else f"column_{i + 1}"
        name = name or f"column_{i + 1}"
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 0
        cols.append(name)
    df.columns = cols
    return df


def load_bytes(filename: str, data: bytes, sheet: str | int | None = 0) -> LoadedDataset:
    """Validate and parse an uploaded file. Raises FileValidationError on bad input."""
    ext = validate_upload(filename, data)
    digest = hashlib.sha256(data).hexdigest()
    enc = delim = sheet_name = None
    try:
        if ext == ".csv":
            text, enc = _decode(data)
            delim = _sniff_delimiter(text)
            df = pd.read_csv(io.StringIO(text), sep=delim, dtype=str, keep_default_na=False,
                             na_values=[""], skipinitialspace=False, on_bad_lines="error",
                             nrows=settings.max_rows + 1)
            df = df.astype(object).where(df.notna(), None)
        else:
            xls = pd.ExcelFile(io.BytesIO(data), engine="openpyxl")
            sheet_name = xls.sheet_names[sheet] if isinstance(sheet, int) else sheet
            if sheet_name not in xls.sheet_names:
                raise FileValidationError(f"Sheet '{sheet}' was not found in the workbook.")
            df = _stringify(xls.parse(sheet_name, dtype=object, nrows=settings.max_rows + 1))
    except FileValidationError:
        raise
    except pd.errors.EmptyDataError as exc:
        raise FileValidationError("The file contains no data.") from exc
    except pd.errors.ParserError as exc:
        raise FileValidationError(
            "The CSV is malformed (inconsistent number of fields). Check quoting and delimiters."
        ) from exc
    except Exception as exc:  # unexpected parser failure: log type only, not content
        log.error("Failed to parse upload (%s): %s", ext, type(exc).__name__)
        raise FileValidationError("The file could not be read. Please verify that it is a valid CSV or XLSX.") from exc

    if len(df) > settings.max_rows:
        raise FileValidationError(f"The file has more than {settings.max_rows:,} rows, which exceeds the limit.")
    if df.shape[1] > settings.max_columns:
        raise FileValidationError(f"The file has {df.shape[1]} columns; the limit is {settings.max_columns}.")
    if df.shape[1] == 0 or len(df) == 0:
        raise FileValidationError("The file has a header but no data rows.")
    df = _clean_headers(df).reset_index(drop=True)
    name = safe_filename(filename).rsplit(".", 1)[0]
    log.info("Loaded dataset rows=%d cols=%d bytes=%d ext=%s", len(df), df.shape[1], len(data), ext)
    return LoadedDataset(name=name, filename=safe_filename(filename), df=df, sha256=digest,
                         size_bytes=len(data), encoding=enc, delimiter=delim, sheet=sheet_name)


def load_path(path, sheet: str | int | None = 0) -> LoadedDataset:
    from pathlib import Path

    p = Path(path)
    return load_bytes(p.name, p.read_bytes(), sheet=sheet)
