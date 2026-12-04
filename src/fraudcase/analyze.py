"""Part 1 feature table: data-quality flags + distance / implied speed + context.

Run from the repo root:
    python -m fraudcase.analyze            (with src/ on PYTHONPATH, see README)

Writes output/part1_features.csv and prints a compact table.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from fraudcase.data_quality import add_quality_flags
from fraudcase.geo import add_travel_features, approx_solar_local_time

REPO = Path(__file__).resolve().parents[2]


def load(data_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    tx = pd.read_csv(data_dir / "transactions.csv", dtype={"ip_address": str, "device_id": str})
    customers = pd.read_csv(data_dir / "customers.csv")
    tx["device_id"] = tx["device_id"].str.strip().str.upper()
    customers["usual_device"] = customers["usual_device"].str.strip().str.upper()
    tx["time"] = pd.to_datetime(tx["time_gmt7"], errors="coerce")
    return tx, customers


def add_context(tx: pd.DataFrame, customers: pd.DataFrame) -> pd.DataFrame:
    out = tx.merge(customers[["customer", "home", "usual_device"]], on="customer", how="left")
    out["is_usual_device"] = out["device_id"] == out["usual_device"]

    # Which customers each device / IP / IP-/16 shows up on (cross-account links).
    def _owners(col):
        return out.groupby(col)["customer"].agg(lambda s: ",".join(sorted(set(s))))

    # No prefix for an invalid IP: reading meaning into a corrupted value is a guess.
    out["ip_prefix16"] = out["ip_address"].str.split(".").str[:2].str.join(".").where(out["ip_valid"])
    out["device_customers"] = out["device_id"].map(_owners("device_id"))
    out["ip_customers"] = out["ip_address"].map(_owners("ip_address"))
    out["ip16_customers"] = out["ip_prefix16"].map(_owners("ip_prefix16")).fillna("(invalid IP)")

    out["approx_local_time"] = [
        approx_solar_local_time(t, lon) if ok else None
        for t, lon, ok in zip(out["time"], out["longitude"], out["location_valid"])
    ]
    out["approx_local_time"] = pd.to_datetime(out["approx_local_time"]).dt.strftime("%m-%d %H:%M")
    return out


def build(data_dir: Path) -> pd.DataFrame:
    tx, customers = load(data_dir)
    tx = add_quality_flags(tx, customers)
    tx = add_travel_features(tx)
    tx = add_context(tx, customers)
    return tx.sort_values("transaction_id").reset_index(drop=True)


PRINT_COLS = [
    "transaction_id", "customer", "time_gmt7", "approx_local_time", "amount_vnd", "vendor",
    "is_usual_device", "device_customers", "ip_customers", "ip16_customers",
    "prev_ref_txn", "hours_since_prev", "distance_km", "speed_kmh", "speed_band",
]


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", type=Path, default=REPO / "data")
    ap.add_argument("--out", type=Path, default=REPO / "output" / "part1_features.csv")
    args = ap.parse_args(argv)

    df = build(args.data)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    df.drop(columns=["time"]).to_csv(args.out, index=False)

    with pd.option_context("display.width", 250, "display.max_columns", None, "display.max_colwidth", 60):
        print("=== Travel & context features ===")
        print(df[PRINT_COLS].to_string(index=False))
        print("\n=== Data-quality issues ===")
        dq = df[(df["dq_errors"] != "") | (df["dq_warnings"] != "")]
        for _, r in dq.iterrows():
            for msg in filter(None, [r["dq_errors"], r["dq_warnings"]]):
                print(f"  #{r['transaction_id']:>2} {r['customer']:<5} {msg}")
        print(f"\nSaved {len(df)} rows -> {args.out}")


if __name__ == "__main__":
    main()
