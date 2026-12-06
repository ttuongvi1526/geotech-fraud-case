"""Reference lookups behind two small interfaces, loaded from CSV files in data/lookups/.

    ip_intel(ip, as_of)   -> IpInfo (holder, kind, registry country, VPN / hosting flags,
                             source, as-of date), or None if the IP is invalid or not covered
    geo_country(lat, lon) -> country code of the nearest reference place, or None
    place(lat, lon)       -> (place name, IANA time zone, km away)

The implementation here reads a dated snapshot:
  data/lookups/ip_registry.csv          IP blocks from RDAP (holder today, not in 2020)
  data/lookups/reference_places.csv     places with a time zone and country
  data/lookups/default_coordinates.csv  points that devices report by default or when spoofed
  (data/lookups/known_bad.csv, the known-bad list, is read by detection/known_bad.py)

Both the case data and a copy made for new rows (--data data_new) carry their own lookups
folder, so a new IP block or place is one line in a CSV, not a code change (README). A data
folder without a lookups folder uses the repository's data/lookups.

In production the same interface is implemented by an approved IP-intelligence service
(historical WHOIS for old cases, VPN / hosting / residential flags) and a geolocation and
reverse-geocoding service, chosen with IT and Security. Until then a value outside the
snapshot comes back unknown, never guessed: Rule A does not fire on it, and the agent hands
such a case to a human.
"""
from __future__ import annotations

import ipaddress
import math
from functools import lru_cache
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Protocol

import pandas as pd

REPO = Path(__file__).resolve().parents[3]
DEFAULT_DIR = REPO / "data" / "lookups"
PLACE_MATCH_KM = 100
STALE_AFTER_DAYS = 365      # a source this far from the transaction date is marked stale


def _haversine_km(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 2 * 6371.0088 * math.asin(math.sqrt(a))


@dataclass(frozen=True)
class IpInfo:
    holder: str
    kind: str
    registry_country: str
    is_vpn: bool
    is_hosting: bool
    source: str
    as_of: date
    stale: bool = False      # source date far from the date asked about


class IpIntel(Protocol):
    def __call__(self, ip, as_of=None) -> IpInfo | None: ...


class Geo(Protocol):
    def place(self, lat: float, lon: float) -> tuple[str | None, str | None, float]: ...
    def geo_country(self, lat: float, lon: float) -> str | None: ...


class SnapshotIpIntel:
    """IP blocks from a dated registry snapshot. The snapshot knows today's holder only, so
    a lookup for a date far from the snapshot comes back with stale=True."""

    def __init__(self, rows: pd.DataFrame):
        self.rows = rows.reset_index(drop=True)
        self._nets = [(ipaddress.ip_network(n), r) for n, r in zip(self.rows["network"], self.rows.itertuples())]

    @classmethod
    def from_csv(cls, path: Path) -> "SnapshotIpIntel":
        df = pd.read_csv(path, dtype=str).fillna("")
        for col in ["is_vpn", "is_hosting"]:
            df[col] = df[col].str.strip().str.lower().eq("true")
        return cls(df)

    def __len__(self) -> int:
        return len(self.rows)

    def __call__(self, ip, as_of=None) -> IpInfo | None:
        try:
            addr = ipaddress.ip_address(str(ip).strip())
        except ValueError:
            return None
        for net, r in self._nets:
            if addr in net:
                snap = date.fromisoformat(r.as_of)
                stale = as_of is not None and abs((snap - pd.Timestamp(as_of).date()).days) > STALE_AFTER_DAYS
                return IpInfo(r.holder, r.kind, r.registry_country, bool(r.is_vpn), bool(r.is_hosting),
                              r.source, snap, stale)
        return None


class ReferenceGeo:
    """Nearest reference place within PLACE_MATCH_KM."""

    def __init__(self, places: pd.DataFrame):
        self.places = places.reset_index(drop=True)

    @classmethod
    def from_csv(cls, path: Path) -> "ReferenceGeo":
        df = pd.read_csv(path, dtype={"name": str, "timezone": str, "country": str})
        return cls(df)

    def __len__(self) -> int:
        return len(self.places)

    def place(self, lat: float, lon: float) -> tuple[str | None, str | None, float]:
        if self.places.empty:
            return None, None, math.inf
        km = [_haversine_km(lat, lon, a, b) for a, b in zip(self.places["latitude"], self.places["longitude"])]
        i = min(range(len(km)), key=km.__getitem__)
        if km[i] > PLACE_MATCH_KM:
            return None, None, round(km[i], 1)
        return self.places.at[i, "name"], self.places.at[i, "timezone"], round(km[i], 1)

    def geo_country(self, lat: float, lon: float) -> str | None:
        name, _, _ = self.place(lat, lon)
        if name is None:
            return None
        return self.places.loc[self.places["name"] == name, "country"].iloc[0]


@dataclass(frozen=True)
class Lookups:
    ip_intel: IpIntel
    geo: Geo
    default_coordinates: list = field(default_factory=list)   # (name, lat, lon, radius_m)
    source_dir: Path | None = None

    def geo_country(self, lat: float, lon: float) -> str | None:
        return self.geo.geo_country(lat, lon)

    def place(self, lat: float, lon: float):
        return self.geo.place(lat, lon)


def lookups_dir(data_dir: Path | None = None) -> Path:
    """<data_dir>/lookups if that folder exists, else the repository's data/lookups."""
    d = Path(data_dir) / "lookups" if data_dir is not None else DEFAULT_DIR
    return (d if d.is_dir() else DEFAULT_DIR).resolve()


def load_lookups(data_dir: Path | None = None) -> Lookups:
    """Lookups from <data_dir>/lookups if that folder exists, else from the repository's."""
    return _load(lookups_dir(data_dir))


@lru_cache(maxsize=None)
def _load(d: Path) -> Lookups:
    defaults = pd.read_csv(d / "default_coordinates.csv")
    return Lookups(
        ip_intel=SnapshotIpIntel.from_csv(d / "ip_registry.csv"),
        geo=ReferenceGeo.from_csv(d / "reference_places.csv"),
        default_coordinates=[(r.name, float(r.latitude), float(r.longitude), float(r.radius_m))
                             for r in defaults.itertuples()],
        source_dir=d,
    )


DEFAULT = load_lookups()
