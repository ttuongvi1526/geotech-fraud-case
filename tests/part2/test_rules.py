import pandas as pd
import pytest

from fraudcase.evidence.analysis import REPO, build
from fraudcase.detection.rules import route_alert, rule_b_replay, tier4_ready


def test_rule_b_replay_flags_only_lan_cashout():
    b = rule_b_replay(build(REPO / "data")).set_index("transaction_id")
    assert b.index[b["rule_b"]].tolist() == [20]
    assert b.loc[[2, 3, 4, 5, 6, 7, 8, 9, 10], "rule_b"].sum() == 0   # escalation blind spot
    assert pd.isna(b.loc[1, "prior_avg_vnd"])                               # first txn has no average


@pytest.mark.parametrize("a,b,ct,new,first,ratio,tier", [
    (True, True, "", True, True, 5.0, 1),
    (False, True, "", True, True, 5.0, 2),
    (None, False, "test_burst", True, False, 0.1, 3),
    (True, False, "", True, True, 1.0, 4),        # A + new device + first at vendor
    (True, False, "", True, False, 2.5, 4),       # A + new device + amount >= 2x median
    (True, False, "", False, True, 5.0, 5),       # usual device: A alone, shadow only
    (True, False, "", True, False, 1.5, 5),       # new device but no second anomaly
    (False, False, "", True, True, 9.0, None),
])
def test_route_alert_tiers(a, b, ct, new, first, ratio, tier):
    assert route_alert(a, b, ct, new, first, ratio).tier == tier


def test_tier4_is_shadow_until_live():
    args = (True, False, "", True, True, 1.0)
    assert route_alert(*args).action.startswith("shadow")
    assert route_alert(*args, tier4_live=True).action.startswith("step-up")


@pytest.mark.parametrize("days,prec,vol,ok", [(14, 0.25, 400, True), (7, 0.25, 400, False),
                                              (14, 0.15, 400, False), (14, 0.25, 900, False)])
def test_tier4_go_live_criteria(days, prec, vol, ok):
    assert tier4_ready(days, prec, vol) is ok


def test_card_test_stages_get_their_own_action():
    burst = route_alert(None, False, "test_burst", True, True, 0.1)
    cashout = route_alert(None, False, "cashout", True, False, 50.0)
    assert burst.tier == cashout.tier == 3
    assert "hold" in burst.action and cashout.action.startswith("block")


def test_rule_a_replay_on_case_data():
    from fraudcase.detection.rules import rule_a_replay
    a = rule_a_replay(build(REPO / "data")).set_index("transaction_id")["rule_a"]
    assert sorted(a[a.fillna(False)].index) == [2, 4, 10, 13, 15]
    assert sorted(a[a.isna()].index) == [6, 7, 9]                       # ocean, ERROR latitude, ERROR IP
    assert not a.loc[[17, 18, 19, 20]].any()                            # Lan's fraud: IP and GPS both US


def test_routing_on_case_data_spares_the_traveller():
    from fraudcase.detection.report import detection_table
    t = detection_table(build(REPO / "data")).set_index("transaction_id")["tier"]
    assert sorted(t[t == 4].index) == [2, 4]                            # A + new device + anomaly
    assert t.loc[10] == 3                                               # pending known-bad range: review, above tier 4
    assert sorted(t[t == 5].index) == [13, 15]                          # Minh, usual device: shadow log only


def test_routing_median_uses_only_earlier_transactions():
    b = rule_b_replay(build(REPO / "data")).set_index("transaction_id")
    assert pd.isna(b.loc[1, "prior_median_vnd"])                        # first transaction: no history
    assert b.loc[3, "prior_median_vnd"] == 1_500_000                    # median of #1 and #2 only


def test_clean_baseline_does_not_fix_rule_b_for_thao():
    """Against her one clean purchase the ring stays at or below 3x, so a clean baseline still
    misses every Thao fraud row and would fire on the undecided #6, #7, #9."""
    b = rule_b_replay(build(REPO / "data")).set_index("transaction_id")
    assert sorted(b.index[b["rule_b_clean"]]) == [6, 7, 9, 20]
    assert b.loc[[2, 3, 5, 8, 10], "amount_vs_clean_prior_median"].max() == 3.0   # fraud verdicts: never above 3x
    assert b.loc[[2, 3, 5, 8, 10], "n_clean_prior"].eq(1).all()                    # thin, one-row history


