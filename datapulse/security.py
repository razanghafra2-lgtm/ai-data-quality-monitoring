"""Secure file handling helpers.

Threats addressed
-----------------
* Path traversal via user-controlled file names  -> ``safe_filename``
* Unexpected file types / renamed executables     -> extension allow-list + magic-byte check
* Oversized uploads (memory exhaustion)           -> size limit
* Zip bombs disguised as .xlsx                    -> uncompressed-size limit
* CSV/Excel formula injection in exported files   -> ``neutralize_formulas``
"""

from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from pathlib import Path

import pandas as pd

from .config import settings


class FileValidationError(ValueError):
    """Raised when an uploaded file is rejected. The message is safe to show to users."""


_SAFE_CHARS = re.compile(r"[^A-Za-z0-9._-]+")


def safe_filename(name: str, max_len: int = 100) -> str:
    """Return a filesystem-safe base name (no directories, no hidden files)."""
    name = unicodedata.normalize("NFKD", str(name))
    name = Path(name.replace("\\", "/")).name  # drop any directory component
    name = _SAFE_CHARS.sub("_", name).strip("._") or "dataset"
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    stem = stem[: max_len - len(ext) - 1]
    return f"{stem}.{ext}" if ext else stem


def validate_upload(filename: str, data: bytes) -> str:
    """Validate an uploaded file and return its normalised extension.

    Raises ``FileValidationError`` with a user-friendly message on failure.
    """
    ext = Path(filename).suffix.lower()
    if ext not in settings.allowed_extensions:
        raise FileValidationError(
            f"Unsupported file type '{ext or 'none'}'. Please upload one of: "
            + ", ".join(settings.allowed_extensions)
        )
    if len(data) == 0:
        raise FileValidationError("The uploaded file is empty.")
    max_bytes = settings.max_upload_mb * 1024 * 1024
    if len(data) > max_bytes:
        raise FileValidationError(
            f"File is {len(data) / 1e6:.1f} MB; the limit is {settings.max_upload_mb} MB."
        )
    if ext == ".xlsx":
        if not data[:4] == b"PK\x03\x04":
            raise FileValidationError("This file has an .xlsx extension but is not a valid Excel workbook.")
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                total = sum(i.file_size for i in zf.infolist())
                if total > settings.max_xlsx_uncompressed_mb * 1024 * 1024:
                    raise FileValidationError("The workbook expands to an unsafe size and was rejected.")
                if "[Content_Types].xml" not in zf.namelist():
                    raise FileValidationError("The workbook structure is invalid.")
        except zipfile.BadZipFile as exc:
            raise FileValidationError("The Excel file is corrupted or not a real .xlsx workbook.") from exc
    else:  # CSV: reject binary content (e.g. a renamed executable or image)
        head = data[:4096]
        if b"\x00" in head and not (head.startswith(b"\xff\xfe") or head.startswith(b"\xfe\xff")):
            raise FileValidationError("The CSV file appears to contain binary data.")
    return ext


_ALWAYS_FORMULA = ("=", "@")
_SIGN_PREFIXES = ("+", "-", "\t", "\r")
_NUMERIC_LIKE = re.compile(r"^[+\-]?[\d\s.,()/+\-]*$")  # phone numbers, signed numbers, date-like ranges


def is_formula_like(v) -> bool:
    """True when a spreadsheet could execute the text as a formula (CWE-1236 / CSV injection).

    '=' and '@' always start a formula. '+', '-', tab and CR are only dangerous when what follows can
    call a function or DDE (letters, '|', '!', quotes); '+1-555-0100' or '-42.5' are left intact so that
    phone numbers and negative values in exported data are not corrupted.
    """
    if not isinstance(v, str) or not v:
        return False
    if v.startswith(_ALWAYS_FORMULA):
        return True
    return v.startswith(_SIGN_PREFIXES) and not _NUMERIC_LIKE.match(v.strip())


def neutralize_formulas(df: pd.DataFrame) -> pd.DataFrame:
    """Prefix formula-like text cells with an apostrophe so spreadsheets show them as text. Returns a copy."""
    out = df.copy()
    for col in out.columns:
        if out[col].dtype == object or pd.api.types.is_string_dtype(out[col]):
            s = out[col]
            mask = s.map(is_formula_like)
            if mask.any():
                out.loc[mask, col] = "'" + s[mask].astype(str)
    return out
