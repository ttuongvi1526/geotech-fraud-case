# Judgment notes

This file records the positions I took and where they differ from AI-assisted drafts: Part 1 in J1–J7, Part 2 in J8–J9, how I used and filtered AI output in J10–J11, the five rounds of AI-assisted review and what I took from each in J12, and the trade-offs in the last changes in J13. `docs/1_evidence_analysis.md` (with `docs/1_appendix.md`), `docs/2_detection_design.md` and the code in `src/fraudcase/` follow these positions.

## Part 1 – Judgment calls

### Summary of changes from the AI draft

| Topic | AI draft | My position |
|---|---|---|
| First pass over the data | Straight to per-transaction verdicts | A **screening step** first (`baseline_candidate` vs `needs_investigation`), then verdicts |
| #9 (IP `156.33.341.9`) | Excluded the IP but still cited its "156.33" prefix as a hint of the ring | An ERROR value is **excluded completely**: no evidence, no linking. Still `can't tell` |
| #6 ocean coordinate | "Unreliable or spoofed GPS" | A **location anomaly whose source must be checked**. Not yet labelled an error or spoofing |
| MAC vs UUID device IDs | A note that mainly affects #9 | A **limitation of the system's device-identity standard**. It weakens "new device" as a stand-alone signal for every row |
| #4, #6 | `fraud`, 65% | **`can't tell`**: no direct link to the device or IP cluster |
| #15 (Minh) | `can't tell`, leaning legit | **`can't tell`**, no lean |
| Card freeze | "Probably triggered by #15" | The trigger is **unknown** (no rule log). I judge the *response process*, not the trigger |
| Confidence | Percentages | A **qualitative ordinal scale** based on how far the evidence converges |
| IP-range linking | /16 prefix | **/24 prefix**. A /16 (65,536 addresses) is too broad to link customers |
| Location and local time | Solar-time column only, used informally ("morning in DC") | Place estimate plus legal local time with a check table, **labelled context only** and never used in screening or verdicts |

### J1. Baseline screening

A transaction is a `baseline_candidate` only if all of these hold:
- it uses the customer's usual device;
- it is within 50 km of the home city;
- it has no data error or warning;
- it has no impossible-travel flag;
- it shares no device, IP or IP /24 with another customer;
- its amount is below 3× the median of the customer's earlier clean-profile transactions (usual device, home city, no data issue) and is not the largest so far. Both use only earlier rows, so the screen never looks ahead.

Everything else is `needs_investigation`.

This is a **workload-reduction step, not a safety verdict.** A fraudster who copies the victim's device ID, location and spending pattern will pass it. A baseline row still has to be read together with velocity, amount and customer reports before anyone calls it legit. In this data the baseline rows are #1, #11, #14 and #16. I reviewed them and agree they are legit. The screen makes that review short; it does not replace it.

### J2. Data error in #9 (`156.33.341.9`)

The value breaks IPv4 rules (octet 341 > 255), so it is an ERROR. Once a value is classed as an ERROR, it is removed from every piece of evidence. I do not read a partial meaning into it, such as "it starts with 156.33 like the ring". Doing that would mean trusting a value I have just declared untrustworthy.

The code enforces this:
- `ip_prefix24`, `ip_customers` and `ip24_customers` are empty for #9;
- the SQL queries exclude rows listed in `dq_errors`.

Without a valid IP, #9 stays **`can't tell`** because the remaining signals conflict:
- GPS is 88 m from Thao's own #1, which points to legit;
- the device is new (UUID) and the amount, 5,000,000 VND, is her largest, which points to fraud.

Next step: pull the original IP from the source system log, and ask Thao about #9 directly.

### J3. Ocean coordinate (#6) and MAC/UUID formats

- **#6 (−30.42, −131.57)** is inside the valid lat/lon range but lies in the open South Pacific. I call it a *location anomaly*. It could be a recording error, a default value, or spoofing, and the data cannot tell these apart. The first thing to check is how the location field is produced (device GPS, IP geocoding or merchant address). The range check in code does not detect this case; I found it by inspection.
- **MAC and UUID** device IDs are mixed in one column. One phone can show up as a MAC address in one channel and as an app-generated UUID in another. "New device" is therefore weaker evidence when considered alone, for every row. I only use it alongside other signals.

### J4. Isolated transactions #4 and #6 → `can't tell`

