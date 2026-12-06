"""Detection report (case Part 2): rule metrics, Rule A and B replay, card testing, routing.

    python -m fraudcase.detection [--data DIR]
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from fraudcase.detection.card_testing import STAGE_CASHOUT, card_testing_alerts, find_bursts
from fraudcase.detection.known_bad import SEED, add_known_bad, effectiveness
from fraudcase.evidence.analysis import REPO, build, coverage_lines, tid
from fraudcase.detection.rule_metrics import summary_lines
from fraudcase.detection.rules import route_alert, rule_a_replay, rule_b_replay


def detection_table(df: pd.DataFrame) -> pd.DataFrame:
    """Evidence features + Rule A and B replay + card-testing columns + tier.

    Joined on the row index, not on transaction_id, so a duplicated or missing id cannot
    multiply or drop rows. Routing uses only the past (median of earlier transactions)."""
    b = rule_b_replay(df)[["prior_avg_vnd", "first_at_vendor", "amount_vs_prior_avg",
                           "prior_median_vnd", "amount_vs_prior_median", "rule_b",
                           "rule_b_clean"]]
    a = rule_a_replay(df)[["rule_a", "rule_a_note"]]
    kb = add_known_bad(df)[["known_bad", "known_bad_reason"]]
    out = card_testing_alerts(df).join(b).join(a).join(kb)
    routes = [
        route_alert(None if pd.isna(r.rule_a) else bool(r.rule_a), r.rule_b, r.card_test_stage,
                    not r.is_usual_device, r.first_at_vendor, r.amount_vs_prior_median,
                    known_bad=r.known_bad)
        for r in out.itertuples()
    ]
    out["tier"] = pd.array([x.tier for x in routes], dtype="Int64")
    out["tier_action"] = [x.action for x in routes]
    return out.sort_values("transaction_id").reset_index(drop=True)


def report(df: pd.DataFrame) -> str:
    t = detection_table(df)
    lines = ["GeoTech detection report", "", "[1] Rule A vs Rule B (daily figures from the brief)"]
    lines += ["  " + line if line else "" for line in summary_lines()]

    lines += ["", "[2] Rule A replayed on the case data (IP registry country vs GPS country; coarse proxy)"]
    for r in t.itertuples():
        ip = r.ip_registry_country if isinstance(r.ip_registry_country, str) else "?"
        gps = r.gps_country if isinstance(r.gps_country, str) else "?"
        verdict = f"n/a ({r.rule_a_note})" if pd.isna(r.rule_a) else ("FIRES" if r.rule_a else "-")
        holder = r.ip_holder if isinstance(r.ip_holder, str) else "-"
        lines.append(f"  #{tid(r.transaction_id):<3} {r.customer:<5} IP {ip:<2} ({holder:<27}) GPS {gps:<2} -> {verdict}")

    lines += ["", "[3] Rule B replayed on the case data (non-usual devices). Right: the same rule against the",
              "    clean baseline, the median of earlier clean rows (usual device, home city, no data issue;",
              "    the same column Part 1 screens on); a check, not routed"]
    for r in t[~t["is_usual_device"]].itertuples():
        ratio = "-" if pd.isna(r.amount_vs_prior_avg) else f"{r.amount_vs_prior_avg:.1f}x"
        clean = "-" if pd.isna(r.amount_vs_clean_prior_median) else f"{r.amount_vs_clean_prior_median:.1f}x"
        lines.append(f"  #{tid(r.transaction_id):<3} {r.customer:<5} {r.amount_vnd:>10,.0f}  vs prior avg {ratio:>7}"
                     f"  first@vendor={'Y' if r.first_at_vendor else 'N'}  -> {'FLAG' if r.rule_b else '-':<4}"
                     f" | vs clean median {clean:>6} (n={r.n_clean_prior}) -> {'FLAG' if r.rule_b_clean else '-'}")

    lines += ["", "[4] Card testing"]
    bursts = find_bursts(df)
    if not bursts:
        lines.append("  no bursts")
    for b in bursts:
        lines.append(f"  {b['id']} {b['customer']} on {b['device']}: {len(b['members'])} test charges "
                     f"{b['first']:%H:%M}-{b['last']:%H:%M} (" + ", ".join(f"#{m}" for m in b["members"]) + ")")
        lines.append(f"     early warning at #{b['alert_txn']} {b['alert_time']:%m-%d %H:%M} -> hold further charges")
        for r in t[(t["card_test_burst"] == b["id"]) & (t["card_test_stage"] == STAGE_CASHOUT)].itertuples():
            gap = (r.time - b["alert_time"]).total_seconds() / 60
            lines.append(f"     cash-out      #{tid(r.transaction_id)} {r.time:%m-%d %H:%M} {r.amount_vnd:,.0f} VND"
                         f" ({gap:.0f} min after warning) -> block and review")

    lines += ["", "[5] Known-bad list (devices and IP /24 ranges from confirmed fraud; checked before every tier)"]
    for e in SEED:
        until = "until removed" if e.review_by is None else f"review by {e.review_by}"
        lines.append(f"  {e.kind:<8} {e.value:<18} from {e.source_case}; added {e.added}, {until}")
    for r in t[t["known_bad"] != ""].itertuples():
        lines.append(f"  match #{tid(r.transaction_id):<3} {r.customer:<5} {r.time:%m-%d %H:%M} -> {r.known_bad_reason}")
    lines.append("  weekly check, matches per entry against the Part 1 verdicts:")
    for x in effectiveness(df).itertuples():
        lines.append(f"    {x.value:<18} {x.matches} match(es): {x.fraud} fraud, {x.cant_tell} can't tell,"
                     f" {x.legit} legit, {x.unlabelled} not judged")

    lines += ["", "[6] Routing on the case data (Rule A from the replay above; tier 4 stays in shadow)"]
    for r in t[t["tier"].notna()].itertuples():
        also = f"  (also card-test {r.card_test_stage})" if r.card_test_stage and r.tier != 3 else ""
        lines.append(f"  #{tid(r.transaction_id):<3} {r.customer:<5} tier {r.tier}: {r.tier_action}{also}")

    lines += ["", "[7] Lookup coverage (Rule A needs both an IP country and a GPS country)"]
    lines += ["  " + x for x in coverage_lines(df)]
    return "\n".join(lines)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m fraudcase.detection", description="Detection report: rules, card testing, routing")
    ap.add_argument("--data", type=Path, default=REPO / "data")
    args = ap.parse_args(argv)
    try:
        df = build(args.data)
    except ValueError as e:
        ap.error(str(e))
    print(report(df))


if __name__ == "__main__":
    main()
