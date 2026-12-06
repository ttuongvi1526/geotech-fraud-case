"""Run the agent's deterministic parts on one transaction: no model and no API key needed.

    python -m fraudcase.agent 20                       # tools, pre-check, original #20 summary
    python -m fraudcase.agent 20 --summary grounded    # the summary #20 should get
    python -m fraudcase.agent 9                        # tools and pre-check only
    python -m fraudcase.agent --regression             # pre-check on every Part 1 verdict, and
                                                       # the grounding check on every claims fixture
    python -m fraudcase.agent --mutations              # mutation test of the grounding check
    python -m fraudcase.agent 22 --data data_new       # a new row

It runs the five read-only tools (the fixed first pass), the hand-off pre-check, and, when a
summary is given or a fixture exists for the transaction, the grounding check on its claims.
Where a model would draft the claims, a fixture file stands in for it.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from fraudcase.agent.claims import FIXTURES, load_summary
from fraudcase.agent.grounding import CONTEXT, FAIL, check_summary, render
from fraudcase.agent.handoff import precheck
from fraudcase.agent.mutations import mutation_lines, run_mutations
from fraudcase.agent.regression import cases, evaluate, grounding_cases
from fraudcase.agent.tools import CaseTools, first_pass
from fraudcase.evidence.analysis import REPO

MAX_REVISIONS = 2


def _short(data: dict, limit: int = 150) -> str:
    text = json.dumps(data, default=str, ensure_ascii=False)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def run(txn_id: int, data_dir: Path, summary: str | None) -> str:
    tools = CaseTools(data_dir)
    calls = first_pass(tools, txn_id)
    lines = [f"Agent run for #{txn_id} (deterministic parts only: tools, pre-check, grounding check)", "",
             "[1] Fixed first pass: five read-only tools"]
    for c in calls:
        args = ", ".join(f"{k}={v}" for k, v in c.args.items())
        lines.append(f"  call {c.call_id} {c.tool}({args})  {'ok' if c.ok else 'FAILED'}"
                     f"  source: {c.source}, as of {c.as_of}")
        lines.append(f"     {_short(c.data)}")
        for f, flag in sorted(c.flags.items()):
            lines.append(f"     flag {f}: {flag}")
            break                                                    # one line is enough per call

    h = precheck(tools, calls)
    lines += ["", "[2] Pre-check (hand-off triggers in code, before any drafting)"]
    lines.append(f"  needs_human: {h.reason} ({h.detail})" if h else "  no trigger: the model may draft")

    name = summary or next((f"summary_{txn_id}_{k}" for k in ("original", "grounded")
                            if (FIXTURES / f"summary_{txn_id}_{k}.json").exists()), None)
    if name is None:
        lines += ["", "[3] Grounding check: no summary for this transaction (pass --summary FILE)"]
        return "\n".join(lines)
    if name in ("original", "grounded"):
        name = f"summary_{txn_id}_{name}"
    s = load_summary(name)
    rep = check_summary(s, calls)
    lines += ["", f"[3] Grounding check on {Path(name).stem} ({len(s.claims)} claims)"]
    for r in rep.claims:
        tag = {FAIL: "FAIL", CONTEXT: "CONTEXT"}.get(r.status, "PASS")
        checks = ",".join(str(x) for x in r.failed)
        lines.append(f"  {tag:<7} {checks:<6} {r.claim.id:<4} {r.claim.kind:<10} \"{r.claim.text}\"")
        for n in r.notes:
            lines.append(f"{'':<23}{n}")
    for n in rep.summary_notes:
        lines.append(f"  FAIL    {','.join(map(str, rep.summary_failed)):<6} summary    {n}")
    n_fail = len(rep.failing)
    lines.append(f"  Result: {n_fail} of {len(s.claims)} claims fail, "
                 f"{sum(r.status == CONTEXT for r in rep.claims)} moved to context"
                 + (f", summary checks {rep.summary_failed} fail" if rep.summary_failed else ""))
    if rep.passed:
        lines += ["", "[4] Rendered for the analyst (passing claims only)"]
        lines += ["  " + x for x in render(s, rep).splitlines()]
    else:
        lines.append(f"  -> back to the model with this error list (max {MAX_REVISIONS} revisions),"
                     " then needs_human: cannot ground")
    case = next((c for c in cases() if c.txn_id == txn_id), None)
    if case:
        problems = evaluate(s, rep, case)
        lines += ["", f"[5] Regression case #{txn_id}: expected {case.expected}"
                      + (f", hand-off at {case.handoff}" if case.handoff else "")]
        lines += [f"  - {p}" for p in problems] or ["  passes"]
    return "\n".join(lines)


def regression(data_dir: Path) -> str:
    tools = CaseTools(data_dir)
    lines = ["Regression cases: pre-check on every Part 1 verdict", ""]
    bad = 0
    for c in cases():
        tools.calls = []
        h = precheck(tools, first_pass(tools, c.txn_id))
        got = h.reason if h else "-"
        want = c.handoff_reason if c.handoff == "precheck" else "-"
        ok = got == want
        bad += not ok
        note = {"precheck": "needs_human at pre-check", "draft": "needs_human at the draft (check 6)",
                None: "model drafts"}[c.handoff]
        lines.append(f"  {'ok ' if ok else 'BAD'} #{c.txn_id:<3} Part 1 {c.part1_verdict:<10} -> expect {c.expected:<11}"
                     f" {note:<36} pre-check: {got}")
    n_pre = len(cases()) - bad
    lines += ["", "Grounding check on every claims fixture (agent/fixtures)"]
    g = grounding_cases(tools)
    for r in g:
        got = "passes" if r.passed_check else "rejected"
        lines.append(f"  {'ok ' if r.ok else 'BAD'} #{r.txn_id:<3} {r.name:<28} expect {r.expect:<7} -> {got}"
                     + (f"  ({'; '.join(r.problems)})" if r.problems and r.expect == "pass" else ""))
    n_g = sum(r.ok for r in g)
    lines += ["", f"Pre-check:       {n_pre}/{len(cases())} cases behave as expected",
              f"Grounding check: {n_g}/{len(g)} summaries behave as expected"
              f" ({len({r.txn_id for r in g})} transactions have claims fixtures)"]
    return "\n".join(lines)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m fraudcase.agent",
                                 description="Agent tools, hand-off pre-check and grounding check (no model)")
    ap.add_argument("txn", nargs="?", type=int, help="transaction id")
    ap.add_argument("--data", type=Path, default=REPO / "data")
    ap.add_argument("--summary", help="original | grounded | fixture name | path to a claims JSON file")
    ap.add_argument("--regression", action="store_true", help="pre-check on every Part 1 verdict, grounding check on every fixture")
    ap.add_argument("--mutations", action="store_true", help="mutation test of the grounding check on #20")
    args = ap.parse_args(argv)
    if args.mutations:
        print("\n".join(mutation_lines(run_mutations(CaseTools(args.data)))))
        return
    if args.regression:
        print(regression(args.data))
        return
    if args.txn is None:
        ap.error("give a transaction id, or --regression")
    try:
        print(run(args.txn, args.data, args.summary))
    except (ValueError, FileNotFoundError) as e:
        ap.error(str(e))


if __name__ == "__main__":
    main()
