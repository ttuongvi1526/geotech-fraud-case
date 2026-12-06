import shutil
from datetime import date

import pandas as pd

from fraudcase.detection.rules import rule_a_replay
from fraudcase.evidence.analysis import REPO, build, report
from fraudcase.evidence.lookups import DEFAULT, load_lookups

BANGKOK_ROW = "22,Minh,2020-09-21 10:00,300000,Grab,13.7563,100.5018,1.46.10.20,3C:22:FB:10:4A:91"


def _append(path, line):
    with open(path, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def test_ip_intel_interface_returns_flags_source_and_date():
    info = DEFAULT.ip_intel("13.32.32.0", as_of="2020-09-06")
    assert (info.holder, info.kind, info.registry_country) == ("Amazon CloudFront", "datacenter / CDN", "US")
    assert info.is_hosting and not info.is_vpn
    assert info.as_of == date(2026, 12, 5) and info.source.startswith("RDAP")
    assert info.stale                                            # a 2026 holder for a 2020 transaction
    assert not DEFAULT.ip_intel("13.32.32.0", as_of="2026-06-01").stale
    assert DEFAULT.ip_intel("156.33.341.9") is None              # invalid IP
    assert DEFAULT.ip_intel("1.46.10.20") is None                # not covered: unknown, never a guess


def test_geo_country_interface():
    assert DEFAULT.geo_country(38.8973, -77.0375) == "US"
    assert DEFAULT.geo_country(-30.4185, -131.5700) is None      # open ocean (#6)
    assert DEFAULT.place(21.0285, 105.8542)[:2] == ("Hanoi, VN", "Asia/Ho_Chi_Minh")


def test_unknown_ip_and_place_never_fire_rule_a_and_say_why(data_with):
    df = build(data_with([BANGKOK_ROW]))
    a = rule_a_replay(df).set_index("transaction_id")
    assert pd.isna(a.loc[22, "rule_a"])
    assert a.loc[22, "rule_a_note"] == "IP not in snapshot; GPS no reference place within 100 km"


def test_a_new_ip_and_place_are_one_csv_line_each(data_with):
    """The README recipe: add the block and the place to data_new/lookups, then rerun."""
    d = data_with([BANGKOK_ROW])
    _append(d / "lookups" / "ip_registry.csv", "1.46.0.0/16,Test ISP,residential ISP,TH,false,false,test,2026-12-06")
    _append(d / "lookups" / "reference_places.csv", '"Bangkok, TH",13.7563,100.5018,Asia/Bangkok,TH')
    df = build(d).set_index("transaction_id")
    assert df.loc[22, ["ip_holder", "ip_registry_country", "gps_country"]].tolist() == ["Test ISP", "TH", "TH"]
    assert df.loc[22, "place_estimate"] == "Bangkok, TH" and "Asia/Bangkok" in df.loc[22, "local_time_basis"]
    a = rule_a_replay(df.reset_index()).set_index("transaction_id")
    assert a.loc[22, "rule_a"] == False                           # noqa: E712 (now judged: TH vs TH)
    assert "10 IP blocks, 9 places" in report(df.reset_index(), d / "x.csv")


def test_default_coordinate_from_csv_gives_a_warning(tmp_path):
    d = tmp_path / "data"
    shutil.copytree(REPO / "data", d)
    with open(d / "transactions.csv", "a", encoding="utf-8") as f:
        f.write("\n22,Lan,2020-09-21 10:00,300000,Grab,48.8584,2.2945,14.162.5.77,D8:BB:2C:71:0E:5A")
    _append(d / "lookups" / "default_coordinates.csv", '"the Eiffel Tower, Paris",48.8584,2.2945,150,test')
    w = build(d).set_index("transaction_id").loc[22, "dq_warnings"]
    assert "the Eiffel Tower, Paris" in w and w.startswith("WARNING location")


def test_data_folder_without_lookups_uses_the_repository_lookups(tmp_path):
    d = tmp_path / "data"
    shutil.copytree(REPO / "data", d, ignore=shutil.ignore_patterns("lookups"))
    assert load_lookups(d).source_dir == (REPO / "data" / "lookups").resolve()
    assert build(d)["ip_holder"].notna().sum() == 20


def test_case_data_unchanged_by_the_move():
    df = build(REPO / "data").set_index("transaction_id")
    assert df.loc[20, "ip_holder"] == "United States Senate"
    assert df.loc[[3, 5, 8, 17, 18, 19, 20], "dq_warning_fields"].str.contains("location").all()
    assert df.loc[13, "place_estimate"] == "Tokyo, JP"
