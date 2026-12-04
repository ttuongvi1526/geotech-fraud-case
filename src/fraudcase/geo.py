"""Distance / implied-speed features.

Design choices (assumptions an analyst may challenge):
  * Great-circle (haversine) distance. Real travel is longer, so the implied speed
    is a LOWER bound on how fast the person had to move.
  * "Previous transaction" = the customer's previous transaction WITH A VALID
    location. A row with an invalid GPS value is skipped as a reference point and
    gets no speed itself; the comparison row id is recorded so nothing is hidden.
  * An impossible speed flags a PAIR of transactions. It says the two were not made
    by the same person in the same place - it does NOT say which one is fraud.
"""
from __future__ import annotations

import math

import pandas as pd

EARTH_RADIUS_KM = 6371.0088

# Thresholds (km/h) on the straight-line lower bound.
GROUND_MAX_KMH = 150   # above this you need to fly
FLIGHT_MAX_KMH = 1000  # above this even a direct jet (~850-950 km/h cruise) can't do it


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def implied_speed_kmh(distance_km: float, hours: float) -> float:
    if hours < 0:
        raise ValueError("transactions must be sorted by time")
    if hours == 0:
        return 0.0 if distance_km == 0 else math.inf
    return distance_km / hours


def speed_band(speed_kmh: float | None) -> str:
    if speed_kmh is None or (isinstance(speed_kmh, float) and math.isnan(speed_kmh)):
        return "n/a"
    if speed_kmh <= GROUND_MAX_KMH:
        return "plausible"
    if speed_kmh <= FLIGHT_MAX_KMH:
        return "plausible-by-air"
    return "IMPOSSIBLE"


def add_travel_features(tx: pd.DataFrame) -> pd.DataFrame:
    """Expects columns: transaction_id, customer, time (datetime), latitude,
    longitude, location_valid. Returns a copy with prev_ref_txn, hours_since_prev,
    distance_km, speed_kmh, speed_band."""
    out = tx.sort_values(["customer", "time", "transaction_id"]).copy()
    cols = {c: [] for c in ["prev_ref_txn", "hours_since_prev", "distance_km", "speed_kmh", "speed_band"]}

    last = {}  # customer -> last row with a valid location
    for _, r in out.iterrows():
        ref = last.get(r["customer"])
        if not r["location_valid"]:
            vals = (ref["transaction_id"] if ref is not None else None, None, None, None, "n/a (invalid location)")
        elif ref is None:
            vals = (None, None, None, None, "n/a (first txn)")
        else:
            hours = (r["time"] - ref["time"]).total_seconds() / 3600
            dist = haversine_km(ref["latitude"], ref["longitude"], r["latitude"], r["longitude"])
            spd = implied_speed_kmh(dist, hours)
            vals = (ref["transaction_id"], round(hours, 2), round(dist, 1), round(spd, 1), speed_band(spd))
        for c, v in zip(cols, vals):
            cols[c].append(v)
        if r["location_valid"]:
            last[r["customer"]] = r

    for c, v in cols.items():
        out[c] = v
    out["prev_ref_txn"] = out["prev_ref_txn"].astype("Int64")
    return out


def approx_solar_local_time(time_gmt7: pd.Timestamp, lon: float):
    """Rough local clock time = UTC + longitude/15 h. Solar time, NOT legal time
    zone (no DST, no political borders) - good to +-1-2 h, enough to tell
    'evening' from 'morning'. Returns None if longitude is invalid."""
    if not (-180 <= lon <= 180):
        return None
    utc = time_gmt7 - pd.Timedelta(hours=7)
    return utc + pd.Timedelta(hours=lon / 15)
