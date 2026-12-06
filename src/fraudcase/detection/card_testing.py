"""Card-testing signal: a burst of small charges on an unfamiliar device, then a cash-out.

Two stages, each with its own action:
  early warning - fires on the charge that completes a burst (the MIN_SMALL-th small
                  charge within BURST_WINDOW). Real-time action: hold or step-up any
                  further charge on the card. The burst's members get stage "test_burst".
  cash-out      - a large charge by the same customer after the early warning and within
                  CASHOUT_WINDOW of the burst's last test charge. Stage "cashout": block
                  and review.

A burst closes when the next small charge is more than BURST_WINDOW after the previous
member, so separate bursts get separate ids.

Two variants run in shadow next to the fast path (same function, other parameters):
  cross-account - by="device": small charges on one device count together across customers,
                  so a ring that splits its tests over several accounts still forms a burst.
                  The burst lists every customer it touched; a cash-out on any of them counts.
  slow          - SLOW_MIN_SMALL or more small charges on one device within SLOW_WINDOW, for
                  tests spread over hours. The 10-minute rule stays the fast path. Rows with a missing/invalid time, amount
or device id, or a duplicated transaction_id, are skipped, never counted. An unknown
device familiarity counts as unfamiliar.
"""
from __future__ import annotations

import pandas as pd

from fraudcase.evidence.data_quality import device_id_format, duplicate_id_mask

SMALL_MAX_VND = 50_000
MIN_SMALL = 3
BURST_WINDOW = pd.Timedelta(minutes=10)
CASHOUT_MIN_VND = 1_000_000
CASHOUT_WINDOW = pd.Timedelta(minutes=30)

SLOW_MIN_SMALL = 5
SLOW_WINDOW = pd.Timedelta(hours=24)

BY_CUSTOMER, BY_DEVICE = "customer", "device"

STAGE_TEST = "test_burst"
STAGE_CASHOUT = "cashout"


def _clean(tx: pd.DataFrame) -> pd.DataFrame:
    """Keep only rows usable as evidence: valid time, positive amount, a device id that is a
    MAC or UUID (an ERROR device id is not evidence), a transaction_id that is present and
    unique, and a valid row key (key_valid, when the data-quality columns are present)."""
    df = tx.assign(
        time=pd.to_datetime(tx["time"], errors="coerce"),
        amount_vnd=pd.to_numeric(tx["amount_vnd"], errors="coerce"),
        device_id=tx["device_id"].astype("string").str.strip(),
        unfamiliar=~tx["is_usual_device"].astype("boolean").fillna(False),
    )
    device_ok = df["device_id"].apply(lambda d: device_id_format(d if isinstance(d, str) else None) != "unknown")
    key_ok = df["key_valid"].astype(bool) if "key_valid" in df else pd.Series(True, index=df.index)
    ok = (df["time"].notna() & df["amount_vnd"].gt(0) & device_ok & df["transaction_id"].notna()
          & ~duplicate_id_mask(df) & key_ok)
    return df[ok].sort_values(["customer", "time", "transaction_id"])


