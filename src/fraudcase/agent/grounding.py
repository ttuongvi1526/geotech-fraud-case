"""Deterministic grounding check, run outside the model (docs/3_agent_design.md section 3.4).

Claim-level checks
  1 Citation        the claim cites a tool call made in this case, from the tool its field
                    belongs to
  2 Value match     ids, IPs, devices, amounts, counts and labels equal the tool output
                    (compared with the tool's own call even when the claim cites nothing).
                    The wording is checked too: every IP, device id, date, time, time zone
                    and number in the claim's text must be in the cited call's output, and
                    every transaction number in the section of it the claim is about, and a type word (VPN, proxy, hosting) needs a cited IP
                    tool call that says so
  3 Recompute       a `computed` claim (time, ratio, distance, minutes) equals the tool's number
  4 Absolutes       words such as "never", "known", "history of", "unusual" need a cited,
                    matching tool value behind them, and the value must agree with the word:
                    "never" / "none" needs 0 or no, "always" / "history of" needs a count of
                    2 or more, "unusual" needs a no or a ratio of at least UNUSUAL_RATIO,
                    "known" needs the known-bad list or the IP registry
  5 Data quality    a value flagged ERROR cannot be cited; a value flagged WARNING can appear
                    only as context, so an evidence claim on it is moved to context; a source
                    far from the transaction date must say its date
  6 Confidence      high / medium / low / n/a only, never a percentage; `high` needs two
                    passing evidence lines from different tools, one of them a link or a pattern;
                    needs_human carries n/a and a reason from HANDOFF_REASONS
  7 Policy          each recommended action is on the allow-list for the verdict
Summary-level checks
  8 Completeness    linked accounts, the card-testing burst, data-quality flags and what was
                    not verified are each addressed when the tools found them, and so is every
                    routing signal that fired (detect_patterns.routing.signals): each needs a
                    passing claim on the field behind it, or a not_verified entry naming it
  9 Verdict         the verdict must follow from what the tools returned, not only from the
                    claims the model chose to make (the Part 1 rules, docs/1_evidence_analysis.md
                    section 1.4):
                    - `fraud` needs a passing evidence claim for line A (the device or IP is on
                      another customer's account, or a confirmed known-bad entry) or line D (a
                      card-testing pattern);
                    - if the tools show line A or D, or a shadow signal that would point to it
                      (the new-device drain, a pending known-bad entry), the verdict cannot be
                      `legit`: it must be `fraud` or `needs_human`;
                    - `legit` needs the customer's usual device.
                    The drain and pending entries can stop a legit verdict but cannot carry a
                    fraud verdict: the drain's precision is not measured yet, and a pending entry
                    was itself built from Medium-confidence verdicts.

The analyst never reads the model's wording: render() writes each line from a template over
the cited tool value (agent/templates.py). The wording check above is a second line: a claim
whose words disagree with its own value goes back to the model as an error, so a confused
draft is caught even though its text would not be shown.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from fraudcase.agent.claims import Claim, Summary
from fraudcase.agent.handoff import HANDOFF_REASONS
from fraudcase.agent.templates import render_action, render_claim
from fraudcase.agent.tools import ToolResult

PASS, CONTEXT, FAIL = "pass", "context", "fail"
CONFIDENCE = ("high", "medium", "low", "n/a")
ABSOLUTE = re.compile(r"\b(never|always|known|history of|unusual|no one|nobody|none|every time|repeatedly)\b",
                      re.IGNORECASE)
NEGATIVE = {"never", "no one", "nobody", "none"}
REPEATED = {"always", "history of", "every time", "repeatedly"}
UNUSUAL_RATIO = 3.0            # same multiple as Rule B: below it an amount is not "unusual"
KNOWN_FIELDS = ("detect_patterns.known_bad", "ip_intel.")   # the only sources that "know" an entity

# Wording tokens, in the order they are taken out of the text (so the digits of an IP or a
# date are not read again as plain numbers).
_IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
_DEVICE = re.compile(r"\b[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}\b")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_TZ = re.compile(r"\b(?:UTC|GMT)\s?([+-])\s?(\d{1,2})(?::?(\d{2}))?\b", re.IGNORECASE)
_TIME = re.compile(r"\b(\d{1,2}):(\d{2})(?:\s*([AaPp])\.?[Mm]\b\.?)?")
_TXN = re.compile(r"#(\d+)(?:\s*[-\u2013]\s*#?(\d+))?")
_NUM = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s*((?:k|K|M|x)(?![a-zA-Z])|\u00d7|%)?")
_TYPE_WORDS = {"vpn": ("is_vpn", "vpn"), "proxy": ("is_vpn", "proxy"), "tor": ("is_vpn", "tor"),
               "hosting": ("is_hosting", "hosting"), "data center": ("is_hosting", "hosting"),
               "datacenter": ("is_hosting", "hosting")}
_TYPE = re.compile(r"\b(vpn|proxy|tor|hosting|data center|datacenter)\b", re.IGNORECASE)
LINK_OR_PATTERN_TOOLS = ("lookup_entity_links", "detect_patterns")

# Check 8, routing signals: the fields that address each signal, matched by the first key found
# in the signal's name (so "Rule A and B" is matched before "Rule A"). A claim citing
# detect_patterns.routing addresses every signal.
SIGNAL_FIELDS = (
    ("known-bad", ("detect_patterns.known_bad",)),
    ("Rule A and B", ("get_transaction_context.history", "ip_intel.", "geo_time.country")),
    ("Rule B", ("get_transaction_context.history",)),
    ("card-test", ("detect_patterns.card_test",)),
    ("drain", ("detect_patterns.drain",)),
    ("tier 4", ("ip_intel.", "geo_time.country")),
    ("Rule A", ("ip_intel.", "geo_time.country")),
)
ROUTING_FIELD = "detect_patterns.routing"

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
    source: ToolResult | None = None                     # the call the value was checked against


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


def _leaves(x):
    if isinstance(x, dict):
        for v in x.values():
            yield from _leaves(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from _leaves(v)
    else:
        yield x


def _hay(call: ToolResult):
    """Everything a claim's wording may quote from its cited call: strings and numbers."""
    leaves = list(_leaves(call.data)) + list(_leaves(call.args)) + [call.as_of]
    strings = [str(v).strip().lower() for v in leaves if isinstance(v, str)]
    numbers = [float(v) for v in leaves if isinstance(v, (int, float)) and not isinstance(v, bool)]
    return strings, numbers


