import math
import shutil
from contextlib import closing

import pandas as pd
import pytest

from fraudcase.evidence.analysis import REPO, build, report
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


def test_every_impossible_pair_rests_on_a_warning_location(tmp_path):
    text = report(build(REPO / "data"), tmp_path / "x.csv")
    pairs = [line for line in text.splitlines() if "km/h" in line and " -> #" in line]
    assert len(pairs) == 3
    for pair, side in zip(pairs, ["#3", "#8", "#20"]):            # each pair has one White House side
        assert f"location WARNING on {side}:" in pair and "not proof of travel" in pair


def test_baseline_candidates(features):
    base = features.index[features["screening_status"] == "baseline_candidate"].tolist()
    assert base == [1, 11, 14, 16]


def test_txn21_is_screened_out_only_by_the_speed_pair(features):
    r = features.loc[21]
    assert r["screening_status"] == "needs_investigation"
    assert r["is_usual_device"] and r["in_home_city"]
    assert r["screening_reasons"] == ("location inconsistency vs #20 (1,169 km/h; location WARNING on #20),"
                                      " not proof of travel")


@pytest.mark.parametrize("txn,side", [(3, "#3"), (9, "#8"), (21, "#20")])
def test_speed_reason_names_the_warning_side_like_section_2(features, txn, side):
    reasons = features.loc[txn, "screening_reasons"]
    assert f"location WARNING on {side}" in reasons and "impossible travel" not in reasons


def test_speed_reason_without_a_warning_still_says_impossible_travel(tmp_path):
    d = _copy_with(tmp_path, ["22,Lan,2020-09-20 10:15,55000,Pret,51.5074,-0.1278,14.162.5.77,D8:BB:2C:71:0E:5A"])
    reasons = build(d).set_index("transaction_id").loc[22, "screening_reasons"]
    assert "impossible travel vs #21" in reasons and "WARNING" not in reasons


# ---------------------------------------------------------------- amount baseline uses only the past (review I-10)

def test_clean_profile_rows_are_row_level_properties(features):
    clean = features.index[features["is_clean_profile"]].tolist()
    assert clean == [1, 11, 14, 15, 16, 21]                    # usual device, home city, no data issue


def test_screening_amount_uses_earlier_clean_rows_only(features):
    assert features.loc[20, "amount_vs_clean_prior_median"] == 56.5      # vs #16 only, as in Parts 2-3
    assert features.loc[20, "n_clean_prior"] == 1
    assert pd.isna(features.loc[1, "clean_prior_median_vnd"])            # first row: no history
    assert "56.5x median of earlier clean txns (n=1)" in features.loc[20, "screening_reasons"]


def test_screening_never_looks_ahead(tmp_path):
    before = build(REPO / "data").set_index("transaction_id")
    d = _copy_with(tmp_path, [   # later, larger rows on each customer's usual device at home
        "22,Thao,2020-09-30 10:00,90000000,Tiki,10.7721,106.6982,118.69.35.205,F4:5C:89:A3:03:A7",
        "23,Lan,2020-09-30 10:00,90000000,Circle K,21.0285,105.8542,14.162.5.77,D8:BB:2C:71:0E:5A",
    ])
    after = build(d).set_index("transaction_id").loc[before.index]
    cols = ["screening_status", "screening_reasons", "clean_prior_median_vnd", "is_largest_so_far"]
    pd.testing.assert_frame_equal(before[cols], after[cols])


def test_largest_so_far_needs_history(features):
    assert not features.loc[[1, 11, 16], "is_largest_so_far"].any()      # first rows are not flagged
    assert features.loc[9, "is_largest_so_far"] and features.loc[20, "is_largest_so_far"]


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
    with closing(connect()) as con:
        rows = con.execute("SELECT transaction_id, field FROM dq_errors ORDER BY 1").fetchall()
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


# ---------------------------------------------------------------- new rows (interview scenario)

