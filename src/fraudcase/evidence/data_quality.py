"""Field-level data-quality checks.

ERROR   - the value cannot be true (e.g. latitude -92). It is excluded from all
          evidence, distance/speed maths and cross-customer linking.
          An ERROR on the row's key (transaction_id or customer) makes the whole row
          unusable for linking and for distance/speed (key_valid = False).
WARNING - the value is possible but unusual. It is kept but not relied on.
"""
from __future__ import annotations

import ipaddress
import math
import re
from dataclasses import dataclass

import pandas as pd

from fraudcase.evidence.geo import haversine_km
from fraudcase.evidence.lookups import DEFAULT

MAC_RE = re.compile(r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$", re.IGNORECASE)
UUID_RE = re.compile(
    r"^[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}$", re.IGNORECASE
)

# Points that real devices rarely report by chance; a match suggests a default or spoofed
# coordinate. Kept in data/lookups/default_coordinates.csv as (name, lat, lon, radius_m), so
# analysts add new defaults there when they find them.
KNOWN_LANDMARKS = DEFAULT.default_coordinates
LANDMARK_RADIUS_M = 150

KEY_FIELDS = ("transaction_id", "customer")


@dataclass(frozen=True)
class Issue:
    severity: str  # "ERROR" or "WARNING"
    field: str
    message: str

    def __str__(self) -> str:
        return f"{self.severity} {self.field}: {self.message}"


def _is_number(x) -> bool:
    try:
        return x is not None and not math.isnan(float(x))
    except (TypeError, ValueError):
        return False


def is_valid_latitude(lat) -> bool:
    return _is_number(lat) and -90.0 <= float(lat) <= 90.0


def is_valid_longitude(lon) -> bool:
    return _is_number(lon) and -180.0 <= float(lon) <= 180.0


def check_ip(ip) -> list[Issue]:
    if not isinstance(ip, str) or not ip.strip():
        return [Issue("ERROR", "ip_address", "missing")]
    try:
        addr = ipaddress.ip_address(ip.strip())
    except ValueError:
        return [Issue("ERROR", "ip_address", f"'{ip}' is not a valid IP address")]
    issues = []
    if addr.is_private or addr.is_loopback or addr.is_reserved or addr.is_unspecified:
        issues.append(Issue("WARNING", "ip_address", f"{ip} is private/reserved"))
    if addr.version == 4 and ip.strip().split(".")[-1] in {"0", "255"}:
        # Network/broadcast address in a /24; unusual for a client host.
        issues.append(Issue("WARNING", "ip_address", f"{ip} ends in .0/.255"))
    return issues


def device_id_format(device_id) -> str:
    """Return 'mac', 'uuid' or 'unknown'."""
    if not isinstance(device_id, str):
        return "unknown"
    d = device_id.strip()
    if MAC_RE.match(d):
        return "mac"
    if UUID_RE.match(d):
        return "uuid"
    return "unknown"


def check_location(lat, lon, landmarks=None) -> list[Issue]:
    issues = []
    if not _is_number(lat):
        issues.append(Issue("ERROR", "latitude", f"{lat!r} is missing or not a number"))
    elif not is_valid_latitude(lat):
        issues.append(Issue("ERROR", "latitude", f"{lat} outside [-90, 90]"))
    if not _is_number(lon):
        issues.append(Issue("ERROR", "longitude", f"{lon!r} is missing or not a number"))
    elif not is_valid_longitude(lon):
        issues.append(Issue("ERROR", "longitude", f"{lon} outside [-180, 180]"))
    if issues:
        return issues
    if float(lat) == 0.0 and float(lon) == 0.0:
        issues.append(Issue("WARNING", "location", "(0, 0) usually means a missing GPS fix"))
    for name, l_lat, l_lon, *radius in (KNOWN_LANDMARKS if landmarks is None else landmarks):
        metres = haversine_km(float(lat), float(lon), l_lat, l_lon) * 1000
        if metres <= (radius[0] if radius else LANDMARK_RADIUS_M):
            issues.append(Issue("WARNING", "location",
                                f"{metres:.0f} m from {name}: possible default or spoofed coordinate"))
    return issues


def _is_valid_id(x) -> bool:
    return _is_number(x) and float(x) > 0 and float(x).is_integer()


def check_row(row: pd.Series, known_customers: set[str] | None = None, landmarks=None) -> list[Issue]:
    issues: list[Issue] = []
    if not _is_valid_id(row.get("transaction_id")):
        issues.append(Issue("ERROR", "transaction_id", f"{row.get('transaction_id')!r} is missing or not a positive integer"))
    issues += check_location(row.get("latitude"), row.get("longitude"), landmarks)
    issues += check_ip(row.get("ip_address"))

    if device_id_format(row.get("device_id")) == "unknown":
        issues.append(Issue("ERROR", "device_id", f"'{row.get('device_id')}' is neither a MAC nor a UUID"))

    if pd.isna(pd.to_datetime(row.get("time_gmt7"), errors="coerce")):
        issues.append(Issue("ERROR", "time_gmt7", f"'{row.get('time_gmt7')}' is not a timestamp"))

    amt = row.get("amount_vnd")
    if not _is_number(amt) or float(amt) <= 0:
        issues.append(Issue("ERROR", "amount_vnd", f"{amt} is not a positive amount"))

    if known_customers is not None and row.get("customer") not in known_customers:
        issues.append(Issue("ERROR", "customer", f"{row.get('customer')} not in customers table"))
    return issues


def duplicate_id_mask(tx: pd.DataFrame) -> pd.Series:
    """True for every row whose transaction_id appears more than once (all copies).
    Missing ids are not counted as duplicates; check_row flags them separately."""
    ids = pd.to_numeric(tx["transaction_id"], errors="coerce")
    return ids.notna() & ids.duplicated(keep=False)


DUPLICATE_ID = Issue("ERROR", "transaction_id", "duplicated transaction_id")


def table_issues(tx: pd.DataFrame, known_customers: set[str] | None = None, landmarks=None) -> pd.Series:
    """Row checks plus checks that need the whole table (duplicate ids). One list per row."""
    issues = tx.apply(lambda r: check_row(r, known_customers, landmarks), axis=1)
    if tx.empty:
        return issues
    dup = duplicate_id_mask(tx)
    return pd.Series([[DUPLICATE_ID] + i if d else i for i, d in zip(issues, dup)], index=tx.index)


def add_quality_flags(tx: pd.DataFrame, customers: pd.DataFrame | None = None, landmarks=None) -> pd.DataFrame:
    """Add dq_* text columns and per-field usability booleans."""
    known = set(customers["customer"]) if customers is not None else None
    out = tx.copy()
    issues = table_issues(out, known, landmarks)

    def _join(xs, sev, attr):
        return "; ".join(str(i) if attr is None else getattr(i, attr) for i in xs if i.severity == sev)

    out["dq_errors"] = issues.apply(_join, args=("ERROR", None))
    out["dq_warnings"] = issues.apply(_join, args=("WARNING", None))
    out["dq_error_fields"] = issues.apply(_join, args=("ERROR", "field"))
    out["dq_warning_fields"] = issues.apply(lambda xs: "; ".join(dict.fromkeys(i.field for i in xs if i.severity == "WARNING")))
    # A row whose key is an ERROR (missing/duplicated id, unknown customer) never links and
    # never enters the distance/speed maths, even if its other values are valid.
    out["key_valid"] = issues.apply(lambda xs: not any(i.severity == "ERROR" and i.field in KEY_FIELDS for i in xs))
    out["location_valid"] = out.apply(
        lambda r: is_valid_latitude(r["latitude"]) and is_valid_longitude(r["longitude"]), axis=1
    )
    out["ip_valid"] = out["ip_address"].apply(lambda ip: not any(i.severity == "ERROR" for i in check_ip(ip)))
    out["device_format"] = out["device_id"].apply(device_id_format)
    out["device_valid"] = out["device_format"] != "unknown"
    return out
