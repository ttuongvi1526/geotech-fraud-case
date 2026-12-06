"""The text the analyst reads, generated from tool values: the model's own wording is never shown.

Each evidence or context claim is rendered by a template over the value its cited tool call
returned, keyed by the claim's field. A field without a template of its own gets the generic
form "<field>: <value>". Actions are rendered from the allow-listed action value, not from the
model's sentence. So whatever the model wrote in `text`, the analyst sees only what the tool
returned, and `text` stays in the audit log next to it.
"""
from __future__ import annotations

import re
from typing import Callable

from fraudcase.agent.claims import Claim
from fraudcase.agent.tools import ToolResult


def _get(data, path: str, default=None):
    cur = data
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return default
    return cur


def fmt(v) -> str:
    """One value as the analyst reads it."""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if v is None:
        return "unknown"
    if isinstance(v, int):
        return f"{v:,}"
    if isinstance(v, float):
        return f"{v:,.2f}".rstrip("0").rstrip(".")
    if isinstance(v, list):
        return ", ".join(fmt(x) for x in v) or "none"
    return str(v)


def txns(ids) -> str:
    return ", ".join(f"#{i}" for i in ids or []) or "none"


def _plural(n, word: str) -> str:
    return f"{fmt(n)} {word}" + ("" if n == 1 else "s")


# field -> template(value, cited call). Values come from the claim, which the checker has
# already matched against the same call, so the two always agree when a claim is rendered.
Template = Callable[[object, ToolResult], str]

TEMPLATES: dict[str, Template] = {
    "lookup_entity_links.n_accounts": lambda v, r: (
        f"{r.data['kind']} {r.data['entity']} appears on {_plural(v, 'account')}"
        f" ({', '.join(r.data['accounts'])}): transactions {txns(r.data['transactions'])}"),
    "lookup_entity_links.n_transactions": lambda v, r: (
        f"{r.data['kind']} {r.data['entity']} appears on {_plural(v, 'transaction')}: {txns(r.data['transactions'])}"),
    "detect_patterns.card_test.burst_members": lambda v, r: (
        f"card-testing burst {txns(v)}; early warning at #{_get(r.data, 'card_test.alert_txn')}"),
    "detect_patterns.card_test.minutes_after_warning": lambda v, r: (
        f"#{r.args['txn_id']} is the cash-out, {fmt(v)} min after the card-testing warning at"
        f" #{_get(r.data, 'card_test.alert_txn')}"),
    "detect_patterns.card_test.stage": lambda v, r: f"card-testing stage of #{r.args['txn_id']}: {fmt(v) or 'none'}",
    "get_transaction_context.is_usual_device": lambda v, r: (
        f"device {_get(r.data, 'transaction.device_id')} is {'' if v else 'not '}the customer's usual device"
        f" ({_get(r.data, 'profile.usual_device')})"),
    "get_transaction_context.in_home_city": lambda v, r: (
        f"location is {'' if v else 'not '}in the customer's home city ({_get(r.data, 'profile.home')})"),
    "get_transaction_context.history.amount_vs_clean_prior_median": lambda v, r: (
        f"amount {fmt(_get(r.data, 'transaction.amount_vnd'))} VND = {fmt(v)}x the median of"
        f" {_plural(_get(r.data, 'history.n_clean_prior'), 'earlier clean row')}"
        + (" (thin history)" if (_get(r.data, 'history.n_clean_prior') or 0) < 3 else "")),
    "get_transaction_context.history.first_at_vendor": lambda v, r: (
        f"{'first' if v else 'not the first'} purchase at {_get(r.data, 'transaction.vendor')}"),
    "get_transaction_context.prior_disputes": lambda v, r: f"{_plural(v, 'dispute')} before this transaction",
    "get_transaction_context.transaction.ip_address": lambda v, r: f"IP {fmt(v)}",
    "get_transaction_context.transaction.device_id": lambda v, r: f"device {fmt(v)}",
    "get_transaction_context.transaction.amount_vnd": lambda v, r: f"amount {fmt(v)} VND",
    "geo_time.location_warning_m": lambda v, r: (
        f"coordinates {fmt(v)} m from {r.data.get('location_warning_point')}: WARNING, possible default"
        " or spoofed point"),
    "geo_time.local_time": lambda v, r: (
        f"local time {fmt(v)} ({r.data.get('local_time_basis')})"
        + (", only if the coordinates are genuine (location WARNING)" if r.flags.get("local_time") else "")),
    "geo_time.place": lambda v, r: f"the record's coordinates are near {fmt(v)}",
    "geo_time.speed_band": lambda v, r: (
        f"{r.data.get('place')}: {fmt(r.data.get('distance_km'))} km from #{r.data.get('previous_txn')}"
        f" at {fmt(r.data.get('speed_kmh'))} km/h ({fmt(v)})"),
    "geo_time.speed_kmh": lambda v, r: (
        f"{fmt(r.data.get('distance_km'))} km from #{r.data.get('previous_txn')} at {fmt(v)} km/h"
        f" ({r.data.get('speed_band')})"),
    "detect_patterns.drain.flag": lambda v, r: (
        f"new-device drain {'trips' if v else 'does not trip'}"
        + (f": {_get(r.data, 'drain.reason')}" if v else "") + " (shadow signal, precision not yet measured)"),
    "detect_patterns.known_bad.kind": lambda v, r: (
        f"known-bad list: {_get(r.data, 'known_bad.reason') or 'no match'}"),
    "detect_patterns.routing.signals": lambda v, r: (
        f"routing: tier {fmt(_get(r.data, 'routing.tier'))}, action {_get(r.data, 'routing.action')};"
        f" signals that fired: {fmt(v)}"),
    "ip_intel.holder": lambda v, r: (
        f"IP {r.args['ip']} holder: {fmt(v)} ({r.data.get('kind')}, registered in"
        f" {r.data.get('registry_country')}); registry snapshot as of {r.as_of}"
        + (", years after the transaction: the holder may have changed" if r.data.get("stale") else "")),
    "ip_intel.is_vpn": lambda v, r: f"IP {r.args['ip']} is {'' if v else 'not '}on the VPN list (as of {r.as_of})",
    "ip_intel.kind": lambda v, r: f"IP {r.args['ip']} type: {fmt(v)} (as of {r.as_of})",
}