def _num_ok(text_value: float, decimals: int, numbers: list[float]) -> bool:
    return any(abs(round(n, decimals) - text_value) <= 1e-9 * max(1.0, abs(n)) for n in numbers)


def wording_problems(c: Claim, call: ToolResult) -> list[str]:
    """What in the claim's text the cited call does not support (check 2, wording)."""
    text = c.text
    strings, numbers = _hay(call)
    joined = " | ".join(strings)
    extra = list(_leaves(c.value))
    numbers = numbers + [float(v) for v in extra if isinstance(v, (int, float)) and not isinstance(v, bool)]
    # Transaction numbers must come from the part of the output the claim is about (e.g. the
    # card_test block, or travel_pairs), or the call's own arguments: a number that appears
    # somewhere else in the same call does not support "#19 -> #21".
    section = c.path.split(".", 1)[0] if c.path else ""
    sub = call.data.get(section) if isinstance(call.data, dict) else None
    scope = sub if isinstance(sub, (dict, list)) else call.data
    scope_name = f"{c.tool}.{section}" if scope is sub else "output"
    txn_scope = [float(v) for v in list(_leaves(scope)) + list(_leaves(call.args)) + extra
                 if isinstance(v, (int, float)) and not isinstance(v, bool)]
    out = []
    spans = []

    def take(rx):
        for m in rx.finditer(text):
            if not any(a <= m.start() < b for a, b in spans):
                spans.append(m.span())
                yield m

    for m in take(_IP):
        if m.group(0).lower() not in strings:
            out.append(f"IP {m.group(0)} is not in the cited output")
    for m in take(_DEVICE):
        if m.group(0).lower() not in strings:
            out.append(f"device {m.group(0)} is not in the cited output")
    for m in take(_DATE):
        if m.group(0) not in joined:
            out.append(f"date {m.group(0)} is not in the cited output")
    for m in take(_TZ):
        tz = f"utc{m.group(1)}{int(m.group(2))}" + (f":{m.group(3)}" if m.group(3) else "")
        if tz not in joined.replace(" ", ""):
            out.append(f"time zone {m.group(0)} is not in the cited output")
    for m in take(_TIME):
        h, mi, ap = int(m.group(1)), m.group(2), (m.group(3) or "").lower()
        h = (h % 12) + (12 if ap == "p" else 0) if ap else h
        if f"{h:02d}:{mi}" not in joined:
            out.append(f"time {m.group(0)} is not in the cited output")
    for m in take(_TXN):
        a, b = int(m.group(1)), int(m.group(2)) if m.group(2) else None
        ids = range(a, b + 1) if b is not None and a < b <= a + 50 else [a] + ([b] if b is not None else [])
        missing = [i for i in ids if float(i) not in txn_scope]
        if missing:
            out.append(f"transaction {', '.join(f'#{i}' for i in missing)} is not in the cited"
                       f" {scope_name}")
    for m in take(_NUM):
        whole, frac, unit = m.group(1).replace(",", ""), m.group(2) or "", m.group(3) or ""
        v = float(whole + frac)
        scale = {"k": 1e3, "K": 1e3, "M": 1e6}.get(unit, 1.0)
        decimals = len(frac) - 1 if frac else 0
        if scale != 1.0:
            ok = any(abs(round(n / scale, decimals) - v) <= 1e-9 * max(1.0, v) for n in numbers)
        else:
            ok = _num_ok(v, decimals, numbers)
        if not ok:
            out.append(f"number {m.group(0).strip()} is not in the cited output")
    for m in _TYPE.finditer(text):
        flag, word = _TYPE_WORDS[m.group(1).lower()]
        # the IP tool's own output must say it; the claim's asserted value does not count
        said = call.tool == "ip_intel" and (call.data.get(flag) is True
                                            or word in str(call.data.get("kind", "")).lower())
        if not said:
            out.append(f"'{m.group(1)}' needs a cited ip_intel call with {flag} = true or kind {word}")
    return out


