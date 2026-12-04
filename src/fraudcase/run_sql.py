"""Load the raw CSVs into an in-memory SQLite DB and run the .sql files in src/sql/.

    python -m fraudcase.run_sql                      # all queries
    python -m fraudcase.run_sql shared_devices       # one query
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[2]
SQL_DIR = REPO / "src" / "sql"


def connect(data_dir: Path = REPO / "data") -> sqlite3.Connection:
    con = sqlite3.connect(":memory:")
    # Read everything as text first so nothing (e.g. an invalid IP) is silently coerced.
    pd.read_csv(data_dir / "transactions.csv", dtype=str).to_sql("transactions", con, index=False)
    pd.read_csv(data_dir / "customers.csv", dtype=str).to_sql("customers", con, index=False)
    return con


def run_query(name: str, con: sqlite3.Connection | None = None) -> pd.DataFrame:
    con = con or connect()
    sql = (SQL_DIR / f"{name}.sql").read_text(encoding="utf-8")
    return pd.read_sql_query(sql, con)


def main(argv=None) -> None:
    names = (argv if argv is not None else sys.argv[1:]) or sorted(p.stem for p in SQL_DIR.glob("*.sql"))
    con = connect()
    with pd.option_context("display.width", 250, "display.max_columns", None):
        for n in names:
            print(f"=== {n}.sql ===")
            print(run_query(n, con).to_string(index=False), end="\n\n")


if __name__ == "__main__":
    main()