_TRAVEL = re.compile(r"^detect_patterns\.travel_pairs\.(\d+)\.(\w+)$")


def _travel(c: Claim, r: ToolResult) -> str | None:
    m = _TRAVEL.match(c.field)
    if not m:
        return None
    pair = _get(r.data, f"travel_pairs.{m.group(1)}")
    if not pair:
        return None
    a, b = pair["pair"]
    text = f"#{a} -> #{b} at {fmt(pair['speed_kmh'])} km/h"
    warn = pair.get("location_warning_on") or []
    return text + (f"; the location WARNING is on {txns(warn)}: a location inconsistency, not travel"
                   if warn else "")


def render_claim(c: Claim, ref: ToolResult | None) -> str:
    """Analyst text for one evidence or context claim, from its cited tool call."""
    tpl = TEMPLATES.get(c.field)
    text = None
    if ref is not None:
        try:
            text = tpl(c.value, ref) if tpl else _travel(c, ref)
        except (KeyError, TypeError, IndexError):
            text = None
    if text is None:
        label = c.path.replace("_", " ").replace(".", " ") or c.field
        text = f"{label}: {fmt(c.value)}"
    return f"{text} | source: {c.field} (call {c.call_id})"


ACTION_TEXT = {
    "contact_customer": "contact the customer",
    "refund_after_confirmation": "confirm with the customer, then refund the disputed charges",
    "reissue_card": "reissue the card",
    "reset_credentials": "reset credentials",
    "block_device": "block the device",
    "block_device_all_accounts": "block the device on all accounts",
    "link_case": "link to the related case",
    "search_entities": "search all customers for the device and IP range",
    "hand_off": "hand off to an analyst",
}


def render_action(c: Claim) -> str:
    return ACTION_TEXT.get(str(c.value), str(c.value))