def absolute_agrees(word: str, c: Claim) -> bool:
    """Whether an absolute word agrees with the claim's (already matched) value."""
    v = c.value
    word = word.lower()
    n = len(v) if isinstance(v, (list, tuple)) else (None if isinstance(v, bool) else v)
    if word in NEGATIVE:
        return v in (0, False, None, "", []) or n == 0
    last = c.path.rsplit(".", 1)[-1]
    if word in REPEATED:
        # a count, a list of events, or a yes; never an unrelated number such as minutes
        is_count = last.startswith("n_") or "disputes" in last or isinstance(v, (list, tuple))
        return v is True or (is_count and isinstance(n, (int, float)) and n >= 2)
    if word == "unusual":
        return v is False or ("_vs_" in c.path and isinstance(v, (int, float)) and v >= UNUSUAL_RATIO)
    # "known": only a list of known things can say so, the known-bad list or the IP registry
    return (c.field.startswith(KNOWN_FIELDS) and bool(v) and v not in (0, "unknown", ""))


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
        res.source = ref
        actual = get_path(ref.data, c.path) if ref is not None else _MISSING
        matched = actual is not _MISSING and _same(c.value, actual)
        if actual is _MISSING:
            res.notes.append(f"no tool returns {c.field}")
        elif not matched:
            res.failed.append(3 if c.type == "computed" else 2)
            res.notes.append(("WRONG VALUE" if c.type == "computed" else "MISMATCH")
                             + f": {c.field} is {actual!r}, the claim says {c.value!r}")
        # 2 wording: what the text says must be in the cited call's output
        if ref is not None:
            wording = wording_problems(c, ref)
            if wording:
                res.failed.append(2)
                res.notes += [f"WORDING: {w}" for w in wording]
        # 4 absolutes need cited, matching support, and the value must agree with the word
        absolute = ABSOLUTE.search(c.text)
        if absolute and not (cited is not None and matched):
            res.failed.append(4)
            res.notes.append(f"UNSUPPORTED ABSOLUTE: '{absolute.group(0)}' is not backed by a tool value")
        elif absolute and not absolute_agrees(absolute.group(0), c):
            res.failed.append(4)
            res.notes.append(f"ABSOLUTE CONTRADICTED: '{absolute.group(0)}' but {c.field} is {c.value!r}")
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
    if s.verdict == "needs_human" and s.reason not in HANDOFF_REASONS:
        summary_failed.append(6)
        notes.append("needs_human must name its reason, one of: " + "; ".join(HANDOFF_REASONS)
                     + (f" (got {s.reason!r})" if s.reason else ""))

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
    for signal in pat.data["routing"]["signals"] if pat else []:
        if not signal_addressed(signal, ok_claims, s.not_verified):
            missing.append(f"routing signal '{signal}'")
    if missing:
        summary_failed.append(8)
        notes.append("INCOMPLETE: not addressed: " + "; ".join(missing))

    # 9 verdict consistency, from the tool outputs
    for problem in verdict_problems(s, results, calls):
        summary_failed.append(9)
        notes.append("VERDICT: " + problem)
    return Report(results, sorted(set(summary_failed)), notes)


def signal_fields(signal: str) -> tuple:
    """The fields that address a routing signal (check 8)."""
    for key, fields in SIGNAL_FIELDS:
        if key.lower() in signal.lower():
            return fields + (ROUTING_FIELD,)
    return (ROUTING_FIELD,)


