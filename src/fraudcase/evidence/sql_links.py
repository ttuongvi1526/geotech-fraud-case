"""Load the raw CSVs into in-memory SQLite and run the queries in evidence/sql/.

    python -m fraudcase.evidence.sql_links [--data DIR] [query_name ...]
"""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

import pandas as pd

from fraudcase.evidence.data_quality import table_issues

REPO = Path(__file__).resolve().parents[3]
SQL_DIR = Path(__file__).resolve().parent / "sql"


def connect(data_dir: Path = REPO / "data") -> sqlite3.Connection:
    con = sqlite3.connect(":memory:")
    # Load as text so malformed values (e.g. an invalid IP) reach SQL unchanged.
    tx = pd.read_csv(data_dir / "transactions.csv", dtype=str)
    tx.to_sql("transactions", con, index=False)
    pd.read_csv(data_dir / "customers.csv", dtype=str).to_sql("customers", con, index=False)

    # dq_errors(transaction_id, field): ERROR values the queries must not link on.
    errors = [(tid, i.field) for tid, issues in zip(tx["transaction_id"], table_issues(tx))
              for i in issues if i.severity == "ERROR"]
    pd.DataFrame(errors, columns=["transaction_id", "field"]).to_sql("dq_errors", con, index=False)
    return con


def run_query(name: str, con: sqlite3.Connection | None = None) -> pd.DataFrame:
    con = con or connect()
    sql = (SQL_DIR / f"{name}.sql").read_text(encoding="utf-8")
    return pd.read_sql_query(sql, con)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="Run the SQL link queries")
    ap.add_argument("--data", type=Path, default=REPO / "data")
    ap.add_argument("queries", nargs="*")
    args = ap.parse_args(argv)

    con = connect(args.data)
    names = args.queries or sorted(p.stem for p in SQL_DIR.glob("*.sql"))
    with pd.option_context("display.width", 200, "display.max_columns", None):
        for n in names:
            print(f"=== {n}.sql ===")
            print(run_query(n, con).to_string(index=False), end="\n\n")


if __name__ == "__main__":
    main()
