"""Detection report (case Part 2): rule metrics, Rule B replay, card testing, routing.

    python -m fraudcase.detection [--data DIR]
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from fraudcase.detection.card_testing import STAGE_CASHOUT, card_testing_alerts, find_bursts
from fraudcase.evidence.analysis import REPO, build, tid
from fraudcase.detection.rule_metrics import summary_lines
from fraudcase.detection.rules import route_alert, rule_b_replay


def detection_table(df: pd.DataFrame) -> pd.DataFrame:
    """Evidence features + Rule B replay + card-testing columns + tier (Rule A unknown).

    Joined on the row index, not on transaction_id, so a duplicated or missing id cannot
    multiply or drop rows. Routing uses only the past (median of earlier transactions)."""
    b = rule_b_replay(df)[["prior_avg_vnd", "first_at_vendor", "amount_vs_prior_avg",
                           "prior_median_vnd", "amount_vs_prior_median", "rule_b"]]
    out = card_testing_alerts(df).join(b)
    routes = [
        route_alert(None, r.rule_b, r.card_test_stage, not r.is_usual_device, r.first_at_vendor,
                    r.amount_vs_prior_median)
        for r in out.itertuples()
    ]
    out["tier"] = pd.array([x.tier for x in routes], dtype="Int64")
    out["tier_action"] = [x.action for x in routes]
    return out.sort_values("transaction_id").reset_index(drop=True)


def report(df: pd.DataFrame) -> str:
    t = detection_table(df)
    lines = ["GeoTech detection report", "", "[1] Rule A vs Rule B (daily figures from the brief)"]
    lines += ["  " + line if line else "" for line in summary_lines()]

    lines += ["", "[2] Rule B replayed on the case data (non-usual devices; Rule A needs IP country)"]
    for r in t[~t["is_usual_device"]].itertuples():
        ratio = "-" if pd.isna(r.amount_vs_prior_avg) else f"{r.amount_vs_prior_avg:.1f}x"
        lines.append(f"  #{tid(r.transaction_id):<3} {r.customer:<5} {r.amount_vnd:>10,.0f}  vs prior avg {ratio:>7}"
                     f"  first@vendor={'Y' if r.first_at_vendor else 'N'}  -> {'FLAG' if r.rule_b else '-'}")

    lines += ["", "[3] Card testing"]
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

    lines += ["", "[4] Routing on the case data (Rule A unknown, so tiers 1/4/5 cannot fire here)"]
    for r in t[t["tier"].notna()].itertuples():
        also = f"  (also card-test {r.card_test_stage})" if r.card_test_stage and r.tier != 3 else ""
        lines.append(f"  #{tid(r.transaction_id):<3} {r.customer:<5} tier {r.tier}: {r.tier_action}{also}")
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
