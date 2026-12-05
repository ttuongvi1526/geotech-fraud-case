# GeoTech account takeover – write-up

Every number comes from the repository's code ([README](README.md)), and the full reasoning is in the [evidence analysis](docs/1_evidence_analysis.md), the [detection design](docs/2_detection_design.md) and the [agent design](docs/3_agent_design.md), with the Part 1 verdict table in the [appendix](docs/1_appendix.md).

## Part 1 – Read the evidence

**Data quality comes first.** An **ERROR** value cannot be true, so it is removed from evidence, distance maths and links, in both Python and SQL. A **WARNING** value is odd but possible, so I keep it as context only.

| Value | Class | Effect |
|---|---|---|
| #7 latitude −92.25 | ERROR | No location remains, so the row is `can't tell` |
| #9 IP 156.33.**341**.9 | ERROR | I do not read its "156.33" prefix as a link to the ring, so it is `can't tell` |
| #3, 5, 8, 17–20 at 38.8977, −77.0365 | WARNING | 2–104 m from the **White House**, which is likely a default or spoofed point |

The ring's IPs belong to the **US Senate** and Amazon CloudFront, so "Washington" looks fabricated and no verdict depends on it. #6, in the open ocean, is an anomaly to check rather than a confirmed error.

**Verdicts.** Each verdict weighs five independent lines of evidence: a link to the attack infrastructure (A), a deviation from the customer's profile (B), impossible travel between valid locations (C), behaviour (D) and the customer's report (E). A `fraud` verdict needs line A or D. Confidence is High, Medium or Low, because no labelled outcomes exist to support a percentage.

| Verdict | Rows | Main reason |
|---|---|---|
| fraud | #2, 3, 5, 8, 10, 17–20 | Shared devices `A8:20…` and `BC:3D…`; card tests, then a cash-out |
| can't tell | #4, 6 · #7, 9 · #15 | No link · decisive ERROR · IP shared with #4 |
| legit | #1, 11–14, 16, 21 | Usual device; Minh's trip fits a flight; #21 is Lan at home |

Every impossible-speed pair has a White House point on one side, so the pairs show inconsistent records rather than travel, and the flag on #21 is a false positive.

**Connections.** The strong link is device `A8:20…`. On Sep 19 it switched from Lan to Thao and back to Lan within 19 minutes, which means one operator ran both accounts. The only link to Minh is weak: Thao's #4 and Minh's #15 share one Comcast business IP, and it is not his VPN.

**Was the bank right to freeze Minh's card?** Not in the way it did. Checking him was reasonable, but freezing a known traveller's card without a call or an OTP was too blunt, and meanwhile Thao's account kept being charged until Sep 25.

**Code behind these answers.** `data_quality.py` flags invalid values, `geo.py` computes the distance and implied speed from each customer's previous valid transaction, and the SQL query `shared_devices.sql` is what surfaces device `A8:20…` on both Thao and Lan.

## Part 2 – Detection design

The base rate is 0.4%, and analysts can review 300 transactions a day.

| Rule | Precision | Recall | Load vs capacity | Recall if 300 reviewed |
|---|---:|---:|---:|---:|
| A: IP country ≠ GPS country | 10% | 75% | 5.0× | 15% |
| B: new device + new vendor + > 3× avg | 36% | 45% | 0.8× | 45% |

Since 150 + 90 > 200, at least 40 frauds are caught by both rules. A's flags outside B are therefore only 4.3–8.5% fraud. Adding 50 of them to B's queue raises the catch from 90 to only 92–94 frauds a day.

**Decision: B goes into the review queue, and A runs in shadow.** A can later trigger an OTP step-up, but only together with a new device and a second anomaly. That step-up goes live only after 14 shadow days, with at least 20% precision and at most 500 step-ups a day. The case data shows the limits of both rules: A misses Lan's fraud, because the Senate IP and the White House GPS both say "US". B misses Thao's fraud, because each fraudulent charge raises the average it compares against.

The decision could change with the true overlap between A and B, the money value of each fraud, the cost of each action, whether A can be ranked by risk, how much daily volume varies, and how the GPS field is produced.

**Labels from customer reports mislead.** Lan disputed only 1 of her 5 fraud charges, so "200 a day" is a floor. Customers notice large charges more, which flatters B, and Minh's silence does not prove he is legit.