def _copy_with(tmp_path, tx_rows=(), customer_rows=()):
    """Copy data/ and append rows, the way README describes adding a new transaction."""
    d = tmp_path / "data"
    shutil.copytree(REPO / "data", d)
    for name, rows in [("transactions.csv", tx_rows), ("customers.csv", customer_rows)]:
        with open(d / name, "a", encoding="utf-8") as f:
            for row in rows:
                f.write("\n" + row)
    return d


def test_invalid_time_is_an_error_not_a_crash(tmp_path):
    d = _copy_with(tmp_path, [
        "22,Lan,2020-13-45 25:00,100000,Grab,51.5074,-0.1278,81.2.69.142,D8:BB:2C:71:0E:5A",
        "23,Lan,2020-09-21 10:00,100000,Grab,21.0285,105.8542,14.162.5.77,D8:BB:2C:71:0E:5A",
    ])
    df = build(d).set_index("transaction_id")
    report(df.reset_index(), tmp_path / "x.csv")           # must not raise
    assert df.loc[22, "dq_error_fields"] == "time_gmt7"
    assert df.loc[22, "speed_band"] == "n/a (invalid time)" and pd.isna(df.loc[22, "local_time_est"])
    assert df.loc[23, "prev_ref_txn"] == 21                 # the bad-time row is never a reference


def test_home_city_outside_reference_list_says_so(tmp_path):
    d = _copy_with(tmp_path,
                   ["22,Hoa,2020-09-21 10:00,100000,Grab,16.0544,108.2022,1.2.3.4,11:22:33:44:55:66"],
                   ["Hoa,Da Nang,11:22:33:44:55:66,new customer"])
    reasons = build(d).set_index("transaction_id").loc[22, "screening_reasons"]
    assert "not in HOME_COORDS" in reasons and "nan" not in reasons


def test_bad_amount_does_not_break_report_formatting(tmp_path):
    d = _copy_with(tmp_path, ["22,Lan,2020-09-21 10:00,abc,Grab,21.0285,105.8542,14.162.5.77,D8:BB:2C:71:0E:5A"])
    text = report(build(d), tmp_path / "x.csv")
    assert "1,000,000 Tiki" in text and "1,000,000.0" not in text


# ---------------------------------------------------------------- bad keys never link (review I-3, I-4, I-5)

MINH_DEVICE_ROW = "{tid},{cust},2020-09-21 10:00,100000,Grab,38.8973,-77.0375,14.162.5.77,3C:22:FB:10:4A:91"


def test_duplicate_id_creates_no_link_and_no_self_speed(tmp_path):
    d = _copy_with(tmp_path, [MINH_DEVICE_ROW.format(tid=21, cust="Lan")])
    df = build(d)
    dup = df[df["transaction_id"] == 21]
    assert len(dup) == 2 and not dup["key_valid"].any()
    assert dup["speed_band"].eq("n/a (invalid row key)").all()
    minh_dev = df[df["device_id"] == "3C:22:FB:10:4A:91"]
    assert set(minh_dev["device_customers"].dropna()) == {"Minh"}          # no Minh-Lan link
    assert run_query_on(d, "shared_devices")["device_id"].tolist() == ["A8:20:66:58:8D:41"]   # SQL agrees


def test_blank_id_does_not_empty_the_sql_result(tmp_path):
    d = _copy_with(tmp_path, [",Lan,2020-09-21 10:00,100000,Grab,21.0285,105.8542,14.162.5.77,junk"])
    df = build(d)
    assert df["transaction_id"].isna().sum() == 1
    assert "transaction_id" in df.loc[df["transaction_id"].isna(), "dq_error_fields"].item()
    res = run_query_on(d, "shared_devices")
    assert res["device_id"].tolist() == ["A8:20:66:58:8D:41"]
    report(df, tmp_path / "x.csv")                                      # prints '#?' rather than crashing


