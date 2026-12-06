from datetime import date

import pandas as pd
import pytest

from fraudcase.detection.known_bad import (CONFIRMED, DEVICE, IP_RANGE, PENDING, add_known_bad, device_entry,
                                           effectiveness, load_known_bad, match, range_entry, range_is_noise,
                                           read_entries)
from fraudcase.detection.report import detection_table, report
from fraudcase.detection.rules import route_alert
from fraudcase.evidence.analysis import REPO, build

# The ring returns two days after the confirmed fraud: same device, Senate IP, Apple again.
REPEAT_ROW = "22,Lan,2020-09-21 08:20,4800000,Apple,38.8973,-77.0375,156.33.242.13,A8:20:66:58:8D:41"
RANGE_ONLY_ROW = "23,Lan,2020-09-21 09:00,300000,Grab,21.0285,105.8542,156.33.242.40,00:11:22:33:44:55"


def test_repeat_charge_from_the_ring_device_routes_to_tier_1(data_with):
    t = detection_table(build(data_with([REPEAT_ROW]))).set_index("transaction_id")
    row = t.loc[22]
    # The three per-transaction signals all stay silent on this row ...
    assert not bool(row["rule_a"]) and not row["rule_b"] and row["card_test_stage"] == ""
    # ... so only the known-bad list routes it.
    assert row["known_bad"] == DEVICE
    assert row["tier"] == 1 and row["tier_action"] == "block and review (known-bad device)"


def test_range_alone_routes_to_tier_2(data_with):
    t = detection_table(build(data_with([RANGE_ONLY_ROW]))).set_index("transaction_id")
    assert t.loc[23, "known_bad"] == IP_RANGE
    assert t.loc[23, "tier"] == 2 and "known-bad IP range" in t.loc[23, "tier_action"]


def test_report_shows_the_match(data_with):
    text = report(build(data_with([REPEAT_ROW])))
    assert "[6] Known-bad list" in text
    assert "match #22  Lan" in text and "known-bad device A8:20:66:58:8D:41" in text
    assert "#22  Lan   tier 1: block and review (known-bad device)" in text


def test_replay_on_case_data_uses_no_hindsight():
    """Entries are added on Sep 20: rows before that never match. The confirmed entries catch
    nothing on the case data; #10 (Sep 25, 156.33.241.10) matches only the pending range, so it
    goes to review and is not counted as a known-bad hit."""
    t = detection_table(build(REPO / "data")).set_index("transaction_id")
    assert t.index[t["known_bad"] != ""].tolist() == [10]
    assert t.loc[10, "known_bad_status"] == PENDING
    assert t.loc[10, "tier"] == 3 and t.loc[10, "tier_action"] == "manual review (pending known-bad IP range)"
    assert t.loc[[2, 8, 17, 18, 19, 20], "known_bad"].eq("").all()


def test_seed_comes_from_the_csv_and_only_confirmed_cases_are_confirmed():
    kb = load_known_bad(build(REPO / "data"))
    assert kb.source.endswith("known_bad.csv") and not kb.refused
    assert {(e.kind, e.value) for e in kb.confirmed} == {(DEVICE, "A8:20:66:58:8D:41"), (IP_RANGE, "156.33.242.0/24")}
    pending = [e for e in kb.entries if e.pending]
    assert [(e.value, e.case_customers) for e in pending] == [("156.33.241.0/24", frozenset({"Thao"}))]


def test_noisy_range_is_refused_at_load(data_with):
    rows = [f"{30 + i},C{i},2020-09-21 10:00,100000,Grab,21.0285,105.8542,156.33.242.{50 + i},00:11:22:33:44:{50 + i}"
            for i in range(5)]
    custs = [f"C{i},Hanoi,00:11:22:33:44:{50 + i},synthetic" for i in range(5)]
    kb = load_known_bad(build(data_with(rows, custs)))
    assert [e.value for e, _ in kb.refused] == ["156.33.242.0/24"]
    assert "noise" in kb.refused[0][1]
    assert "156.33.242.0/24" not in {e.value for e in kb.entries}


def test_pending_match_never_outranks_a_confirmed_one(tmp_path):
    csv = tmp_path / "known_bad.csv"
    csv.write_text("kind,value,status,source_case,case_customers,added,review_by\n"
                   "ip_range,10.0.0.0/24,pending,x,X,2020-09-20,\n"
                   "device,00:11:22:33:44:55,confirmed,y,Y,2020-09-20,\n", encoding="utf-8")
    entries = read_entries(csv)
    assert entries[0].review_by == date(2020, 10, 20)               # 30-day default for ranges
    m = match("00:11:22:33:44:55", "10.0.0.7", pd.Timestamp("2020-09-21"), entries)
    assert m.kind == DEVICE and m.status == CONFIRMED
    m = match("AA:BB:CC:DD:EE:FF", "10.0.0.7", pd.Timestamp("2020-09-21"), entries)
    assert m.status == PENDING and m.describe().startswith("pending known-bad IP range")


