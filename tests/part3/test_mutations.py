"""Mutation test: every single-element change to the passing #20 summary must be rejected."""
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
                     "verdict", "action", "completeness"}
    assert mutation_lines(results)[-1] == f"{len(MUTATIONS)}/{len(MUTATIONS)} mutations rejected"