def test_clean_baseline_does_not_depend_on_screening():
    df = build(REPO / "data")
    with_status = rule_b_replay(df)["rule_b_clean"]
    without = rule_b_replay(df.drop(columns=["screening_status", "screening_reasons"]))["rule_b_clean"]
    pd.testing.assert_series_equal(with_status, without)


def test_rule_a_unknown_says_why():
    from fraudcase.detection.rules import rule_a_replay
    note = rule_a_replay(build(REPO / "data")).set_index("transaction_id")["rule_a_note"]
    assert note.loc[6] == "GPS no reference place within 100 km"
    assert note.loc[7] == "GPS invalid (ERROR)"
    assert note.loc[9] == "IP invalid (ERROR)"
    assert note.loc[2] == ""


def test_clean_baseline_leaves_out_the_card_tests():
    b = rule_b_replay(build(REPO / "data")).set_index("transaction_id")
    assert b.loc[20, "prior_avg_vnd"] == 31_250                         # #16-#19, three of them card tests
    assert b.loc[20, "clean_prior_median_vnd"] == 85_000                # #16 only
    assert b.loc[20, "n_clean_prior"] == 1                              # too little history to lean on
    assert b.loc[20, "amount_vs_clean_prior_median"] == 56.5


def _three_clean_rows_then_new_device(data_with):
    """A customer with three clean rows of different sizes (100k, 200k, 900k): mean 400k,
    median 200k. Their fourth row, on a new device at a new vendor, is 1.2M."""
    rows = [f"{22 + i},Hoa,2020-09-0{1 + i} 10:00,{amt},Shop{i},10.7769,106.7009,118.69.35.9,AA:AA:AA:AA:AA:01"
            for i, amt in enumerate([100_000, 200_000, 900_000])]
    rows.append("25,Hoa,2020-09-05 10:00,1200000,Apple,10.7769,106.7009,118.69.35.9,AA:AA:AA:AA:AA:02")
    return data_with(rows, ["Hoa,Ho Chi Minh City,AA:AA:AA:AA:AA:01,synthetic test customer"])


def test_parts_1_and_2_report_the_same_clean_ratio(data_with):
    df = build(_three_clean_rows_then_new_device(data_with))
    part1 = df.set_index("transaction_id")
    part2 = rule_b_replay(df).set_index("transaction_id")
    assert part1.loc[25, "clean_prior_median_vnd"] == 200_000            # the median, not the 400k mean
    assert part1.loc[25, "n_clean_prior"] == 3
    pd.testing.assert_series_equal(part1["amount_vs_clean_prior_median"], part2["amount_vs_clean_prior_median"])
    assert part2.loc[25, "amount_vs_clean_prior_median"] == 6.0
    assert bool(part2.loc[25, "rule_b_clean"])                          # 6x the median > 3x (only 3x the mean)


def test_action_is_the_strongest_signal_and_tier_the_highest_priority():
    """#20: Rule B (tier 2, review) and the card-test cash-out (tier 3, block) both fire.
    It must be blocked, and stay at tier-2 priority in the queue."""
    r = route_alert(False, True, "cashout", True, True, 56.5)
    assert r.tier == 2 and r.action == "block and review (card-test cash-out)"
    assert r.signals == ("card-test cash-out", "Rule B") and r.others == ("Rule B",)
    # a hold beats a review; a lone signal keeps its own tier and action
    assert route_alert(False, True, "test_burst", True, True, 9.0).action == "manual review; hold further charges"
    assert route_alert(False, True, "", True, True, 9.0).action == "manual review"


def test_20_is_blocked_in_the_detection_report():
    from fraudcase.detection.report import detection_table, report
    from fraudcase.evidence.analysis import REPO, build
    df = build(REPO / "data")
    row = detection_table(df).set_index("transaction_id").loc[20]
    assert row["tier"] == 2 and row["tier_action"] == "block and review (card-test cash-out)"
    assert row["tier_signals"] == "card-test cash-out; Rule B"
    assert "#20  Lan   tier 2: block and review (card-test cash-out)  (also Rule B)" in report(df)