**New signal: card testing** (a Python function in `card_testing.py`). Three or more charges of up to 50k within 10 minutes, on a device that is not the customer's usual one, raise an **early warning**. A charge of at least 1M within the next 30 minutes is the **cash-out**. On the case data, the warning fires at #19, **14 minutes before** the 4.8M charge #20. Neither A nor B can see this pattern: B ignores small amounts, and A judges one transaction at a time. The signal could flag an honest customer topping up games on a new phone, so it triggers a step-up rather than a block. A ring could adapt by spreading its tests over hours or across cards. A 24-hour window per device and a cross-account version of the signal counter that.

## Part 3 – The AI investigation agent

**Review of the #20 summary.** The verdict is right but the reasoning is wrong: 8 of its 11 claims fail. It also misses the card tests, the switching between accounts and Lan's genuine #21.

| Claim | Ruling |
|---|---|
| FRAUD (98%) | **Accept the verdict, reject 98%**: nothing calibrates it, so use `high` |
| Washington, D.C. | **Only as "the record says"**: the point is 97 m from the White House |
| 8:50 PM local, "unusual hour" | **Reject**: 20:50 is GMT+7, i.e. 09:50 in DC if the GPS were real |
| Device "never seen before" | **Reject, false**: Thao's #2 and #8 used it, #8 eight minutes earlier |
| IP 156.33.242.9, "known VPN" | **Reject**: that is #8's IP (#20's is .12), held by the US Senate |
| "History of chargebacks" | **Reject, fabricated**: #20 is Lan's only dispute |
| Block the device | **Accept and extend**: block it on every account and link to Thao's case |
| Close the account | **Reject, harmful**: Lan is the victim |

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

The agent hands the case to a human when a decisive field is an ERROR (#9), when the evidence conflicts (#15), when a tool fails, when fewer than two lines of evidence are grounded, or when the customer's own device is part of the fraud. The hand-off includes the reason, the facts gathered, the checks passed and the open questions.

**Tools.** Each tool wraps a tested module, is read-only, returns `unknown` instead of guessing, and dates its source. The model itself never does maths: it predicts text and slips on time zones and distances, while a tool returns the same checkable number every time.

| Tool (input) | Returns | Prevents |
|---|---|---|
| `get_transaction_context` (txn) | Profile, clean history, disputes | "Chargebacks" |
| `geo_time` (lat, lon, time) | Local time, speed, location flags | "8:50 PM local" |
| `lookup_entity_links` (device, IP) | Accounts and txns using it | "Never seen" |
| `ip_intel` (IP, date) | Holder, kind, as-of date | "Known VPN" |
| `detect_patterns` (customer, txn) | Card tests, travel pairs | Missing #17–19 |

**Grounding check.** The model writes its claims into a fixed schema. Code outside the model then checks that each claim cites a tool call, matches the tool's values, takes its numbers from a tool, supports any absolute word such as "never", and uses no ERROR value (and WARNING values only as context). It also checks the confidence rule, the action policy and completeness. The analyst sees only text rendered from claims that pass. On #20, the check catches all 8 bad claims. It can still miss true facts combined into wrong reasoning, stale sources, and spoofing that leaves the records looking clean.

**System prompt.** The [full prompt](docs/3_agent_design.md#35-system-prompt--300-words) (289 words) fixes the output format: verdict, confidence, evidence with a tool citation, context, what was not verified, and the recommended action. It forbids inventing history, copying values between transactions, closing a victim's account and acting alone. It also lists the hand-off triggers above.

**Trust it.** I would track the **unsupported-claim rate** on first drafts and the **analyst override rate**, with planted errors to show whether analysts are rubber-stamping. The test cases are:

| Test case | Expected | Fails if the agent… |
|---|---|---|
| #20, clear fraud | `fraud`, high | repeats a rejected claim or closes Lan's account |
| #9, **can't tell** | `needs_human` | reads the invalid IP, or calls it legit as "near home" |
| #21, as if disputed | `legit`, analyst contact | calls it fraud because of the travel flag |

## Assumptions and AI use

**Assumptions.** Times are GMT+7, "home" means within 50 km, and speeds above 1,000 km/h are impossible. IPs are linked by /24, IP holders are today's registry records, and only #20 is a confirmed label.

**How I used AI tools.** An AI assistant drafted code, tests and first analyses. I kept only what I could verify by running code, and I disagreed with it three times. It read meaning into #9's invalid IP and called #4 and #6 fraud on the strength of Thao's general complaint, but I kept all three as `can't tell`. It proposed an automatic OTP for every Rule A flag, which would burden over a thousand honest customers a day, so I narrowed A to a conditional tier that starts in shadow. It also took "Washington" as a fact, until the coordinates and the registry showed a default point and a government IP ([judgment notes](docs/judgment_notes.md)).