Thao's complaint is non-specific ("a huge amount"). Neither #4 nor #6 links directly to the attack infrastructure:
- devices `A8:20:66:58:8D:41` and `BC:3D:85:22:19:BC`;
- IP ranges `156.33.241.x` and `156.33.242.x`.

What remains is "new device, abroad", which is a profile deviation, not proof. Calling them fraud would mean using her general complaint as specific evidence, and that reasoning is circular. #4's IP is shared with Minh's #15, not with the cluster.

### J5. Minh's #15 and the card freeze on Sep 12

- **#15 stays `can't tell`, without a lean.** Its device, GPS and amount are normal. Its IP `173.166.164.121` is the same as on Thao's #4, and it is not the VPN IP Minh used while travelling (`103.252.200.14`). Whether it is his employer's VPN exit is unknown until GeoTech has the egress list; if it is, #15 leans legit and #4 ties the ring to that network instead. Device and GPS can both be imitated, so a clean profile does not cancel an unexplained shared IP.
- **The freeze:** GeoTech's data has no log of which rule fired, so I cannot say for certain why the card was frozen. What I can judge is the response. A hard freeze without a verification call is too blunt for a customer the bank already knows travels and uses a VPN. Meanwhile Thao's account kept being charged through Sep 25. The process lacks a verification step (call or OTP) between "flag" and "freeze", and it focused on the wrong account.

### J6. Cross-check hypothesis on Thao, and the confidence scale

- **Cross-check hypothesis.** The shared device `A8:20…` first appears on *Thao's* account (#2, Sep 5, GPS in Hai Phong, 89 km from Lan's city), and her complaint does not name specific transactions. In principle this fits a story in which Thao is involved. I do not make it the main hypothesis: she reported the problem herself and lost the most money (12.5M VND fraud plus 14.7M unresolved). It stays on the list of things an investigator should rule out, not something I assert.
- **Confidence scale.** `High` / `Medium` / `Low` measure how far independent lines of evidence agree. They are not statistical probabilities. The data has no labelled outcomes, so a number like "85%" would suggest a precision I don't have.

### J7. Location and local time are context, not evidence

Coordinates are matched to a small hand-built list of reference places (within 100 km), and GMT+7 is converted to that place's legal time zone (Appendix 1B in `1_appendix.md`). This corrects misleading readings: *if* the GPS is genuine, the Washington session happened on a Saturday morning around 09:30 local time, not at 20:30. That "if" matters: every Washington coordinate is 2–104 m from the White House, a typical default or spoofed value, so the code now flags it as a data WARNING and the local time stays conditional. It also shows that Minh's Changi-evening to Tokyo-morning sequence fits an overnight flight.

