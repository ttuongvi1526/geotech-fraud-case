import shutil
from contextlib import closing

import pandas as pd
import pytest

from fraudcase.evidence.analysis import REPO, build
from fraudcase.evidence.data_quality import (
    add_quality_flags,
    check_ip,
    check_location,
    device_id_format,
    is_valid_latitude,
    is_valid_longitude,
)


@pytest.mark.parametrize("lat,ok", [(90, True), (-90, True), (10.77, True), (-92.253425, False),
                                    (90.0001, False), (None, False), (float("nan"), False), ("abc", False)])
def test_latitude_range(lat, ok):
    assert is_valid_latitude(lat) is ok


@pytest.mark.parametrize("lon,ok", [(180, True), (-180, True), (-131.57, True), (-180.1, False), (200, False)])
def test_longitude_range(lon, ok):
    assert is_valid_longitude(lon) is ok


def test_invalid_ip_octet_is_error():
    assert [i.severity for i in check_ip("156.33.341.9")] == ["ERROR"]


def test_valid_public_ip_has_no_issue():
    assert check_ip("118.69.35.205") == []


def test_ip_ending_in_zero_is_only_a_warning():
    issues = check_ip("13.32.32.0")
    assert issues and all(i.severity == "WARNING" for i in issues)


def test_private_ip_is_warning():
    assert any("private" in i.message for i in check_ip("192.168.1.10"))


@pytest.mark.parametrize("dev,fmt", [
    ("F4:5C:89:A3:03:A7", "mac"),
    ("f4:5c:89:a3:03:a7", "mac"),
    ("BE084451-3CC0-46FB-8CCE-F29D2C48B68D", "uuid"),
    ("F4:5C:89:A3:03", "unknown"),
    (None, "unknown"),
])
def test_device_format(dev, fmt):
    assert device_id_format(dev) == fmt


def test_null_island_warning():
    assert [i.severity for i in check_location(0.0, 0.0)] == ["WARNING"]


# --- real dataset --------------------------------------------------------------

@pytest.fixture(scope="module")
def features():
    return build(REPO / "data").set_index("transaction_id")


def test_only_7_and_9_have_hard_errors(features):
    assert features.index[features["dq_errors"] != ""].tolist() == [7, 9]
    assert features.loc[7, "dq_error_fields"] == "latitude"
    assert features.loc[9, "dq_error_fields"] == "ip_address"


def test_error_location_gets_no_distance_speed_or_local_time(features):
    r = features.loc[7]
    assert not r["location_valid"]
    assert pd.isna(r["distance_km"]) and pd.isna(r["speed_kmh"]) and pd.isna(r["prev_ref_txn"])
    assert pd.isna(r["home_distance_km"]) and pd.isna(r["local_time_est"]) and pd.isna(r["place_estimate"])


def test_error_location_is_never_a_reference_point(features):
    assert features.loc[8, "prev_ref_txn"] == 6


def test_error_ip_creates_no_link(features):
    r = features.loc[9]
    assert not r["ip_valid"]
    assert pd.isna(r["ip_prefix24"])
    assert pd.isna(r["ip_customers"]) and pd.isna(r["ip24_customers"])
    assert "shared" not in r["screening_reasons"]


def test_raw_data_is_not_modified():
    raw = pd.read_csv(REPO / "data" / "transactions.csv", dtype=str)
    assert len(raw) == 21
    assert raw.loc[raw.transaction_id == "7", "latitude"].item() == "-92.253425"
    assert raw.loc[raw.transaction_id == "9", "ip_address"].item() == "156.33.341.9"


def test_duplicate_transaction_id_is_an_error_on_every_copy():
    tx = pd.DataFrame({
        "transaction_id": [1, 2, 2, 3], "customer": ["X"] * 4, "time_gmt7": ["2020-09-01 10:00"] * 4,
        "amount_vnd": [1000] * 4, "latitude": [10.0] * 4, "longitude": [106.0] * 4,
        "ip_address": ["1.2.3.4"] * 4, "device_id": ["AA:BB:CC:DD:EE:01"] * 4,
    })
    out = add_quality_flags(tx)
    assert out["dq_error_fields"].tolist() == ["", "transaction_id", "transaction_id", ""]


def test_sql_dq_errors_include_duplicate_ids(tmp_path):
    from fraudcase.evidence.sql_links import connect
    d = tmp_path / "data"
    shutil.copytree(REPO / "data", d)
    with open(d / "transactions.csv", "a", encoding="utf-8") as f:
        f.write("\n21,Lan,2020-09-21 10:00,100000,Grab,21.0285,105.8542,14.162.5.77,D8:BB:2C:71:0E:5A")
    with closing(connect(d)) as con:
        rows = con.execute("SELECT transaction_id FROM dq_errors WHERE field = 'transaction_id'").fetchall()
    assert rows == [("21",), ("21",)]


def test_missing_coordinate_says_missing_not_out_of_range():
    issues = check_location(None, 105.85)
    assert [i.field for i in issues] == ["latitude"] and "missing" in issues[0].message


def test_empty_transactions_file_gives_a_clear_error(tmp_path):
    d = tmp_path / "data"
    shutil.copytree(REPO / "data", d)
    header = (d / "transactions.csv").read_text(encoding="utf-8").splitlines()[0]
    (d / "transactions.csv").write_text(header + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no transaction rows"):
        build(d)
