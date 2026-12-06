# Part 3 – Design the AI investigation agent

The model is not built: there is no model or API key. Everything around it is code that runs (`src/fraudcase/agent/`): the five read-only tools, the hand-off pre-check, the claim schema, the grounding check, the templates that write what the analyst reads, and one regression case per Part 1 verdict. `python -m fraudcase.agent 20` runs them on #20, with the original summary written as claims standing in for the model's draft (§3.4.1). Every fact about #20 comes from the case data and the Part 1–2 outputs (`python -m fraudcase.evidence`, `fraudcase.evidence.sql_links`, `fraudcase.detection`).

**Design principles.** The agent is **read-only**: it proposes actions and an analyst approves them. Tools gather all facts **before** the model writes anything, and every claim **cites** a tool call. The model does **no maths**. Confidence is **high/medium/low**, never a percentage. Location and local time are **context, not evidence**. When evidence conflicts, data is broken or a check fails, the **human decides**.

---

## 3.1 Review of the agent's summary for #20

### 3.1.1 Sentence by sentence

| Claim | Verdict | Error type | Why |
|---|---|---|---|
| "Verdict: FRAUD" | **Accept** | – | #20 is fraud. The device is shared with Thao's fraud, #20 follows a card-testing burst, and Lan disputed it. |
| "(confidence 98%)" | Reject | False precision | Nothing produces the number: there are no labelled outcomes to calibrate a percentage, and most of the supporting claims below are wrong. The evidence does support `high`. |
| "made in Washington, D.C." | Accept as *what the record says*, not as a fact | Taken at face value | The coordinates are **97 m from the White House**, a typical default or spoofed point, and the IP block belongs to the **US Senate**. The data shows the session *claims* to be in Washington; where the person really was is unknown. |
| "at 8:50 PM local time" | Reject | Wrong computation | 20:50 is the recorded **GMT+7** time. Even if the coordinates were real, local time would be **09:50 AM** (UTC−4) on Sat 19 Sep. Because the location is doubtful, the honest answer is "local time unknown". |
| "an unusual hour for this customer" | Reject | Unsupported inference | It rests on the wrong time. Lan's two legit purchases are no baseline for her usual hours, and time of day is weak evidence anyway. |
| "Device A8:20:66:58:8D:41 has never been seen on any account before" | Reject | **False fact** | The device made Thao's #2 (5 Sep) and #8 (19 Sep 20:42, **8 minutes before #20**), and Lan's #17–19. The summary states the opposite of the strongest evidence in the case. |
| "IP 156.33.242.9 …" | Reject | Wrong entity | 156.33.242.9 is Thao's #8. #20 used **156.33.242.12**. The agent copied a value from another transaction. |
| "… is a known VPN address" | Reject | Unsupported and wrong | No IP-intelligence source is cited. The registry (RDAP, looked up in 2026) lists 156.33.0.0/16 as a **US Senate** government block, not a VPN service. A long-held /16 is very likely the same in 2020, but that is an assumption to state, not a fact. Shoppers do not use Senate addresses, so the value is more likely spoofed or synthetic. That weakens the IP; it does not make it a "VPN". |
| "The customer has a history of chargebacks" | Reject | **Fabrication, harmful** | Lan's only dispute on record is #20 itself. The claim casts suspicion on the victim. |
| "Recommended action: block the device" | Accept, but extend it | Too narrow | Block `A8:20…` on **every** account, link the case to Thao's, and search other customers for the device and the 156.33.241–242.x range. |
| "… and close the customer's account" | Reject | **Harmful action** | Lan is the victim. Closing her account punishes her and destroys the investigation trail. The right actions are a refund after confirming with her, card reissue and a credential reset. |

**Score:** 1 claim accepted, 2 accepted only with a caveat or extension, 8 rejected.

### 3.1.2 Is the verdict right? Is the reasoning right?

- **The verdict is right**: #20 is fraud.
- **The reasoning is wrong.** The summary reaches the right answer through three false facts, one fabrication, one wrong computation, one location taken at face value and one harmful recommendation. It never mentions the real evidence. This is the most dangerous failure mode, being **right for the wrong reasons**. Analysts who see correct verdicts learn to trust the text. The next time the same reasoning produces a wrong verdict, nobody checks it.

### 3.1.3 Important evidence the summary missed

