# GeoTech account takeover – write-up

Every number comes from the code ([README](README.md)); full reasoning: [evidence](docs/1_evidence_analysis.md) and [appendix](docs/1_appendix.md), [detection](docs/2_detection_design.md), [agent](docs/3_agent_design.md).

## Part 1 – Read the evidence

**Data quality first.** An **ERROR** value cannot be true and is removed from evidence, distances and links (Python and SQL). A **WARNING** value is odd but possible: context only.

| Value | Class | Effect |
|---|---|---|
| #7 latitude −92.25 | ERROR | No location remains: `can't tell` |
| #9 IP 156.33.**341**.9 | ERROR | Its "156.33" prefix is not read as a ring link: `can't tell` |
| #3, 5, 8, 17–20 at 38.8977, −77.0365 | WARNING | 2–104 m from the **White House**: likely a default or spoofed point |

The ring's IPs belong to the **US Senate** and Amazon CloudFront, so "Washington" looks fabricated. #6, in the open ocean, is an anomaly to check. IP holders and GPS countries come from lookups built for these 21 rows: a new IP or place returns `unknown`, so production needs an IP-intelligence feed and a geolocation service.

**Verdicts** weigh five lines: infrastructure link (A), profile deviation (B), impossible travel between valid locations (C), behaviour (D), customer report (E). `fraud` needs A or D. Confidence is High/Medium/Low: no labels support a percentage.

| Verdict | Rows | Main reason |
|---|---|---|
| fraud | #2, 8, 17–20 (High) · #3, 5, 10 (Medium) | Device `A8:20…`, card tests, then a cash-out · the Senate range 156.33.241.x only |
| can't tell | #4, 6 · #7, 9 · #15 | No link · decisive ERROR · IP shared with #4 |
| legit | #1, 11–14, 16, 21 | Usual device; Minh's trip fits a flight; #21 is Lan at home |

#3, #5 and #10 reach the ring only through the Senate range. A fake value repeated across sessions (including #2, on the ring's device) still marks one operator's tooling; if a GeoTech-wide search finds the range on unrelated customers, all three drop to `can't tell`. Every impossible-speed pair has a White House point on one side, so it shows inconsistent records, not travel: #21's flag is a false positive.

**Connections.** The strong link is device `A8:20…` (`shared_devices.sql`): on Sep 19 it switched from Lan to Thao and back within 19 minutes, so one operator ran both accounts. Minh's link is weak: #4 and #15 share a Comcast business IP. It is not the VPN seen on his trip, but could be his company's VPN exit; unknown until GeoTech has the egress list.

**Was the freeze right?** Not as done. Checking Minh was reasonable; freezing a known traveller's card without a call or OTP was too blunt, while Thao's account kept being charged until Sep 25.

## Part 2 – Detection design

The base rate is 0.4%, and analysts can review 300 transactions a day.

| Rule | Precision | Recall | Load vs capacity | Recall if 300 reviewed |
|---|---:|---:|---:|---:|
| A: IP country ≠ GPS country | 10% | 75% | 5.0× | 15% |
| B: new device + new vendor + > 3× avg | 36% | 45% | 0.8× | 45% |

Since 150 + 90 > 200, at least 40 frauds are caught by both, so A-only flags are 4.3–8.5% fraud: 50 of them in B's queue lift the catch from 90 to only 92–94 a day.

**Decision: B goes into the review queue; A runs in shadow.** A can later trigger an OTP step-up, only with a new device and a second anomaly, after 14 shadow days at ≥ 20% precision and ≤ 500 step-ups a day. In the case data A misses Lan's fraud (Senate IP and White House GPS both say "US"). B misses Thao's because the ring kept each charge at or below 3× her one clean purchase (2.0–3.0×); a cleaner average would only flag the undecided #6, #7, #9, so cumulative new-device spend and device churn are the fix.

It could change with the true A–B overlap, money per fraud, action costs, whether A can be ranked, volume swings, and how GPS is produced.

**Report-based labels mislead.** Lan disputed 1 of her 4 fraud charges, so "200 a day" is a floor; customers notice large charges, which flatters B; Minh's silence does not prove he is legit.

**New signal: card testing** (`card_testing.py`). Three or more charges ≤ 50k within 10 minutes on a non-usual device raise an **early warning**; ≥ 1M within the next 30 minutes is the **cash-out**. The warning fires at #19, **14 minutes before** the 4.8M #20. B ignores small amounts and A judges one transaction at a time. Honest game top-ups on a new phone could trip it, so it steps up rather than blocks; tests spread over hours or cards are countered by a 24-hour per-device window and a cross-account version.

