import pandas as pd
import pytest

from fraudcase.detection.drain import add_drain, drain_baseline, first_trips
from fraudcase.detection.report import detection_table, report, signal_value
from fraudcase.detection.rules import route_alert
from fraudcase.evidence.analysis import REPO, build


@pytest.fixture(scope="module")
def case():
    return build(REPO / "data")


def test_first_trips_at_4_and_holds_19_2m_of_later_charges(case):
    trips = first_trips(case)
    assert trips["customer"].tolist() == ["Thao"]
    first = trips.iloc[0]
    assert first["transaction_id"] == 4                      # Sep 10: 8M on 3 new devices in 7 days
    assert first["later_ids"] == [5, 6, 7, 8, 9, 10]
    assert first["later_vnd"] == 19_200_000


def test_window_values_on_case_data(case):
    d = add_drain(case).set_index("transaction_id")
    assert d.loc[3, ["new_device_spend_7d", "new_device_count_7d"]].tolist() == [5_000_000, 2]   # not yet
    assert d.loc[4, ["new_device_spend_7d", "new_device_count_7d"]].tolist() == [8_000_000, 3]
    assert not d.loc[5, "drain_flag"]                         # #2 and #3 left the window: 2 devices
    assert d.index[d["drain_flag"]].tolist() == [4, 6, 7, 8, 9, 10]


def test_silent_on_minh_and_lan(case):
    d = add_drain(case).set_index("transaction_id")
    assert not d.loc[11:21, "drain_flag"].any()               # Minh: usual device; Lan: one new device


def test_never_looks_ahead(case, data_with):
    """Adding later rows must not change any earlier row's window values."""
    later = [f"{22 + i},Thao,2020-09-26 0{i}:00,3000000,Shop{i},10.0,100.0,1.2.3.{i},00:00:00:00:00:0{i}"
             for i in range(3)]
    before = add_drain(case).set_index("transaction_id")
    after = add_drain(build(data_with(later))).set_index("transaction_id").loc[before.index]
    cols = ["new_device_spend_7d", "new_device_count_7d", "drain_flag"]
    pd.testing.assert_frame_equal(before[cols], after[cols])


@pytest.mark.parametrize("median,n,expected", [
    (1_000_000, 1, 1_000_000),          # thin history: max(own 1M, default 1M)
    (200_000, 2, 1_000_000),            # thin history and small: default
    (5_000_000, 1, 5_000_000),          # thin history but big spender: own median
    (200_000, 3, 200_000),              # enough history: own median
    (float("nan"), 0, 1_000_000),       # no clean history at all
])
def test_baseline_needs_minimum_history(median, n, expected):
    assert drain_baseline(median, n) == expected


def test_invalid_rows_are_not_counted(case, data_with):
    bad = ["22,Thao,2020-09-10 09:00,9000000,X,10.0,100.0,1.2.3.4,junk",              # ERROR device
           "23,Thao,2020-09-10 09:30,abc,Y,10.0,100.0,1.2.3.5,00:00:00:00:00:09"]    # ERROR amount
    d = add_drain(build(data_with(bad))).set_index("transaction_id")
    assert d.loc[[22, 23], "new_device_spend_7d"].isna().all()
    assert not d.loc[[22, 23], "drain_flag"].any()
    before = add_drain(case).set_index("transaction_id")
    assert d.loc[5, "new_device_spend_7d"] == before.loc[5, "new_device_spend_7d"]   # 9M never entered


def test_shadow_drain_does_not_change_the_tier_but_live_drain_does():
    assert route_alert(False, False, "", True, True, 1.0, drain=True).tier is None
    assert route_alert(False, False, "", True, True, 1.0, drain=True, drain_live=True).tier == 3
    assert route_alert(False, True, "", True, True, 9.0, drain=True, drain_live=True).tier == 2   # B first


def test_detection_report_shows_drain_and_money(case):
    text = report(case)
    assert "Thao: first trips at #4" in text and "19,200,000 VND" in text
    assert "#6   Thao  no tier  (drain shadow: would hold)" in text
    assert "[8] What each signal catches" in text


def test_signal_value_by_count_and_money(case):
    v = signal_value(detection_table(case)).set_index("signal")
    assert v.loc["Rule B", ["flags", "fraud", "fraud_vnd"]].tolist() == [1, 1, 4_800_000]
    assert v.loc["Card testing", ["flags", "fraud", "fraud_vnd"]].tolist() == [4, 4, 4_840_000]
    assert v.loc["Rule A", ["flags", "fraud", "legit"]].tolist() == [5, 2, 1]
    assert v.loc["Review queue (tiers 1-3)", "legit"] == 0
