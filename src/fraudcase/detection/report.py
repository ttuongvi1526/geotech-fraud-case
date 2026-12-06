"""Detection report (case Part 2): rule metrics, Rule A and B replay, card testing, routing.

    python -m fraudcase.detection [--data DIR]
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from fraudcase.detection.card_testing import (STAGE_CASHOUT, card_testing_alerts, find_bursts,
                                              find_cross_account_bursts, find_slow_bursts)
from fraudcase.detection.drain import MIN_NEW_DEVICES, SPEND_MULTIPLE, add_drain, first_trips
from fraudcase.detection.known_bad import add_known_bad, effectiveness, load_known_bad
from fraudcase.evidence.analysis import REPO, build, coverage_lines, tid
from fraudcase.evidence.verdicts import CANT_TELL, FRAUD, LEGIT, verdict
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
    kb = add_known_bad(df)[["known_bad", "known_bad_status", "known_bad_reason"]]
    dr = add_drain(df)[["new_device_spend_7d", "new_device_count_7d", "drain_baseline_vnd", "drain_flag", "drain_reason"]]
    out = card_testing_alerts(df).join(b).join(a).join(kb).join(dr)
    routes = [
        route_alert(None if pd.isna(r.rule_a) else bool(r.rule_a), r.rule_b, r.card_test_stage,
                    not r.is_usual_device, r.first_at_vendor, r.amount_vs_prior_median,
                    known_bad=r.known_bad, drain=r.drain_flag, known_bad_status=r.known_bad_status)
        for r in out.itertuples()
    ]
    out["tier"] = pd.array([x.tier for x in routes], dtype="Int64")
    out["tier_action"] = [x.action for x in routes]
    out["tier_signals"] = ["; ".join(x.signals) for x in routes]
    return out.sort_values("transaction_id").reset_index(drop=True)


def _rel(path: str) -> str:
    p = Path(path)
    try:
        return p.resolve().relative_to(REPO).as_posix()
    except ValueError:
        return p.as_posix()


def report(df: pd.DataFrame) -> str:
    t = detection_table(df)
    lines = ["GeoTech detection report", "", "[1] Rule A vs Rule B (daily figures from the brief)"]
    lines += ["  " + line if line else "" for line in summary_lines()]

    lines += ["", "[2] Rule A replayed on the case data (IP registry country vs GPS country; coarse proxy)"]
    for r in t.itertuples():
        ip = r.ip_registry_country if isinstance(r.ip_registry_country, str) else "?"
        gps = r.gps_country if isinstance(r.gps_country, str) else "?"
        outcome = f"n/a ({r.rule_a_note})" if pd.isna(r.rule_a) else ("FIRES" if r.rule_a else "-")
        holder = r.ip_holder if isinstance(r.ip_holder, str) else "-"
        lines.append(f"  #{tid(r.transaction_id):<3} {r.customer:<5} IP {ip:<2} ({holder:<27}) GPS {gps:<2} -> {outcome}")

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

    fast = {tuple(b["members"]) for b in bursts}
    for label, found in [("cross-account (one device, any account; shadow)", find_cross_account_bursts(df)),
                         ("slow (>= 5 small charges on one device in 24 h; shadow)", find_slow_bursts(df))]:
        extra = [b for b in found if tuple(b["members"]) not in fast]
        same = len(found) - len(extra)
        lines.append(f"  {label}: {len(found)} burst(s)" + (f", {same} same as above" if same else ""))
        for b in extra:
            lines.append(f"     {b['id']} on {b['device']} across {', '.join(b['customers'])}: "
                         + ", ".join(f"#{m}" for m in b["members"]) + f"; warning at #{b['alert_txn']}")

    lines += ["", f"[5] New-device drain (shadow): 7-day spend on new devices > {SPEND_MULTIPLE:g}x the clean baseline"
                  f" and >= {MIN_NEW_DEVICES} new devices"]
    trips = first_trips(df)
    if trips.empty:
        lines.append("  no customer trips it")
    for x in trips.itertuples():
        held = ", ".join(f"#{i}" for i in x.later_ids) or "none"
        lines.append(f"  {x.customer}: first trips at #{tid(x.transaction_id)} {x.time:%m-%d %H:%M} ({x.reason})")
        v = [verdict(i) for i in x.later_ids]
        fraud_vnd = sum(a for i, a in zip(x.later_ids, x.later_amounts) if verdict(i) == FRAUD)
        lines.append(f"     a hold from there stops {x.later_vnd:,.0f} VND of later charges ({held}):"
                     f" {v.count(FRAUD)} fraud ({fraud_vnd:,.0f} VND), {v.count(CANT_TELL)} can't tell,"
                     f" {v.count(LEGIT)} legit")
    also = t[t["drain_flag"]]
    if len(also):
        lines.append("  rows that trip it: " + ", ".join(f"#{tid(i)}" for i in also["transaction_id"]))

    kb = load_known_bad(df)
    lines += ["", "[6] Known-bad list (devices and IP /24 ranges from confirmed fraud; pending entries from cases",
              f"    not confirmed yet go to review only). Source: {_rel(kb.source)}"]
    for e in kb.entries:
        until = "until removed" if e.review_by is None else f"review by {e.review_by}"
        lines.append(f"  {e.status:<9} {e.kind:<8} {e.value:<18} from {e.source_case}; added {e.added}, {until}")
    for e, why in kb.refused:
        lines.append(f"  REFUSED   {e.kind:<8} {e.value:<18} {why}")
    for r in t[t["known_bad"] != ""].itertuples():
        lines.append(f"  match #{tid(r.transaction_id):<3} {r.customer:<5} {r.time:%m-%d %H:%M} -> {r.known_bad_reason}")
    lines.append("  weekly check, matches per entry against the Part 1 verdicts:")
    for x in effectiveness(df).itertuples():
        lines.append(f"    {x.value:<18} ({x.status}) {x.matches} match(es): {x.fraud} fraud, {x.cant_tell} can't tell,"
                     f" {x.legit} legit, {x.unlabelled} not judged")

    lines += ["", "[7] Routing on the case data (Rule A from the replay above; tiers 4 and the drain stay in shadow).",
              "    Tier = queue priority (highest among the signals); action = the strongest among them"]
    for r in t[t["tier"].notna() | t["drain_flag"]].itertuples():
        others = r.tier_signals.split("; ")[1:] if r.tier_signals else []
        also = f"  (also {', '.join(others)})" if others else ""
        also += "  (drain shadow: would hold)" if r.drain_flag else ""
        tier = f"tier {r.tier}: {r.tier_action}" if pd.notna(r.tier) else "no tier"
        lines.append(f"  #{tid(r.transaction_id):<3} {r.customer:<5} {tier}{also}")

    lines += ["", "[8] What each signal catches on the case data, by count and by money (Part 1 verdicts)"]
    lines += ["  " + x for x in signal_value_lines(t)]

    lines += ["", "[9] Lookup coverage (Rule A needs both an IP country and a GPS country)"]
    lines += ["  " + x for x in coverage_lines(df)]
    return "\n".join(lines)


def signal_masks(t: pd.DataFrame) -> dict[str, pd.Series]:
    """Which rows each signal flags, on the detection table."""
    review = t["tier"].isin([1, 2, 3]) if "tier" in t else pd.Series(False, index=t.index)
    return {
        "Rule A": t["rule_a"].fillna(False).astype(bool),
        "Rule B": t["rule_b"].astype(bool),
        "Card testing": t["card_test_stage"].ne(""),
        "Drain (shadow)": t["drain_flag"].astype(bool),
        "Known-bad list (confirmed)": t["known_bad"].ne("") & t["known_bad_status"].eq("confirmed"),
        "Known-bad list (pending)": t["known_bad"].ne("") & t["known_bad_status"].eq("pending"),
        "Review queue (tiers 1-3)": review,
    }


def signal_value(t: pd.DataFrame) -> pd.DataFrame:
    """Per signal: rows flagged, fraud / can't tell / legit among them, fraud VND caught and
    fraud VND per flagged row (one flag = one review slot)."""
    v = t["transaction_id"].map(verdict)
    rows = []
    for name, m in signal_masks(t).items():
        fraud_vnd = float(t.loc[m & v.eq(FRAUD), "amount_vnd"].sum())
        n = int(m.sum())
        rows.append({"signal": name, "flags": n, "fraud": int((m & v.eq(FRAUD)).sum()),
                     "cant_tell": int((m & v.eq(CANT_TELL)).sum()), "legit": int((m & v.eq(LEGIT)).sum()),
                     "fraud_vnd": fraud_vnd, "fraud_vnd_per_flag": fraud_vnd / n if n else 0.0})
    return pd.DataFrame(rows)


def signal_value_lines(t: pd.DataFrame) -> list[str]:
    total = float(t.loc[t["transaction_id"].map(verdict).eq(FRAUD), "amount_vnd"].sum())
    lines = [f"{'signal':<27} {'flags':>5} {'fraud':>5} {'cant':>5} {'legit':>5} {'fraud VND':>12}"
             f" {'share':>6} {'VND/flag':>11}"]
    for x in signal_value(t).itertuples():
        share = x.fraud_vnd / total if total else 0
        lines.append(f"{x.signal:<27} {x.flags:>5} {x.fraud:>5} {x.cant_tell:>5} {x.legit:>5} {x.fraud_vnd:>12,.0f}"
                     f" {share:>6.0%} {x.fraud_vnd_per_flag:>11,.0f}")
    lines += [f"Fraud verdicts total {total:,.0f} VND. 'cant' = can't tell. A flag is one review slot, so",
              "VND/flag compares signals by money per review as well as by count. Real-time holds also prevent",
              "later charges: see the early warning in [4] and the hold in [5]."]
    return lines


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
