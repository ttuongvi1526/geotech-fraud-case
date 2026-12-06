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

Status
  confirmed  from a case confirmed as fraud: the routes above.
  pending    from a case that is not confirmed yet (for example Medium-confidence verdicts
             with no dispute). A match goes to tier 3 manual review and is reported apart:
             it is not a known-bad hit until the case is confirmed and the entry promoted.

The list lives in data/lookups/known_bad.csv (or <data_dir>/lookups/known_bad.csv), one row
per entry with its source case, the customers in that case, the date added and the review
date, so an analyst maintains it without changing code. Each entry records the case it came
from, the date it was added and its review date. A match counts only while the entry is
active at the transaction time, so replaying the list on the case data never uses knowledge
from after the fact.

Maintenance (docs/2_detection_design.md section 2.3)
  - an analyst adds an entry when a case is confirmed as fraud (or as pending while it is
    being investigated);
  - before adding a range, search every customer for it (range_customers): a range seen on
    many unrelated customers is noise, not the ring's fingerprint. load_known_bad runs the
    same search on every range when the list is loaded and refuses any range that fails it;
  - each week, count the matches per entry and the share later confirmed as fraud
    (effectiveness); remove any entry whose matches are mostly honest customers.
"""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from fraudcase.evidence.data_quality import device_id_format
from fraudcase.evidence.lookups import lookups_dir
from fraudcase.evidence.verdicts import verdict

DEVICE, IP_RANGE = "device", "ip_range"
CONFIRMED, PENDING = "confirmed", "pending"
FILE_NAME = "known_bad.csv"
RANGE_TTL_DAYS = 30
NOISE_MIN_CUSTOMERS = 5   # a range on this many customers outside the source case is noise


@dataclass(frozen=True)
class Entry:
    kind: str                 # DEVICE or IP_RANGE
    value: str                # device id (upper case) or IPv4 network such as 156.33.242.0/24
    source_case: str          # the confirmed case it came from
    added: date
    review_by: date | None    # None: stays until removed (devices)
    status: str = CONFIRMED   # CONFIRMED or PENDING
    case_customers: frozenset = frozenset()   # customers in the source case (noise check)

    @property
    def pending(self) -> bool:
        return self.status == PENDING

    def active(self, on: date) -> bool:
        return self.added <= on and (self.review_by is None or on <= self.review_by)


def _status(status: str) -> str:
    if status not in (CONFIRMED, PENDING):
        raise ValueError(f"known-bad status must be {CONFIRMED!r} or {PENDING!r}, not {status!r}")
    return status


def device_entry(device_id: str, source_case: str, added: date, status: str = CONFIRMED,
                 case_customers=()) -> Entry:
    if device_id_format(device_id.strip()) == "unknown":
        raise ValueError(f"{device_id!r}: not a valid device id")
    return Entry(DEVICE, device_id.strip().upper(), source_case, added, None, _status(status),
                 frozenset(case_customers))


def range_entry(network: str, source_case: str, added: date, ttl_days: int = RANGE_TTL_DAYS,
                status: str = CONFIRMED, case_customers=(), review_by: date | None = None) -> Entry:
    net = ipaddress.ip_network(network, strict=False)
    if net.version != 4 or net.prefixlen != 24:
        raise ValueError(f"{network}: the known-bad list stores IPv4 /24 ranges only")
    return Entry(IP_RANGE, str(net), source_case, added, review_by or added + timedelta(days=ttl_days),
                 _status(status), frozenset(case_customers))


@dataclass(frozen=True)
class KnownBadList:
    entries: list[Entry]
    refused: list[tuple[Entry, str]] = field(default_factory=list)   # (entry, reason)
    source: str = ""

    @property
    def confirmed(self) -> list[Entry]:
        return [e for e in self.entries if not e.pending]


def read_entries(path: Path) -> list[Entry]:
    """Entries from a known_bad.csv file: kind, value, status, source_case, case_customers
    (';'-separated), added, review_by (empty for a device)."""
    df = pd.read_csv(path, dtype=str).fillna("")
    out = []
    for r in df.itertuples():
        added = date.fromisoformat(r.added)
        custs = [c.strip() for c in r.case_customers.split(";") if c.strip()]
        if r.kind == DEVICE:
            out.append(device_entry(r.value, r.source_case, added, r.status, custs))
        elif r.kind == IP_RANGE:
            review = date.fromisoformat(r.review_by) if r.review_by else None
            out.append(range_entry(r.value, r.source_case, added, status=r.status, case_customers=custs,
                                   review_by=review))
        else:
            raise ValueError(f"{path.name}: unknown kind {r.kind!r}")
    return out


def load_known_bad(tx: pd.DataFrame, path: Path | None = None) -> KnownBadList:
    """The list for a feature table: <its lookups folder>/known_bad.csv unless a path is given.
    Every range is searched across all customers first (range_is_noise); a noisy range is
    refused and reported, never matched."""
    if path is None:
        d = tx.attrs.get("lookups_dir")
        path = (Path(d) if d else lookups_dir()) / FILE_NAME
    kept, refused = [], []
    for e in read_entries(path):
        if e.kind == IP_RANGE and range_is_noise(tx, e.value, set(e.case_customers)):
            n = len(range_customers(tx, e.value) - set(e.case_customers))
            refused.append((e, f"seen on {n} customers outside the source case: noise"))
        else:
            kept.append(e)
    return KnownBadList(kept, refused, str(path))


def _entries(tx: pd.DataFrame, entries) -> list[Entry]:
    return load_known_bad(tx).entries if entries is None else list(entries)


@dataclass(frozen=True)
class Match:
    kind: str
    entry: Entry

    @property
    def status(self) -> str:
        return self.entry.status

    def describe(self) -> str:
        what = "device" if self.kind == DEVICE else "IP range"
        tag = "pending known-bad" if self.entry.pending else "known-bad"
        return f"{tag} {what} {self.entry.value} (from {self.entry.source_case}, added {self.entry.added})"


def match(device_id, ip, at, entries: list[Entry]) -> Match | None:
    """Best active match for one transaction: a confirmed entry wins over a pending one, and a
    device match over a range match. An invalid device id or IP never matches (an ERROR value
    is not evidence)."""
    on = pd.Timestamp(at).date() if pd.notna(at) else None
    if on is None:
        return None
    dev = device_id.strip().upper() if isinstance(device_id, str) and device_id_format(device_id) != "unknown" else None
    try:
        addr = ipaddress.ip_address(str(ip).strip())
    except ValueError:
        addr = None
    for status in (CONFIRMED, PENDING):
        for e in entries:
            if e.status == status and e.kind == DEVICE and dev == e.value and e.active(on):
                return Match(DEVICE, e)
        for e in entries:
            if (e.status == status and e.kind == IP_RANGE and addr is not None
                    and addr in ipaddress.ip_network(e.value) and e.active(on)):
                return Match(IP_RANGE, e)
    return None


def add_known_bad(tx: pd.DataFrame, entries: list[Entry] | None = None) -> pd.DataFrame:
    """Copy of tx with known_bad ('device', 'ip_range' or ''), known_bad_status ('confirmed',
    'pending' or '') and known_bad_reason. entries=None loads the list for tx (load_known_bad).
    Rows with an invalid key never match. Needs device_id, ip_address, time."""
    entries = _entries(tx, entries)
    out = tx.copy()
    key_ok = out["key_valid"] if "key_valid" in out else pd.Series(True, index=out.index)
    hits = [match(d, ip, t, entries) if ok else None
            for d, ip, t, ok in zip(out["device_id"], out["ip_address"], out["time"], key_ok)]
    out["known_bad"] = [m.kind if m else "" for m in hits]
    out["known_bad_status"] = [m.status if m else "" for m in hits]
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


def effectiveness(tx: pd.DataFrame, entries: list[Entry] | None = None) -> pd.DataFrame:
    """Weekly check per entry: matches, and how many were later confirmed fraud (here: the
    Part 1 verdicts). An entry whose matches are mostly legit should be removed."""
    entries = _entries(tx, entries)
    t = add_known_bad(tx, entries)
    rows = []
    for e in entries:
        hit = t[t["known_bad_reason"].str.contains(e.value, regex=False)]
        v = [verdict(i) for i in hit["transaction_id"]]
        rows.append({"kind": e.kind, "value": e.value, "status": e.status, "added": e.added, "review_by": e.review_by,
                     "matches": len(hit), "fraud": v.count("fraud"), "cant_tell": v.count("can't tell"),
                     "legit": v.count("legit"), "unlabelled": v.count(None),
                     "txns": [int(i) for i in hit["transaction_id"].dropna()]})
    return pd.DataFrame(rows)