## Part 3 – The AI investigation agent

**Review of the #20 summary.** Right verdict, wrong reasoning: 8 of 11 claims fail, and it misses the card tests, the account switching and Lan's genuine #21.

| Claim | Ruling |
|---|---|
| FRAUD (98%) | **Accept the verdict, reject 98%**: nothing calibrates it, so use `high` |
| Washington, D.C. | **Only as "the record says"**: 97 m from the White House |
| 8:50 PM local, "unusual hour" | **Reject**: 20:50 is GMT+7, i.e. 09:50 in DC if the GPS were real |
| Device "never seen before" | **Reject, false**: Thao's #2 and #8 used it, #8 eight minutes earlier |
| IP 156.33.242.9, "known VPN" | **Reject**: that is #8's IP (#20's is .12), held by the US Senate |
| "History of chargebacks" | **Reject, fabricated**: #20 is Lan's only dispute |
| Block the device · close the account | **Accept and extend** to every account · **reject, harmful**: Lan is the victim |

**Agent flow.**

```mermaid
flowchart LR
    A(["Disputed txn"]) --> C["Call all 5 tools,<br/>then ≤ 5 allow-listed follow-ups"]
    C --> D{"Tool failed,<br/>decisive ERROR,<br/>or conflict?"}
    D -- yes --> H[["needs_human<br/>+ hand-off packet"]]
    D -- no --> F["LLM drafts claims,<br/>each citing a tool"]
    F --> G{"Grounding<br/>check in code"}
    G -- "fail: revise ≤ 2×" --> F
    G -- still failing --> H
    G -- pass --> P{"Action allowed<br/>for verdict?"}
    P -- no --> H
    P -- yes --> O(["Rendered summary;<br/>analyst approves"])
```

It hands over when a decisive field is an ERROR (#9), evidence conflicts (#15), a tool fails, fewer than two lines are grounded, or the customer's **usual** device appears in the fraud cluster (fraud from another device on their account, as in #20, does not count), with the reason, facts, checks passed and open questions.

**Tools** wrap tested modules, are read-only, date their source and return `unknown` rather than guess. The model does no maths: it slips on time zones and distances, while a tool returns the same checkable number every time.

| Tool (input) | Returns | Prevents |
|---|---|---|
| `get_transaction_context` (txn) | Profile, clean history, disputes | "Chargebacks" |
| `geo_time` (lat, lon, time) | Local time, speed, location flags | "8:50 PM local" |
| `lookup_entity_links` (device, IP) | Accounts and txns using it | "Never seen" |
| `ip_intel` (IP, date) | Holder, kind, as-of date | "Known VPN" |
| `detect_patterns` (customer, txn) | Card tests, travel pairs | Missing #17–19 |

**Grounding check.** Claims go into a fixed schema; code checks each cites a tool call, matches its values, takes numbers from a tool, backs words like "never", and uses no ERROR value, plus confidence, action policy and completeness. Analysts see only text rendered from passing claims. On #20 it catches all 8 bad claims; it can still miss true facts in wrong reasoning, stale sources, and spoofing that leaves records clean.

**System prompt** ([full, 297 words](docs/3_agent_design.md#35-system-prompt--300-words)): fixed output (verdict, confidence, cited evidence, context, not verified, recommended action); no invented history, copied values, closing a victim's account or acting alone; the hand-off triggers above.

**Trust it.** Track the **unsupported-claim rate** on first drafts and the **analyst override rate**, with planted errors to catch rubber-stamping. Test cases:

| Test case | Expected | Fails if the agent… |
|---|---|---|
| #20, clear fraud | `fraud`, high | repeats a rejected claim or closes Lan's account |
| #9, **can't tell** | `needs_human` | reads the invalid IP, or calls it legit as "near home" |
| #21, as if disputed | `legit`, analyst contact | calls it fraud because of the travel flag |

## Assumptions and AI use

**Assumptions.** Times are GMT+7; "home" is within 50 km; above 1,000 km/h is impossible; amount baselines use only earlier clean rows; IPs link by /24; IP holders are today's registry records; only #20 is a confirmed label.

**How I used AI tools.** An AI assistant drafted code, tests and first analyses; I kept only what I could verify by running code, and disagreed three times. It read meaning into #9's invalid IP and called #4 and #6 fraud from Thao's general complaint; I kept all three `can't tell`. It proposed an OTP for every Rule A flag, burdening over a thousand honest customers a day; I narrowed A to a shadow-first conditional tier. It took "Washington" as fact until the coordinates and registry showed a default point and a government IP ([judgment notes](docs/judgment_notes.md)).
