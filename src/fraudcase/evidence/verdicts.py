"""Part 1 verdicts as data, so later parts can measure against them.

The reasoning behind each verdict is in docs/1_evidence_analysis.md (section 1.4) and
docs/1_appendix.md (Appendix 1A). The code does not derive them: they are an analyst's
judgment, recorded here so the detection report can count what each signal catches and
the agent's regression cases can compare against them.
"""
from __future__ import annotations

FRAUD, CANT_TELL, LEGIT = "fraud", "can't tell", "legit"

# transaction_id -> (verdict, confidence)
VERDICTS: dict[int, tuple[str, str]] = {
    1: (LEGIT, "High"),
    2: (FRAUD, "High"),
    3: (FRAUD, "Medium"),
    4: (CANT_TELL, "Low"),
    5: (FRAUD, "Medium"),
    6: (CANT_TELL, "Low"),
    7: (CANT_TELL, "Low"),
    8: (FRAUD, "High"),
    9: (CANT_TELL, "Low"),
    10: (FRAUD, "Medium"),
    11: (LEGIT, "High"),
    12: (LEGIT, "High"),
    13: (LEGIT, "Medium"),
    14: (LEGIT, "High"),
    15: (CANT_TELL, "Low"),
    16: (LEGIT, "High"),
    17: (FRAUD, "High"),
    18: (FRAUD, "High"),
    19: (FRAUD, "High"),
    20: (FRAUD, "High"),
    21: (LEGIT, "High"),
}

# Disputes on record (the brief: Lan disputed #20 only; Thao's complaint names no transaction).
DISPUTES: dict[str, list[int]] = {"Thao": [], "Minh": [], "Lan": [20]}


def verdict(txn_id) -> str | None:
    """Part 1 verdict for a case row, or None for a row outside the case data."""
    try:
        return VERDICTS[int(txn_id)][0]
    except (KeyError, TypeError, ValueError):
        return None
