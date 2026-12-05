"""Evidence report (case Part 1): feature table and screening summary.

    python -m fraudcase.evidence [--data DIR] [--out FILE]

Writes the full feature table to output/evidence_features.csv and prints a short
summary of what needs investigation and why.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from fraudcase.evidence.data_quality import add_quality_flags
from fraudcase.evidence.geo import (
    add_travel_features,
    estimate_country,
    estimate_local_time,
    estimate_place,
    haversine_km,
)
from fraudcase.evidence.ip_registry import SNAPSHOT_DATE, lookup

REPO = Path(__file__).resolve().parents[3]

# City-centre coordinates and radius used to decide "in home city" (assumption).
HOME_COORDS = {"Ho Chi Minh City": (10.7769, 106.7009), "Hanoi": (21.0285, 105.8542)}
HOME_RADIUS_KM = 50
AMOUNT_RATIO_FLAG = 3.0  # amount >= 3x the customer's median is flagged

BASELINE = "baseline_candidate"
INVESTIGATE = "needs_investigation"


def load(data_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    tx = pd.read_csv(data_dir / "transactions.csv",
                     dtype={"ip_address": str, "device_id": str, "amount_vnd": str, "transaction_id": str})
    customers = pd.read_csv(data_dir / "customers.csv")
    # Ids as nullable integers: a blank or non-integer id becomes <NA> and is flagged by data_quality.
    ids = pd.to_numeric(tx["transaction_id"], errors="coerce")
    tx["transaction_id"] = ids.where(ids.notna() & (ids % 1 == 0)).astype("Int64")
    # Amounts as written in the brief ("4,800,000") are accepted: drop thousands separators.
    tx["amount_vnd"] = tx["amount_vnd"].str.replace(r"[,\s_]", "", regex=True)
    tx["device_id"] = tx["device_id"].str.strip().str.upper()
    tx["ip_address"] = tx["ip_address"].str.strip()
    customers["usual_device"] = customers["usual_device"].str.strip().str.upper()
    tx["time"] = pd.to_datetime(tx["time_gmt7"], errors="coerce")
    return tx, customers


def _home_distance(row) -> float | None:
    home = HOME_COORDS.get(row["home"])
    if home is None or not row["location_valid"]:
        return None
    return round(haversine_km(*home, row["latitude"], row["longitude"]), 1)


def _home_known(home) -> bool:
    return isinstance(home, str) and home in HOME_COORDS


def tid(x) -> str:
    """Transaction id for display; '?' when the id itself is missing."""
    return "?" if pd.isna(x) else str(int(x))


def _customers_by(df: pd.DataFrame, key: str, valid: str) -> pd.Series:
    """Comma list of customers sharing `key`; NA where the key is an ERROR value or the
    row's own key (transaction_id, customer) is an ERROR."""
    ok = df[valid] & df["key_valid"]
    owners = df[ok].groupby(key)["customer"].agg(lambda s: ",".join(sorted(set(s))))
    return df[key].map(owners).where(ok)


def add_context(tx: pd.DataFrame, customers: pd.DataFrame) -> pd.DataFrame:
    out = tx.merge(customers[["customer", "home", "usual_device"]], on="customer", how="left")
    out["is_usual_device"] = out["device_id"] == out["usual_device"]
    out["home_distance_km"] = out.apply(_home_distance, axis=1)
    out["in_home_city"] = out["home_distance_km"].le(HOME_RADIUS_KM)

    # Links are built only from valid values; an ERROR value never links anything.
    out["ip_prefix24"] = out["ip_address"].str.rsplit(".", n=1).str[0].where(out["ip_valid"] & out["key_valid"])
    out["device_customers"] = _customers_by(out, "device_id", "device_valid")
    out["ip_customers"] = _customers_by(out, "ip_address", "ip_valid")
    out["ip24_customers"] = _customers_by(out, "ip_prefix24", "ip_valid")

    median = out.groupby("customer")["amount_vnd"].transform("median")
    out["amount_vs_median"] = (out["amount_vnd"] / median).round(1)
    out["is_customer_max_amount"] = out["amount_vnd"].eq(out.groupby("customer")["amount_vnd"].transform("max"))

    # Context only, never used in screening: place estimate and local clock time.
    rows = []
    for t, lat, lon, ok in zip(out["time"], out["latitude"], out["longitude"], out["location_valid"]):
        if not ok:
            rows.append((None, None, None, "n/a (invalid location)"))
            continue
        place, _, km = estimate_place(lat, lon)
        if pd.isna(t):
            rows.append((place or "no reference place", km, None, "n/a (invalid time)"))
            continue
        local, basis = estimate_local_time(t, lat, lon)
        rows.append((place or "no reference place", km, local, basis))
    cols = ["place_estimate", "place_match_km", "local_time_est", "local_time_basis"]
    out[cols] = pd.DataFrame(rows, columns=cols, index=out.index)

    # Context only: who holds the IP block (registry snapshot) and the GPS country.
    owners = [lookup(ip) if ok else (None, None, None) for ip, ok in zip(out["ip_address"], out["ip_valid"])]
    out[["ip_holder", "ip_kind", "ip_registry_country"]] = pd.DataFrame(owners, index=out.index)
    out["gps_country"] = [estimate_country(lat, lon) if ok else None
                          for lat, lon, ok in zip(out["latitude"], out["longitude"], out["location_valid"])]
    return out


