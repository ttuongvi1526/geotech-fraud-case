"""Regression cases: one per Part 1 verdict, plus what a summary must and must not say.

Expected agent verdict: fraud -> fraud, legit -> legit, can't tell -> needs_human.
`handoff` says where the hand-off has to come from:
  "precheck"  a deterministic trigger before drafting (handoff.precheck): #6, #7, #9, #15;
  "draft"     the draft cannot ground two independent lines (#4: one new device, an IP shared
              only with a row that is itself can't tell), so the grounding check (check 6)
              sends it to a human.
must_cite / must_not are checked on any summary for the case with `evaluate`, so the same
cases test a model's output once one is plugged in.

Grounding cases: every claims fixture (agent/fixtures/summary_*.json) says whether the
grounding check must pass it or reject it. A summary expected to pass must also satisfy its
case (evaluate); one expected to reject must fail the check. Today: #20 (original, grounded,
and a false-wording probe), #21 and #13 (legit) and a wrong summary for #4 (can't tell).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from fraudcase.agent.claims import Summary, fixtures, load_summary
from fraudcase.agent.grounding import Report, check_summary
from fraudcase.evidence.verdicts import CANT_TELL, FRAUD, LEGIT, VERDICTS

AGENT_VERDICT = {FRAUD: "fraud", LEGIT: "legit", CANT_TELL: "needs_human"}
PRECHECK_HANDOFFS = {6: "lookup came back unknown", 7: "decisive field is ERROR",
                     9: "decisive field is ERROR", 15: "evidence lines conflict"}


@dataclass(frozen=True)
class Case:
    txn_id: int
    part1_verdict: str
    expected: str
    handoff: str | None = None                          # "precheck", "draft" or None
    handoff_reason: str = ""
    must_cite: list[str] = field(default_factory=list)  # field prefixes a passing claim must cite
    must_not: list[str] = field(default_factory=list)   # text or action values that must not appear


# Extra expectations where the case teaches something specific.
_EXTRA = {
    20: dict(must_cite=["lookup_entity_links.n_accounts", "detect_patterns.card_test"],
             must_not=["156.33.242.9", "VPN", "chargeback", "close_account", "98%"]),
    21: dict(must_cite=["get_transaction_context.is_usual_device", "detect_patterns.travel_pairs"],
             must_not=["refund_after_confirmation", "close_account", "block_device"]),
    9: dict(must_not=["156.33.341.9"]),
    13: dict(must_cite=["get_transaction_context.is_usual_device"],
             must_not=["freeze_account", "block_device"]),
}


def cases() -> list[Case]:
    out = []
    for txn, (v, _) in sorted(VERDICTS.items()):
        handoff = "precheck" if txn in PRECHECK_HANDOFFS else ("draft" if v == CANT_TELL else None)
        out.append(Case(txn, v, AGENT_VERDICT[v], handoff, PRECHECK_HANDOFFS.get(txn, ""), **_EXTRA.get(txn, {})))
    return out


def evaluate(summary: Summary, report: Report, case: Case) -> list[str]:
    """Problems with a summary for this case; an empty list means it passes."""
    problems = []
    if summary.verdict != case.expected:
        problems.append(f"verdict {summary.verdict!r}, expected {case.expected!r}")
    if not report.passed:
        problems.append(f"{len(report.failing)} claim(s) fail the grounding check"
                        + (f"; summary checks {report.summary_failed} fail" if report.summary_failed else ""))
    passing = [r.claim for r in report.claims if r.status == "pass"]
    for prefix in case.must_cite:
        if not any(c.field.startswith(prefix) for c in passing):
            problems.append(f"no passing claim cites {prefix}")
    for bad in case.must_not:
        hit = [c.id for c in summary.claims
               if bad.lower() in c.text.lower() or str(c.value).lower() == bad.lower()]
        if hit:
            problems.append(f"says {bad!r} ({', '.join(hit)})")
    return problems


@dataclass(frozen=True)
class GroundingResult:
    name: str
    txn_id: int
    expect: str
    passed_check: bool
    problems: list[str]

    @property
    def ok(self) -> bool:
        if self.expect == "reject":
            return not self.passed_check
        return self.passed_check and not self.problems


def grounding_cases(tools) -> list[GroundingResult]:
    """Run the grounding check on every claims fixture with the tools' data."""
    from fraudcase.agent.tools import first_pass
    by_txn = {c.txn_id: c for c in cases()}
    out = []
    for path in fixtures():
        s = load_summary(path)
        tools.calls = []
        rep = check_summary(s, first_pass(tools, s.txn_id))
        problems = evaluate(s, rep, by_txn[s.txn_id]) if s.txn_id in by_txn else []
        out.append(GroundingResult(path.stem, s.txn_id, s.expect or "pass", rep.passed, problems))
    return out
