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
from fraudcase.evidence.ip_registry import lookup
from fraudcase.evidence.lookups import DEFAULT, Lookups, load_lookups, lookups_dir

REPO = Path(__file__).resolve().parents[3]

# City-centre coordinates and radius used to decide "in home city" (assumption).
HOME_COORDS = {"Ho Chi Minh City": (10.7769, 106.7009), "Hanoi": (21.0285, 105.8542)}
HOME_RADIUS_KM = 50
AMOUNT_RATIO_FLAG = 3.0  # amount >= 3x the customer's median is flagged

BASELINE = "baseline_candidate"
INVESTIGATE = "needs_investigation"

# Why an IP holder or a GPS country is (un)known. The lookups in data/lookups/ only cover the
# case data; production would plug in an IP-intelligence feed and a geolocation /
# reverse-geocoding service behind the same interface (evidence.lookups, coverage_lines).
IP_FOUND, IP_NOT_IN_SNAPSHOT, IP_INVALID = "in snapshot", "not in snapshot", "invalid (ERROR)"
GPS_FOUND, GPS_NO_PLACE, GPS_INVALID = "reference place", "no reference place within 100 km", "invalid (ERROR)"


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


def add_context(tx: pd.DataFrame, customers: pd.DataFrame, lookups: Lookups = DEFAULT) -> pd.DataFrame:
    geo = lookups.geo
    out = tx.merge(customers[["customer", "home", "usual_device"]], on="customer", how="left")
    out["is_usual_device"] = out["device_id"] == out["usual_device"]
    out["home_distance_km"] = out.apply(_home_distance, axis=1)
    out["in_home_city"] = out["home_distance_km"].le(HOME_RADIUS_KM)

    # Links are built only from valid values; an ERROR value never links anything.
    out["ip_prefix24"] = out["ip_address"].str.rsplit(".", n=1).str[0].where(out["ip_valid"] & out["key_valid"])
    out["device_customers"] = _customers_by(out, "device_id", "device_valid")
    out["ip_customers"] = _customers_by(out, "ip_address", "ip_valid")
    out["ip24_customers"] = _customers_by(out, "ip_prefix24", "ip_valid")

    out = add_amount_baseline(out)

    # Context only, never used in screening: place estimate and local clock time.
    rows = []
    for t, lat, lon, ok in zip(out["time"], out["latitude"], out["longitude"], out["location_valid"]):
        if not ok:
            rows.append((None, None, None, "n/a (invalid location)"))
            continue
        place, _, km = estimate_place(lat, lon, geo)
        if pd.isna(t):
            rows.append((place or "no reference place", km, None, "n/a (invalid time)"))
            continue
        local, basis = estimate_local_time(t, lat, lon, geo)
        rows.append((place or "no reference place", km, local, basis))
    cols = ["place_estimate", "place_match_km", "local_time_est", "local_time_basis"]
    out[cols] = pd.DataFrame(rows, columns=cols, index=out.index)

    # Context only: who holds the IP block (registry snapshot) and the GPS country.
    # Both lookups are hand-built for the case data, so a new IP or place returns "unknown";
    # the *_lookup columns say why a value is missing (see coverage_lines).
    owners = [lookup(ip, lookups.ip_intel) if ok else (None, None, None)
              for ip, ok in zip(out["ip_address"], out["ip_valid"])]
    out[["ip_holder", "ip_kind", "ip_registry_country"]] = pd.DataFrame(owners, index=out.index)
    out["ip_lookup"] = [IP_INVALID if not ok else (IP_FOUND if isinstance(h, str) else IP_NOT_IN_SNAPSHOT)
                        for h, ok in zip(out["ip_holder"], out["ip_valid"])]
    out["gps_country"] = [estimate_country(lat, lon, geo) if ok else None
                          for lat, lon, ok in zip(out["latitude"], out["longitude"], out["location_valid"])]
    out["gps_lookup"] = [GPS_INVALID if not ok else (GPS_FOUND if isinstance(cc, str) else GPS_NO_PLACE)
                         for cc, ok in zip(out["gps_country"], out["location_valid"])]
    return out