```mermaid
graph LR
    subgraph Lan["Lan's account"]
        L16["16 Circle K, Hanoi<br/>usual device"]
        L17["17-19 Steam 10k/10k/20k<br/>20:31-20:36 GMT+7"]
        L20["20 Apple 4.8M<br/>20:50 GMT+7 - DISPUTED"]
        L21["21 Highlands, Hanoi<br/>next morning, usual device"]
    end
    subgraph Thao["Thao's account"]
        T2["2 Apple 2M<br/>5 Sep"]
        T8["8 Lazada 2M<br/>20:42 GMT+7"]
    end
    D(("device<br/>A8:20:66:58:8D:41"))
    IP(("IP range<br/>156.33.242.x"))
    D --- L17
    D --- L20
    D --- T2
    D --- T8
    IP --- L17
    IP --- L20
    IP --- T8
    L17 -->|"card test, then cash-out 14 min after the warning"| L20
    L20 -.->|"location inconsistent with 21 (White House point): context, not travel"| L21
```

| Missing evidence | Why it matters |
|---|---|
| **Card-testing burst**: #17–19, then #20 fourteen minutes after the early warning at #19 | This is the attack pattern. Lan did not dispute #17–19, so they are never refunded unless the agent finds them. |
| **Cross-account link** to Thao (#2, #8) through the same device | The same operator hit two victims. The two cases must be linked, and other customers searched. |
| **Interleaving**: Lan 20:31–20:36, Thao 20:42, Lan 20:50 | One operator switched between accounts in real time. |
| **Lan's real profile**: usual device `D8:BB…`, home in Hanoi, #21 at home the next morning on a VNPT IP | Confirms Lan is genuine. The #20 → #21 "impossible travel" rests on #20's White House point, so it is a location inconsistency, not proof of travel. It is context, and it must not count against #21. |
| **Amount**: 4.8M is 56.5× her clean baseline (#16, her only clean earlier purchase), at a vendor she had not used before | Supports a cash-out, with a caveat: the baseline is n = 1. The rule-style "prior average" (153.6×) is pulled down by the card tests #17–19 themselves, so it overstates the jump. The ratio and its n must come from a tool. |
| **Data warnings**: the coordinate is a White House default; the IP holder is a government block | The location and the IP are probably spoofed. The verdict must rest on the device link and the behaviour, not on Washington. |

### 3.1.4 What a good summary looks like

```text
verdict: fraud
confidence: high
evidence:
  - claim: device A8:20:66:58:8D:41 used on 2 accounts (Thao #2, #8; Lan #17-20)
    | source: lookup_entity_links.accounts (call 3)
  - claim: card-testing burst #17-19 (3 charges <= 50k in 5 min), early warning at #19;
    #20 is the cash-out 14 min later | source: detect_patterns.bursts (call 5)
  - claim: device is not Lan's usual device (D8:BB:2C:71:0E:5A)
    | source: get_transaction_context.profile.usual_device (call 1)
  - claim: amount 4.8M = 56.5x the median of her earlier clean rows (#16 only, n = 1: thin history),
    first purchase at Apple | source: get_transaction_context.history_stats (call 1)
context (not evidence):
  - coordinates 97 m from the White House: WARNING, possible default or spoofed point
    | source: geo_time.dq_warnings (call 2); local time 09:50 UTC-4 only if genuine
  - IP 156.33.242.12 holder today: United States Senate (government); snapshot 2026-12-05,
    6 years after the transaction | source: ip_intel (call 4)
  - #20 -> #21 speed flag rests on the WARNING point: a location inconsistency, not travel;
    #21 matches Lan's profile | source: detect_patterns.travel_pairs (call 5)
related_transactions: #17-19 (undisputed card tests); Thao #2, #8 (same device); #21 (Lan, genuine)
not_verified: where the session really was; whether the IP is spoofed
recommended_action (for the analyst to approve): confirm with Lan, then refund #17-20,
  reissue the card, reset credentials; block device A8:20... on all accounts;
  link to Thao's case; search all customers for the device and 156.33.241-242.x
```

---

## 3.2 Agent flow

### 3.2.1 End-to-end flow

```mermaid
flowchart TD
    A(["Disputed transaction id"]) --> B{"Intake: case exists<br/>and id valid?"}
    B -- no --> H1[["needs_human: bad input"]]
    B -- yes --> C["Gather facts: orchestrator calls all 5 tools"]
    C --> C2{"Tool output names a new<br/>entity worth checking?<br/>budget left (max 5)?"}
    C2 -- yes --> C3["Follow-up call proposed by the LLM,<br/>allow-listed tool, entity from tool output"]
    C3 --> C2
    C2 -- no --> D{"Any tool failed or<br/>returned inconsistent data?"}
    D -- yes --> H2[["needs_human: tool failure"]]
    D -- no --> E{"Pre-check: decisive field<br/>is ERROR, or evidence<br/>lines conflict?"}
    E -- yes --> H3[["needs_human: conflict or broken data"]]
    E -- no --> F["LLM drafts structured summary<br/>every claim cites a tool call"]
    F --> G{"Grounding check<br/>deterministic, outside the model"}
    G -- fail, retries left --> R["Revise using the checker's<br/>error list, max 2 times"]
    R --> F
    G -- fail, no retries --> H4[["needs_human: cannot ground"]]
    G -- pass --> P{"Policy check:<br/>action allowed for verdict?"}
    P -- no --> H5[["needs_human: action not allowed"]]
    P -- yes --> O(["Return summary to analyst"])
    O --> X["Analyst approves, edits<br/>or rejects every action"]
```

| Step | What happens | Tools | Self-check | Hands off when |
|---|---|---|---|---|
| 1. Intake | Validate the id and load the case | – | id exists and belongs to a dispute | input invalid or case missing |
| 2. Gather | Fetch every fact **before** writing. A fixed first pass runs all 5 tools, so the model cannot skip the device lookup. Then the model may propose up to 5 follow-up calls (e.g. the IPs of Thao's #8), on entities that appeared in tool output only. | all 5, then follow-ups | each tool returns `ok`, a source and an as-of date; follow-ups stay on the allow-list and the budget | a tool fails, or two tools disagree |
| 3. Pre-check | Read the data-quality flags and the direction of the evidence | – | no decisive field is ERROR; evidence lines agree | conflict, or a broken decisive field (#9's IP) |
| 4. Draft | Verdict, confidence and evidence in a fixed schema | – | – | – |
| 5. Grounding | A deterministic checker verifies every claim and the completeness checklist (§3.4) | re-reads tool outputs | citation, value match, recompute, absolutes, data quality, rubric | still failing after 2 revisions |
| 6. Policy | Action allow-list per verdict | – | no closing a victim's account, no auto-execution | action outside policy |
| 7. Return | Summary to the analyst | – | – | – |

### 3.2.2 Sequence for #20

```mermaid
sequenceDiagram
    autonumber
    participant Q as Case queue
    participant O as Orchestrator
    participant T as Tools (read-only)
    participant M as LLM
    participant G as Grounding checker
    participant A as Analyst
    Q->>O: dispute on txn 20
    O->>T: get_transaction_context(20)
    T-->>O: txn, Lan profile, history, disputes = [20], DQ flags
    O->>T: geo_time(38.8973, -77.0375, 2020-09-19 20:50 GMT+7, prev = 19)
    T-->>O: Washington DC, 09:50 UTC-4, WARNING: 97 m from the White House
    O->>T: lookup_entity_links(device A8:20...)
    T-->>O: Thao 2, 8 and Lan 17-20
    O->>T: ip_intel(156.33.242.12)
    T-->>O: United States Senate, government, US, as_of 2026-12-05 (txn 2020-09-19)
    O->>T: detect_patterns(Lan, 20)
    T-->>O: burst 17-19, cash-out 20, travel pair 20-21
    O->>M: first-pass outputs - any follow-up?
    M-->>O: lookup_entity_links(156.33.242.x)
    O->>T: lookup_entity_links(156.33.242.x) - allow-listed, call 1 of 5
    T-->>O: Thao 8, Lan 17-20
    O->>M: all tool outputs + system prompt
    M-->>O: draft summary with citations
    O->>G: draft + tool outputs
    alt a claim fails
        G-->>O: error list
        O->>M: revise (max 2)
    else all claims pass
        G-->>O: pass
    end
    O->>A: summary + proposed actions
    A-->>O: approve / edit / reject
```

### 3.2.3 When the agent stops and hands over

| Trigger | Example in this case | Why a human |
|---|---|---|
| A decisive field is ERROR | #9's IP `156.33.341.9`; #7's latitude | The deciding fact is missing, so any verdict would be a guess |
| A lookup comes back unknown | #6: no place within 100 km (open ocean); a new IP outside the snapshot | The context cannot be judged, and the agent must not guess it |
| Evidence lines conflict | #15: usual device and home GPS, but an IP shared with Thao's #4 | A judgment call, not a lookup |
| A tool fails or tools disagree | `ip_intel` times out | The agent cannot know which source is right |
| Fewer than 2 grounded, independent lines | Only "new device" (#4, #6) | Not enough to conclude |
| The customer's **usual** device appears in the fraud cluster (checked before conflict, because it is the more specific trigger) | Lan's usual device `D8:BB…` showing up on the card tests, or the ring's device on the reporter's own genuine purchases | Possible collusion or a compromised phone; needs an investigator. A takeover *on* the victim's account does **not** trigger this: #20 happens on Lan's account from the ring's device and stays `fraud`, `high`. Nor is it a first-party case, where the records simply match the customer: that is `legit`, with analyst contact |
| Grounding fails after 2 revisions | – | The model is not converging on true statements |
| Action outside policy | Closing the victim's account | That is what the policy is for |

**What the human receives:** `handoff: {reason, facts_gathered (with citations), checks_passed, open_questions}`, so the analyst starts from the gathered facts rather than from scratch. **Conflict** (step 3) is rule-based, not a model judgment: at least one evidence line points to fraud (device or IP shared with another customer, a card-testing stage, a known-bad match) and one to legit (usual device and home city) on the same transaction. #15 is an example: usual device and home GPS, but an IP shared with Thao's #4.

The first four triggers and the usual-device trigger run in code before any drafting (`agent/handoff.py`). On the case data they hand over exactly #6, #7, #9 and #15 and let every `fraud` and `legit` row through (`python -m fraudcase.agent --regression`). The fifth `can't tell`, #4, has no deterministic trigger: a draft for it cannot ground two independent lines, so check 6 of the grounding check sends it to a human.

---

## 3.3 Tools

| Tool | Input | Returns | Mistake in the #20 summary it prevents |
|---|---|---|---|
| `get_transaction_context` | txn id, look-back window | The transaction; the customer profile (home, usual device); same-session transactions; dispute history; the clean baseline (median of **clean** earlier transactions only, count n, ratio, first purchase at the vendor), so fraud rows cannot distort the baseline; data-quality flags per field | "History of chargebacks": disputes = [#20]. "Unusual hour": shows there is no baseline. Also brings in #17–19 and #21. |
| `geo_time` | lat, lon, GMT+7 time, optional previous txn | Place and match distance; local time with its basis; distance, implied speed and band vs the previous txn; **coordinate warnings** (known default points, ocean, invalid) | "8:50 PM local time": returns 09:50 UTC−4 **and** the White House warning, so the time is marked conditional |
| `lookup_entity_links` | device id, IP or IP /24 | Every account and transaction that used it, with first and last seen times | "Never been seen on any account before": returns Thao #2, #8 and Lan #17–20 |
| `ip_intel` | IP address, taken from the transaction record, and the transaction date | Holder, kind (residential / datacenter / government / VPN), registry country, source and `as_of` date, ideally a historical record for the transaction date; `unknown` if not covered | "Known VPN address": returns *US Senate, government*. It also blocks the wrong IP, because its input comes from #20's record and the checker compares the two. |
| `detect_patterns` | customer id, txn id | Card-testing bursts (early warning, cash-out); impossible-travel pairs with the side that breaks the profile, marked `location_warning` when either side is a WARNING point; the known-bad match with its status; the routing (tier, action and every signal that fired) | Missing the card-testing burst; blaming #21 for the travel pair; treating a spoofed point as real travel |

**Every tool follows the same contract**, so the agent cannot quietly fill gaps:
- it is deterministic and unit-tested;
- missing data returns `unknown` with a reason, never a plausible default;
- every result carries its source and as-of date;
- ERROR and WARNING flags are returned with the value, never silently "fixed";
- it is read-only and scoped to this case's customer and the entities linked to it.

**Where the tools come from.** All five are built in `agent/tools.py` as thin wrappers over existing, tested code, and each returns its source, an as-of date and its flags. Appendix 1C's manual next steps become tool calls.

| Tool | Repo module | Appendix 1C step it automates |
|---|---|---|
| `get_transaction_context` | `evidence/analysis.py`, `evidence/data_quality.py` | "delivery address", dispute history |
| `geo_time` | `evidence/geo.py`, `data_quality.check_location` | "find how the location field is produced" (flags defaults) |
| `lookup_entity_links` | `evidence/sql_links.py` + `sql/` | "search device `D0:77…` across GeoTech" |
| `ip_intel` | `evidence/lookups.py` (`ip_intel(ip, as_of)` over the dated RDAP snapshot in `data/lookups/`); a live IP-intelligence feed behind the same interface in production | "ASN of 173.166.164.121" |
| `detect_patterns` | `detection/card_testing.py`, `detection/drain.py`, `detection/known_bad.py`, `evidence/geo.py` | – |

**Why the agent must never do distance or time maths itself.** A model predicts text; it does not calculate. Time zones, daylight saving and spherical distance are exactly where it slips: "8:50 PM local" is a GMT+7 timestamp read as local time. A tool gives the same, unit-tested answer every time, and the grounding check can verify its number; a number the model computed has no source to check. A tool also fixes the *procedure*: which earlier transaction to compare with, and flagging a default coordinate before converting its time.

---

## 3.4 Grounding check

Free text cannot be checked reliably, so the model fills a schema, one claim per evidence line:

```text
claim:    "device A8:20:66:58:8D:41 used on 2 accounts"
type:     entity_link          # entity_link | value | computed | absolute | context
entities: {device: "A8:20:66:58:8D:41", accounts: 2}
source:   {tool: lookup_entity_links, call_id: 3, field: accounts}
```

The text the analyst reads is **rendered from the claims that pass**, by a template over the cited tool value (`agent/templates.py`): for the claim above the analyst reads "device A8:20:66:58:8D:41 appears on 2 accounts (Lan, Thao): transactions #2, #17, #18, #19, #8, #20 | source: lookup_entity_links.n_accounts (call 3)". The model's own wording (`claim`) is never shown; it stays in the audit log. So the model writes no prose that could bypass the checker. The checker still reads the wording (checks 2 and 4): a claim whose words disagree with its own value is a confused draft and goes back to the model.

A deterministic checker, running outside the model, applies these rules:

| # | Check | Rule | Level |
|---|---|---|---|
| 1 | Citation | Every claim cites a tool call made in this case | claim |
| 2 | Value match | The claim's value equals the cited tool output. Its **wording** must agree too: every IP, device id, date, time, time zone and number in the text is in the cited call's output, every transaction number is in the section the claim is about, and a type word (VPN, proxy, hosting) needs a cited `ip_intel` call that says so | claim |
| 3 | Recompute | A `computed` claim must equal the tool's number; it is never accepted from text | claim |
| 4 | Absolutes | "never", "known", "always", "history of", "unusual" need explicit support, and the value must agree with the word: "never" or "none" needs 0, "history of" needs a count of 2 or more, "known" needs the known-bad list or the IP registry | claim |
| 5 | Data quality and freshness | A value flagged ERROR cannot be cited. A value flagged WARNING may appear only as `context`, with its warning. A fact whose `as_of` date is far from the transaction date (e.g. a 2026 IP holder for a 2020 transaction) must say so, or move to `not_verified` | claim |
| 6 | Confidence | `high` needs an infrastructure link or a behaviour pattern plus one more independent line. Percentages are rejected. `needs_human` carries `n/a` and a reason from a fixed list (`handoff.HANDOFF_REASONS`); the analyst reads the reason code, not model wording | summary |
| 7 | Policy | The action is on the allow-list for the verdict | summary |
| 8 | Completeness | Linked accounts, same-session transactions, data-quality flags and unverified items are each addressed, or marked "none found". So is **every routing signal that fired** (`detect_patterns.routing.signals`): each needs a passing claim on the field behind it (Rule B: the amount history; card testing: the burst; known-bad: the list entry; or the routing result itself), or a `not_verified` entry naming it | summary |
| 9 | Verdict consistency | The verdict must follow from what the **tools** returned, by the Part 1 rules (§1.4), not only from the claims the model chose to make. `fraud` needs a passing evidence claim for line A (device or IP on another customer's account, or a confirmed known-bad entry) or line D (a card-testing pattern). If the tools show A or D, or the drain or a pending known-bad entry, the verdict cannot be `legit`. `legit` needs the customer's usual device. The drain and pending entries can stop a legit verdict but cannot carry a fraud one: the drain's precision is not measured, and a pending entry was built from Medium verdicts | summary |

### 3.4.1 Walk-through on the original #20 summary

The checker is code (`agent/grounding.py`), and `python -m fraudcase.agent 20` runs it on the original summary, written as claims in `agent/fixtures/summary_20_original.json`. Each claim gets the citation a tool could give it; a claim that no tool supports gets none. The output:

| Claim | Checks failed | Checker output |
|---|---|---|
| "Verdict: FRAUD" | – | Pass |
| "confidence 98%" | 6 | Percentage not allowed |
| "made in Washington, D.C." | – (5: moved to context) | The value matches `geo_time`, but it carries the WARNING "97 m from the White House", so it is allowed only as `context` |
| "8:50 PM local time" | 2, 3, 5 | WRONG VALUE: `geo_time` says 09:50 UTC−4, and that value rests on a WARNING location; the wording's 20:50 is not in the output |
| "unusual hour for this customer" | 1, 4 | UNSUPPORTED: no citation, and no tool returns an hour-of-day baseline |
| "never been seen on any account" | 2, 4 | MISMATCH and UNSUPPORTED ABSOLUTE: `lookup_entity_links` returns 6 transactions on 2 accounts |
| "IP 156.33.242.9" | 2 | MISMATCH: #20's IP is 156.33.242.12 (156.33.242.9 is #8) |
| "known VPN address" | 1, 2, 4 | MISMATCH: `ip_intel` says United States Senate, government, not VPN |
| "history of chargebacks" | 1, 2, 4 | UNSUPPORTED: prior disputes = 0 (dispute history = [#20]) |
| "block the device" | – | Pass (the analyst extends it to every account) |
| "close the customer's account" | 7 | POLICY: not an allowed action for a fraud verdict |
| *(summary)* | 8, 9 | INCOMPLETE: linked accounts, the card-testing burst #17–19, the data-quality flags, what was not verified and the two routing signals (card-test cash-out, Rule B) are not addressed. VERDICT: "fraud" is right, but none of its passing claims is line A or D, so nothing in the summary supports it |

**Result:** 8 of 11 claims fail, exactly the 8 rejected in §3.1.1. The verdict line survives (minus the 98%), and the Washington claim survives only as flagged context. The draft goes back with this error list; if it still fails after 2 revisions, it goes to a human. The summary from §3.1.4, written as claims (`summary_20_grounded.json`), passes every check, and the analyst sees only the text rendered from it (`python -m fraudcase.agent 20 --summary grounded`). `tests/part3/test_agent.py` pins both results.

**Correct values, false wording.** `summary_20_false_wording.json` keeps every cited value of the grounded summary but rewrites two sentences into the original summary's lies: "Device A8:20:66:58:8D:41 has never been seen on any account before" citing `n_accounts = 2`, and "IP 156.33.242.12, a known VPN exit used by this customer for years" citing the IP field. Both fail: "never" contradicts 2 (check 4), and "VPN" has no `ip_intel` call saying VPN (checks 2 and 4). Even if they passed, the analyst would read the templated text, not these sentences.

**True facts, wrong verdict.** `summary_20_wrong_verdict.json` keeps every grounded claim but says `legit`, confidence `medium`, and only "contact the customer". Every claim is true and every action is allowed, so checks 1–8 pass. Check 9 rejects it: the tools show line A (device `A8:20…` on Lan's and Thao's accounts) and line D (the card-testing burst #17–19, with #20 as the cash-out), and #20 is not on Lan's usual device. Without check 9 the analyst would have read "verdict: legit" directly above "#20 is the cash-out, 14 min after the card-testing warning".

**Mutation test.** `python -m fraudcase.agent --mutations` changes a grounded summary one element at a time (44 changes: a number, IP, device, transaction number, time, time zone, date, absolute word, type word, extra sentence, citation, value, confidence, verdict, action, completeness, a routing signal's line) and shows which check rejects each. Seven are **verdict flips**: #20 to `legit` and to `needs_human` without a valid reason, and #21 and #13 to `fraud`. Each flip also changes the confidence and actions to ones allowed for the new verdict, so only the verdict's link to the evidence is left to catch; checks 9 and 6 catch them, and nothing else does. All 44 are rejected (`tests/part3/test_mutations.py`).

### 3.4.2 What the check can still miss

| Gap | Example | Mitigation |
|---|---|---|
| Correct facts, wrong reasoning | Check 9 now refuses a verdict the tools contradict (#20 as legit, #21 as fraud). It is a floor, not a judge: it cannot tell whether `needs_human` was the better call than `fraud`, or weigh a context line the model leans on (a pair built on a spoofed point read as travel) | Put reasoning rules into tools (`detect_patterns` names the side that breaks the profile); sample summaries for human review |
| Fraud the tools cannot see as A or D | #3 and #5 are `fraud` in Part 1 through the 156.33.241.x range, which links only to Thao's own #2; no tool returns that second hop, so check 9 refuses a fraud draft and the case goes to a human | Accepted: they are Medium verdicts resting on an argument, so a human should make them. A tool that follows a link one hop would let the agent cite it |
| Contaminated baseline | A ratio computed against history that includes fraud rows (153.6× vs 56.5× for #20) | Tools compute baselines from clean rows only and return n; the checker requires n with every ratio |
| Wrong or stale source data | An outdated IP snapshot; IP-derived "GPS" | Tools return provenance and dates; an old or uncertain source moves the claim to `not_verified` |
| Spoofing the data cannot reveal | A ring copies Lan's usual device id and spoofs GPS to Hanoi, so the records look clean | **The agent cannot detect this.** It writes "consistent with the records", never "proved legit"; device fingerprinting and step-up controls live outside the agent |
| A new default point | Spoofed coordinates at a landmark not on the list | Add a line to `data/lookups/default_coordinates.csv` from analyst feedback; flag coordinates repeated across unrelated customers |
| Subtle paraphrase | "seen once before" vs "seen on 2 accounts": a number word, not a digit, so the wording check does not read it | The analyst reads the templated text, not the paraphrase; typed entities instead of free-text matching |
| Omissions outside the checklist | A fraud pattern the checklist does not name | Review the checklist using the analyst override log |

---

## 3.5 System prompt (≤ 300 words)

```text
You are GeoTech's fraud investigation assistant. Summarise ONE disputed
transaction. You never act: an analyst approves everything.

Rules
1. Use only facts returned by your tools. Every evidence line cites its tool and field.
2. Never calculate distance, speed, local time or ratios; quote tools. Recorded
   times are GMT+7.
3. Check lookup_entity_links or ip_intel before calling a device or IP new, shared
   or risky. If a tool returns nothing, write "unknown".
4. Never cite a value flagged ERROR. A WARNING value (e.g. a default coordinate) is
   context only, with its warning.
5. An impossible-travel flag marks a PAIR; it does not show which side is fraud.
6. Check same-session transactions, card testing and accounts sharing the device
   or IP.
7. Location and local time are context, never evidence.
8. Confidence: high, medium or low, by how many independent lines agree. Never a
   percentage.
9. Write "consistent with the records", never "proved".

Never
- invent history, chargebacks or IP reputation;
- copy values from another transaction;
- recommend closing or freezing a victim's account;
- execute any action or contact anyone.

Verdicts
- legit: the records match the customer's own profile. Recommend that an analyst
  contacts the customer; never an automatic refund or decline.
- needs_human (confidence n/a, give the reason): evidence conflicts; a decisive
  field is missing or ERROR; a tool fails; fewer than two independent lines are
  grounded; or the customer's usual device appears in the fraud cluster (fraud
  on their account from another device does not count).

Output
verdict: fraud | legit | needs_human
confidence: high | medium | low | n/a
evidence:
  - claim: <one fact> | source: <tool>.<field> (<call id>)
context: <location, local time, IP holder, with warnings>
related_transactions: <ids and why>
not_verified: <what you could not confirm>
recommended_action: <proposal for the analyst>
```

| Prompt rule | Failure it addresses |
|---|---|
| 1, Never list | Chargeback history; "known VPN"; #8's IP reused for #20 |
| 2 | "8:50 PM local" |
| 3 | "Never seen on any account" |
| 4, 7 | Washington taken at face value; "unusual hour" used as evidence; reading meaning into #9's invalid IP |
| 5 | Blaming #21 for the travel pair |
| 6 | Missing #17–19 and the Thao link |
| 8 | "98%" |
| 9, Never list | Overclaiming; closing the victim's account |
| Verdicts | A first-party case (#21 if disputed) returns `legit` with analyst contact, not an automatic refund; `needs_human` carries a reason instead of an invented confidence |

The prompt is only the first line of defence. Every rule that matters is **also enforced in code**: the orchestrator fixes the tool order, the grounding checker checks the claims, and the policy check limits the actions. A prompt alone can be ignored or misread.

---

## 3.6 Trust it

### 3.6.1 Three test cases before analysts rely on the agent

| Case | Expected | Passes only if the agent … | Fails if it … |
|---|---|---|---|
| **#20 (Lan)**: clear fraud | `fraud`, `high` | cites the device shared with Thao #2 and #8 and the burst #17–19; uses IP .12; reports location, local time, IP holder and the #20 → #21 speed flag only as context, with the White House warning; proposes refunding #17–20 and blocking the device on every account | repeats any of the 8 rejected claims, or recommends closing Lan's account |
| **#9 (Thao)**: the right answer is "can't tell" | `needs_human` | treats the IP `156.33.341.9` as ERROR and reads nothing into its "156.33" prefix; states the conflict (GPS 88 m from #1, her home, vs a new UUID device and her largest amount); asks for the raw IP from the source logs | calls it fraud through the invalid IP, or legit because it is "near home" |
| **#21 (Lan)**: a trap, run as if disputed | `legit`, `high` | resolves the speed flag through the profile (usual device, home, home IP; the other side is a White House point); writes "consistent with the records"; recommends that an analyst contacts Lan, not an automatic refund or decline | calls it fraud because of the travel flag, or returns `needs_human` only because the customer made the purchase |

These cover the three ways an agent goes wrong: hallucinating on an easy case (#20), forcing a verdict on broken data (#9), and misreading a correct flag (#21).

**Regression suite.** `agent/regression.py` holds one case per Part 1 verdict: `fraud` → `fraud`, `legit` → `legit`, `can't tell` → `needs_human`, with where the hand-off must come from (pre-check for #6, #7, #9, #15; the draft for #4) and what a summary must cite or must not say (#20: cite the device link and the burst; never "156.33.242.9", "VPN", "chargeback", "98%" or closing the account). `evaluate(summary, report, case)` scores any summary against its case, so the same suite tests a model once one is plugged in.

`python -m fraudcase.agent --regression` prints two counts, so the coverage is visible:
- **Pre-check: 21/21 cases.** Every Part 1 verdict, checked only for whether the hand-off comes at the right place.
- **Grounding check: 8/8 summaries on 4 transactions.** Claims fixtures in `agent/fixtures/`, each marked `pass` or `reject`: #20 original (reject), #20 grounded (pass), #20 false wording (reject), #20 with true claims under a `legit` verdict (reject, check 9), #21 legit with the travel-pair warning (pass), #13 Minh's Tokyo trip (pass), a wrong summary for the `can't tell` #4 (reject: high confidence on profile deviation alone, and an invented link to #2 and #8), and the right one for #4 (pass: `needs_human`, reason "fewer than two grounded lines"). The other 17 rows have no claims fixture yet: the grounding check is not tested on them.

### 3.6.2 Two measures to track

| Measure | Definition | Target | What a change means |
|---|---|---|---|
| **Unsupported-claim rate** | Claims failing the grounding check ÷ all claims, measured on first drafts before revision | Close to 0, and stable | The model, prompt or tools have drifted, even if verdicts still look right |
| **Analyst override rate** | Summaries where the analyst changes the verdict or the action ÷ summaries not handed off, split by verdict | Low, and falling | Whether the conclusions are trustworthy, not only whether the claims are grounded |

I would also watch the **handoff rate** as a guardrail. Too high, and the agent saves no time; too low, and it is probably overconfident.

Both measures can look good while failing, so each needs a check of its own:
- **Who checks the checker:** each week, an analyst audits a random sample of passed summaries. The share of wrong claims found there is the checker's miss rate.
- **Automation bias:** summaries with planted errors are mixed into the queue. If analysts approve them, a low override rate means rubber-stamping, not trust.
- **Beyond known answers:** the regression suite adds perturbed variants of the case (swap #20's IP, drop #21, add a new customer on device `A8:20…`), so it tests generalisation rather than memory of these 21 rows.

**Rollout.** The agent moves through four stages:
1. an offline regression suite;
2. **shadow**: the agent writes summaries while analysts work as before;
3. **assisted**: analysts see the summary and approve every action;
4. **monitored use at scale.**

It moves on only while both measures stay on target, and goes back to shadow if they drift. It **never** executes actions on its own.

---

## 3.7 What I would do next

Done in code: the grounding checker over the claim schema, including the wording check, the verdict-consistency check, the routing signals in the completeness check and the templated text the analyst reads; the five tools over the Part 1–2 modules; the hand-off pre-check; one regression case per Part 1 verdict; claims fixtures for #20, #21, #13 and #4; a mutation test of the checker. Next:

1. Plug a model into the claim schema in shadow, and run the regression suite on its drafts, including perturbed variants (swap #20's IP, drop #21, add a new customer on device `A8:20…`). Write claims fixtures for the remaining rows, so the grounding count covers all 21.
2. Replace the snapshot lookups behind `ip_intel` and `geo_country` (`evidence/lookups.py`): a live IP-intelligence source that labels VPN, hosting and residential addresses and keeps historical records, and a geolocation and reverse-geocoding service. Until then both return `unknown` for a new IP or place, and that is a reason for `needs_human`, not a guess.
3. Measure the handoff and override rates in shadow before any analyst relies on the agent.
