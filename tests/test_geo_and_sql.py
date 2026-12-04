import math

import pandas as pd
import pytest

from fraudcase.analyze import REPO, build
from fraudcase.geo import add_travel_features, haversine_km, implied_speed_kmh, speed_band
from fraudcase.run_sql import run_query


def test_haversine_zero_and_one_degree():
    assert haversine_km(10, 106, 10, 106) == 0
    # 1 degree of latitude ~ 111.2 km anywhere
    assert haversine_km(0, 0, 1, 0) == pytest.approx(111.2, abs=0.1)


def test_haversine_known_city_pair():
    # London -> Paris is ~344 km great-circle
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
    assert out.loc[3, "prev_ref_txn"] == 1          # compared with #1, not the broken #2
    assert out.loc[3, "hours_since_prev"] == 2


def test_impossible_travel_rows_on_real_data():
    df = build(REPO / "data")
    assert df.loc[df.speed_band == "IMPOSSIBLE", "transaction_id"].tolist() == [3, 9, 21]


def test_shared_device_query():
    res = run_query("shared_devices")
    assert res["device_id"].tolist() == ["A8:20:66:58:8D:41"]
    assert set(res.loc[0, "customers"].split(",")) == {"Thao", "Lan"}
    assert res.loc[0, "n_transactions"] == 6
