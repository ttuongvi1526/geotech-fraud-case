"""Hand-off triggers checked in code before the model drafts anything (step 3 of the flow,
docs/3_agent_design.md section 3.2.3). Each one sends the case to a human with a reason.

  tool failure       a tool failed
  decisive ERROR     a field of the disputed transaction is an ERROR value (#7, #9)
  unknown lookup     the IP or the place came back unknown, so the context cannot be judged (#6)
  usual device       the customer's usual device appears on another customer's transactions or
  in the cluster     in a card-testing burst: possible collusion or a compromised phone. A
                     takeover from another device on the victim's account does not count (#20).
  conflict           one evidence line points to legit (usual device and home city) and one to
                     fraud (device or IP shared with another customer, a card-testing stage, a
                     known-bad match) on the same transaction (#15)

The fifth trigger in the design, fewer than two grounded lines, is a property of the draft
and is enforced by the grounding check (check 6), not here.
"""
from __future__ import annotations

from dataclasses import dataclass

from fraudcase.agent.tools import CaseTools, ToolResult


# Every reason a case may go to a human. The pre-check uses the first five; the sixth comes
# from the draft (the grounding check). A needs_human summary must name one of them.
HANDOFF_REASONS = ("tool failure", "decisive field is ERROR", "lookup came back unknown",
                   "customer's usual device is in the fraud cluster", "evidence lines conflict",
                   "fewer than two grounded lines")


@dataclass(frozen=True)
class Handoff:
    reason: str
    detail: str


def precheck(tools: CaseTools, calls: list[ToolResult]) -> Handoff | None:
    failed = [c for c in calls if not c.ok]
    if failed:
        return Handoff("tool failure", "; ".join(f"{c.tool}: {c.error}" for c in failed))
    by = {c.tool: c for c in calls}
    ctx = by["get_transaction_context"].data
    if ctx["dq"]["errors"]:
        return Handoff("decisive field is ERROR", "; ".join(ctx["dq"]["errors"]))
    unknown = []
    if by["ip_intel"].data.get("status") == "unknown":
        unknown.append("IP: " + by["ip_intel"].data["reason"])
    if by["geo_time"].data.get("country") is None:
        unknown.append("place: " + by["geo_time"].data.get("country_status", "unknown"))
    if unknown:
        return Handoff("lookup came back unknown", "; ".join(unknown))

    txn = ctx["transaction"]
    row = tools.t[tools.t["transaction_id"] == txn["id"]].iloc[0]
    me = txn["customer"]
    shared = [label for col, label in [("device_customers", "device"), ("ip_customers", "IP"),
                                       ("ip24_customers", "IP /24")]
              if isinstance(row[col], str) and set(row[col].split(",")) - {me}]
    if "IP" in shared and "IP /24" in shared and row["ip_customers"] == row["ip24_customers"]:
        shared.remove("IP /24")                      # the same link, counted once
    pattern = by["detect_patterns"].data
    fraud_lines = shared + (["card-testing stage"] if pattern["card_test"]["stage"] else []) \
        + (["known-bad match"] if pattern["known_bad"]["kind"] and pattern["known_bad"]["status"] == "confirmed"
           else [])
    usual = ctx["profile"]["usual_device"]
    t = tools.t
    on_others = t[(t["device_id"] == usual) & (t["customer"] != me) & t["key_valid"]]
    in_burst = t[(t["device_id"] == usual) & (t["card_test_stage"] != "")]
    if len(on_others) or len(in_burst):
        ids = sorted(set(on_others["transaction_id"]) | set(in_burst["transaction_id"]))
        return Handoff("customer's usual device is in the fraud cluster",
                       f"{usual} on " + ", ".join(f"#{int(i)}" for i in ids))
    legit_line = ctx["is_usual_device"] and ctx["in_home_city"]
    if legit_line and fraud_lines:
        return Handoff("evidence lines conflict",
                       "usual device and home city vs " + ", ".join(f"{x} shared with another customer"
                                                                     if x in ("device", "IP", "IP /24") else x
                                                                     for x in fraud_lines))
    return None
