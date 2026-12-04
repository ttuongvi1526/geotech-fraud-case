"""Data-quality checks for the GeoTech transaction table.

Two severities, on purpose:
  * ERROR   - the value cannot be true (e.g. latitude -92). The field must not be
              used as evidence; it is a recording problem, not a fraud signal.
  * WARNING - the value is possible but unusual (e.g. an IP ending in .0). It is
              kept, but an analyst should not lean on it without checking.

Every check is a small pure function so it can be unit-tested on its own.
"""
from __future__ import annotations

import ipaddress
import math
import re
from dataclasses import dataclass

import pandas as pd

MAC_RE = re.compile(r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$", re.IGNORECASE)
UUID_RE = re.compile(
    r"^[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}$", re.IGNORECASE
)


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
    """IPv4/IPv6 syntax check. 156.33.341.9 fails (octet 341 > 255)."""
    if not isinstance(ip, str) or not ip.strip():
        return [Issue("ERROR", "ip_address", "missing")]
    try:
        addr = ipaddress.ip_address(ip.strip())
    except ValueError:
        return [Issue("ERROR", "ip_address", f"'{ip}' is not a valid IP address")]
    issues = []
    if addr.is_private or addr.is_loopback or addr.is_reserved or addr.is_unspecified:
        issues.append(Issue("WARNING", "ip_address", f"{ip} is private/reserved, not a public internet address"))
    if addr.version == 4 and ip.strip().split(".")[-1] in {"0", "255"}:
        # Valid in large subnets, but .0/.255 are network/broadcast addresses in a /24.
        issues.append(Issue("WARNING", "ip_address", f"{ip} ends in .0/.255 (unusual for a client host)"))
    return issues


def device_id_format(device_id) -> str:
    """'mac' (AA:BB:..), 'uuid' (iOS-style vendor id) or 'unknown'."""
    if not isinstance(device_id, str):
        return "unknown"
    d = device_id.strip()
    if MAC_RE.match(d):
        return "mac"
    if UUID_RE.match(d):
        return "uuid"
    return "unknown"


def check_location(lat, lon) -> list[Issue]:
    issues = []
    if not is_valid_latitude(lat):
        issues.append(Issue("ERROR", "latitude", f"{lat} outside [-90, 90]"))
    if not is_valid_longitude(lon):
        issues.append(Issue("ERROR", "longitude", f"{lon} outside [-180, 180]"))
    if not issues and float(lat) == 0.0 and float(lon) == 0.0:
        issues.append(Issue("WARNING", "location", "(0, 0) 'null island' - usually a missing GPS fix"))
    return issues


def check_row(row: pd.Series, known_customers: set[str] | None = None) -> list[Issue]:
    issues: list[Issue] = []
    issues += check_location(row.get("latitude"), row.get("longitude"))
    issues += check_ip(row.get("ip_address"))

    fmt = device_id_format(row.get("device_id"))
    if fmt == "unknown":
        issues.append(Issue("ERROR", "device_id", f"'{row.get('device_id')}' is neither a MAC nor a UUID"))

    if pd.isna(pd.to_datetime(row.get("time_gmt7"), errors="coerce")):
        issues.append(Issue("ERROR", "time_gmt7", f"'{row.get('time_gmt7')}' is not a timestamp"))

    amt = row.get("amount_vnd")
    if not _is_number(amt) or float(amt) <= 0:
        issues.append(Issue("ERROR", "amount_vnd", f"{amt} is not a positive amount"))

    if known_customers is not None and row.get("customer") not in known_customers:
        issues.append(Issue("ERROR", "customer", f"{row.get('customer')} not in customers table"))
    return issues


def add_quality_flags(tx: pd.DataFrame, customers: pd.DataFrame | None = None) -> pd.DataFrame:
    """Append dq_errors / dq_warnings text columns plus usable-field booleans."""
    known = set(customers["customer"]) if customers is not None else None
    out = tx.copy()
    all_issues = out.apply(lambda r: check_row(r, known), axis=1)
    out["dq_errors"] = all_issues.apply(lambda xs: "; ".join(str(i) for i in xs if i.severity == "ERROR"))
    out["dq_warnings"] = all_issues.apply(lambda xs: "; ".join(str(i) for i in xs if i.severity == "WARNING"))
    out["location_valid"] = out.apply(
        lambda r: is_valid_latitude(r["latitude"]) and is_valid_longitude(r["longitude"]), axis=1
    )
    out["ip_valid"] = out["ip_address"].apply(
        lambda ip: not any(i.severity == "ERROR" for i in check_ip(ip))
    )
    out["device_format"] = out["device_id"].apply(device_id_format)
    return out