def test_unknown_customer_creates_no_link(tmp_path):
    d = _copy_with(tmp_path, [MINH_DEVICE_ROW.format(tid=22, cust="Ghost")])
    df = build(d).set_index("transaction_id")
    assert "customer" in df.loc[22, "dq_error_fields"] and not df.loc[22, "key_valid"]
    assert df.loc[11, "device_customers"] == "Minh"
    assert run_query_on(d, "shared_devices")["device_id"].tolist() == ["A8:20:66:58:8D:41"]


def test_amount_written_like_the_brief_is_accepted(tmp_path):
    d = _copy_with(tmp_path, ['22,Lan,2020-09-21 10:00,"4,800,000",Apple,21.0285,105.8542,14.162.5.77,D8:BB:2C:71:0E:5A'])
    r = build(d).set_index("transaction_id").loc[22]
    assert r["amount_vnd"] == 4_800_000 and r["dq_errors"] == ""


def run_query_on(data_dir, name):
    from fraudcase.evidence.sql_links import connect
    with closing(connect(data_dir)) as con:
        return run_query(name, con)


# ---------------------------------------------------------------- location and IP context (review I-6, I-7)

def test_white_house_coordinates_are_a_warning_not_an_error(features):
    flagged = features.index[features["dq_warning_fields"].str.contains("location")].tolist()
    assert flagged == [3, 5, 8, 17, 18, 19, 20]
    assert features.loc[flagged, "dq_error_fields"].eq("").all()


def test_ip_holders_from_registry_snapshot(features):
    assert features.loc[[2, 5, 8, 10, 17, 20], "ip_holder"].eq("United States Senate").all()
    assert features.loc[3, "ip_kind"] == "datacenter / CDN"
    assert features.loc[12, "ip_registry_country"] == "SG"
    assert pd.isna(features.loc[9, "ip_holder"])                        # ERROR IP: no lookup


def test_ip_holder_section_states_the_snapshot_is_not_the_transaction_date(tmp_path):
    text = report(build(REPO / "data"), tmp_path / "x.csv")
    header = next(line for line in text.splitlines() if line.startswith("[7]"))
    assert "current holders, may differ from the transaction dates" in header


# ---------------------------------------------------------------- lookups outside the case data (review N-2)

BANGKOK_ROWS = [
    "22,Minh,2020-09-21 10:00,300000,Grab,13.7563,100.5018,1.46.10.20,3C:22:FB:10:4A:91",
    "23,Lan,2020-09-21 11:00,300000,Grab,13.7563,100.5018,1.46.10.21,D8:BB:2C:71:0E:5A",
]


def test_new_ip_and_place_are_unknown_with_a_reason(tmp_path):
    df = build(_copy_with(tmp_path, BANGKOK_ROWS)).set_index("transaction_id")
    assert df.loc[[22, 23], "ip_lookup"].eq("not in snapshot").all()
    assert df.loc[[22, 23], "gps_lookup"].eq("no reference place within 100 km").all()
    assert df.loc[[22, 23], "ip_holder"].isna().all() and df.loc[[22, 23], "gps_country"].isna().all()


def test_lookup_status_on_case_data(features):
    assert features.loc[9, "ip_lookup"] == "invalid (ERROR)"
    assert features.loc[7, "gps_lookup"] == "invalid (ERROR)"
    assert features.loc[6, "gps_lookup"] == "no reference place within 100 km"
    assert features["ip_lookup"].eq("in snapshot").sum() == 20


def test_reports_state_lookup_coverage(tmp_path):
    from fraudcase.detection.report import report as detection_report
    df = build(_copy_with(tmp_path, BANGKOK_ROWS))
    text = report(df, tmp_path / "x.csv")
    assert "[8] Lookup coverage" in text
    assert "IP holder known for 20/23 rows (2 not in the snapshot, 1 invalid IP)" in text
    assert "#22 1.46.10.20" in text and "geolocation" in text
    det = detection_report(df)
    assert "#22  Minh  IP ?  (-                          ) GPS ?  -> n/a (IP not in snapshot;" in det
    assert "[7] Lookup coverage" in det


def test_ip_holder_does_not_affect_screening(features):
    assert not any("Senate" in s or "datacenter" in s for s in features["screening_reasons"])
