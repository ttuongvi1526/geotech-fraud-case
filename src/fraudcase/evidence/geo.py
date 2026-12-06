"""Distance and implied-speed features.

The implied speed uses great-circle distance, so it is a lower bound on how fast
someone had to move. An impossible speed flags a PAIR of transactions; it does
not say which side of the pair is fraud.
"""
from __future__ import annotations

import math
from datetime import timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd

from fraudcase.evidence.lookups import DEFAULT, PLACE_MATCH_KM, Geo  # noqa: F401 (re-exported)

EARTH_RADIUS_KM = 6371.0088
GROUND_MAX_KMH = 150   # above this the trip needs a flight
FLIGHT_MAX_KMH = 1000  # above this even a direct jet cannot make it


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
    """Compare each row with the customer's previous row that has a valid location and time.

    Needs: transaction_id, customer, time, latitude, longitude, location_valid.
    Adds: prev_ref_txn, hours_since_prev, distance_km, speed_kmh, speed_band.
    A row with an invalid time or location, or an invalid key (key_valid False, e.g. a
    duplicated id), gets no speed and is never a reference.
    """
    out = tx.sort_values(["customer", "time", "transaction_id"]).copy()
    cols = {c: [] for c in ["prev_ref_txn", "hours_since_prev", "distance_km", "speed_kmh", "speed_band"]}

    last = {}  # customer -> last row with a valid location and time
    for _, r in out.iterrows():
        ref = last.get(r["customer"])
        key_ok = bool(r.get("key_valid", True))
        usable = bool(r["location_valid"]) and pd.notna(r["time"]) and key_ok
        if not key_ok:
            vals = (None, None, None, None, "n/a (invalid row key)")
        elif pd.isna(r["time"]):
            vals = (None, None, None, None, "n/a (invalid time)")
        elif not r["location_valid"]:
            vals = (None, None, None, None, "n/a (invalid location)")
        elif ref is None:
            vals = (None, None, None, None, "n/a (first txn)")
        else:
            hours = (r["time"] - ref["time"]).total_seconds() / 3600
            dist = haversine_km(ref["latitude"], ref["longitude"], r["latitude"], r["longitude"])
            spd = implied_speed_kmh(dist, hours)
            vals = (ref["transaction_id"], round(hours, 2), round(dist, 1), round(spd, 1), speed_band(spd))
        for c, v in zip(cols, vals):
            cols[c].append(v)
        if usable:
            last[r["customer"]] = r

    for c, v in cols.items():
        out[c] = v
    out["prev_ref_txn"] = out["prev_ref_txn"].astype("Int64")
    return out


def approx_solar_local_time(time_gmt7: pd.Timestamp, lon: float):
    """UTC + lon/15 h. Solar time, not legal time (no DST or zone borders)."""
    if not (-180 <= lon <= 180):
        return None
    return time_gmt7 - pd.Timedelta(hours=7) + pd.Timedelta(hours=lon / 15)


# Reference places for the places in this dataset (name, lat, lon, IANA zone), loaded from
# data/lookups/reference_places.csv. Used for context only: a coordinate is matched to the
# nearest place within PLACE_MATCH_KM. A build on another data folder passes its own Geo.
REFERENCE_PLACES = list(zip(DEFAULT.geo.places["name"], DEFAULT.geo.places["latitude"],
                            DEFAULT.geo.places["longitude"], DEFAULT.geo.places["timezone"]))
PLACE_COUNTRY = dict(zip(DEFAULT.geo.places["name"], DEFAULT.geo.places["country"]))
GMT7 = timezone(timedelta(hours=7))


def estimate_place(lat: float, lon: float, geo: Geo | None = None) -> tuple[str | None, str | None, float]:
    """Nearest reference place -> (name, IANA zone, km away); name/zone are None beyond PLACE_MATCH_KM."""
    return (geo or DEFAULT.geo).place(lat, lon)


def estimate_country(lat: float, lon: float, geo: Geo | None = None) -> str | None:
    """Country code of the matched reference place, or None (open ocean, unlisted place)."""
    return (geo or DEFAULT.geo).geo_country(lat, lon)


def estimate_local_time(time_gmt7: pd.Timestamp, lat: float, lon: float,
                        geo: Geo | None = None) -> tuple[str, str]:
    """-> (local time 'MM-DD HH:MM ZZZ', basis). Legal time if a place matches, else solar time."""
    _, tz, _ = estimate_place(lat, lon, geo)
    if tz:
        local = time_gmt7.to_pydatetime().replace(tzinfo=GMT7).astimezone(ZoneInfo(tz))
        offset = local.utcoffset().total_seconds() / 3600
        return f"{local:%m-%d %H:%M} UTC{offset:+g}", f"time zone {tz}"
    solar = approx_solar_local_time(time_gmt7, lon)
    return f"{solar:%m-%d %H:%M} solar (UTC{lon / 15:+.1f})", "solar (no reference place)"
