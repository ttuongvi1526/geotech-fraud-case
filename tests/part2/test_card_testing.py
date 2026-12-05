import pandas as pd

from fraudcase.detection.card_testing import card_testing_alerts, find_bursts
from fraudcase.evidence.analysis import REPO, build


def _tx(rows, usual=False):
    df = pd.DataFrame(rows, columns=["transaction_id", "time", "amount_vnd"])
    df["customer"], df["device_id"], df["is_usual_device"] = "X", "AA:BB:CC:DD:EE:01", usual
    df["time"] = pd.to_datetime(df["time"], errors="coerce")
    return df


def _stages(df):
    return card_testing_alerts(df).set_index("transaction_id")["card_test_stage"].to_dict()


def test_case_data_early_warning_then_cashout():
    ct = card_testing_alerts(build(REPO / "data")).set_index("transaction_id")
    hits = ct[ct["card_test_stage"] != ""]
    assert hits["card_test_stage"].to_dict() == {17: "test_burst", 18: "test_burst", 19: "test_burst", 20: "cashout"}
    assert hits.index[hits["card_test_alert"]].tolist() == [19]     # warning 14 min before #20
    assert set(hits["card_test_burst"]) == {"CT1"}


def test_burst_without_cashout():
    df = _tx([(1, "2020-01-01 10:00", 10_000), (2, "2020-01-01 10:03", 15_000), (3, "2020-01-01 10:08", 20_000)])
    assert set(_stages(df).values()) == {"test_burst"}


def test_spread_out_small_charges_are_not_a_burst():
    df = _tx([(1, "2020-01-01 10:00", 10_000), (2, "2020-01-01 10:30", 10_000),
              (3, "2020-01-01 11:00", 10_000), (4, "2020-01-01 11:05", 3_000_000)])
    assert set(_stages(df).values()) == {""}


def test_usual_device_is_ignored_but_unknown_familiarity_is_not():
    rows = [(i, f"2020-01-01 10:0{i}", 10_000) for i in range(1, 4)]
    assert set(_stages(_tx(rows, usual=True)).values()) == {""}
    assert set(_stages(_tx(rows, usual=None)).values()) == {"test_burst"}


def test_long_burst_alerts_once_and_extends():
    rows = [(i, f"2020-01-01 10:0{i}", 10_000) for i in range(1, 6)]
    out = card_testing_alerts(_tx(rows)).set_index("transaction_id")
    assert out["card_test_alert"].sum() == 1 and out.loc[3, "card_test_alert"]
    assert set(out["card_test_burst"]) == {"CT1"}


def test_separate_bursts_get_separate_ids():
    rows = [(1, "2020-01-01 10:00", 10_000), (2, "2020-01-01 10:01", 10_000), (3, "2020-01-01 10:02", 10_000),
            (4, "2020-01-01 12:00", 10_000), (5, "2020-01-01 12:01", 10_000), (6, "2020-01-01 12:02", 10_000)]
    assert [len(b["members"]) for b in find_bursts(_tx(rows))] == [3, 3]
    assert set(card_testing_alerts(_tx(rows))["card_test_burst"]) == {"CT1", "CT2"}


def test_cashout_timing_edges():
    burst = [(1, "2020-01-01 10:00", 10_000), (2, "2020-01-01 10:01", 10_000), (3, "2020-01-01 10:02", 10_000)]
    before = _stages(_tx([(0, "2020-01-01 10:01:30", 5_000_000)] + burst))
    late = _stages(_tx(burst + [(4, "2020-01-01 11:00", 5_000_000)]))
    on_time = _stages(_tx(burst + [(4, "2020-01-01 10:20", 5_000_000)]))
    assert before[0] == ""            # before the early warning: not a follow-on cash-out
    assert late[4] == ""              # outside the 30-min window
    assert on_time[4] == "cashout"


def test_missing_or_invalid_values_are_skipped_not_counted():
    df = _tx([(1, "2020-01-01 10:00", 10_000), (2, "not a time", 10_000),
              (3, "2020-01-01 10:02", None), (4, "2020-01-01 10:03", -5), (5, "2020-01-01 10:04", 10_000)])
    df.loc[df.transaction_id == 5, "device_id"] = None
    assert set(_stages(df).values()) == {""}


def test_empty_input():
    out = card_testing_alerts(_tx([]))
    assert out.empty and "card_test_stage" in out.columns


def test_error_device_id_is_not_evidence():
    burst = [(1, "2020-01-01 10:00", 10_000), (2, "2020-01-01 10:02", 10_000), (3, "2020-01-01 10:04", 10_000)]
    df = _tx(burst)
    df["device_id"] = "junk"                      # neither MAC nor UUID: a data-quality ERROR
    assert set(_stages(df).values()) == {""}


def test_duplicated_transaction_ids_are_skipped():
    df = _tx([(1, "2020-01-01 10:00", 10_000), (2, "2020-01-01 10:02", 10_000), (2, "2020-01-01 10:04", 10_000)])
    assert find_bursts(df) == []
