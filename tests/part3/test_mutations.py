"""Mutation test: every single-element change to a passing summary (#20, and #21 / #13 for verdict
flips) must be rejected."""
import pytest

from fraudcase.agent.mutations import MUTATIONS, mutation_lines, run_mutations
from fraudcase.agent.tools import CaseTools
from fraudcase.evidence.analysis import REPO


@pytest.fixture(scope="module")
def results():
    return run_mutations(CaseTools(REPO / "data"))


def test_every_mutation_is_rejected(results):
    missed = [(r.kind, r.description) for r in results if not r.caught]
    assert not missed, missed


def test_wording_only_changes_are_caught_by_the_wording_check(results):
    """These change the text and nothing else: before the wording check they all passed."""
    wording = [r for r in results if r.kind in ("number in text", "IP", "device id", "transaction", "time",
                                                "time zone", "type word", "extra sentence")]
    assert len(wording) >= 15 and all(2 in r.checks for r in wording)
    absolute = [r for r in results if r.kind == "absolute word"]
    assert absolute and all(4 in r.checks for r in absolute)


def test_mutations_cover_every_kind_the_check_claims_to_catch(results):
    kinds = {k for k, _, _ in MUTATIONS}
    assert kinds >= {"number in text", "value", "IP", "device id", "transaction", "time", "time zone", "date",
                     "absolute word", "type word", "extra sentence", "citation", "stale source", "confidence",
                     "verdict", "action", "completeness", "verdict flip", "routing signal"}
    assert mutation_lines(results)[-1] == f"{len(MUTATIONS)}/{len(MUTATIONS)} mutations rejected"


def test_verdict_flips_are_caught_only_by_the_verdict_checks(results):
    """Each flip keeps every claim true and the confidence and actions allowed: before check 9
    (and the needs_human reason) these all passed."""
    flips = {r.description: r.checks for r in results if r.kind == "verdict flip"}
    assert len(flips) >= 7
    assert all(c == [9] for d, c in flips.items() if "needs_human" not in d)
    assert all(c == [6] for d, c in flips.items() if "needs_human" in d)
    assert any(d.startswith("#21:") for d in flips) and any(d.startswith("#13:") for d in flips)


def test_dropping_a_signal_line_is_caught_by_completeness(results):
    signal = [r for r in results if r.kind == "routing signal"]
    assert len(signal) == 2 and all(r.checks == [8] and "routing signal" in r.note for r in signal)
