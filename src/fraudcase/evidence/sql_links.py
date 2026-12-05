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


def available_queries() -> list[str]:
    return sorted(p.stem for p in SQL_DIR.glob("*.sql"))


def run_query(name: str, con: sqlite3.Connection | None = None) -> pd.DataFrame:
    """Run evidence/sql/<name>.sql. Opens (and closes) its own connection if none is given."""
    sql = (SQL_DIR / f"{name}.sql").read_text(encoding="utf-8")
    if con is not None:
        return pd.read_sql_query(sql, con)
    own = connect()
    try:
        return pd.read_sql_query(sql, own)
    finally:
        own.close()


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m fraudcase.evidence.sql_links", description="Run the SQL link queries")
    ap.add_argument("--data", type=Path, default=REPO / "data")
    ap.add_argument("queries", nargs="*", help=f"any of: {', '.join(available_queries())} (default: all)")
    args = ap.parse_args(argv)

    unknown = sorted(set(args.queries) - set(available_queries()))
    if unknown:
        ap.error(f"unknown query {', '.join(unknown)}; choose from {', '.join(available_queries())}")
    names = args.queries or available_queries()
    con = connect(args.data)
    try:
        with pd.option_context("display.width", 200, "display.max_columns", None):
            for n in names:
                print(f"=== {n}.sql ===")
                print(run_query(n, con).to_string(index=False), end="\n\n")
    finally:
        con.close()


if __name__ == "__main__":
    main()
