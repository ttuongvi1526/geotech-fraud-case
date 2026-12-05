import pytest

from fraudcase.detection.rule_metrics import (
    RULE_A,
    RULE_B,
    Rule,
    a_only_precision_bounds,
    lift,
    overlap_fraud_bounds,
    precision,
    recall,
    reviewed_recall,
    tiered_manual_yield,
    union_recall_bounds,
)


def test_precision_recall_lift():
    assert precision(RULE_A) == pytest.approx(0.10)
    assert recall(RULE_A) == pytest.approx(0.75)
    assert precision(RULE_B) == pytest.approx(0.36)
    assert recall(RULE_B) == pytest.approx(0.45)
    assert lift(RULE_A) == pytest.approx(25)
    assert lift(RULE_B) == pytest.approx(90)


def test_capacity_cuts_rule_a_recall():
    assert reviewed_recall(RULE_A) == pytest.approx(0.15)   # 300 of 1,500 flags
    assert reviewed_recall(RULE_B) == pytest.approx(0.45)   # all 250 fit


def test_overlap_and_union_bounds():
    assert overlap_fraud_bounds(RULE_A, RULE_B) == (40, 90)
    assert union_recall_bounds(RULE_A, RULE_B) == (pytest.approx(0.75), pytest.approx(1.0))


def test_no_forced_overlap_when_rules_fit_inside_total():
    small = Rule("S", flagged=100, fraud_caught=20)
    assert overlap_fraud_bounds(small, RULE_B)[0] == 0


def test_a_only_precision_and_tiered_yield():
    lo, hi = a_only_precision_bounds(RULE_A, RULE_B)
    assert lo == pytest.approx(60 / 1410)
    assert hi == pytest.approx(110 / 1300)
    y_lo, y_hi = tiered_manual_yield(RULE_A, RULE_B, spare_slots=50)
    assert 92 <= y_lo <= y_hi <= 95


@pytest.mark.parametrize("flagged,fraud", [(0, 0), (10, 11), (10, -1)])
def test_invalid_rule_inputs_rejected(flagged, fraud):
    with pytest.raises(ValueError):
        Rule("X", flagged=flagged, fraud_caught=fraud)