def find_bursts(tx: pd.DataFrame, small_max_vnd=SMALL_MAX_VND, min_small=MIN_SMALL,
                burst_window=BURST_WINDOW, by: str = BY_CUSTOMER, id_prefix: str = "CT") -> list[dict]:
    """Return one dict per burst: id, customer, customers, device, members, alert_txn,
    alert_time, first, last.

    by="customer" (the fast path) groups small charges by customer and device; by="device"
    groups by device only, across accounts. "Unfamiliar" is always judged against the
    customer of each charge."""
    if by not in (BY_CUSTOMER, BY_DEVICE):
        raise ValueError(f"by must be {BY_CUSTOMER!r} or {BY_DEVICE!r}")
    df = _clean(tx)
    small = df[(df["amount_vnd"] <= small_max_vnd) & df["unfamiliar"]].sort_values(["time", "transaction_id"])
    keys = ["customer", "device_id"] if by == BY_CUSTOMER else ["device_id"]
    bursts = []
    for _, g in small.groupby(keys, sort=False):
        dev = g["device_id"].iloc[0]
        cust_of = dict(zip(g["transaction_id"], g["customer"]))
        rows = list(zip(g["transaction_id"], g["time"]))
        current = None
        for i, (tid, t) in enumerate(rows):
            if current and t - current["last"] > burst_window:
                bursts.append(current)
                current = None
            if current:
                current["members"].append(tid)
                current["last"] = t
                continue
            window = [(j_tid, j_t) for j_tid, j_t in rows[: i + 1] if t - j_t <= burst_window]
            if len(window) >= min_small:
                current = {"device": dev, "members": [w[0] for w in window],
                           "alert_txn": tid, "alert_time": t, "first": window[0][1], "last": t}
        if current:
            bursts.append(current)
        for b in bursts:
            if "customers" not in b:
                b["customers"] = sorted({cust_of[m] for m in b["members"]})
                b["customer"] = ",".join(b["customers"])
    for n, b in enumerate(sorted(bursts, key=lambda b: b["alert_time"]), start=1):
        b["id"] = f"{id_prefix}{n}"
    return sorted(bursts, key=lambda b: b["alert_time"])


def find_cross_account_bursts(tx: pd.DataFrame) -> list[dict]:
    """Shadow variant: the fast rule, grouped by device across accounts."""
    return find_bursts(tx, by=BY_DEVICE, id_prefix="XA")


def find_slow_bursts(tx: pd.DataFrame) -> list[dict]:
    """Shadow variant: SLOW_MIN_SMALL small charges on one device within SLOW_WINDOW."""
    return find_bursts(tx, min_small=SLOW_MIN_SMALL, burst_window=SLOW_WINDOW, by=BY_DEVICE, id_prefix="SL")


def card_testing_alerts(tx: pd.DataFrame, small_max_vnd=SMALL_MAX_VND, min_small=MIN_SMALL,
                        burst_window=BURST_WINDOW, cashout_min_vnd=CASHOUT_MIN_VND,
                        cashout_window=CASHOUT_WINDOW, by: str = BY_CUSTOMER) -> pd.DataFrame:
    """Copy of `tx` with card_test_stage, card_test_alert, card_test_burst and card_test_reason.

    Needs: transaction_id, customer, time, amount_vnd, device_id, is_usual_device.
    """
    out = tx.copy()
    out["card_test_stage"] = ""
    out["card_test_alert"] = False
    out["card_test_burst"] = ""
    out["card_test_reason"] = ""
    if out.empty:
        return out

    df = _clean(tx)
    idx = out.set_index("transaction_id").index
    prefix = "CT" if by == BY_CUSTOMER else "XA"
    for b in find_bursts(tx, small_max_vnd, min_small, burst_window, by=by, id_prefix=prefix):
        span = (b["last"] - b["first"]).total_seconds() / 60
        members = idx.isin(b["members"])
        out.loc[members, "card_test_stage"] = STAGE_TEST
        out.loc[members, "card_test_burst"] = b["id"]
        out.loc[members, "card_test_reason"] = (
            f"{len(b['members'])} charges <= {small_max_vnd:,.0f} VND in {span:.0f} min on {b['device']}"
        )
        alert = idx == b["alert_txn"]
        out.loc[alert, "card_test_alert"] = True
        out.loc[alert, "card_test_reason"] += " | EARLY WARNING: hold further charges"

        cashouts = df[df["customer"].isin(b["customers"]) & (df["amount_vnd"] >= cashout_min_vnd)
                      & (df["time"] > b["alert_time"]) & (df["time"] <= b["last"] + cashout_window)]
        for _, r in cashouts.iterrows():
            gap = (r["time"] - b["alert_time"]).total_seconds() / 60
            row = idx == r["transaction_id"]
            out.loc[row, "card_test_stage"] = STAGE_CASHOUT
            out.loc[row, "card_test_burst"] = b["id"]
            out.loc[row, "card_test_reason"] = (
                f"{r['amount_vnd']:,.0f} VND {gap:.0f} min after early warning at #{b['alert_txn']}"
            )
    return out