def add_amount_baseline(df: pd.DataFrame) -> pd.DataFrame:
    """Amount features that use only the past, so screening never looks ahead.

    A row is a *clean profile* row if it is on the usual device, in the home city, has no
    data error or warning and a valid key and time. These are properties of the row itself,
    known when it happens, so the clean history does not depend on later rows or on the
    screening result. For each row:
      clean_prior_median_vnd / n_clean_prior  median and count of the customer's EARLIER
                                              clean-profile amounts (NaN / 0 if none);
      amount_vs_clean_prior_median            amount / that median;
      is_largest_so_far                       larger than every earlier amount (needs >= 1).
    Rows with an invalid key or time get no baseline and never enter anyone's history.
    """
    out = df.copy()
    in_home = out["in_home_city"].astype("boolean").fillna(False).astype(bool)
    usable = out["key_valid"] & out["time"].notna() & out["amount_vnd"].notna()
    out["is_clean_profile"] = (usable & out["is_usual_device"] & in_home
                               & out["dq_error_fields"].eq("") & out["dq_warning_fields"].eq(""))
    clean_hist: dict = {}
    all_hist: dict = {}
    med, n, largest = {}, {}, {}
    for i in out.sort_values(["customer", "time", "transaction_id"]).index:
        if not usable[i]:
            med[i], n[i], largest[i] = float("nan"), 0, False
            continue
        cust, amt = out.at[i, "customer"], out.at[i, "amount_vnd"]
        clean, prior = clean_hist.setdefault(cust, []), all_hist.setdefault(cust, [])
        med[i] = float(pd.Series(clean).median()) if clean else float("nan")
        n[i] = len(clean)
        largest[i] = bool(prior) and amt > max(prior)
        prior.append(amt)
        if out.at[i, "is_clean_profile"]:
            clean.append(amt)
    out["clean_prior_median_vnd"] = pd.Series(med)
    out["n_clean_prior"] = pd.Series(n).astype(int)
    out["amount_vs_clean_prior_median"] = (out["amount_vnd"] / out["clean_prior_median_vnd"]).round(1)
    out["is_largest_so_far"] = pd.Series(largest).astype(bool)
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
        warned = r.get("speed_pair_warning_ids") or []
        if warned:
            # Same reading as report section [2]: a WARNING point makes it an inconsistency.
            sides = ", ".join(f"#{tid(x)}" for x in warned)
            reasons.append(f"location inconsistency vs #{r['prev_ref_txn']} ({r['speed_kmh']:,.0f} km/h;"
                           f" location WARNING on {sides}), not proof of travel")
        else:
            reasons.append(f"impossible travel vs #{r['prev_ref_txn']} ({r['speed_kmh']:,.0f} km/h)")
    for col, label in [("device_customers", "device"), ("ip_customers", "IP"), ("ip24_customers", "IP /24")]:
        others = _others(r[col], r["customer"])
        if others and not (label == "IP /24" and _others(r["ip_customers"], r["customer"]) == others):
            reasons.append(f"{label} shared with {others}")
    if r["amount_vs_clean_prior_median"] >= AMOUNT_RATIO_FLAG:
        reasons.append(f"amount {r['amount_vs_clean_prior_median']:g}x median of earlier clean txns"
                       f" (n={r['n_clean_prior']})")
    if r["is_largest_so_far"]:
        reasons.append("largest amount so far")
    return reasons


def add_screening(df: pd.DataFrame) -> pd.DataFrame:
    """Triage only: baseline = usual device + home city + no flag of any kind."""
    out = df.copy()
    out["speed_pair_warning_ids"] = [location_warning_sides(out, r) if r["speed_band"] == "IMPOSSIBLE" else []
                                     for _, r in out.iterrows()]
    reasons = out.apply(screening_reasons, axis=1)
    out["screening_reasons"] = reasons.apply("; ".join)
    out["screening_status"] = reasons.apply(lambda rs: BASELINE if not rs else INVESTIGATE)
    return out


