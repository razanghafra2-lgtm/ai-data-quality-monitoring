"""Execute docs/sql/analytics_queries.sql against the configured database and save the results.

Usage:  python scripts/seed_demo.py && python scripts/check_sql.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
from sqlalchemy import text  # noqa: E402

from datapulse.storage.repository import get_engine  # noqa: E402


def main() -> None:
    sql = (ROOT / "docs" / "sql" / "analytics_queries.sql").read_text()
    blocks = re.split(r"\n(?=-- Q\d+\.)", sql)
    out = []
    with get_engine().connect() as conn:
        for b in blocks:
            m = re.match(r"-- (Q\d+\..*)", b)
            if not m:
                continue
            query = (
                "\n".join(line for line in b.splitlines() if not line.startswith("--")).strip().rstrip(";")
            )
            df = pd.read_sql(text(query), conn)
            out.append(f"## {m.group(1)}\n\n{df.to_string(index=False) if len(df) else '(no rows)'}\n")
            print(f"{m.group(1)[:60]}: {len(df)} rows")
    (ROOT / "docs" / "results" / "sql_check.txt").write_text("\n".join(out))


if __name__ == "__main__":
    main()
