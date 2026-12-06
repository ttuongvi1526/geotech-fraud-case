"""Rule B replay on transaction data, and routing of alerts into review tiers.

Every signal that fires is collected (fired_signals). The row's tier, which sets queue
priority, is the highest priority among them; its action is the strongest among them
(block > hold > review > step-up > shadow), chosen independently. Example: #20 fires Rule B
(tier 2, review) and the card-test cash-out (tier 3, block), so it is blocked at tier 2.

Tiers (highest priority first):
  1  known-bad device              -> block and review
     A and B                       -> manual review, top of queue
  2  known-bad IP range            -> manual review
     B                             -> manual review
  3  pending known-bad entry       -> manual review (the source case is not confirmed yet)
     card-testing burst            -> manual review; real-time hold at early warning
     card-testing cash-out         -> block and review
     new-device drain (drain.py)   -> hold and review, once drain_live; shadow until then
                                      (in shadow it does not change the row's tier)
  4  A + new device + (first purchase at vendor or amount >= 2x the median of the
     customer's earlier transactions), not B
                                   -> shadow until it passes TIER4 go-live criteria,
                                      then targeted step-up (never a freeze)
  5  A alone                       -> shadow log only
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

RULE_B_MULTIPLIER = 3.0
TIER4_AMOUNT_VS_MEDIAN = 2.0

# Tier 4 goes live only if shadow data shows it is worth the friction.
TIER4_MIN_SHADOW_DAYS = 14
TIER4_MIN_PRECISION = 0.20      # 2x Rule A's 10%, measured on an investigated sample
TIER4_MAX_DAILY_VOLUME = 500    # 1% of daily transactions


def rule_b_replay(tx: pd.DataFrame, multiplier: float = RULE_B_MULTIPLIER) -> pd.DataFrame:
    """New device + first purchase at this vendor + amount > multiplier x the average of
    the customer's PRIOR transactions. A first transaction has no average, so it can't fire."""
    out = tx.sort_values(["customer", "time", "transaction_id"]).copy()
    out["prior_avg_vnd"] = out.groupby("customer")["amount_vnd"].transform(lambda s: s.shift().expanding().mean())
    out["first_at_vendor"] = ~out.duplicated(["customer", "vendor"])
    out["amount_vs_prior_avg"] = (out["amount_vnd"] / out["prior_avg_vnd"]).round(2)
    # Real-time routing may only use the past: median of the customer's earlier transactions.
    out["prior_median_vnd"] = out.groupby("customer")["amount_vnd"].transform(lambda s: s.shift().expanding().median())
    out["amount_vs_prior_median"] = (out["amount_vnd"] / out["prior_median_vnd"]).round(2)
    new_device = ~out["is_usual_device"].astype("boolean").fillna(False)
    out["rule_b"] = (new_device & out["first_at_vendor"] & out["amount_vs_prior_avg"].gt(multiplier)).astype(bool)
    # The clean baseline has ONE definition, evidence.analysis.add_amount_baseline: the median of
    # the customer's earlier clean-profile rows (usual device, home city, no data issue), with
    # n_clean_prior rows behind it. Part 1 screening and this counterfactual read the same columns,
    # so the two parts can never report different ratios for the same row.
    if "clean_prior_median_vnd" in out:
        ratio = out["amount_vnd"] / out["clean_prior_median_vnd"]
        # Counterfactual only (not routed): Rule B against the clean baseline. On the case data it
        # still misses every Thao fraud row, because the ring stayed at or below 3x her one clean
        # purchase, and it would fire on the undecided #6, #7 and #9.
        out["rule_b_clean"] = (new_device & out["first_at_vendor"] & ratio.gt(multiplier)).astype(bool)
    return out.sort_values("transaction_id")


def rule_a_replay(tx: pd.DataFrame) -> pd.DataFrame:
    """Rule A (IP country != GPS country) with the registry country as the IP country.

    rule_a_note says why the rule could not be evaluated (invalid IP, IP not in the
    snapshot, invalid location, no reference place), so a new row outside the hand-built
    lookups reads as "not judged", never as "silent".

    Needs the evidence context columns ip_registry_country and gps_country. rule_a is
    <NA> when either side is unknown (invalid IP, IP not in the snapshot, invalid or
    unmatched location such as open ocean). The registry country is a coarse proxy:
    a CDN or VPN exit is registered in one country and used from another.
    """
    out = tx.copy()
    ip_cc, gps_cc = out["ip_registry_country"], out["gps_country"]
    known = ip_cc.notna() & gps_cc.notna()
    out["rule_a"] = pd.array([bool(a != g) if k else pd.NA for a, g, k in zip(ip_cc, gps_cc, known)],
                             dtype="boolean")
    out["rule_a_note"] = [_unknown_note(r) if not k else "" for (_, r), k in zip(out.iterrows(), known)]
    return out


def _unknown_note(r) -> str:
    parts = []
    if pd.isna(r["ip_registry_country"]):
        parts.append("IP " + str(r.get("ip_lookup", "unknown")))
    if pd.isna(r["gps_country"]):
        parts.append("GPS " + str(r.get("gps_lookup", "unknown")))
    return "; ".join(parts)


# Action strength, strongest first. The tier sets queue priority; the action is the strongest
# among all signals that fired. The two are chosen independently, so a row that is tier 2 by
# Rule B and also a confirmed card-test cash-out is blocked, and sits at tier 2 in the queue.
ACTION_STRENGTH = ("block", "hold", "review", "step-up", "shadow")


@dataclass(frozen=True)
class Signal:
    name: str
    tier: int
    action: str
    strength: str          # one of ACTION_STRENGTH


@dataclass(frozen=True)
class Route:
    tier: int | None
    action: str
    signals: tuple = ()    # names of every signal that fired, highest priority first

    @property
    def others(self) -> tuple:
        """Signals that fired besides the one whose action was taken."""
        return self.signals[1:] if self.signals else ()


def fired_signals(rule_a: bool | None, rule_b: bool, card_test_stage: str, new_device: bool,
                  first_at_vendor: bool, amount_vs_median: float, tier4_live: bool = False,
                  known_bad: str = "", drain: bool = False, drain_live: bool = False,
                  known_bad_status: str = "confirmed") -> list[Signal]:
    """Every routing signal that fires on one transaction, each with its own tier and action."""
    out = []
    pending = known_bad_status == "pending"
    if known_bad == "device" and not pending:
        out.append(Signal("known-bad device", 1, "block and review (known-bad device)", "block"))
    if known_bad == "ip_range" and not pending:
        out.append(Signal("known-bad IP range", 2, "manual review (known-bad IP range)", "review"))
    if known_bad and pending:
        what = "device" if known_bad == "device" else "IP range"
        out.append(Signal(f"pending known-bad {what}", 3, f"manual review (pending known-bad {what})", "review"))
    a = bool(rule_a)
    if a and rule_b:
        out.append(Signal("Rule A and B", 1, "manual review (priority)", "review"))
    elif rule_b:
        out.append(Signal("Rule B", 2, "manual review", "review"))
    if card_test_stage == "cashout":
        out.append(Signal("card-test cash-out", 3, "block and review (card-test cash-out)", "block"))
    elif card_test_stage:
        out.append(Signal("card-test burst", 3, "manual review; hold further charges", "hold"))
    if drain and drain_live:
        out.append(Signal("new-device drain", 3, "hold and review (new-device drain)", "hold"))
    if a and new_device and (first_at_vendor or amount_vs_median >= TIER4_AMOUNT_VS_MEDIAN):
        out.append(Signal("tier 4" if tier4_live else "tier 4 (shadow)", 4, "step-up (OTP/3DS)" if tier4_live else "shadow: would step-up",
                          "step-up" if tier4_live else "shadow"))
    elif a:
        out.append(Signal("Rule A", 5, "shadow log", "shadow"))
    return out


def route_alert(rule_a: bool | None, rule_b: bool, card_test_stage: str, new_device: bool,
                first_at_vendor: bool, amount_vs_median: float, tier4_live: bool = False,
                known_bad: str = "", drain: bool = False, drain_live: bool = False,
                known_bad_status: str = "confirmed") -> Route:
    """Route one transaction: the highest queue priority (lowest tier) among the signals that
    fired, and independently the strongest action among them. rule_a=None means Rule A could
    not be evaluated. known_bad is 'device', 'ip_range' or '' (detection.known_bad), with
    known_bad_status 'confirmed' or 'pending'."""
    sig = fired_signals(rule_a, rule_b, card_test_stage, new_device, first_at_vendor, amount_vs_median,
                        tier4_live, known_bad, drain, drain_live, known_bad_status)
    if not sig:
        return Route(None, "none")
    tier = min(s.tier for s in sig)
    top = min(sig, key=lambda s: (ACTION_STRENGTH.index(s.strength), s.tier))
    names = [top.name] + [s.name for s in sorted(sig, key=lambda s: s.tier) if s is not top]
    return Route(tier, top.action, tuple(names))


def tier4_ready(shadow_days: int, precision: float, daily_volume: float) -> bool:
    return (shadow_days >= TIER4_MIN_SHADOW_DAYS and precision >= TIER4_MIN_PRECISION
            and daily_volume <= TIER4_MAX_DAILY_VOLUME)
