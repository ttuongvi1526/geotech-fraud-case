# GeoTech account takeover – write-up

Every number comes from the code ([README](README.md)); the reasoning is in [evidence](docs/1_evidence_analysis.md), [appendix](docs/1_appendix.md), [detection](docs/2_detection_design.md) and [agent](docs/3_agent_design.md).

## Part 1 – Read the evidence

I checked data quality first. An **ERROR** value cannot be true and is removed from evidence, distances and links. A **WARNING** value is odd but possible and is kept as context only.

| Value | Class | Effect |
|---|---|---|
| #7 latitude −92.25 | ERROR | No location remains, so the row is `can't tell` |
| #9 IP 156.33.**341**.9 | ERROR | Its "156.33" prefix is not read as a ring link, so the row is `can't tell` |
| #3, 5, 8, 17–20 at 38.8977, −77.0365 | WARNING | 2–104 m from the **White House**: likely a default or spoofed point |

The ring's IPs belong to the **US Senate** and Amazon CloudFront, so "Washington" looks fabricated. IP holders and places come from lookup files in `data/lookups/`; a new IP or place returns `unknown` with a reason, never a guess.

**Verdicts** weigh five lines of evidence: infrastructure link (A), profile deviation (B), impossible travel (C), behaviour (D) and customer report (E). A `fraud` verdict needs A or D. Confidence is High, Medium or Low, since no labels support a percentage.

| Verdict | Rows | Main reason |
|---|---|---|
| fraud | #2, 8, 17–20 (High) · #3, 5, 10 (Medium) | Device `A8:20…`, card tests, then a cash-out · the Senate range 156.33.241.x only |
| can't tell | #4, 6 · #7, 9 · #15 | No link · a decisive ERROR · an IP shared with #4 |
| legit | #1, 11–14, 16, 21 | Usual device; Minh's trip fits a flight; #21 is Lan at home |

#3, #5 and #10 reach the ring only through the Senate range: a fake value repeated across sessions, including #2 on the ring's device, still marks one operator's tooling. If the range turns up on unrelated customers, all three drop to `can't tell` ([what each verdict depends on](docs/1_evidence_analysis.md#what-each-verdict-depends-on)). Every impossible-speed pair has a White House point on one side, so it shows inconsistent records, not travel: #21's flag is a false positive.

**Connections.** Device `A8:20…` switched from Lan to Thao and back within 19 minutes on Sep 19, so one operator ran both accounts. Minh's link is weak: #4 and #15 share a Comcast business IP, which could be his company's VPN exit.

**Was the freeze right?** Not as done. Checking Minh was reasonable; freezing a known traveller's card without a call or OTP was too blunt, while Thao kept being charged until Sep 25.

## Part 2 – Detection design

The base rate is 0.4%, and analysts can review 300 transactions a day.

| Rule | Precision | Recall | Load vs capacity | Recall if 300 reviewed |
|---|---:|---:|---:|---:|
| A: IP country ≠ GPS country | 10% | 75% | 5.0× | 15% |
| B: new device + new vendor + > 3× avg | 36% | 45% | 0.8× | 45% |

Since 150 + 90 > 200, at least 40 frauds are caught by both, so A-only flags are 4.3–8.5% fraud: 50 of them lift the catch from 90 to only 92–94 a day.

**Decision: B goes into the review queue, and A runs in shadow.** A can later trigger an OTP step-up, only with a new device and a second anomaly, after 14 shadow days at ≥ 20% precision and ≤ 500 step-ups a day. A misses Lan's fraud because the Senate IP and the White House GPS both say "US"; B misses Thao's because each charge stayed at or below 3× her one clean purchase. The true A–B overlap, money per fraud and action costs could change the decision.

**Report-based labels mislead.** Lan disputed 1 of her 4 fraud charges, so "200 a day" is a floor; customers notice large charges, which flatters B.

**New signal: card testing.** Three or more charges ≤ 50k within 10 minutes on a non-usual device raise an **early warning**; ≥ 1M within 30 minutes is the **cash-out**. The warning fires at #19, **14 minutes before** the 4.8M #20, which A and B cannot see. Honest top-ups on a new phone could trip it, so it steps up rather than blocks. Cross-account and 24-hour versions run in shadow.

