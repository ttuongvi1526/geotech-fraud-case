"""Deterministic grounding check, run outside the model (docs/3_agent_design.md section 3.4).

Claim-level checks
  1 Citation        the claim cites a tool call made in this case, from the tool its field
                    belongs to
  2 Value match     ids, IPs, devices, amounts, counts and labels equal the tool output
                    (compared with the tool's own call even when the claim cites nothing)
  3 Recompute       a `computed` claim (time, ratio, distance, minutes) equals the tool's number
  4 Absolutes       words such as "never", "known", "history of", "unusual" need a cited,
                    matching tool value behind them
  5 Data quality    a value flagged ERROR cannot be cited; a value flagged WARNING can appear
                    only as context, so an evidence claim on it is moved to context; a source
                    far from the transaction date must say its date
  6 Confidence      high / medium / low / n/a only, never a percentage; `high` needs two
                    passing evidence lines from different tools, one of them a link or a pattern
  7 Policy          each recommended action is on the allow-list for the verdict
Summary-level check
  8 Completeness    linked accounts, the card-testing burst, data-quality flags and what was
                    not verified are each addressed when the tools found them
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from fraudcase.agent.claims import Claim, Summary
from fraudcase.agent.tools import ToolResult

PASS, CONTEXT, FAIL = "pass", "context", "fail"
CONFIDENCE = ("high", "medium", "low", "n/a")
ABSOLUTE = re.compile(r"\b(never|always|known|history of|unusual|no one|none)\b", re.IGNORECASE)
LINK_OR_PATTERN_TOOLS = ("lookup_entity_links", "detect_patterns")

# Actions an analyst may be offered, per verdict. Anything else is refused (check 7). Closing
# or freezing a victim's account, and acting without the analyst, are never on any list.
ALLOWED_ACTIONS = {
    "fraud": {"contact_customer", "refund_after_confirmation", "reissue_card", "reset_credentials",
              "block_device", "block_device_all_accounts", "link_case", "search_entities"},
    "legit": {"contact_customer"},
    "needs_human": {"hand_off"},
}


@dataclass
class ClaimResult:
    claim: Claim
    status: str
    failed: list[int] = field(default_factory=list)      # check numbers that failed
    notes: list[str] = field(default_factory=list)


@dataclass
class Report:
    claims: list[ClaimResult]
    summary_failed: list[int]
    summary_notes: list[str]

    @property
    def failing(self) -> list[ClaimResult]:
        return [r for r in self.claims if r.status == FAIL]

    @property
    def passed(self) -> bool:
        return not self.failing and not self.summary_failed


_MISSING = object()


def get_path(data, path: str):
    """Value at a dotted path ('card_test.burst_members', 'travel_pairs.0.pair'), or _MISSING."""
    cur = data
    for part in path.split(".") if path else []:
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return _MISSING
    return cur


def _same(a, b) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b or a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) <= 1e-9          # exact, to the tool's own rounding
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return str(a).strip().lower() == str(b).strip().lower()


def _flag_for(result: ToolResult, path: str) -> str:
    """The ERROR/WARNING flag on a field, matching the field or any parent path."""
    parts = path.split(".")
    for i in range(len(parts), 0, -1):
        f = result.flags.get(".".join(parts[:i]))
        if f:
            return f
    return ""


def _canonical(calls: list[ToolResult], tool: str) -> ToolResult | None:
    return next((c for c in calls if c.tool == tool and c.ok), None)


def check_claim(c: Claim, calls: list[ToolResult], verdict) -> ClaimResult:
    res = ClaimResult(c, PASS)
    by_id = {r.call_id: r for r in calls}

    if c.kind == "verdict":
        if c.value not in ALLOWED_ACTIONS:
            res.failed.append(6)
            res.notes.append(f"verdict must be one of {', '.join(ALLOWED_ACTIONS)}")
    elif c.kind == "confidence":
        if c.value not in CONFIDENCE:
            res.failed.append(6)
            res.notes.append(f"'{c.value}' is not allowed: confidence is high, medium, low or n/a, never a percentage")
    elif c.kind == "action":
        if c.value not in ALLOWED_ACTIONS.get(verdict, set()):
            res.failed.append(7)
            res.notes.append(f"POLICY: '{c.value}' is not an allowed action for verdict '{verdict}'")
    else:
        cited = by_id.get(c.call_id) if c.call_id is not None else None
        # 1 citation
        if cited is None or cited.tool != c.tool:
            res.failed.append(1)
            res.notes.append("UNSUPPORTED: no citation" if c.call_id is None
                             else f"citation call {c.call_id} is not a {c.tool} call in this case")
        # 2 / 3 value match against the cited call, or the tool's own call if none is cited
        ref = cited if cited is not None and cited.tool == c.tool else _canonical(calls, c.tool)
        actual = get_path(ref.data, c.path) if ref is not None else _MISSING
        matched = actual is not _MISSING and _same(c.value, actual)
        if actual is _MISSING:
            res.notes.append(f"no tool returns {c.field}")
        elif not matched:
            res.failed.append(3 if c.type == "computed" else 2)
            res.notes.append(("WRONG VALUE" if c.type == "computed" else "MISMATCH")
                             + f": {c.field} is {actual!r}, the claim says {c.value!r}")
        # 4 absolutes need cited, matching support
        if ABSOLUTE.search(c.text) and not (cited is not None and matched):
            res.failed.append(4)
            res.notes.append(f"UNSUPPORTED ABSOLUTE: '{ABSOLUTE.search(c.text).group(0)}' is not backed by a tool value")
        # 5 data quality and freshness
        flag = _flag_for(ref, c.path) if ref is not None else ""
        if flag.startswith("ERROR"):
            res.failed.append(5)
            res.notes.append(f"cites an ERROR value ({flag})")
        elif flag.startswith("WARNING"):
            if c.kind == "evidence":
                res.notes.append(f"moved to context: {flag}")
                if res.failed:
                    res.failed.append(5)
                else:
                    res.status = CONTEXT
        stale = ref is not None and ref.data.get("stale")
        if stale and matched and ref.as_of[:4] not in c.text:
            res.failed.append(5)
            res.notes.append(f"source is as of {ref.as_of}, far from the transaction date; the claim must say so")
    if res.failed:
        res.status = FAIL
        res.failed = sorted(set(res.failed))
    return res


def check_summary(s: Summary, calls: list[ToolResult]) -> Report:
    results = [check_claim(c, calls, s.verdict) for c in s.claims]
    summary_failed, notes = [], []

    # 6 confidence: `high` needs two passing evidence lines from different tools, one a link or pattern
    conf = s.of_kind("confidence")
    good = [r.claim for r in results if r.claim.kind == "evidence" and r.status == PASS]
    if conf and conf[0].value == "high":
        tools = {c.tool for c in good}
        if len(tools) < 2 or not tools & set(LINK_OR_PATTERN_TOOLS):
            for r in results:
                if r.claim.kind == "confidence" and 6 not in r.failed:
                    r.failed.append(6)
                    r.status = FAIL
                    r.notes.append("high needs two passing evidence lines from different tools, one a link or a pattern")
    if s.verdict == "needs_human" and conf and conf[0].value != "n/a":
        summary_failed.append(6)
        notes.append("needs_human carries confidence n/a and a reason")

    # 8 completeness: what the tools found must be addressed
    ok_claims = [r.claim for r in results if r.status in (PASS, CONTEXT)]
    cites = lambda prefix: any(c.field.startswith(prefix) for c in ok_claims)  # noqa: E731
    missing = []
    links = _canonical(calls, "lookup_entity_links")
    if links and links.data.get("n_accounts", 0) > 1 and not cites("lookup_entity_links"):
        missing.append("linked accounts")
    pat = _canonical(calls, "detect_patterns")
    burst = pat.data["card_test"]["burst_members"] if pat else []
    if burst and not (cites("detect_patterns.card_test") or set(burst) <= set(s.related_transactions)):
        missing.append("same-session card-testing burst " + ", ".join(f"#{x}" for x in burst))
    # Data-quality flags must be stated by the summary itself, as context claims. An evidence
    # claim that the checker had to move to context does not count: the summary missed the flag.
    if any(r.flags for r in calls) and not any(r.claim.kind == "context" and r.status == PASS for r in results):
        missing.append("data-quality flags")
    if not s.not_verified:
        missing.append("what could not be verified")
    if missing:
        summary_failed.append(8)
        notes.append("INCOMPLETE: not addressed: " + "; ".join(missing))
    return Report(results, sorted(set(summary_failed)), notes)


def render(s: Summary, report: Report) -> str:
    """The text the analyst reads: rendered from passing claims only, never from model prose."""
    if not report.passed:
        raise ValueError("render only a summary that passed the grounding check")
    ok = {r.claim.id: r for r in report.claims}
    lines = [f"verdict: {s.verdict}", "confidence: " + ", ".join(str(c.value) for c in s.of_kind("confidence")),
             "evidence:"]
    for c in s.of_kind("evidence"):
        if ok[c.id].status == PASS:
            lines.append(f"  - {c.text} | source: {c.field} (call {c.call_id})")
    lines.append("context (not evidence):")
    for c in s.claims:
        if c.kind == "context" or (c.kind == "evidence" and ok[c.id].status == CONTEXT):
            lines.append(f"  - {c.text} | source: {c.field} (call {c.call_id})")
    lines.append("related_transactions: " + ", ".join(f"#{x}" for x in s.related_transactions))
    lines.append("not_verified: " + "; ".join(s.not_verified))
    lines.append("recommended_action (for the analyst to approve): "
                 + "; ".join(c.text for c in s.of_kind("action")))
    return "\n".join(lines)
