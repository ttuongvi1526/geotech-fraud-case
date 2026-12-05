import math

import pandas as pd
import pytest

from fraudcase.evidence.analysis import REPO, build
from fraudcase.evidence.geo import add_travel_features, haversine_km, implied_speed_kmh, speed_band
from fraudcase.evidence.sql_links import run_query


def test_haversine_zero_and_one_degree():
    assert haversine_km(10, 106, 10, 106) == 0
    assert haversine_km(0, 0, 1, 0) == pytest.approx(111.2, abs=0.1)


def test_haversine_known_city_pair():
    # London -> Paris ~344 km
    assert haversine_km(51.5074, -0.1278, 48.8566, 2.3522) == pytest.approx(344, abs=3)


def test_speed_edge_cases():
    assert implied_speed_kmh(0, 0) == 0
    assert math.isinf(implied_speed_kmh(5, 0))
    with pytest.raises(ValueError):
        implied_speed_kmh(5, -1)


@pytest.mark.parametrize("speed,band", [(10, "plausible"), (500, "plausible-by-air"),
                                        (1500, "IMPOSSIBLE"), (None, "n/a")])
def test_speed_band(speed, band):
    assert speed_band(speed) == band


def test_invalid_location_is_skipped_as_reference():
    tx = pd.DataFrame({
        "transaction_id": [1, 2, 3],
        "customer": ["X"] * 3,
        "time": pd.to_datetime(["2020-01-01 00:00", "2020-01-01 01:00", "2020-01-01 02:00"]),
        "latitude": [0.0, -95.0, 1.0],
        "longitude": [0.0, 0.0, 0.0],
        "location_valid": [True, False, True],
    })
    out = add_travel_features(tx).set_index("transaction_id")
    assert out.loc[2, "speed_band"] == "n/a (invalid location)"
    assert out.loc[3, "prev_ref_txn"] == 1
    assert out.loc[3, "hours_since_prev"] == 2


@pytest.fixture(scope="module")
def features():
    return build(REPO / "data").set_index("transaction_id")


def test_impossible_travel_rows(features):
    assert features.index[features["speed_band"] == "IMPOSSIBLE"].tolist() == [3, 9, 21]


def test_baseline_candidates(features):
    base = features.index[features["screening_status"] == "baseline_candidate"].tolist()
    assert base == [1, 11, 14, 16]


def test_txn21_is_screened_out_only_by_the_speed_pair(features):
    r = features.loc[21]
    assert r["screening_status"] == "needs_investigation"
    assert r["is_usual_device"] and r["in_home_city"]
    assert r["screening_reasons"] == "impossible travel vs #20 (1,169 km/h)"


def test_txn15_is_screened_out_only_by_shared_ip(features):
    assert features.loc[15, "screening_reasons"] == "IP shared with Thao"


def test_shared_device_query():
    res = run_query("shared_devices")
    assert res["device_id"].tolist() == ["A8:20:66:58:8D:41"]
    assert set(res.loc[0, "customers"].split(",")) == {"Thao", "Lan"}
    assert res.loc[0, "n_transactions"] == 6


def test_shared_ip_query_ignores_invalid_ip():
    res = run_query("shared_ips")
    assert res["ip_address"].tolist() == ["173.166.164.121"]
    assert "156.33.341.9" not in res["ip_address"].tolist()


def test_sql_dq_errors_table_matches_python_checks():
    from fraudcase.evidence.sql_links import connect
    rows = connect().execute("SELECT transaction_id, field FROM dq_errors ORDER BY 1").fetchall()
    assert rows == [("7", "latitude"), ("9", "ip_address")]


@pytest.mark.parametrize("txn,place,local", [
    (3, "Washington, DC, US", "09-05 18:26 UTC-4"),    # previous calendar day locally
    (20, "Washington, DC, US", "09-19 09:50 UTC-4"),   # morning in DC, not evening
    (10, "Melbourne, AU", "09-25 06:56 UTC+10"),
    (12, "Singapore (Changi Airport)", "09-03 22:05 UTC+8"),
    (13, "Tokyo, JP", "09-04 09:30 UTC+9"),
])
def test_place_and_local_time(features, txn, place, local):
    assert features.loc[txn, "place_estimate"] == place
    assert features.loc[txn, "local_time_est"] == local


def test_unmatched_and_invalid_locations(features):
    assert features.loc[6, "place_estimate"] == "no reference place"
    assert features.loc[6, "local_time_basis"].startswith("solar")
    assert pd.isna(features.loc[7, "place_estimate"]) and pd.isna(features.loc[7, "local_time_est"])


def test_context_columns_do_not_affect_screening(features):
    assert not any("UTC" in s or "solar" in s for s in features["screening_reasons"])