I keep it as context only, for three reasons:
- the source of the location field is unknown (#6 shows it can be implausible);
- people shop at any hour, so time of day is weak evidence;
- the list of places is built from this dataset and would not cover a new location.

The code enforces this: the place and time columns never feed into `screening_reasons`, and a test checks it.

## Part 2 – Detection design decisions

### J8. Decisions and trade-offs

| Decision | What I chose | Trade-off I accept |
|---|---|---|
| Which rule | **Both, in different roles**: B for manual review; A never in the review queue, shadow first, later at most a conditional step-up (tier 4) | A's headline 75% recall is mostly left unused. As a manual queue it adds only 2–4 frauds a day, and I prefer that to burdening 1,000+ honest customers |
| Rule A's action | No shared queue and no mass step-up. Tier 4 = A **and** new device **and** (first purchase at vendor **or** amount ≥ 2× the median of *earlier* transactions), shadow until it passes go-live criteria | A ring that copies the victim's usual device passes tier 4. I dropped the "A + usual device + first vendor" branch to protect travellers like Minh |
| Go-live criteria | ≥ 14 shadow days, ≥ 20% precision on an investigated sample, ≤ 500/day | These thresholds are my judgment, not derived from the brief. They need review once real shadow data exists |
| Spare review capacity | ~50 slots go to the new signal, not to A-only flags | The card-testing signal's real volume and precision are unknown until shadow data exists |
| New signal | **Card testing** (burst of small charges on an unfamiliar device, then cash-out), chosen from three candidates | It is silent on Thao-style drains with no tests, so other layers must cover them (`2_detection_design.md` §2.2.7) |
| Two stages | Separate **early warning** (hold further charges) from **cash-out** (block and review) | Prevention needs real-time scoring. Run as a batch job, it only labels the loss |
| Rule B replay | "Average" = mean of the customer's prior transactions in this dataset, plus a clean-baseline check | A clean baseline does not rescue B for Thao: her fraud rows are 2.0–3.0× her one clean purchase, at or below the 3× bar, and B would fire on the undecided #6, #7, #9 instead. The ratios also depend on her unknown pre-September history |

### J9. Why card testing over the other candidates

The three candidates were:
1. a device shared across accounts;
2. card testing;
3. impossible travel resolved to the anomalous side.

I chose card testing even though the shared-device link had the strongest Part 1 evidence, for three reasons:
- It targets the fraud customers **don't report** (Lan disputed #20 but not #17–19), which is exactly the label bias that distorts the A/B metrics.
- It gives an **early warning before the loss**. The alert fires at #19, 14 minutes before the 4.8M charge.
- The shared-device link sits close to the Part 1 SQL query, so it would add less new insight to Part 2.

## Working with AI

### J10. Where I filtered, corrected or rejected AI output

| Where | AI suggestion | What I did and why |
|---|---|---|
| Part 1 verdicts | Percentage confidences (85%, 65% …) | Replaced with an ordinal scale. There are no labelled outcomes, so the percentages implied false precision (J6) |
| Part 1, #9 | Use the "156.33" prefix of the invalid IP as a hint | Rejected. An ERROR value is not evidence (J2) |
| Part 1, #4 / #6 | Call them fraud on the strength of Thao's complaint | Rejected as circular reasoning. They stay `can't tell` (J4) |
| Part 2, Rule A | Send every A-only flag to automatic step-up (about 1,250–1,460 customers a day) | Rejected as mass friction. Narrowed to a conditional tier that is shadow-first (J8) |
| Part 2, tier 4 | First draft: A plus *any one* anomaly | Tightened to require a new device plus a second anomaly, with explicit go-live criteria |
| Part 2 numbers | A-only precision first quoted as roughly 4–9% | Checking the derivation in code showed the upper bound ignored that B has only 160 non-fraud flags. The corrected range is 4.3–8.5%, and a unit test pins it |
| Part 2 code review | First card-testing version | A review round I asked for found three problems: separate bursts were merged; an unknown device familiarity was silently treated as "usual", which hid bursts; the cash-out window was measured from the burst end instead of from the early warning. All three were fixed and each now has a test |
| Naming and docs | "part1/part2" module names, mixed heading styles | Renamed by role (`evidence`, `sql_links`, `detection`) and numbered the docs consistently |

The practice behind these changes: every number in the write-ups comes from code I ran, every rule or signal has tests for edge cases and bad data, and I treat an AI suggestion as a draft to check rather than an answer.

### J11. How I used AI tools: the full picture

I used AI throughout, in three roles. This section lists all of them, so the panel can weigh what is mine.

| Role | What the AI did | What I did |
|---|---|---|
| **Coding assistant** (an AI coding agent in my editor and terminal) | Drafted most of the code and tests in `src/` and `tests/`, first versions of the analysis docs and the write-up, and the commit messages. In the later rounds it also implemented the review's suggested fixes, often close to the wording of the suggested solution | Set the task for each step, chose which suggestions to apply, ran every report and test, and checked each number against the data before keeping it (J10) |
| **Reviewer** (AI-assisted review reports) | Five rounds of review of the repo against the brief, each with a score, a list of issues and suggested solutions (J12). Rounds 1–2 found bugs and overreaching claims; rounds 3–5 also proposed enhancements, which I built | Re-checked each point against the data or an RDAP lookup before acting; rejected or narrowed some (J12, "What I kept") |
| **Part 3 critique** | A first review of the #20 summary | Disagreed on two points (below) |

**Where my own judgment is.** The Part 1 verdicts and their confidence, keeping #4, #6, #7, #9 and #15 as `can't tell`, the choice of card testing as the new signal, the combined rule decision (B in the queue, A in shadow) and the Part 3 principles (read-only agent, claims with citations, the human decides). The later structure (the known-bad list, the drain signal, the money table, the coded grounding checker, the wording check, the templated analyst text, the verdict-consistency check and the routing signals in the completeness check) came from review suggestions that I accepted and checked; the trade-offs I accept are in J13.

**Where I disagreed with the AI.** It wanted to read meaning into the invalid IP of #9 and to label #4 and #6 as fraud based only on Thao's general complaint; I kept all three as `can't tell`. In Part 2 it proposed sending every Rule A flag to automatic OTP. I disagreed, because that would add friction for over a thousand honest customers a day, mostly travellers like Minh, and narrowed Rule A to a conditional, shadow-first tier instead. In Part 3 its first review of the #20 summary accepted "Washington" as a fact and called "known VPN" merely unsourced; after checking the coordinates and the RDAP registry, I treated the location as a likely default point and the IP as a government block, both context only.

### J12. The five review rounds, and what I took from each

Each round was an AI-assisted review report on the repo; I acted on it in the commits that followed. I re-checked every point against the data or an RDAP lookup before acting on it. The times below are commit times from `git log`.

| Round | Commits that followed | Scope |
|---|---|---|
| 1 | Dec 5, 19:57–23:46 (21 commits). Fixes to Parts 1–2 until 20:54; Part 3 written and corrected from 21:32 | Parts 1–2: code bugs, missing IP-ownership check, the White House point, Rule A not replayed; Part 3 missing |
| 2 | Dec 6, 12:44–13:15 (8 commits) | Whole submission: verdicts resting on the Senate range, overreaching claims, an ambiguous prompt rule |
| 3 | Dec 6, 18:55–19:54 (9 commits) | Whole submission: a repeat attack with no route, write-up length, hard-coded lookups, two baselines; plus suggested enhancements |
| 4 | Dec 6, 20:59–21:16 (6 commits) | Whole submission: the grounding check ignored claim wording, routing action, the known-bad seed, thin regression cases; plus a mutation test |
| 5 | the latest commits, after 21:16 on Dec 6 | Part 3: the grounding check did not test whether the verdict follows from the evidence; the summary did not have to address every routing signal; mixed line endings |

Not in a round: Dec 4 (13 commits, the first versions of Parts 1–2) and Dec 5, 15:40–15:52 (6 commits: regrouping the repo by case part, two doc clarifications and three bug fixes).

**First round**

| Review point | What I did |
|---|---|
| A duplicated `transaction_id` still linked and entered the speed check; a blank id emptied the SQL device query; an unknown customer still linked | Accepted. A missing, non-integer or duplicated id, or an unknown customer, is now a **row-key ERROR**: the row never links and never enters speed (Python and SQL). Tests cover each case |
| Amounts written as "4,800,000" were rejected | Accepted. Thousands separators are stripped on load |
| No IP-ownership lookup | Accepted. A dated RDAP snapshot (`ip_registry.py`): 156.33.x is the US Senate, 13.32.x Amazon CloudFront, 98.139.x Yahoo, 173.166.x Comcast business, 103.252.200.x MyRepublic SG. Shown as **context**, like place and local time, not as a new evidence line |
| The Washington coordinates are the White House | Accepted. A known-coordinate check now raises a WARNING; the Washington place and local time are conditional (J7) |
| Rule A can be replayed | Accepted. Replayed with the registry country as a coarse proxy (`rules.rule_a_replay`) |
| Tier-4 routing used a median that looked ahead | Accepted. It now uses only the median of earlier transactions |
| Device churn cited in Part 2 but not Part 1, and miscounted | Accepted. Part 1 now has the churn paragraph; the count is 7 distinct devices, not 8 |

**Second round**

| Review point | What I did |
|---|---|
| #3, #5 and #10 lean on the Senate range I call spoofed, so "the verdicts rest on device links" was not true for them | Accepted. The argument is now explicit (a fabricated value repeated across sessions still marks one operator's tooling), #3 and #10 drop to Medium under my own rule, and §1.4 says what happens if the range is set aside |
| The IP and country lookups only know the 21 case rows | Accepted. An unknown value now says why (not in snapshot, no reference place, ERROR), both reports print a coverage section, and the docs name the production sources |
| "B misses Thao because fraud raises the average" is wrong by my own clean ratios | Accepted. Her fraud rows are 2.0–3.0× her one clean purchase. The real cause is a thin history and charges kept at or below 3×; the fix is a cumulative-spend and churn signal, not a better average |
| "It is not his VPN" overreaches | Accepted. Now "unknown until the egress list" |
| Lan disputed 1 of "5" fraud charges | Corrected to 4 (#17–20) |
| The prompt's "customer's own device or account is part of the fraud" covers every takeover | Accepted. Now "the customer's usual device appears in the fraud cluster" |
| #21's screening reason still said "impossible travel" | Accepted. It names the WARNING side, like the pair section |
| Part 1 screening used a whole-month median; the clean baseline used the screening result | Accepted. Both use earlier clean-profile rows only; a test adds later rows and checks that nothing earlier changes |

**Third round**

| Review point | What I did |
|---|---|
| A repeat charge from the ring's device `A8:20…` got no route: it passes A, B and card testing | Accepted. A known-bad list of devices and IP ranges, with a no-hindsight replay (§2.3) |
| Thao's account was drained in medium charges that no per-transaction rule sees | Accepted the suggested signal: 7-day new-device spend and device count, in shadow (§2.4) |
| Card testing only within one customer and 10 minutes | Accepted. Cross-account and 24-hour variants in shadow; they find nothing new on the case data |
| Signals compared only by count | Accepted. A table by fraud VND per flag (§2.5) |
| The grounding check was only designed, not built | Accepted. The five tools, the pre-check and the checker now run as code |
| Lookups hand-built in code; two different clean baselines; write-up over 3 pages | Accepted. CSV lookups behind interfaces; one clean median; the write-up shortened |
| The verdicts did not say which assumptions they depend on | Accepted. A table of which verdicts change under each assumption (Part 1 §1.4) |

**Fourth round**

| Review point | What I did |
|---|---|
| The grounding check compared each claim's value with the tool but never its wording, and the analyst read the wording | Accepted both suggested fixes: the analyst's text is now written by templates from tool values, and the checker also compares the wording with the value. Added the two false-wording probes as a fixture that must fail |
| #20 matched Rule B first, so a confirmed cash-out went to review instead of being blocked | Accepted. Priority and action are chosen separately (J13) |
| The known-bad seed included 156.33.241.0/24, which comes from unconfirmed verdicts; the seed was in code | Accepted. The seed is a CSV; that range is `pending`; ranges are checked for noise at load. The confirmed entries now catch nothing on the case data |
| "21/21 regression cases" tested only the pre-check | Accepted. Claims fixtures for #21, #13 and a wrong #4 summary; the regression prints the pre-check and grounding counts separately |
| Suggested enhancement: a mutation test of the checker | Built: 35 one-element changes, all rejected. It found one gap while I built it (a transaction number elsewhere in the same tool output was accepted), which I closed |
| Suggested enhancements not done: a synthetic month to measure the shadow signals; a sixth tool for the detection signals | Not built. The `detect_patterns` tool now returns the routing (tier, action, signals), which covers part of the second |

**Fifth round**

| Review point | What I did |
|---|---|
| The grounding check did not test whether the verdict follows from the evidence: #20's grounded claims under "legit", with "contact the customer", passed every check | Accepted, narrowed in one place. Check 9 works out from the tool outputs which Part 1 lines apply: `fraud` needs a passing claim for line A or D; `legit` is refused when the tools show A or D, and needs the usual device. The review counted the drain as line D; I let the drain and a pending known-bad entry stop a legit verdict but not carry a fraud one, because the drain's precision is unmeasured and the pending range was built from my own Medium verdicts (for #10 it would be circular). The review's probe is now a fixture that must fail |
| "fraud → needs_human without a reason" was not caught | Accepted. A `needs_human` summary names its reason from a fixed list (the pre-check's five plus "fewer than two grounded lines"), and the analyst reads the reason code. Added a passing `needs_human` fixture for #4 |
| Suggested: mutations that flip the verdict | Built: 7 flips (#20 to `legit` and to `needs_human`; #21 and #13 to `fraud`). Each also changes the confidence and actions so that only the verdict checks can catch it; 44/44 mutations rejected |
| Suggested enhancement: the summary should address every routing signal that fired | Built: check 8 reads `detect_patterns.routing.signals`; each needs a passing claim on the field behind it, or a `not_verified` entry naming it |
| Mixed line endings made the history hard to review | Accepted. A `.gitattributes` with `eol=lf`, renormalized in a commit of its own |
| Suggested enhancement not done: a synthetic month to measure the shadow signals | Still not built |

What check 9 showed me: the original #20 summary's "fraud" was the right verdict, but none of its claims is the link or the pattern that makes it fraud, so it now fails check 9 as well. It also means #3 and #5, which I call fraud through the 156.33.241.x range, cannot be called fraud by the agent: that range links only to Thao's own #2, a second hop no tool returns, so the case goes to a human (J13).

What I kept:
- **No verdict changes, two confidence changes.** The IP holders and the White House point weaken location, local time and IP-vs-GPS readings. #2, #8 and #17–20 rest on device `A8:20…`. #3, #5 and #10 rest on the 156.33.241.x range as a tooling fingerprint, so they are Medium.
- **#4, #6, #7, #9 and #15 stay `can't tell`.** A Comcast business IP shared by #4 and #15 is a reason to ask, not a link to the ring.
- **The combined rule decision.** I made it explicit in one line (B in the review queue now, A in shadow and later a conditional step-up) rather than switching to "B only".

### J13. Decisions in the last changes, and the trade-offs I accept

| Decision | What I chose | Trade-off I accept |
|---|---|---|
| Known-bad list | A data file (`data/lookups/known_bad.csv`). A device match goes to tier 1 (block and review), a /24 range alone to tier 2 (manual review). Devices stay until removed; ranges expire after 30 days. Every range is searched across customers when the list is loaded, and a noisy one is refused | A range is shared and reassigned, so a range match never blocks on its own. 30 days is my judgment and needs the weekly match check to tune |
| Seed | Only the confirmed case seeds confirmed entries: `A8:20…` and 156.33.242.0/24 from #20. 156.33.241.0/24 comes from Thao's Medium-confidence verdicts, so it is `pending`: a match goes to review and is reported apart. Entries count from Sep 20, the day after Lan's dispute | The brief gives no confirmation date. On the case data the confirmed entries catch **nothing**; #10 is caught only by the pending range. The list's value is the repeat attack, not this replay |
| Routing: priority vs action | A row takes the highest queue priority and, separately, the strongest action among all signals that fired | #20 is now blocked (card-test cash-out) at tier-2 priority (Rule B). A strong action from a low-priority signal can block a row the queue would see late, so every blocked row is still reviewed |
| Drain thresholds | More than 5x the clean baseline on at least 3 new devices in 7 days; below 3 clean rows, the larger of the customer's median and a 1M population default | 5x, 3 devices and 1M are starting points, not fitted values. It also holds 3 `can't tell` rows on Thao's account, so it stays in shadow until its precision is measured |
| One clean baseline | The median of earlier clean rows, used by Part 1 screening, the Rule B check and the drain signal | Rule B itself keeps the brief's definition (mean of all prior transactions), so the replay stays faithful to the rule as given |
| Card-testing variants | Cross-account and 24-hour versions run in shadow; the 10-minute per-customer rule stays the fast path | Their volume on full traffic is unknown; on the case data they find nothing new |
| What the analyst reads | Every evidence and context line is written by a template over the cited tool value (`agent/templates.py`); the model's wording is never shown. The checker also compares the wording with the value (every number, IP, device, transaction, date, time and time zone; absolute words such as "never" must agree with the value; "VPN" needs the IP tool to say so) | The rendered text is plainer than a model's. The wording check is strict, so a correct draft that adds a rule parameter ("3 charges in 5 min") is sent back; I prefer a revision to a false sentence with a valid citation |
| Verdict check (check 9) | The verdict must follow from the tool outputs by the Part 1 rules: `fraud` needs a cited link (line A) or card-testing pattern (line D); `legit` is refused when the tools show either, or the drain, or a pending known-bad entry | It is a floor, not a judge: it does not tell `needs_human` from `fraud` when both are allowed. #3 and #5, `fraud` in Part 1 through an IP range, go to a human, because no tool follows the range to #2; I accept that for Medium verdicts resting on an argument |
| Grounding check outcomes | Three outcomes, not two: pass, fail, and "moved to context" for a true value that carries a WARNING (Washington) | A summary that relies on a WARNING value still passes, but only as context, and the completeness check asks for the flag to be stated |
| Hand-off order | Usual device in the cluster is checked before conflict, because it is the more specific reason | An analyst sees one reason, not all of them; the hand-off packet carries the facts for the rest |
| Lookups | CSV files in `data/lookups/` behind `ip_intel` and `geo_country`, copied with the data folder | A new row still needs a person to add a line until a production feed sits behind the same interface |