**Two more layers.** A **known-bad list** from confirmed fraud blocks a repeat charge from `A8:20…`, which passes A, B and card testing; Thao's unconfirmed range only sends to review. Routing takes the highest priority and, separately, the strongest action, so #20 is blocked. A **new-device drain** signal compares 7-day new-device spend with clean history: it trips at Thao's #4, before 19.2M of later charges. The report compares signals by fraud VND per review slot as well as by count.

## Part 3 – The AI investigation agent

**Review of the #20 summary.** The verdict is right but 8 of 11 claims fail: it invents chargebacks, calls the ring's device new, copies #8's IP, calls a Senate IP a "known VPN", reads GMT+7 as local time and proposes closing the victim's account. It misses the card tests and the account switching ([each ruling](docs/3_agent_design.md#311-sentence-by-sentence)).

**Agent flow.**

```mermaid
flowchart LR
    A(["Disputed txn"]) --> C["5 read-only tools"]
    C --> D{"Hand-off<br/>trigger?"}
    D -- yes --> H[["needs_human"]]
    D -- no --> F["LLM drafts claims,<br/>each citing a tool"]
    F --> G{"Grounding check<br/>in code"}
    G -- "fail after 2 revisions" --> H
    G -- pass --> O(["Analyst approves"])
```

It hands over when a decisive field is an ERROR (#9), a lookup is unknown (#6), evidence conflicts (#15), a tool fails, fewer than two lines are grounded (#4), or the customer's **usual** device is in the fraud cluster (fraud from another device, as in #20, does not count), with the reason, facts and open questions.

**Tools** wrap tested modules, are read-only, date their source and return `unknown` rather than guess. The model does no maths: it slips on time zones, while a tool returns a checkable number.

| Tool (input) | Returns | Prevents |
|---|---|---|
| `get_transaction_context` (txn) | Profile, clean history, disputes | "Chargebacks" |
| `geo_time` (txn) | Local time, speed, location flags | "8:50 PM local" |
| `lookup_entity_links` (device, IP) | Accounts and txns using it | "Never seen" |
| `ip_intel` (IP, date) | Holder, kind, as-of date | "Known VPN" |
| `detect_patterns` (customer, txn) | Card tests, travel pairs, known-bad | Missing #17–19 |

**Grounding check.** The model writes claims into a fixed schema; code checks that each cites a tool call, matches its values, takes numbers from a tool, checks the wording against the value (a "never" citing 2 accounts fails) and uses no ERROR value, plus confidence, action policy, completeness (including every routing signal that fired) and whether the verdict follows from the tools (fraud needs a link or pattern; legit cannot have one). Analysts never read the model's wording: each line is written by a template from the tool value. This runs today without a model: `python -m fraudcase.agent 20` fails exactly the 8 bad claims and passes the corrected summary; all 44 one-element mutations, including verdict flips, are rejected. It can still miss wrong reasoning the verdict rule does not cover, stale sources, and spoofing that leaves records clean.

**System prompt** ([297 words](docs/3_agent_design.md#35-system-prompt--300-words)) fixes the output, forbids invented history, copied values, closing a victim's account and acting alone, and lists the hand-off triggers.

**Trust it.** Track the **unsupported-claim rate** on first drafts and the **analyst override rate**, with planted errors to catch rubber-stamping. A regression suite holds one case per Part 1 verdict; the key ones are [#20, #9 and #21](docs/3_agent_design.md#361-three-test-cases-before-analysts-rely-on-the-agent).

## Assumptions and AI use

**Assumptions.** Times are GMT+7; "home" is within 50 km; above 1,000 km/h is impossible; the clean baseline is the median of earlier clean rows; IPs link by /24; IP holders are today's registry records; only #20 is a confirmed label.

**How I used AI tools.** An AI coding assistant drafted most of the code, tests and docs. Five rounds of AI-assisted review reports on the repo found bugs and overclaims and suggested the later additions (known-bad list, drain signal, coded grounding check, wording and verdict checks), which I built with the assistant and checked by running code. My own calls are the verdicts, the new signal, the rule decision and the agent's principles. Two disagreements: it read meaning into #9's invalid IP and called #4 and #6 fraud from Thao's general complaint; I kept all three `can't tell`. It proposed an OTP for every Rule A flag, burdening over a thousand honest customers a day; I narrowed A to a shadow-first tier. The full account, with a third disagreement, is in [judgment notes J11–J12](docs/judgment_notes.md#j11-how-i-used-ai-tools-the-full-picture).
