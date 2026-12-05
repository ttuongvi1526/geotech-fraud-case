"""Aggregate metrics for Rule A and Rule B against daily volume and review capacity.

Inputs are the daily averages from the brief. "Confirmed fraud" is report-based, so
every recall here is recall on *reported* fraud (see docs/2_detection_design.md).
"""
from __future__ import annotations

from dataclasses import dataclass

DAILY_TX = 50_000
DAILY_FRAUD = 200
REVIEW_CAPACITY = 300


@dataclass(frozen=True)
class Rule:
    name: str
    flagged: int
    fraud_caught: int

    def __post_init__(self):
        if self.flagged <= 0 or not 0 <= self.fraud_caught <= self.flagged:
            raise ValueError(f"rule {self.name}: need flagged > 0 and 0 <= fraud_caught <= flagged")


RULE_A = Rule("A", flagged=1_500, fraud_caught=150)
RULE_B = Rule("B", flagged=250, fraud_caught=90)


def precision(rule: Rule) -> float:
    return rule.fraud_caught / rule.flagged


def recall(rule: Rule, total_fraud: int = DAILY_FRAUD) -> float:
    return rule.fraud_caught / total_fraud


def lift(rule: Rule, daily_tx: int = DAILY_TX, total_fraud: int = DAILY_FRAUD) -> float:
    """How many times better than reviewing at random."""
    return precision(rule) / (total_fraud / daily_tx)


def reviewed_recall(rule: Rule, capacity: int = REVIEW_CAPACITY, total_fraud: int = DAILY_FRAUD) -> float:
    """Recall if analysts review `capacity` flags picked at random from the rule's queue."""
    reviewed = min(capacity, rule.flagged)
    return reviewed * precision(rule) / total_fraud


def overlap_fraud_bounds(a: Rule, b: Rule, total_fraud: int = DAILY_FRAUD) -> tuple[int, int]:
    """Min/max fraud caught by BOTH rules. Neither rule can catch more fraud than exists,
    so the overlap is at least a + b - total."""
    return max(0, a.fraud_caught + b.fraud_caught - total_fraud), min(a.fraud_caught, b.fraud_caught)


def union_recall_bounds(a: Rule, b: Rule, total_fraud: int = DAILY_FRAUD) -> tuple[float, float]:
    lo_overlap, hi_overlap = overlap_fraud_bounds(a, b, total_fraud)
    return (a.fraud_caught + b.fraud_caught - hi_overlap) / total_fraud, \
           (a.fraud_caught + b.fraud_caught - lo_overlap) / total_fraud


def a_only_precision_bounds(a: Rule, b: Rule, total_fraud: int = DAILY_FRAUD) -> tuple[float, float]:
    """Precision of A's flags that B did NOT flag.

    Flags in A∩B lie between the overlapping fraud (o) and o + B's non-fraud flags.
    Worst case: largest fraud overlap, fewest shared flags. Best case: smallest fraud
    overlap, most shared flags.
    """
    lo_o, hi_o = overlap_fraud_bounds(a, b, total_fraud)
    b_clean = b.flagged - b.fraud_caught
    worst = (a.fraud_caught - hi_o) / (a.flagged - hi_o)
    best = (a.fraud_caught - lo_o) / (a.flagged - min(b.flagged, lo_o + b_clean))
    return worst, best


def tiered_manual_yield(a: Rule, b: Rule, spare_slots: int, total_fraud: int = DAILY_FRAUD) -> tuple[float, float]:
    """Fraud per day if analysts review all of B and spend `spare_slots` on A-only flags."""
    p_lo, p_hi = a_only_precision_bounds(a, b, total_fraud)
    return b.fraud_caught + spare_slots * p_lo, b.fraud_caught + spare_slots * p_hi


def summary_lines() -> list[str]:
    base = DAILY_FRAUD / DAILY_TX
    lines = [
        f"Base rate: {DAILY_FRAUD}/{DAILY_TX:,} = {base:.1%} | review capacity {REVIEW_CAPACITY}/day",
        "",
        f"{'Rule':<5}{'Flags':>7}{'Fraud':>7}{'Precision':>11}{'Recall':>8}{'Lift':>7}"
        f"{'Load vs cap':>13}{'Recall @300 random':>20}",
    ]
    for r in (RULE_A, RULE_B):
        lines.append(
            f"{r.name:<5}{r.flagged:>7,}{r.fraud_caught:>7}{precision(r):>11.0%}{recall(r):>8.0%}"
            f"{lift(r):>6.0f}x{r.flagged / REVIEW_CAPACITY:>12.1f}x{reviewed_recall(r):>20.0%}"
        )
    lo_o, hi_o = overlap_fraud_bounds(RULE_A, RULE_B)
    u_lo, u_hi = union_recall_bounds(RULE_A, RULE_B)
    p_lo, p_hi = a_only_precision_bounds(RULE_A, RULE_B)
    spare = REVIEW_CAPACITY - RULE_B.flagged
    y_lo, y_hi = tiered_manual_yield(RULE_A, RULE_B, spare)
    lines += [
        "",
        f"Fraud caught by both A and B: {lo_o}-{hi_o}/day (150 + 90 > 200, so at least {lo_o} overlap)",
        f"Union recall (A or B): {u_lo:.0%}-{u_hi:.0%}, but the union is {RULE_A.flagged:,}-"
        f"{RULE_A.flagged + RULE_B.flagged:,} flags/day",
        f"A-only precision (A not B): {p_lo:.1%}-{p_hi:.1%}",
        f"Review all of B + {spare} A-only flags: {y_lo:.0f}-{y_hi:.0f} fraud/day "
        f"(recall {y_lo / DAILY_FRAUD:.0%}-{y_hi / DAILY_FRAUD:.0%}) vs B alone {RULE_B.fraud_caught}",
    ]
    return lines
