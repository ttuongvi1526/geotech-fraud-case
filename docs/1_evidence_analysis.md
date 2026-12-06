# Part 1 – Read the evidence

Numbers come from `python -m fraudcase.evidence` (full table: `output/evidence_features.csv`) and `python -m fraudcase.evidence.sql_links`. `data/` is never modified. The reasons behind the judgment calls are in [`judgment_notes.md`](judgment_notes.md).

## 1.1 Method

1. **Validate before trusting.** Each value is valid, **ERROR** (cannot be true) or WARNING (odd but possible). ERROR values are removed from evidence, distance maths and linking, in both Python and SQL. An ERROR on the row's key (missing or duplicated `transaction_id`, unknown customer) removes the whole row from linking and speed.
2. **Screen.** `baseline_candidate` means usual device, home city and no flag. Everything else is `needs_investigation`. This is triage to reduce workload, not a safety verdict: a fraudster who copies the usual device and location would pass it.
3. **Physical check.** Distance and implied speed from the previous transaction with a valid location.
4. **Link check.** Device, exact IP and IP /24 shared across customers, or a new device reused within one customer.
5. **Verdict.** Weigh independent lines of evidence (§1.4).

## 1.2 Data quality

| Row | Value | Class | Effect |
|---|---|---|---|
| #7 | latitude −92.25 | **ERROR** | No location, speed or local time. Too little evidence left, so **can't tell**. |
| #9 | IP 156.33.**341**.9 | **ERROR** | No IP evidence or link. The readable part of the string is not interpreted. The remaining signals conflict, so **can't tell**. |
| #3 | IP 13.32.32.0 | WARNING | Kept, not relied on. |
| #3, #5, #8, #17–20 | ≈ 38.8977, −77.0365 | WARNING | 2–104 m from **the White House**. A real device rarely reports that point by chance, so it is probably a default or spoofed coordinate. Kept, not relied on. |
| #6 | −30.42, −131.57 | Location anomaly | Valid range but open South Pacific. The range check cannot detect this. Check how the field is produced before calling it an error or spoofing. |

**Who holds the IPs** (RDAP registry snapshot, 2026-12-05, `evidence/ip_registry.py`; context, not evidence). These are **today's** holders, six years after the transactions. The Senate /16 is a long-held block and very likely the same in 2020; the small Comcast business sub-blocks and the cloud range may not be.

| IP | Rows | Holder | Reading |
|---|---|---|---|
| 156.33.241–242.x | Thao #2, 5, 8, 10 · Lan #17–20 | **United States Senate** | A fraud ring is unlikely to run from Senate addresses. Together with the White House coordinate, the cluster's IP and location values look **spoofed or fabricated**, not the operator's real network. |
| 13.32.32.0 | #3 | Amazon CloudFront | Datacenter / CDN, a proxy signal |
| 98.139.212.180 | #7 | Yahoo | Datacenter |
| 173.166.164.121 · 173.166.175.121 | #4, #15 · #6 | Comcast (US business customers) | A US ISP seen with Ukraine GPS (#4) and Ho Chi Minh City GPS (#15) |
| 103.252.200.14 | Minh #12, #13 | MyRepublic, Singapore | A consumer ISP, not a corporate network. It stays the same in Tokyo, which fits a personal VPN or home-router tunnel. "Company VPN" is not confirmed by the data. |
| 118.69.x · 113.161.x · 14.162.x | home rows | FPT, VNPT (Vietnam) | Home ISPs, consistent with the legit rows |

**What this changes.** No verdict changes, but not every fraud verdict rests on the same thing:
- **#2, #8 and #17–20** rest on device `A8:20…` and the alternation between accounts. They do not depend on the IP or GPS values.
- **#3, #5 and #10** reach the ring **only through the Senate range** 156.33.241.x. #5 and #10 share it with #2 (which carries `A8:20…`); #3 joins only through device `BC:3D…`, which appears on no account but Thao's (#3, #10). #5's device is a one-off UUID.

So the range has to carry weight, and the argument is this: if the values are fabricated, the range says nothing about *where* the operator was, but a fabricated value that repeats across sessions still marks **one operator's tooling**. Shoppers do not emit US Senate addresses by chance, and the same /24 sits on #2, a row on the ring's own device. I keep the link, but as line A *through an IP range only*, which my confidence rule caps at **Medium** (§1.4). §1.4 also says what happens if the range is set aside.

