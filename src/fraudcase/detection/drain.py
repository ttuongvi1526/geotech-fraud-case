"""New-device drain: spend on new devices over 7 days, against the customer's own history.

Rules A and B judge one transaction at a time, so a ring that drains an account in medium
charges, each at or below 3x a thin history, passes both (Thao: 28.2M in 3 weeks against a
1M history, every charge 2.0-3.0x her one clean purchase). This signal looks at the window.

For each row, over the customer's rows in (time - WINDOW, time], i.e. this row and earlier
ones only:
  new_device_spend   total amount on devices that are not the customer's usual device;
  new_device_count   distinct such devices.
A row on a non-usual device trips the signal when
  new_device_spend > SPEND_MULTIPLE x baseline   and   new_device_count >= MIN_NEW_DEVICES.

baseline is the clean baseline from Part 1 (evidence.analysis.add_amount_baseline: median of
earlier clean-profile rows). With fewer than MIN_HISTORY clean rows that median is too thin to
trust alone, so the larger of it and POPULATION_DEFAULT_VND is used.

Rows with an invalid key, time, amount or device id are skipped, never counted. It starts in
shadow mode: route_alert sends it to tier 3 (hold and review) only once drain_live is set.
"""
from __future__ import annotations

import pandas as pd

from fraudcase.evidence.data_quality import device_id_format

WINDOW = pd.Timedelta(days=7)
SPEND_MULTIPLE = 5.0
MIN_NEW_DEVICES = 3
MIN_HISTORY = 3
# Assumption: a typical online purchase. In production, the population median of clean amounts.
POPULATION_DEFAULT_VND = 1_000_000


def drain_baseline(clean_median, n_clean: int, min_history: int = MIN_HISTORY,
                   default: float = POPULATION_DEFAULT_VND) -> float:
    """Own clean median with enough history; otherwise the larger of it and the default."""
    own = float(clean_median) if pd.notna(clean_median) else float("nan")
    if n_clean >= min_history and own == own:
        return own
    return max(own, default) if own == own else float(default)


def _usable(df: pd.DataFrame) -> pd.Series:
    key_ok = df["key_valid"].astype(bool) if "key_valid" in df else pd.Series(True, index=df.index)
    dev_ok = df["device_id"].apply(lambda d: device_id_format(d) != "unknown")
    return key_ok & df["time"].notna() & pd.to_numeric(df["amount_vnd"], errors="coerce").gt(0) & dev_ok


def add_drain(tx: pd.DataFrame, window=WINDOW, spend_multiple=SPEND_MULTIPLE,
              min_new_devices=MIN_NEW_DEVICES) -> pd.DataFrame:
    """Copy of tx with new_device_spend_7d, new_device_count_7d, drain_baseline_vnd,
    drain_flag and drain_reason. Needs the evidence feature table columns."""
    out = tx.copy()
    spend, count, base, flag, reason = {}, {}, {}, {}, {}
    usable = _usable(out)
    new_dev = ~out["is_usual_device"].astype("boolean").fillna(False).astype(bool)
    for cust, g in out[usable].sort_values(["time", "transaction_id"]).groupby("customer", sort=False):
        for p, (i, t) in enumerate(zip(g.index, g["time"])):
            upto = g.iloc[: p + 1]                       # this row and earlier ones, never later
            win = upto[(upto["time"] > t - window) & new_dev[upto.index]]
            s, n = float(win["amount_vnd"].sum()), int(win["device_id"].nunique())
            b = drain_baseline(out.at[i, "clean_prior_median_vnd"], int(out.at[i, "n_clean_prior"]))
            hit = bool(new_dev[i]) and s > spend_multiple * b and n >= min_new_devices
            spend[i], count[i], base[i], flag[i] = s, n, b, hit
            reason[i] = (f"{s / 1e6:.1f}M on {n} new devices in 7 days > {spend_multiple:g}x baseline"
                         f" {b / 1e6:.1f}M" if hit else "")
    out["new_device_spend_7d"] = pd.Series(spend, dtype="float64")
    out["new_device_count_7d"] = pd.Series(count, dtype="Int64")
    out["drain_baseline_vnd"] = pd.Series(base, dtype="float64")
    out["drain_flag"] = pd.Series(flag, dtype="boolean").reindex(out.index).fillna(False).astype(bool)
    out["drain_reason"] = pd.Series(reason, dtype="object").reindex(out.index).fillna("")
    return out


def first_trips(tx: pd.DataFrame) -> pd.DataFrame:
    """One row per customer where the signal first trips, with what a hold from that point
    would have stopped: the customer's later charges (count and VND)."""
    d = add_drain(tx)
    rows = []
    for cust, g in d.sort_values(["time", "transaction_id"]).groupby("customer", sort=False):
        trips = g[g["drain_flag"]]
        if trips.empty:
            continue
        first = trips.iloc[0]
        later = g[(g["time"] > first["time"]) & _usable(g)]
        rows.append({"customer": cust, "transaction_id": first["transaction_id"], "time": first["time"],
                     "reason": first["drain_reason"], "later_ids": [int(x) for x in later["transaction_id"]],
                     "later_amounts": [float(x) for x in later["amount_vnd"]],
                     "later_vnd": float(later["amount_vnd"].sum())})
    return pd.DataFrame(rows, columns=["customer", "transaction_id", "time", "reason", "later_ids",
                                       "later_amounts", "later_vnd"])
