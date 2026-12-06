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


# ---------------------------------------------------------------- cross-account and 24-hour variants

from fraudcase.detection.card_testing import find_cross_account_bursts, find_slow_bursts  # noqa: E402


def _split_ring_tests(data_with):
    """The #17-19 pattern a week later, with the ring splitting the tests over two accounts
    (Thao, Lan, Thao) and cashing out 4.8M on Lan. New ids 22-25."""
    d = data_with([
        "22,Thao,2020-09-26 20:31,10000,Steam,38.8973,-77.0375,156.33.242.11,A8:20:66:58:8D:41",
        "23,Lan,2020-09-26 20:33,10000,Steam,38.8973,-77.0375,156.33.242.11,A8:20:66:58:8D:41",
        "24,Thao,2020-09-26 20:36,20000,Steam,38.8973,-77.0375,156.33.242.11,A8:20:66:58:8D:41",
        "25,Lan,2020-09-26 20:50,4800000,Apple,38.8973,-77.0375,156.33.242.12,A8:20:66:58:8D:41",
    ])
    return build(d)


def test_cross_account_mode_catches_tests_split_over_two_accounts(data_with):
    df = _split_ring_tests(data_with)
    per_customer = [b for b in find_bursts(df) if 22 in b["members"] or 23 in b["members"]]
    assert per_customer == []                                   # 2 + 1 per account: no burst
    xa = [b for b in find_cross_account_bursts(df) if 22 in b["members"]]
    assert len(xa) == 1
    assert xa[0]["members"] == [22, 23, 24] and xa[0]["customers"] == ["Lan", "Thao"]
    assert xa[0]["alert_txn"] == 24


def test_cross_account_cashout_counts_on_any_touched_account(data_with):
    df = _split_ring_tests(data_with)
    ct = card_testing_alerts(df, by="device").set_index("transaction_id")
    assert ct.loc[25, "card_test_stage"] == "cashout"
    assert ct.loc[[22, 23, 24], "card_test_stage"].eq("test_burst").all()
    assert card_testing_alerts(df).set_index("transaction_id").loc[25, "card_test_stage"] == ""


def test_slow_variant_catches_tests_spread_over_hours():
    rows = [(i, f"2020-01-01 {8 + 3 * i:02d}:00", 10_000) for i in range(1, 6)]   # 11:00 ... 23:00
    df = _tx(rows)
    assert find_bursts(df) == []                                # 3 h apart: never 3 within 10 min
    slow = find_slow_bursts(df)
    assert len(slow) == 1 and slow[0]["members"] == [1, 2, 3, 4, 5] and slow[0]["alert_txn"] == 5


def test_slow_variant_needs_five_within_24_hours():
    rows = [(i, f"2020-01-0{1 + (i - 1) // 2} {10 + i}:00", 10_000) for i in range(1, 6)]  # spread over 3 days
    assert find_slow_bursts(_tx(rows)) == []


def test_case_data_variants_find_nothing_new():
    df = build(REPO / "data")
    assert [b["members"] for b in find_cross_account_bursts(df)] == [[17, 18, 19]]
    assert find_slow_bursts(df) == []


def test_unknown_grouping_is_rejected():
    import pytest
    with pytest.raises(ValueError):
        find_bursts(_tx([(1, "2020-01-01 10:00", 10_000)]), by="card")
