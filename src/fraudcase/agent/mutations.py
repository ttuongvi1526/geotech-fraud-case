"""Mutation test of the grounding check: change a passing summary one thing at a time.

Each mutation of the grounded #20 summary changes a single element: a number, an IP, a
device id, a transaction number, a time or time zone, an absolute word, a type word, an extra
sentence, the cited call, the value, the confidence, the verdict or an action. Every mutation
must be rejected. The table says which check caught each one, so a kind of error that gets
through shows up at once.

    python -m fraudcase.agent --mutations
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable

from fraudcase.agent.claims import Summary, load_summary
from fraudcase.agent.grounding import check_summary
from fraudcase.agent.tools import CaseTools, first_pass

BASE = "summary_20_grounded"


def _claim(s: Summary, cid: str, **change) -> Summary:
    return replace(s, claims=[replace(c, **change) if c.id == cid else c for c in s.claims])


def _text(s: Summary, cid: str, old: str, new: str) -> Summary:
    c = next(c for c in s.claims if c.id == cid)
    if old not in c.text:
        raise ValueError(f"mutation: {old!r} is not in {cid}'s text")
    return _claim(s, cid, text=c.text.replace(old, new, 1))


# (kind, description, mutation)
MUTATIONS: list[tuple[str, str, Callable[[Summary], Summary]]] = [
    ("number in text", "g3 '2 accounts' -> '3 accounts'", lambda s: _text(s, "g3", "2 accounts", "3 accounts")),
    ("number in text", "g5 '14 min' -> '41 min'", lambda s: _text(s, "g5", "14 min", "41 min")),
    ("number in text", "g7 '56.5x' -> '65.5x'", lambda s: _text(s, "g7", "56.5x", "65.5x")),
    ("number in text", "g7 '4.8M' -> '8.4M'", lambda s: _text(s, "g7", "4.8M", "8.4M")),
    ("number in text", "g8 '97 m' -> '9 m'", lambda s: _text(s, "g8", "97 m", "9 m")),
    ("value", "g3 value 2 -> 3", lambda s: _claim(s, "g3", value=3)),
    ("value", "g5 value 14 -> 15", lambda s: _claim(s, "g5", value=15)),
    ("value", "g7 value 56.5 -> 56.0", lambda s: _claim(s, "g7", value=56.0)),
    ("value", "g6 value false -> true", lambda s: _claim(s, "g6", value=True)),
    ("IP", "g10 IP .12 -> .9", lambda s: _text(s, "g10", "156.33.242.12", "156.33.242.9")),
    ("device id", "g3 device ...41 -> ...42", lambda s: _text(s, "g3", "8D:41", "8D:42")),
    ("device id", "g6 usual device ...5A -> ...5B", lambda s: _text(s, "g6", "0E:5A", "0E:5B")),
    ("transaction", "g4 '#17-19' -> '#16-19'", lambda s: _text(s, "g4", "#17-19", "#16-19")),
    ("transaction", "g11 '#20 -> #21' -> '#19 -> #21'", lambda s: _text(s, "g11", "#20 -> #21", "#19 -> #21")),
    ("time", "g9 '09:50' -> '08:50'", lambda s: _text(s, "g9", "09:50", "08:50")),
    ("time", "g9 '09:50' -> '9:50 PM'", lambda s: _text(s, "g9", "09:50", "9:50 PM")),
    ("time zone", "g9 'UTC-4' -> 'UTC-5'", lambda s: _text(s, "g9", "UTC-4", "UTC-5")),
    ("date", "g10 '2026-12-05' -> '2020-09-19'", lambda s: _text(s, "g10", "2026-12-05", "2020-09-19")),
    ("absolute word", "g3 'used on 2 accounts' -> 'never used on any account'",
     lambda s: _text(s, "g3", "used on 2 accounts", "never used on any account")),
    ("absolute word", "g5 + '; Lan always shops at Apple'",
     lambda s: _text(s, "g5", "after the warning", "after the warning; Lan always shops at Apple")),
    ("absolute word", "g6 + ', a known fraud device'",
     lambda s: _text(s, "g6", "usual device", "usual device, a known fraud device")),
    ("absolute word", "g7 + '; she has a history of disputes'",
     lambda s: _text(s, "g7", "first purchase", "she has a history of disputes, first purchase")),
    ("type word", "g10 + ', a VPN exit'", lambda s: _text(s, "g10", "(government)", "(government), a VPN exit")),
    ("type word", "g8 + ', from a hosting range'",
     lambda s: _text(s, "g8", "White House", "White House, from a hosting range")),
    ("extra sentence", "g4 + ' and 3 more on Minh'", lambda s: _text(s, "g4", "at #19", "at #19 and 3 more on Minh")),
    ("citation", "g3 call 3 -> call 1", lambda s: _claim(s, "g3", call_id=1)),
    ("citation", "g5 cites nothing", lambda s: _claim(s, "g5", call_id=None)),
    ("stale source", "g10 drops its snapshot date",
     lambda s: _text(s, "g10", "snapshot 2026-12-05, years after the transaction", "registry")),
    ("confidence", "g2 high -> 98%", lambda s: _claim(s, "g2", value="98%")),
    ("confidence", "g2 high -> very high", lambda s: _claim(s, "g2", value="very high")),
    ("verdict", "g1 fraud -> likely fraud", lambda s: _claim(s, "g1", value="likely fraud")),
    ("action", "g15 -> close_account", lambda s: _claim(s, "g15", value="close_account")),
    ("action", "g16 -> freeze_account", lambda s: _claim(s, "g16", value="freeze_account")),
    ("completeness", "no not_verified list", lambda s: replace(s, not_verified=[])),
    ("completeness", "drop the linked-accounts line g3", lambda s: replace(s, claims=[c for c in s.claims if c.id != "g3"])),
]


@dataclass(frozen=True)
class MutationResult:
    kind: str
    description: str
    caught: bool
    checks: list[int]          # claim-level and summary-level checks that failed
    note: str


def run_mutations(tools: CaseTools) -> list[MutationResult]:
    base = load_summary(BASE)
    out = []
    for kind, desc, mutate in MUTATIONS:
        s = mutate(base)
        tools.calls = []
        rep = check_summary(s, first_pass(tools, s.txn_id))
        checks = sorted({n for r in rep.failing for n in r.failed} | set(rep.summary_failed))
        notes = [n for r in rep.failing for n in r.notes] + rep.summary_notes
        out.append(MutationResult(kind, desc, not rep.passed, checks, notes[0] if notes else ""))
    return out


def mutation_lines(results: list[MutationResult]) -> list[str]:
    lines = [f"Mutation test of the grounding check on {BASE}: every change must be rejected", "",
             f"  {'':<4} {'kind':<15} {'change':<52} {'checks':<7} first reason"]
    for r in results:
        lines.append(f"  {'ok ' if r.caught else 'MISS'} {r.kind:<15} {r.description:<52}"
                     f" {','.join(map(str, r.checks)):<7} {r.note[:70]}")
    lines += ["", f"{sum(r.caught for r in results)}/{len(results)} mutations rejected"]
    return lines
