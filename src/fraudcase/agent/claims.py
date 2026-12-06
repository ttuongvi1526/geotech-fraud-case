"""The claim schema. The model fills this schema instead of writing free text; the analyst
only ever reads text rendered from the claims that pass the grounding check.

A claim holds the text, the field it is about (a dotted path into one tool's output, e.g.
"lookup_entity_links.n_accounts"), the value it asserts, and the id of the tool call that
supports it. Verdict, confidence and recommended actions are claims too, so one checker
covers everything the summary says. A needs_human summary also names its reason, picked from
a fixed list (grounding.HANDOFF_REASONS), so the analyst reads a reason code, not model wording.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures"

KINDS = ("verdict", "confidence", "evidence", "context", "action")
TYPES = ("value", "computed", "absolute", "entity_link", "")


@dataclass(frozen=True)
class Claim:
    id: str
    kind: str                     # one of KINDS
    text: str
    value: object = None          # what the claim asserts
    field: str = ""               # "<tool>.<path>"; empty for verdict / confidence / action
    call_id: int | None = None    # the tool call that supports it; None = no citation
    type: str = ""                # one of TYPES (evidence and context claims)

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"claim {self.id}: kind must be one of {KINDS}")
        if self.type not in TYPES:
            raise ValueError(f"claim {self.id}: type must be one of {TYPES}")

    @property
    def tool(self) -> str:
        return self.field.split(".", 1)[0] if self.field else ""

    @property
    def path(self) -> str:
        return self.field.split(".", 1)[1] if "." in self.field else ""


@dataclass(frozen=True)
class Summary:
    txn_id: int
    claims: list[Claim]
    related_transactions: list[int] = field(default_factory=list)
    not_verified: list[str] = field(default_factory=list)
    label: str = ""
    expect: str = ""          # fixtures only: "pass" or "reject" (regression cases)
    reason: str = ""          # needs_human only: one of grounding.HANDOFF_REASONS

    def of_kind(self, kind: str) -> list[Claim]:
        return [c for c in self.claims if c.kind == kind]

    @property
    def verdict(self):
        v = self.of_kind("verdict")
        return v[0].value if v else None


def summary_from_dict(d: dict) -> Summary:
    return Summary(int(d["txn_id"]), [Claim(**c) for c in d["claims"]],
                   [int(x) for x in d.get("related_transactions", [])], list(d.get("not_verified", [])),
                   d.get("label", ""), d.get("expect", ""), d.get("reason", ""))


def fixtures() -> list[Path]:
    """Every claims fixture, in name order."""
    return sorted(FIXTURES.glob("summary_*.json"))


def load_summary(path_or_name: str | Path) -> Summary:
    """A summary from a JSON file, or by fixture name (e.g. 'summary_20_original')."""
    p = Path(path_or_name)
    if not p.suffix:
        p = FIXTURES / f"{p.name}.json"
    return summary_from_dict(json.loads(p.read_text(encoding="utf-8")))