def build(data_dir: Path) -> pd.DataFrame:
    """Feature table for the transactions in data_dir, with the lookups in data_dir/lookups
    (or the repository's, if that folder is missing). attrs["lookups_dir"] names the folder used."""
    tx, customers = load(data_dir)
    if tx.empty:
        raise ValueError(f"{data_dir / 'transactions.csv'} has no transaction rows")
    lookups = load_lookups(data_dir)
    tx = add_quality_flags(tx, customers, lookups.default_coordinates)
    # Validate raw values first, then coerce so one bad cell can't break the maths.
    for col in ["latitude", "longitude", "amount_vnd"]:
        tx[col] = pd.to_numeric(tx[col], errors="coerce")
    tx = add_travel_features(tx)
    tx = add_context(tx, customers, lookups)
    tx = add_screening(tx)
    out = tx.sort_values("transaction_id").reset_index(drop=True)
    out.attrs["lookups_dir"] = str(lookups_dir(data_dir))
    return out


def lookups_of(df: pd.DataFrame) -> Lookups:
    """The lookups a feature table was built with."""
    d = df.attrs.get("lookups_dir")
    return load_lookups(Path(d).parent) if d else DEFAULT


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

    lines += ["", f"[7] IP holders (registry snapshot {_snapshot_date(df)}: current holders, may differ from"
                  " the transaction dates) - context only, not evidence"]
    for ip, g in df[df["ip_valid"]].groupby("ip_address", sort=False):
        r = g.iloc[0]
        holder = (f"{r.ip_holder} ({r.ip_kind}, {r.ip_registry_country})"
                  if isinstance(r.ip_holder, str) else "not in snapshot")
        lines.append(f"  {ip:<16} {holder:<45} {_ids(g)}")

    lines += ["", "[8] Lookup coverage"] + ["  " + x for x in coverage_lines(df)]
    return "\n".join(lines)


def coverage_lines(df: pd.DataFrame) -> list[str]:
    """How many rows the hand-built lookups could judge, and what a new row would need.

    The IP registry, the reference places and the landmark list are fitted to the case
    data. A row outside them comes back "unknown" (never a guess), so the Rule A replay,
    the place / local-time context and the default-coordinate check cannot judge it."""
    lk = lookups_of(df)
    n = len(df)
    ip_miss = df.loc[df["ip_lookup"] == IP_NOT_IN_SNAPSHOT]
    gps_miss = df.loc[df["gps_lookup"] == GPS_NO_PLACE]
    lines = [f"IP holder known for {(df['ip_lookup'] == IP_FOUND).sum()}/{n} rows"
             f" ({len(ip_miss)} not in the snapshot, {(df['ip_lookup'] == IP_INVALID).sum()} invalid IP)",
             f"GPS country known for {(df['gps_lookup'] == GPS_FOUND).sum()}/{n} rows"
             f" ({len(gps_miss)} with no reference place within 100 km,"
             f" {(df['gps_lookup'] == GPS_INVALID).sum()} invalid location)"]
    if len(ip_miss):
        lines.append("  not in snapshot: " + ", ".join(f"#{tid(i)} {ip}" for i, ip in
                                                        zip(ip_miss["transaction_id"], ip_miss["ip_address"])))
    if len(gps_miss):
        lines.append("  no reference place: " + ", ".join(f"#{tid(i)}" for i in gps_miss["transaction_id"]))
    where = (lk.source_dir.relative_to(REPO) if lk.source_dir.is_relative_to(REPO) else lk.source_dir).as_posix()
    lines += [f"The lookups in {where} were built for the case data ({len(lk.ip_intel)} IP blocks, {len(lk.geo)} places,"
              f" {len(lk.default_coordinates)} known default coordinates).",
              "A new row outside them comes back 'unknown': Rule A, place / local time and the default-coordinate",
              "check cannot judge it. Add a line to the CSV and rerun (README). In production: an IP-intelligence",
              "feed (holder, type, VPN / hosting flags, historical records), a geolocation and reverse-geocoding",
              "service, and a maintained list of default coordinates."]
    return lines


def _snapshot_date(df: pd.DataFrame) -> str:
    rows = getattr(lookups_of(df).ip_intel, "rows", None)
    return max(rows["as_of"]) if rows is not None and len(rows) else "n/a"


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