def _others(owners, me: str) -> str:
    if not isinstance(owners, str):
        return ""
    return ",".join(c for c in owners.split(",") if c != me)


def screening_reasons(r: pd.Series) -> list[str]:
    reasons = []
    if r["dq_error_fields"]:
        reasons.append(f"data error ({r['dq_error_fields']}) excluded")
    if r["dq_warning_fields"]:
        reasons.append(f"data warning ({r['dq_warning_fields']})")
    if not r["is_usual_device"]:
        reasons.append("new device" + (" (UUID)" if r["device_format"] == "uuid" else ""))
    if not r["location_valid"]:
        reasons.append("location unknown")
    elif not _home_known(r["home"]):
        reasons.append(f"home city '{r['home']}' not in HOME_COORDS, distance unknown")
    elif not r["in_home_city"]:
        reasons.append(f"{r['home_distance_km']:,.0f} km from home")
    if r["speed_band"] == "IMPOSSIBLE":
        reasons.append(f"impossible travel vs #{r['prev_ref_txn']} ({r['speed_kmh']:,.0f} km/h)")
    for col, label in [("device_customers", "device"), ("ip_customers", "IP"), ("ip24_customers", "IP /24")]:
        others = _others(r[col], r["customer"])
        if others and not (label == "IP /24" and _others(r["ip_customers"], r["customer"]) == others):
            reasons.append(f"{label} shared with {others}")
    if r["amount_vs_median"] >= AMOUNT_RATIO_FLAG:
        reasons.append(f"amount {r['amount_vs_median']:g}x customer median")
    if r["is_customer_max_amount"]:
        reasons.append("customer's largest amount")
    return reasons


def add_screening(df: pd.DataFrame) -> pd.DataFrame:
    """Triage only: baseline = usual device + home city + no flag of any kind."""
    out = df.copy()
    reasons = out.apply(screening_reasons, axis=1)
    out["screening_reasons"] = reasons.apply("; ".join)
    out["screening_status"] = reasons.apply(lambda rs: BASELINE if not rs else INVESTIGATE)
    return out


def build(data_dir: Path) -> pd.DataFrame:
    tx, customers = load(data_dir)
    if tx.empty:
        raise ValueError(f"{data_dir / 'transactions.csv'} has no transaction rows")
    tx = add_quality_flags(tx, customers)
    # Validate raw values first, then coerce so one bad cell can't break the maths.
    for col in ["latitude", "longitude", "amount_vnd"]:
        tx[col] = pd.to_numeric(tx[col], errors="coerce")
    tx = add_travel_features(tx)
    tx = add_context(tx, customers)
    tx = add_screening(tx)
    return tx.sort_values("transaction_id").reset_index(drop=True)


# ---------------------------------------------------------------- console report

def location_warning_sides(df: pd.DataFrame, r: pd.Series) -> list:
    """Ids on either side of a speed pair whose location carries a WARNING (e.g. a known
    default coordinate). Such a pair shows the locations are inconsistent, not that anyone
    physically travelled, so it is not used as an impossible-travel evidence line."""
    warned = df.loc[df["dq_warning_fields"].str.contains("location", na=False) & df["key_valid"], "transaction_id"]
    return [x for x in (r["prev_ref_txn"], r["transaction_id"]) if pd.notna(x) and x in set(warned)]


def _ids(rows: pd.DataFrame) -> str:
    return " | ".join(
        f"{c} " + ", ".join(f"#{tid(i)}" for i in g["transaction_id"]) for c, g in rows.groupby("customer", sort=False)
    )