What weakens is everything that reads the location as real: "Washington", its local time (§1.3), and the IP-vs-GPS comparison. I treat those as properties of the attacker's tooling, not facts about where they were.

Two system limitations:
- **MAC and UUID** device IDs are mixed, so "new device" is weak evidence on its own.
- **Coordinates repeat** to six decimals, on legit rows too. That suggests geocoded points, so repetition alone is not a spoofing signal. The repeated Washington point is different because it is a landmark (above).

## 1.3 What the numbers show

**Screening.** The baseline rows are #1, #11, #14 and #16. I reviewed them and they are legit. The other 17 rows need investigation, including two that have the usual device in the home city:
- #21, flagged only by the speed pair with #20;
- #15, flagged only by the IP it shares with Thao.

**Speed flags a pair, not the fraud.** Every impossible pair also has one side at the White House point (#3, #8, #20, a WARNING location). None of them proves that anyone physically travelled. Each shows that the recorded locations are inconsistent with the profile, and the report marks this on each pair.

| Pair | Speed | Reading |
|---|---|---|
| #2 → #3 (Thao) | 1,524 km/h | #3 is a White House point: a location inconsistency, not travel. Both sides link to the attack cluster anyway |
| #8 → #9 (Thao) | 1,091 km/h | #8 is a White House point and fraud on other grounds, so the pair says **nothing** about #9 |
| #20 → #21 (Lan) | 1,169 km/h | **False positive for #21:** #20 is a White House point and fraud on other grounds; #21 is Lan at home |

A plausible speed does not clear a row either. #2 is in Hai Phong, only 15 km/h from #1.

**Links (valid values only).**

| Link | Rows | Scope |
|---|---|---|
| device `A8:20:66:58:8D:41` (SQL) | Thao #2, #8 · Lan #17–20 | cross-customer |
| IP /24 156.33.242.x | Thao #8 · Lan #17–20 | cross-customer |
| IP 173.166.164.121 (SQL) | Thao #4 · Minh #15 | cross-customer |
| device `BC:3D:85:22:19:BC` · IP /24 156.33.241.x | Thao #3, #10 · #2, #5, #10 | within Thao |

Code output behind the two strongest rows of this table (`python -m fraudcase.evidence.sql_links`):

```text
=== shared_devices.sql ===
        device_id  n_customers customers  n_transactions transaction_ids  first_seen_gmt7   last_seen_gmt7
A8:20:66:58:8D:41            2  Thao,Lan               6 2,8,17,18,19,20 2020-09-05 20:40 2020-09-19 20:50

=== shared_ips.sql ===
     ip_address  n_customers customers transaction_ids
173.166.164.121            2 Thao,Minh            4,15
```

These define the **attack cluster**: Thao #2, #3, #5, #8, #10 and Lan #17–20 (#3, #5 and #10 only through the 156.33.241.x range, §1.2). On Sep 19 device `A8:20…` alternated between accounts (Lan 20:31, 20:33, 20:36 → Thao 20:42 → Lan 20:50), 11.5 m apart. That is one operator working two accounts.

**Place and local time are context only** ([Appendix 1B](1_appendix.md#appendix-1b--place-and-local-time-estimates-context-not-evidence)). Coordinates are matched to a small hand-built list of reference places, and GMT+7 is converted to that place's legal time zone. Two things they make clear:
- *If* the Washington location were real, the session (#8, #17–20) took place on a Saturday around **09:30 local time**, not in the evening. That location is the White House (§1.2) and probably fake, so this reading is conditional.
- Minh's evening at Changi (#12) followed by a morning in Tokyo (#13) fits an overnight flight.

They are not used to decide any verdict. The location field's source is unknown (#6 and the White House point show it can be implausible), and time of day is a weak signal.

## 1.4 How verdicts are decided

**Independent lines of evidence.** Device and IP range count as one line, because they are likely one toolkit.
- **A. Infrastructure link** to the cluster.
- **B. Profile deviation:** new device, far from home, unusual amount.
- **C. Impossible-travel pair**, counted only when both locations are valid and unflagged. A pair with a WARNING location (here, all three) is a location inconsistency: at most a weak part of line B.
- **D. Behavioural pattern:** card testing, alternating between accounts.
- **E. Customer report:** a specific dispute is strong; a general complaint is weak.

**Confidence is ordinal, not a probability.**
- **High:** line A or D applies directly and another line agrees.
- **Medium:** one line, or line A only through an IP range.
- **Low:** the evidence conflicts or a decisive field is missing.

**Rules:**
- `fraud` needs line A or D.
- `legit` means the row matches the profile, or deviates in a way known context explains, and has no link.
- `can't tell` covers conflicting evidence, or profile deviation plus only a non-specific complaint.

**Result** (full table in [Appendix 1A](1_appendix.md#appendix-1a--verdicts-121)):

| Verdict | Rows |
|---|---|
| fraud (9) | #2, 8, 17, 18, 19, 20 (High, device `A8:20…`) · #3, 5, 10 (Medium, IP range only) |
| can't tell (5) | #4, 6 (no direct cluster link; Thao's complaint is general) · #7, 9 (decisive field is an ERROR) · #15 (IP shared with #4) |
| legit (7) | #1, 11, 12, 13, 14, 16, 21 |

### What each verdict depends on

Each row sets one assumption aside and lists the verdicts that would change. The rest stay as they are.

| If … | Verdicts that change | Why |
|---|---|---|
| **the 156.33.x range is set aside** (a GeoTech-wide search finds it on many unrelated customers) | #3, #5, #10: fraud → `can't tell` | #5's only link is the range. #3 and #10 would rest on a device seen only on Thao's account, their distance from home and her general complaint, with no tie to Lan's case. #2, #8 and #17–20 do not move: they stand on device `A8:20…` and the card tests. |
| **the Washington GPS is real**, not a default point | None | The verdicts stand on the device, the range and the card tests, not on location. The #2 → #3 pair would become real impossible travel (line C), which supports #3 but cannot make a fraud verdict alone. #21 stays `legit`: the other side of its pair is the ring's device. |
| **"home" means within 100 km**, not 50 | None | Every row with a valid location is either within 1 km of the home centre or more than 1,000 km away, so no row changes side. |
| **Thao says which devices are hers** | Claims `D0:77…`, `00:9D…`, `8631…` or `E892…`: that row (#4, #6, #7 or #9) → `legit`. Claims `A8:20…` or `BC:3D…`: #2, #8 or #3, #10 → investigation, not `legit` | A one-off device she owns explains the row. A device that is also on Lan's fraud would tie Thao to the ring: the first-party hypothesis in §1.5. If she disowns the four one-off devices, they gain a specific report but no link, so they stay `can't tell` until a device search finds them elsewhere. |
| **173.166.164.121 is on Minh's company VPN egress list** | #15 → `legit` | The conflict on #15 disappears. #4 stays `can't tell`, but the ring then used that company's network, which is a new lead. |

The range search is therefore the first check on the cluster (Appendix 1C), and the question to Thao is "which devices have you used since September 2".

Thao lost 12.5M fraud and has 14.7M unresolved, out of 28.2M. Lan lost 4.84M but **disputed only 4.8M**: the card tests #17–19 were not reported.

**Device churn on Thao's account, and why #4, #6 and #7 stay `can't tell`.** Thao used her own device only on #1 (Sep 2). Every later row uses one of 7 different non-usual devices. That pattern fits a takeover of the account as a whole, and it raises my suspicion of #4, #6 and #7. I still keep them at `can't tell`:
- churn shows the *account* was abused, not that a *specific* row was the attacker's; four of the 7 devices (on #4, #6, #7 and #9) appear only once and link to nothing in the cluster;
- Thao may have changed or borrowed phones, and only she can say;
- calling them fraud from churn plus a general complaint would be the circular reasoning I reject in J4.

The first question to Thao is therefore not "which ones are fraud" but "which devices have you used since September 2".

## 1.5 Connections and the card freeze

| Link | Strength | Why |
|---|---|---|
| Thao ↔ Lan through device `A8:20…`, used in alternation within 19 min | **Strong** | A shared device ID between strangers is rare, and the timing shows one operator. The IP range confirms it but is not counted twice. |
| Thao #4 ↔ Minh #15 through IP 173.166.164.121 | **Weak** | A single match, and public IPs are widely shared. It is unexplained: it is not the VPN IP seen on Minh's trip (103.252.200.14), but a US business address at 23:50 while his GPS is at home fits his **company VPN exit** at least as well. Unknown until GeoTech has the egress list. If it is the company VPN, #15 moves toward legit and #4 means the ring used that company's network, which is a different lead. |
| Same month | None | Selection effect: these customers were pulled because they were flagged. |

**Thao and Lan were hit by the same operator. Minh is linked by one unresolved IP.**

**Was the bank right to freeze Minh's card on Sep 12? No, not as it was done.** Checking Minh was reasonable, because #15 shares an unexplained IP with Thao's #4. A hard freeze with no verification step was not.

There is no log of which rule fired, so I cannot state the cause. Ranked hypotheses for an analyst to check first:
1. **An IP-country vs GPS-country rule fired on #15** (Sep 12, 23:50, the freeze date): a US Comcast IP with Ho Chi Minh City GPS. Against it: the same logic would also have fired on #13 (Singapore IP, Tokyo GPS) on Sep 4, and no freeze followed, unless travel or VPN context suppressed it then.
2. **A link rule fired on the shared IP** 173.166.164.121 with Thao's #4.
3. Something outside this data (a manual decision, another rule).

The response can still be judged:
- A hard freeze without a verification call is too blunt for a known traveller who uses a VPN.
- Meanwhile Thao's account kept being charged until Sep 25.

The process lacks a verification step (call or OTP) before a hard freeze.

**Hypothesis considered and set aside:** the shared device first appears on Thao's account, and her complaint names no transactions. I do not treat her involvement as the main hypothesis, because she reported the problem and lost the most. Investigators should still rule it out.

## 1.6 Assumptions

- Home city: within 50 km of the city centre. Centres are listed only for Ho Chi Minh City and Hanoi (`HOME_COORDS`). A customer from another city is screened as "distance unknown" rather than guessed.
- A row with an invalid time is an ERROR like an invalid location: it gets no speed or local time and is never the reference for the next row.
- A `transaction_id` that appears more than once is an ERROR on every copy.
- "Previous transaction" for distance and speed means the customer's previous transaction **with a valid location**. A row whose location is an ERROR (#7) gets no distance or speed, and the next row (#8) is compared with the last valid one (#6), so an invalid value never enters the distance maths.
- Speed bands: ≤150 km/h plausible on the ground, ≤1,000 km/h plausible by air, above that impossible. These apply to the straight-line lower bound.
- Amount flag: ≥3× the median of the customer's **earlier clean-profile** transactions (usual device, home city, no data issue), plus "largest amount so far". Both use only the past, so screening never looks ahead and matches the clean baseline of Parts 2–3 (#20: 56.5×). The history is thin (n = 1 for Thao and Lan), so the report prints n with every ratio.
- The IP registry (9 blocks), the reference places (8) and the known default coordinates (the White House and two country centroids) were built for these 21 rows. They are CSV files in `data/lookups/`, read through two small interfaces (`ip_intel(ip, as_of)` and `geo_country(lat, lon)` in `evidence/lookups.py`). A new IP or place comes back `unknown` with the reason, never a guess, and both reports print a coverage section; adding one line to a CSV covers it (README). Production would put an IP-intelligence feed (holder, type, VPN / hosting flags, historical records) and a geolocation / reverse-geocoding service behind the same interfaces.
- IP range: /24, because a /16 is too broad.
- Device IDs are trimmed and upper-cased.
- IP holders come from an RDAP registry snapshot (2026-12-05) stored in `data/lookups/ip_registry.csv`. They are current holders, not necessarily the holders in September 2020; a historical WHOIS source would be needed to confirm them. The registry country is where the block is registered, a coarse proxy for location: a CDN or VPN exit is used far from where it is registered. No commercial IP geolocation is used.
- Labels are inferred. Only #20 is disputed.
- The location field is read as reported. If it turns out to be IP-geocoded, location-based context (including #9's "near home") weakens.
