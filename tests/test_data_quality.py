import math

import pandas as pd
import pytest

from fraudcase.analyze import REPO, build
from fraudcase.data_quality import (
    check_ip,
    check_location,
    device_id_format,
    is_valid_latitude,
    is_valid_longitude,
)


# --- unit checks on single values -------------------------------------------

@pytest.mark.parametrize("lat,ok", [(90, True), (-90, True), (10.77, True), (-92.253425, False),
                                    (90.0001, False), (None, False), (float("nan"), False), ("abc", False)])
def test_latitude_range(lat, ok):
    assert is_valid_latitude(lat) is ok


@pytest.mark.parametrize("lon,ok", [(180, True), (-180, True), (-131.57, True), (-180.1, False), (200, False)])
def test_longitude_range(lon, ok):
    assert is_valid_longitude(lon) is ok


def test_invalid_ip_octet_is_error():
    issues = check_ip("156.33.341.9")
    assert [i.severity for i in issues] == ["ERROR"]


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
    issues = check_location(0.0, 0.0)
    assert [i.severity for i in issues] == ["WARNING"]


# --- the real dataset ----------------------------------------------------------

@pytest.fixture(scope="module")
def features():
    return build(REPO / "data")


def test_only_7_and_9_have_hard_errors(features):
    errs = features.loc[features["dq_errors"] != "", "transaction_id"].tolist()
    assert errs == [7, 9]


def test_txn7_location_unusable_and_txn9_ip_unusable(features):
    r7 = features.set_index("transaction_id").loc[7]
    r9 = features.set_index("transaction_id").loc[9]
    assert not r7["location_valid"] and r7["ip_valid"]
    assert r9["location_valid"] and not r9["ip_valid"]


def test_raw_data_is_not_modified(features):
    raw = pd.read_csv(REPO / "data" / "transactions.csv", dtype=str)
    assert raw.loc[raw.transaction_id == "7", "latitude"].item() == "-92.253425"
    assert raw.loc[raw.transaction_id == "9", "ip_address"].item() == "156.33.341.9"