def shared_links(df: pd.DataFrame) -> list[tuple[str, str, pd.DataFrame]]:
    """Device / IP / IP-/24 groups that span customers, or reuse a non-usual device
    within one customer. Built from valid values only."""
    links, seen = [], set()
    for key, valid, label in [("device_id", "device_valid", "device"), ("ip_address", "ip_valid", "IP"),
                              ("ip_prefix24", "ip_valid", "IP /24")]:
        for value, g in df[df[valid] & df["key_valid"]].groupby(key):
            ids = tuple(g["transaction_id"])
            cross = g["customer"].nunique() > 1
            reused_new = len(g) > 1 and not g["is_usual_device"].all()
            if ids in seen or not (cross or reused_new):
                continue
            seen.add(ids)
            links.append((label, f"{value}.x" if label == "IP /24" else value, g))
    return sorted(links, key=lambda x: -x[2]["customer"].nunique())


def report(df: pd.DataFrame, out_path: Path) -> str:
    n_base = (df["screening_status"] == BASELINE).sum()
    lines = [
        "GeoTech evidence report - screening summary",
        f"{len(df)} transactions | {n_base} {BASELINE} | {len(df) - n_base} {INVESTIGATE}",
        f"Full feature table: {out_path}",
        "",
        "[1] Data errors - value excluded from all evidence and linking",
    ]
    for _, r in df[df["dq_errors"] != ""].iterrows():
        lines.append(f"  #{tid(r.transaction_id):<3} {r.customer:<5} {r.dq_errors.replace('ERROR ', '')}")
    for _, r in df[df["dq_warnings"] != ""].iterrows():
        lines.append(f"  #{tid(r.transaction_id):<3} {r.customer:<5} (warning, kept) {r.dq_warnings.replace('WARNING ', '')}")

    lines += ["", "[2] Impossible-travel pairs - flags the pair, not which side is fraud"]
    for _, r in df[df["speed_band"] == "IMPOSSIBLE"].iterrows():
        pair = f"#{tid(r.prev_ref_txn)} -> #{tid(r.transaction_id)}"
        warned = location_warning_sides(df, r)
        note = (f"  location WARNING on {', '.join(f'#{tid(x)}' for x in warned)}: a location inconsistency,"
                " not proof of travel") if warned else ""
        lines.append(f"  {pair:<11} {r.customer:<5} {r.distance_km:>9,.0f} km in {r.hours_since_prev:>5.1f} h"
                     f" = {r.speed_kmh:>6,.0f} km/h{note}")

    lines += ["", "[3] Device / IP links (valid values only; * = spans customers)"]
    for label, value, g in shared_links(df):
        mark = "*" if g["customer"].nunique() > 1 else " "
        lines.append(f"  {mark} {label:<7} {value:<20} {_ids(g)}")

    lines += ["", f"[4] {INVESTIGATE}"]
    for _, r in df[df["screening_status"] == INVESTIGATE].iterrows():
        lines.append(f"  #{tid(r.transaction_id):<3} {r.customer:<5} {r.amount_vnd:>10,.0f} {r.vendor:<17} {r.screening_reasons}")

    lines += ["", f"[5] {BASELINE} - usual device, home city, no flags (triage, not a verdict)"]
    for _, r in df[df["screening_status"] == BASELINE].iterrows():
        lines.append(f"  #{tid(r.transaction_id):<3} {r.customer:<5} {r.amount_vnd:>10,.0f} {r.vendor}")

    lines += ["", "[6] Place and local time outside the home city - context only, not evidence"]
    for _, r in df[df["in_home_city"] != True].iterrows():  # noqa: E712 (NaN-safe)
        place = r.place_estimate if isinstance(r.place_estimate, str) else "location invalid"
        local = r.local_time_est if isinstance(r.local_time_est, str) else "-"
        lines.append(f"  #{tid(r.transaction_id):<3} {r.customer:<5} {r.time_gmt7} GMT+7 -> {local:<27} {place}")

    lines += ["", f"[7] IP holders (registry snapshot {SNAPSHOT_DATE}: current holders, may differ from"
                  " the transaction dates) - context only, not evidence"]
    for ip, g in df[df["ip_valid"]].groupby("ip_address", sort=False):
        r = g.iloc[0]
        holder = (f"{r.ip_holder} ({r.ip_kind}, {r.ip_registry_country})"
                  if isinstance(r.ip_holder, str) else "not in snapshot")
        lines.append(f"  {ip:<16} {holder:<45} {_ids(g)}")
    return "\n".join(lines)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m fraudcase.evidence", description="Evidence report: feature table and screening summary")
    ap.add_argument("--data", type=Path, default=REPO / "data")
    ap.add_argument("--out", type=Path, default=REPO / "output" / "evidence_features.csv")
    args = ap.parse_args(argv)

    try:
        df = build(args.data)
    except ValueError as e:
        ap.error(str(e))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    df.drop(columns=["time"]).to_csv(args.out, index=False)
    print(report(df, args.out))


if __name__ == "__main__":
    main()
