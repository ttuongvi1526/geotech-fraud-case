"""The agent's five read-only tools, as thin wrappers around the tested Part 1-2 modules.

Every tool follows one contract (docs/3_agent_design.md section 3.3):
  - deterministic, and built on unit-tested code;
  - missing data comes back as status "unknown" with a reason, never a plausible default;
  - every result carries its source and an as-of date;
  - ERROR and WARNING flags travel with the value they describe (`flags`, keyed by field
    path), never silently "fixed";
  - read-only.

A ToolResult's `data` is plain JSON-like data, so the grounding checker can address any value
by a dotted path such as "lookup_entity_links.n_accounts" or "detect_patterns.travel_pairs.0.pair".
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from fraudcase.detection.report import detection_table
from fraudcase.evidence.analysis import REPO, build, location_warning_sides, lookups_of
from fraudcase.evidence.verdicts import DISPUTES

SAME_SESSION = pd.Timedelta(minutes=60)
LOCATION_FIELDS = ("place", "local_time", "country", "distance_km", "speed_kmh")


@dataclass
class ToolResult:
    call_id: int
    tool: str
    args: dict
    ok: bool
    source: str
    as_of: str
    data: dict
    flags: dict = field(default_factory=dict)    # field path -> "ERROR ..." / "WARNING ..."
    error: str = ""


def _num(x):
    if x is None or (isinstance(x, float) and x != x) or x is pd.NA or x is pd.NaT:
        return None
    if hasattr(x, "item"):
        x = x.item()
    return round(x, 2) if isinstance(x, float) else x


def _time(t) -> str | None:
    return None if pd.isna(t) else f"{pd.Timestamp(t):%Y-%m-%d %H:%M}"


def _fields(text: str) -> list[str]:
    return [p.strip() for p in str(text).split(";") if p.strip()]


class CaseTools:
    """All five tools over one data folder. Each call gets the next call id."""

    def __init__(self, data_dir: Path = REPO / "data"):
        self.data_dir = Path(data_dir)
        self.df = build(self.data_dir)
        self.t = detection_table(self.df)
        self.lookups = lookups_of(self.df)
        self.calls: list[ToolResult] = []
        self._as_of = _time(self.df["time"].max()) or "n/a"
        self._source = f"{self.data_dir.name}/transactions.csv, customers.csv"

    # ------------------------------------------------------------------ helpers

    def _record(self, tool: str, args: dict, data: dict, flags=None, source=None, as_of=None,
                ok=True, error="") -> ToolResult:
        r = ToolResult(len(self.calls) + 1, tool, args, ok, source or self._source, as_of or self._as_of,
                       data, flags or {}, error)
        self.calls.append(r)
        return r

    def _row(self, txn_id: int) -> pd.Series | None:
        hit = self.t[self.t["transaction_id"] == txn_id]
        return hit.iloc[0] if len(hit) == 1 else None

    def _fail(self, tool: str, args: dict, reason: str) -> ToolResult:
        return self._record(tool, args, {"status": "unknown", "reason": reason}, ok=False, error=reason)

    # ------------------------------------------------------------------ 1. context

    def get_transaction_context(self, txn_id: int) -> ToolResult:
        args = {"txn_id": txn_id}
        r = self._row(txn_id)
        if r is None:
            return self._fail("get_transaction_context", args, f"transaction {txn_id} not found or not unique")
        cust = r["customer"]
        mine = self.t[self.t["customer"] == cust]
        same = mine[(mine["transaction_id"] != txn_id) & ((mine["time"] - r["time"]).abs() <= SAME_SESSION)]
        disputes = DISPUTES.get(cust, [])
        flags = {}
        for f in _fields(r["dq_errors"]):
            name = f.split(":")[0].replace("ERROR ", "").strip()
            flags[f"transaction.{name}"] = f
        for f in _fields(r["dq_warnings"]):
            name = f.split(":")[0].replace("WARNING ", "").strip()
            flags.setdefault(f"transaction.{name}", f)
        data = {
            "transaction": {"id": int(txn_id), "customer": cust, "time_gmt7": _time(r["time"]),
                            "amount_vnd": _num(r["amount_vnd"]), "vendor": r["vendor"],
                            "ip_address": r["ip_address"], "device_id": r["device_id"],
                            "latitude": None if pd.isna(r["latitude"]) else float(r["latitude"]),
                            "longitude": None if pd.isna(r["longitude"]) else float(r["longitude"])},
            "profile": {"home": r["home"], "usual_device": r["usual_device"]},
            "is_usual_device": bool(r["is_usual_device"]),
            "in_home_city": bool(r["in_home_city"]) if pd.notna(r["in_home_city"]) else None,
            "history": {"clean_prior_median_vnd": _num(r["clean_prior_median_vnd"]),
                        "n_clean_prior": int(r["n_clean_prior"]),
                        "amount_vs_clean_prior_median": _num(r["amount_vs_clean_prior_median"]),
                        "first_at_vendor": bool(r["first_at_vendor"])},
            "disputes": disputes,
            "prior_disputes": len([d for d in disputes if d < txn_id]),
            "same_session": [int(x) for x in same["transaction_id"]],
            "dq": {"errors": _fields(r["dq_errors"]), "warnings": _fields(r["dq_warnings"])},
        }
        return self._record("get_transaction_context", args, data, flags)

    # ------------------------------------------------------------------ 2. geo and time

    def geo_time(self, txn_id: int) -> ToolResult:
        args = {"txn_id": txn_id}
        r = self._row(txn_id)
        if r is None:
            return self._fail("geo_time", args, f"transaction {txn_id} not found or not unique")
        if not r["location_valid"]:
            data = {"status": "unknown", "reason": "invalid location (ERROR)"}
            return self._record("geo_time", args, data, {f: "ERROR location invalid" for f in LOCATION_FIELDS})
        warn = [w for w in _fields(r["dq_warnings"]) if w.startswith("WARNING location")]
        point, metres = None, None
        if warn:
            # "WARNING location: 97 m from the White House, Washington DC: possible default ..."
            body = warn[0].split(":", 1)[1].strip()
            metres = int(body.split(" m from ")[0])
            point = body.split(" m from ")[1].split(":")[0].strip()
        speed_ok = r["speed_band"] not in ("n/a (first txn)",) and not str(r["speed_band"]).startswith("n/a")
        data = {
            "place": r["place_estimate"] if isinstance(r["place_estimate"], str) else None,
            "place_match_km": _num(r["place_match_km"]),
            "country": r["gps_country"] if isinstance(r["gps_country"], str) else None,
            "local_time": r["local_time_est"] if isinstance(r["local_time_est"], str) else None,
            "local_time_basis": r["local_time_basis"],
            "location_warning_point": point,
            "location_warning_m": metres,
            "previous_txn": _num(r["prev_ref_txn"]) if speed_ok else None,
            "distance_km": _num(r["distance_km"]) if speed_ok else None,
            "speed_kmh": _num(r["speed_kmh"]) if speed_ok else None,
            "speed_band": r["speed_band"],
        }
        flags = {f: warn[0] for f in LOCATION_FIELDS} if warn else {}
        if data["country"] is None:
            data["country_status"] = "unknown: " + str(r["gps_lookup"])
        return self._record("geo_time", args, data, flags)

    # ------------------------------------------------------------------ 3. entity links

    def lookup_entity_links(self, kind: str, value: str) -> ToolResult:
        args = {"kind": kind, "value": value}
        col, valid = {"device": ("device_id", "device_valid"), "ip": ("ip_address", "ip_valid"),
                      "ip24": ("ip_prefix24", "ip_valid")}.get(kind, (None, None))
        if col is None:
            return self._fail("lookup_entity_links", args, f"unknown entity kind {kind!r}")
        ok = self.t[valid] & self.t["key_valid"]
        key = value.upper() if kind == "device" else value.removesuffix(".x")
        hit = self.t[ok & (self.t[col] == key)].sort_values("time")
        data = {"entity": value, "kind": kind,
                "transactions": [int(x) for x in hit["transaction_id"]],
                "accounts": sorted(set(hit["customer"])),
                "n_accounts": int(hit["customer"].nunique()),
                "n_transactions": len(hit),
                "first_seen": _time(hit["time"].min()) if len(hit) else None,
                "last_seen": _time(hit["time"].max()) if len(hit) else None}
        return self._record("lookup_entity_links", args, data)

    # ------------------------------------------------------------------ 4. IP intelligence

    def ip_intel(self, ip: str, txn_date: str | None = None) -> ToolResult:
        args = {"ip": ip, "txn_date": txn_date}
        info = self.lookups.ip_intel(ip, as_of=txn_date)
        if info is None:
            from fraudcase.evidence.data_quality import check_ip
            bad = [str(i) for i in check_ip(ip) if i.severity == "ERROR"]
            reason = bad[0] if bad else "not in the registry snapshot"
            flags = {"holder": bad[0]} if bad else {}
            return self._record("ip_intel", args, {"status": "unknown", "reason": reason}, flags,
                                source="registry snapshot (data/lookups/ip_registry.csv)")
        data = {"holder": info.holder, "kind": info.kind, "registry_country": info.registry_country,
                "is_vpn": info.is_vpn, "is_hosting": info.is_hosting, "stale": info.stale,
                "as_of": str(info.as_of)}
        return self._record("ip_intel", args, data, source=info.source, as_of=str(info.as_of))

    # ------------------------------------------------------------------ 5. patterns

    def detect_patterns(self, customer: str, txn_id: int) -> ToolResult:
        args = {"customer": customer, "txn_id": txn_id}
        r = self._row(txn_id)
        if r is None:
            return self._fail("detect_patterns", args, f"transaction {txn_id} not found or not unique")
        mine = self.t[self.t["customer"] == customer]
        card = {"stage": r["card_test_stage"], "burst": r["card_test_burst"], "burst_members": [],
                "alert_txn": None, "minutes_after_warning": None}
        burst_id = r["card_test_burst"]
        if not burst_id:      # a same-session burst on this customer still counts as related
            near = mine[(mine["card_test_burst"] != "") & ((mine["time"] - r["time"]).abs() <= SAME_SESSION)]
            burst_id = near["card_test_burst"].iloc[0] if len(near) else ""
        if burst_id:
            g = self.t[self.t["card_test_burst"] == burst_id]
            members = g[g["card_test_stage"] == "test_burst"]
            alert = g[g["card_test_alert"]]
            card["burst"] = burst_id
            card["burst_members"] = [int(x) for x in members["transaction_id"]]
            if len(alert):
                card["alert_txn"] = int(alert["transaction_id"].iloc[0])
                if r["card_test_stage"] == "cashout":
                    card["minutes_after_warning"] = int((r["time"] - alert["time"].iloc[0]).total_seconds() // 60)
        pairs = []
        for _, x in mine[mine["speed_band"] == "IMPOSSIBLE"].iterrows():
            pair = [int(x["prev_ref_txn"]), int(x["transaction_id"])]
            if txn_id in pair:
                pairs.append({"pair": pair, "speed_kmh": _num(x["speed_kmh"]),
                              "location_warning_on": [int(i) for i in location_warning_sides(self.df, x)]})
        data = {"card_test": card, "travel_pairs": pairs,
                "drain": {"flag": bool(r["drain_flag"]), "reason": r["drain_reason"]},
                "known_bad": {"kind": r["known_bad"], "status": r["known_bad_status"],
                              "reason": r["known_bad_reason"]},
                "routing": {"tier": _num(r["tier"]) if pd.notna(r["tier"]) else None,
                            "action": r["tier_action"],
                            "signals": [x for x in r["tier_signals"].split("; ") if x]}}
        return self._record("detect_patterns", args, data)


def first_pass(tools: CaseTools, txn_id: int) -> list[ToolResult]:
    """The orchestrator's fixed first pass: all five tools, in order, before any drafting."""
    ctx = tools.get_transaction_context(txn_id)
    if not ctx.ok:
        return [ctx]
    tr = ctx.data["transaction"]
    out = [ctx, tools.geo_time(txn_id),
           tools.lookup_entity_links("device", tr["device_id"]),
           tools.ip_intel(tr["ip_address"], (tr["time_gmt7"] or "")[:10] or None),
           tools.detect_patterns(tr["customer"], txn_id)]
    return out
