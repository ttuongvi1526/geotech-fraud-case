"""Known-bad list: devices and IP ranges tied to confirmed fraud, checked before every other tier.

Rules A and B and card testing judge a transaction by its own shape. None of them asks the
simplest question: has this device or IP range already been used in confirmed fraud? A ring
that comes back two days later with the same device and a normal-looking charge passes all
three. This list closes that gap.

Entries
  device    exact device id. Specific to one handset, so it stays until someone removes it
            (review_by None). A match routes to tier 1: block and review.
  ip_range  an IPv4 /24. Ranges are shared and get reassigned, so an entry expires
            RANGE_TTL_DAYS after it was added unless renewed. A match on the range alone
            routes to tier 2: manual review, because a range is weaker evidence than a device.

Each entry records the case it came from, the date it was added and its review date. A
match counts only while the entry is active at the transaction time, so replaying the list
on the case data never uses knowledge from after the fact.

Maintenance (docs/2_detection_design.md section 2.3)
  - an analyst adds an entry when a case is confirmed as fraud;
  - before adding a range, search every customer for it (range_customers): a range seen on
    many unrelated customers is noise, not the ring's fingerprint;
  - each week, count the matches per entry and the share later confirmed as fraud
    (effectiveness); remove any entry whose matches are mostly honest customers.
"""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd

from fraudcase.evidence.data_quality import device_id_format
from fraudcase.evidence.verdicts import verdict

DEVICE, IP_RANGE = "device", "ip_range"
RANGE_TTL_DAYS = 30
NOISE_MIN_CUSTOMERS = 5   # a range on this many customers outside the source case is noise


@dataclass(frozen=True)
class Entry:
    kind: str                 # DEVICE or IP_RANGE
    value: str                # device id (upper case) or IPv4 network such as 156.33.242.0/24
    source_case: str          # the confirmed case it came from
    added: date
    review_by: date | None    # None: stays until removed (devices)

    def active(self, on: date) -> bool:
        return self.added <= on and (self.review_by is None or on <= self.review_by)


def device_entry(device_id: str, source_case: str, added: date) -> Entry:
    return Entry(DEVICE, device_id.strip().upper(), source_case, added, None)


def range_entry(network: str, source_case: str, added: date, ttl_days: int = RANGE_TTL_DAYS) -> Entry:
    net = ipaddress.ip_network(network, strict=False)
    if net.version != 4 or net.prefixlen != 24:
        raise ValueError(f"{network}: the known-bad list stores IPv4 /24 ranges only")
    return Entry(IP_RANGE, str(net), source_case, added, added + timedelta(days=ttl_days))


# Seed from the Part 1 fraud verdicts. Lan disputed #20 on Sep 19; the entries are assumed to
# be added the next day, once the case was confirmed (the brief gives no confirmation date).
SEED_ADDED = date(2020, 9, 20)
SEED_CASE = "Lan #20; device also on Thao #2, #8"
SEED: list[Entry] = [
    device_entry("A8:20:66:58:8D:41", SEED_CASE, SEED_ADDED),
    range_entry("156.33.241.0/24", "Thao #2, #5, #10; one ring range", SEED_ADDED),
    range_entry("156.33.242.0/24", SEED_CASE, SEED_ADDED),
]


@dataclass(frozen=True)
class Match:
    kind: str
    entry: Entry

    def describe(self) -> str:
        what = "device" if self.kind == DEVICE else "IP range"
        return f"known-bad {what} {self.entry.value} (from {self.entry.source_case}, added {self.entry.added})"


def match(device_id, ip, at, entries: list[Entry] = SEED) -> Match | None:
    """Best active match for one transaction: a device match wins over a range match.
    An invalid device id or IP never matches (an ERROR value is not evidence)."""
    on = pd.Timestamp(at).date() if pd.notna(at) else None
    if on is None:
        return None
    dev = device_id.strip().upper() if isinstance(device_id, str) and device_id_format(device_id) != "unknown" else None
    try:
        addr = ipaddress.ip_address(str(ip).strip())
    except ValueError:
        addr = None
    for e in entries:
        if e.kind == DEVICE and dev == e.value and e.active(on):
            return Match(DEVICE, e)
    for e in entries:
        if e.kind == IP_RANGE and addr is not None and addr in ipaddress.ip_network(e.value) and e.active(on):
            return Match(IP_RANGE, e)
    return None


def add_known_bad(tx: pd.DataFrame, entries: list[Entry] = SEED) -> pd.DataFrame:
    """Copy of tx with known_bad ('device', 'ip_range' or '') and known_bad_reason.
    Rows with an invalid key never match. Needs device_id, ip_address, time."""
    out = tx.copy()
    key_ok = out["key_valid"] if "key_valid" in out else pd.Series(True, index=out.index)
    hits = [match(d, ip, t, entries) if ok else None
            for d, ip, t, ok in zip(out["device_id"], out["ip_address"], out["time"], key_ok)]
    out["known_bad"] = [m.kind if m else "" for m in hits]
    out["known_bad_reason"] = [m.describe() if m else "" for m in hits]
    return out


def range_customers(tx: pd.DataFrame, network: str) -> set[str]:
    """Customers with at least one valid-IP row inside `network`: the search to run before
    adding a range."""
    net = ipaddress.ip_network(network, strict=False)
    found = set()
    for cust, ip in zip(tx["customer"], tx["ip_address"]):
        try:
            if ipaddress.ip_address(str(ip).strip()) in net:
                found.add(cust)
        except ValueError:
            continue
    return found


def range_is_noise(tx: pd.DataFrame, network: str, case_customers: set[str],
                   min_customers: int = NOISE_MIN_CUSTOMERS) -> bool:
    """True if the range shows up on at least min_customers customers outside the source case."""
    return len(range_customers(tx, network) - set(case_customers)) >= min_customers


def effectiveness(tx: pd.DataFrame, entries: list[Entry] = SEED) -> pd.DataFrame:
    """Weekly check per entry: matches, and how many were later confirmed fraud (here: the
    Part 1 verdicts). An entry whose matches are mostly legit should be removed."""
    t = add_known_bad(tx, entries)
    rows = []
    for e in entries:
        hit = t[t["known_bad_reason"].str.contains(e.value, regex=False)]
        v = [verdict(i) for i in hit["transaction_id"]]
        rows.append({"kind": e.kind, "value": e.value, "added": e.added, "review_by": e.review_by,
                     "matches": len(hit), "fraud": v.count("fraud"), "cant_tell": v.count("can't tell"),
                     "legit": v.count("legit"), "unlabelled": v.count(None),
                     "txns": [int(i) for i in hit["transaction_id"].dropna()]})
    return pd.DataFrame(rows)
