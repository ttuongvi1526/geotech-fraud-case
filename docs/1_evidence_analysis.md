# Part 1 – Read the evidence

Numbers come from `python -m fraudcase.evidence` (full table: `output/evidence_features.csv`) and `python -m fraudcase.evidence.sql_links`. `data/` is never modified. The reasons behind the judgment calls are in [`judgment_notes.md`](judgment_notes.md).

## 1.1 Method

1. **Validate before trusting.** Each value is valid, **ERROR** (cannot be true) or WARNING (odd but possible). ERROR values are removed from evidence, distance maths and linking, in both Python and SQL.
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
| #6 | −30.42, −131.57 | Location anomaly | Valid range but open South Pacific. Code cannot detect this. Check how the field is produced before calling it an error or spoofing. |

Two system limitations:
- **MAC and UUID** device IDs are mixed, so "new device" is weak evidence on its own.
- **Coordinates repeat** to six decimals, on legit rows too. That suggests geocoded points, so repetition is not used as a spoofing signal.

## 1.3 What the numbers show

**Screening.** The baseline rows are #1, #11, #14 and #16. I reviewed them and they are legit. The other 17 rows need investigation, including two that have the usual device in the home city:
- #21, flagged only by the speed pair with #20;
- #15, flagged only by the IP it shares with Thao.

**Speed flags a pair, not the fraud.**

| Pair | Speed | Reading |
|---|---|---|
| #2 → #3 (Thao) | 1,524 km/h | Both sides link to the attack cluster |
| #8 → #9 (Thao) | 1,091 km/h | #8 is fraud on other grounds, so the pair says **nothing** about #9 |
| #20 → #21 (Lan) | 1,169 km/h | **False positive:** #20 is fraud, #21 is Lan at home |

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

These define the **attack cluster**: Thao #2, #3, #5, #8, #10 and Lan #17–20. On Sep 19 device `A8:20…` alternated between accounts (Lan 20:31, 20:33, 20:36 → Thao 20:42 → Lan 20:50), 11.5 m apart. That is one operator working two accounts.

**Place and local time are context only** ([Appendix 1B](1_appendix.md#appendix-1b--place-and-local-time-estimates-context-not-evidence)). Coordinates are matched to a small hand-built list of reference places, and GMT+7 is converted to that place's legal time zone. Two things they make clear:
- The Washington session (#8, #17–20) took place on a Saturday around **09:30 local time**, not in the evening.
- Minh's evening at Changi (#12) followed by a morning in Tokyo (#13) fits an overnight flight.

They are not used to decide any verdict. The location field's source is unknown (#6 shows it can be implausible), and time of day is a weak signal.

## 1.4 How verdicts are decided

**Independent lines of evidence.** Device and IP range count as one line, because they are likely one toolkit.
- **A. Infrastructure link** to the cluster.
- **B. Profile deviation:** new device, far from home, unusual amount.
- **C. Impossible-travel pair.**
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
| fraud (9) | #2, 3, 5, 8, 10, 17, 18, 19, 20 |
| can't tell (5) | #4, 6 (no direct cluster link; Thao's complaint is general) · #7, 9 (decisive field is an ERROR) · #15 (IP shared with #4) |
| legit (7) | #1, 11, 12, 13, 14, 16, 21 |

Thao lost 12.5M fraud and has 14.7M unresolved, out of 28.2M. Lan lost 4.84M but **disputed only 4.8M**: the card tests #17–19 were not reported.

## 1.5 Connections and the card freeze

| Link | Strength | Why |
|---|---|---|
| Thao ↔ Lan through device `A8:20…`, used in alternation within 19 min | **Strong** | A shared device ID between strangers is rare, and the timing shows one operator. The IP range confirms it but is not counted twice. |
| Thao #4 ↔ Minh #15 through IP 173.166.164.121 | **Weak** | A single match, and public IPs are widely shared. It is still unexplained: this is not Minh's observed VPN IP (103.252.200.14). |
| Same month | None | Selection effect: these customers were pulled because they were flagged. |

**Thao and Lan were hit by the same operator. Minh is linked by one unresolved IP.**

**Was the bank right to freeze Minh's card on Sep 12? No, not as it was done.** Checking Minh was reasonable, because #15 shares an unexplained IP with Thao's #4. A hard freeze with no verification step was not.

There is no log of which rule fired, so I cannot state the cause. The response can still be judged:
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
- Amount flag: ≥3× the customer's median. The median is itself distorted by fraud rows.
- IP range: /24, because a /16 is too broad.
- Device IDs are trimmed and upper-cased.
- No offline IP geolocation is available.
- Labels are inferred. Only #20 is disputed.
- The location field is read as reported. If it turns out to be IP-geocoded, location-based context (including #9's "near home") weakens.