def test_bad_rows_in_the_csv_are_rejected(tmp_path):
    csv = tmp_path / "known_bad.csv"
    for row in ["ip_range,10.0.0.0/16,confirmed,x,X,2020-09-20,", "device,junk,confirmed,x,X,2020-09-20,",
                "ip_range,10.0.0.0/24,maybe,x,X,2020-09-20,", "asn,1234,confirmed,x,X,2020-09-20,"]:
        csv.write_text("kind,value,status,source_case,case_customers,added,review_by\n" + row, encoding="utf-8")
        with pytest.raises(ValueError):
            read_entries(csv)


def test_known_bad_is_routed_with_every_other_signal():
    r = route_alert(True, True, "cashout", True, True, 9.0, known_bad="device")
    assert r.tier == 1 and r.action == "block and review (known-bad device)"
    # A and B keep tier-1 priority; the range adds its signal but cannot lower the priority
    r = route_alert(True, True, "", True, True, 9.0, known_bad="ip_range")
    assert r.tier == 1 and "known-bad IP range" in r.signals
    assert route_alert(False, False, "", False, False, 1.0, known_bad="ip_range").tier == 2
    assert route_alert(False, False, "", False, False, 1.0).tier is None
    pending = route_alert(False, False, "", False, False, 1.0, known_bad="ip_range", known_bad_status="pending")
    assert pending.tier == 3 and pending.action == "manual review (pending known-bad IP range)"


SEED = load_known_bad(build(REPO / "data")).entries


def test_device_beats_range_and_entries_expire():
    at = pd.Timestamp("2020-09-21 08:20")
    assert match("a8:20:66:58:8d:41", "156.33.242.13", at, SEED).kind == DEVICE      # case-insensitive device
    assert match("00:11:22:33:44:55", "156.33.242.13", at, SEED).kind == IP_RANGE
    assert match("00:11:22:33:44:55", "156.33.242.13", pd.Timestamp("2020-10-21"), SEED) is None   # range expired
    assert match("A8:20:66:58:8D:41", "1.2.3.4", pd.Timestamp("2021-06-01"), SEED).kind == DEVICE  # device stays
    assert match("A8:20:66:58:8D:41", "156.33.242.13", pd.Timestamp("2020-09-19 20:50"), SEED) is None  # not yet added


@pytest.mark.parametrize("device,ip,t", [
    ("junk", "156.33.341.9", "2020-09-21"),               # ERROR device and ERROR IP never match
    ("A8:20:66:58:8D:41", "1.2.3.4", None),                # no time, no match
])
def test_invalid_values_never_match(device, ip, t):
    assert match(device, ip, pd.Timestamp(t) if t else pd.NaT, SEED) is None


def test_invalid_row_key_never_matches(data_with):
    dup = REPEAT_ROW.replace("22,Lan", "20,Lan")         # duplicated transaction_id
    t = add_known_bad(build(data_with([dup])))
    assert (~t["key_valid"]).sum() == 2                                 # both copies of #20
    assert t.loc[~t["key_valid"], "known_bad"].eq("").all()


def test_only_ipv4_24_ranges_are_stored():
    with pytest.raises(ValueError):
        range_entry("156.33.0.0/16", "x", date(2020, 9, 20))
    assert range_entry("156.33.242.77/24", "x", date(2020, 9, 20)).value == "156.33.242.0/24"
    assert device_entry(" a8:20:66:58:8d:41 ", "x", date(2020, 9, 20)).value == "A8:20:66:58:8D:41"


def test_range_seen_on_many_unrelated_customers_is_noise(data_with):
    df = build(REPO / "data")
    assert not range_is_noise(df, "156.33.242.0/24", {"Thao", "Lan"})
    rows = [f"{30 + i},C{i},2020-09-21 10:00,100000,Grab,21.0285,105.8542,156.33.242.{50 + i},00:11:22:33:44:{50 + i}"
            for i in range(5)]
    custs = [f"C{i},Hanoi,00:11:22:33:44:{50 + i},synthetic" for i in range(5)]
    assert range_is_noise(build(data_with(rows, custs)), "156.33.242.0/24", {"Thao", "Lan"})


def test_weekly_effectiveness_counts_matches_against_verdicts(data_with):
    eff = effectiveness(build(data_with([REPEAT_ROW]))).set_index("value")
    assert eff.loc["156.33.241.0/24", ["status", "matches", "fraud"]].tolist() == [PENDING, 1, 1]   # #10
    assert eff.loc["A8:20:66:58:8D:41", ["matches", "unlabelled"]].tolist() == [1, 1]   # the new row
    assert len(eff) == len(SEED)
