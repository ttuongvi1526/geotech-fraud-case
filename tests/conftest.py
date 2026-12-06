import shutil

import pytest

from fraudcase.evidence.analysis import REPO


def copy_data_with(tmp_path, tx_rows=(), customer_rows=()):
    """Copy data/ and append rows, the way README describes adding a new transaction."""
    d = tmp_path / "data"
    shutil.copytree(REPO / "data", d)
    for name, rows in [("transactions.csv", tx_rows), ("customers.csv", customer_rows)]:
        with open(d / name, "a", encoding="utf-8") as f:
            for row in rows:
                f.write("\n" + row)
    return d


@pytest.fixture
def data_with(tmp_path):
    """data_with(tx_rows, customer_rows) -> path of a copy of data/ with the rows appended."""
    return lambda tx_rows=(), customer_rows=(): copy_data_with(tmp_path, tx_rows, customer_rows)