def signal_addressed(signal: str, ok_claims: list[Claim], not_verified: list[str]) -> bool:
    fields = signal_fields(signal)
    if any(c.field.startswith(fields) for c in ok_claims):
        return True
    names = {signal.lower()} | {k.lower() for k, _ in SIGNAL_FIELDS if k.lower() in signal.lower()}
    return any(n in item.lower() for item in not_verified for n in names)


def lines_shown(calls: list[ToolResult]) -> tuple[dict, dict]:
    """What the tools show, before any claim: (lines that can carry a fraud verdict, shadow
    signals that only stop a legit one). Each maps a short name to a description."""
    support, shadow = {}, {}
    for c in calls:
        if c.tool == "lookup_entity_links" and c.ok and c.data.get("n_accounts", 0) > 1:
            support["A"] = (f"line A: {c.data['kind']} {c.data['entity']} is on {c.data['n_accounts']}"
                            f" accounts ({', '.join(c.data['accounts'])})")
    pat = _canonical(calls, "detect_patterns")
    if pat is not None:
        kb, card = pat.data["known_bad"], pat.data["card_test"]
        if kb["kind"] and kb["status"] == "confirmed":
            support["A known-bad"] = f"line A: confirmed known-bad {kb['kind']}"
        elif kb["kind"]:
            shadow["pending known-bad"] = f"pending known-bad {kb['kind']} (not confirmed)"
        if card["burst_members"]:
            support["D"] = ("line D: card-testing burst " + ", ".join(f"#{x}" for x in card["burst_members"])
                            + (f" ({card['stage']})" if card["stage"] else ""))
        if pat.data["drain"]["flag"]:
            shadow["drain"] = "new-device drain (shadow signal)"
    return support, shadow


def _supports(r: ClaimResult) -> bool:
    """Whether a passing evidence claim carries line A or D (check 9)."""
    if r.claim.kind != "evidence" or r.status != PASS or r.source is None:
        return False
    f, d = r.claim.field, r.source.data
    if f.startswith("lookup_entity_links"):
        return d.get("n_accounts", 0) > 1
    if f.startswith("detect_patterns.card_test"):
        return bool(d["card_test"]["burst_members"])
    if f.startswith("detect_patterns.known_bad"):
        return bool(d["known_bad"]["kind"]) and d["known_bad"]["status"] == "confirmed"
    return False


def verdict_problems(s: Summary, results: list[ClaimResult], calls: list[ToolResult]) -> list[str]:
    """Check 9: does the verdict follow from the tool outputs (Part 1 rules)?"""
    support, shadow = lines_shown(calls)
    out = []
    if s.verdict == "fraud" and not any(_supports(r) for r in results):
        out.append("fraud needs a passing evidence claim for line A (device or IP on another customer's"
                   " account, or a confirmed known-bad entry) or line D (card-testing pattern)"
                   + ("; the tools show " + "; ".join(support.values()) if support else
                      "; the tools show neither"))
    if s.verdict == "legit":
        shown = list(support.values()) + list(shadow.values())
        if shown:
            out.append("the tools show " + "; ".join(shown) + ": the verdict cannot be legit"
                       " (fraud, or needs_human with a reason)")
        ctx = _canonical(calls, "get_transaction_context")
        if ctx is not None and not ctx.data.get("is_usual_device"):
            out.append("legit needs the customer's usual device; this transaction is not on it")
    return out


def render(s: Summary, report: Report) -> str:
    """The text the analyst reads: passing claims only, each line written by a template over
    the cited tool value (agent/templates.py). The model's wording (claim.text) is never shown."""
    if not report.passed:
        raise ValueError("render only a summary that passed the grounding check")
    ok = {r.claim.id: r for r in report.claims}
    lines = [f"verdict: {s.verdict}", "confidence: " + ", ".join(str(c.value) for c in s.of_kind("confidence")),
             *([f"reason (needs_human): {s.reason}"] if s.verdict == "needs_human" else []), "evidence:"]
    for c in s.of_kind("evidence"):
        if ok[c.id].status == PASS:
            lines.append(f"  - {render_claim(c, ok[c.id].source)}")
    lines.append("context (not evidence):")
    for c in s.claims:
        if c.kind == "context" or (c.kind == "evidence" and ok[c.id].status == CONTEXT):
            lines.append(f"  - {render_claim(c, ok[c.id].source)}")
    lines.append("related_transactions: " + ", ".join(f"#{x}" for x in s.related_transactions))
    lines.append("not_verified: " + "; ".join(s.not_verified))
    lines.append("recommended_action (for the analyst to approve): "
                 + "; ".join(render_action(c) for c in s.of_kind("action")))
    return "\n".join(lines)
