"""Central configuration.

All tunable settings live here and can be overridden with environment variables
(optionally loaded from a local ``.env`` file). Secrets such as the LLM API key are
*only* read from the environment and are never written to disk, logs or the database.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:  # optional dependency: load a local .env for development convenience
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Settings:
    # --- storage ---------------------------------------------------------
    database_url: str = os.getenv(
        "DATAPULSE_DATABASE_URL", f"sqlite:///{PROJECT_ROOT / 'storage' / 'datapulse.db'}"
    )
    upload_dir: Path = Path(os.getenv("DATAPULSE_UPLOAD_DIR", PROJECT_ROOT / "storage" / "uploads"))
    log_dir: Path = Path(os.getenv("DATAPULSE_LOG_DIR", PROJECT_ROOT / "storage" / "logs"))

    # --- file handling ---------------------------------------------------
    max_upload_mb: int = _env_int("DATAPULSE_MAX_UPLOAD_MB", 200)
    max_rows: int = _env_int("DATAPULSE_MAX_ROWS", 2_000_000)
    max_columns: int = _env_int("DATAPULSE_MAX_COLUMNS", 500)
    # an .xlsx is a zip archive; refuse archives that inflate beyond this (zip-bomb guard)
    max_xlsx_uncompressed_mb: int = _env_int("DATAPULSE_MAX_XLSX_UNCOMPRESSED_MB", 1_000)
    allowed_extensions: tuple[str, ...] = (".csv", ".xlsx")

    # --- analysis --------------------------------------------------------
    # expensive row-level ML runs on a reproducible sample above this size
    ml_sample_rows: int = _env_int("DATAPULSE_ML_SAMPLE_ROWS", 50_000)
    random_seed: int = 42

    # --- LLM assistant ----------------------------------------------------
    llm_model: str = os.getenv("DATAPULSE_LLM_MODEL", "claude-opus-5-5")
    llm_max_tokens: int = _env_int("DATAPULSE_LLM_MAX_TOKENS", 4000)
    llm_timeout_s: int = _env_int("DATAPULSE_LLM_TIMEOUT_S", 60)
    # values listed here are never sent to the LLM, even as examples
    pii_semantic_types: tuple[str, ...] = field(
        default=("email", "phone", "person_name", "national_id")
    )

    @property
    def llm_enabled(self) -> bool:
        """The assistant uses the LLM only when a key is configured in the environment."""
        return bool(os.getenv("ANTHROPIC_API_KEY")) and os.getenv("DATAPULSE_DISABLE_LLM", "0") != "1"


settings = Settings()

# Quality bands (see docs/SCORING_METHODOLOGY.md for the justification)
# Scores are pass rates, so the bands are expressed as tolerated defect rates:
# Excellent <= 1 % defective units, Good <= 5 %, Fair <= 10 %, Poor > 10 %.
QUALITY_BANDS: list[tuple[float, str]] = [
    (99.0, "Excellent"),
    (95.0, "Good"),
    (90.0, "Fair"),
    (0.0, "Poor"),
]

DIMENSIONS = ["completeness", "validity", "uniqueness", "consistency", "accuracy", "timeliness"]

# Default weights (an explicit, documented assumption - change them per use case).
# Completeness and validity get the most weight because a missing or malformed value
# makes a record unusable for most processes; uniqueness and consistency follow;
# accuracy and timeliness get less by default only because they are measurable solely
# when reference data or a freshness SLA is supplied. When a dimension is not
# assessed its weight is redistributed (see scoring.py).
DEFAULT_WEIGHTS: dict[str, float] = {
    "completeness": 0.25,
    "validity": 0.25,
    "uniqueness": 0.15,
    "consistency": 0.15,
    "accuracy": 0.10,
    "timeliness": 0.10,
}

SEVERITY_ORDER = ["Critical", "High", "Medium", "Low"]
