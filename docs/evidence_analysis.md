# Part 1 – Read the evidence

Numbers come from `python -m fraudcase.evidence` (full table: `output/evidence_features.csv`) and `python -m fraudcase.sql_links`. `data/` is never modified. The reasons behind the judgment calls are in [`judgment_notes.md`](judgment_notes.md).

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

These define the **attack cluster**: Thao #2, #3, #5, #8, #10 and Lan #17–20. On Sep 19 device `A8:20…` alternated between accounts (Lan 20:31, 20:33, 20:36 → Thao 20:42 → Lan 20:50), 11.5 m apart. That is one operator working two accounts.

**Place and local time are context only** (Appendix 1B). Coordinates are matched to a small hand-built list of reference places, and GMT+7 is converted to that place's legal time zone. Two things they make clear:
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

**Result** (full table in Appendix 1A):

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

**Freeze on Sep 12.** There is no log of which rule fired, so I cannot state the cause. The response can still be judged:
- A hard freeze without a verification call is too blunt for a known traveller who uses a VPN.
- Meanwhile Thao's account kept being charged until Sep 25.

The process lacks a verification step (call or OTP) before a hard freeze.

**Hypothesis considered and set aside:** the shared device first appears on Thao's account, and her complaint names no transactions. I do not treat her involvement as the main hypothesis, because she reported the problem and lost the most. Investigators should still rule it out.

## 1.6 Assumptions

- Home city: within 50 km of the city centre.
- Speed bands: ≤150 km/h plausible on the ground, ≤1,000 km/h plausible by air, above that impossible. These apply to the straight-line lower bound.
- Amount flag: ≥3× the customer's median. The median is itself distorted by fraud rows.
- IP range: /24, because a /16 is too broad.
- Device IDs are trimmed and upper-cased.
- No offline IP geolocation is available.
- Labels are inferred. Only #20 is disputed.
- The location field is read as reported. If it turns out to be IP-geocoded, location-based context (including #9's "near home") weakens.

---

## Appendix 1A – Verdicts #1–#21

| # | Cust. | Amount | Screen | Verdict | Conf. | Primary evidence | Data-error impact |
|---|---|---:|---|---|---|---|---|
| 1 | Thao | 1,000,000 | baseline | legit | High | Usual device, home, Vietnamese IP | – |
| 2 | Thao | 2,000,000 | investigate | **fraud** | High | A: device `A8:20…` (Lan's disputed #20). B: new device. Domestic GPS, so a GPS rule would miss it. | – |
| 3 | Thao | 3,000,000 | investigate | **fraud** | High | A: device `BC:3D…` reused in #10. C: 1,524 km/h from #2. B. | IP warning not used |
| 4 | Thao | 3,000,000 | investigate | can't tell | Low | B only (new device, Ukraine). No cluster link. IP shared with Minh #15. | – |
| 5 | Thao | 3,000,000 | investigate | **fraud** | Medium | A through range only: 156.33.241.x with #2 and #10. 75 m from #3. B: new UUID device. | – |
| 6 | Thao | 3,200,000 | investigate | can't tell | Low | B only. IP 173.166.175.121 not in cluster. | Ocean anomaly: no location evidence |
| 7 | Thao | 3,500,000 | investigate | can't tell | Low | New UUID device only. No link. | **ERROR latitude** (decisive) |
| 8 | Thao | 2,000,000 | investigate | **fraud** | High | A: device and /24 shared with Lan. D: alternates with Lan's #17–20. | – |
| 9 | Thao | 5,000,000 | investigate | can't tell | Low | Conflict: GPS 88 m from #1 vs new UUID device and largest amount. Pair with #8 is uninformative. | **ERROR IP** (decisive) |
| 10 | Thao | 2,500,000 | investigate | **fraud** | High | A: device `BC:3D…` and IP 156.33.241.10. B: Melbourne. | – |
| 11 | Minh | 350,000 | baseline | legit | High | Usual device, home, Vietnamese IP | – |
| 12 | Minh | 1,800,000 | investigate | legit | High | Usual device, 91 km/h, known travel, VPN 103.252.200.14 | – |
| 13 | Minh | 4,500,000 | investigate | legit | Medium | Usual device, 509 km/h (by air), same VPN IP. Amount 7.5× his median. | – |
| 14 | Minh | 600,000 | baseline | legit | High | Usual device, home, Vietnamese IP | – |
| 15 | Minh | 260,000 | investigate | can't tell | Low | Conflict: usual device, home, small amount vs IP shared with #4 that is not his VPN IP | – |
| 16 | Lan | 85,000 | baseline | legit | High | Usual device, home, Vietnamese IP | – |
| 17 | Lan | 10,000 | investigate | **fraud** | High | D: card test. A: device `A8:20…`, 156.33.242.x. Not disputed. | – |
| 18 | Lan | 10,000 | investigate | **fraud** | High | D: card test 2 min later. A. Not disputed. | – |
| 19 | Lan | 20,000 | investigate | **fraud** | High | D: card test, amount doubled. A. Not disputed. | – |
| 20 | Lan | 4,800,000 | investigate | **fraud** | High | E: disputed. D: cash-out after the tests. A. | – |
| 21 | Lan | 55,000 | investigate | legit | High | Usual device, home, home IP. Only flag is the pair with #20 (false positive). | – |

## Appendix 1B – Place and local-time estimates (context, not evidence)

**How they are derived** (`geo.estimate_place`, `geo.estimate_local_time`):
1. Match the coordinate to the nearest entry in a hand-built list of reference places, within 100 km (`place_match_km` in the CSV).
2. Treat the recorded time as fixed GMT+7.
3. Convert it to that place's IANA time zone, which handles DST.
4. If no place matches, show solar time (UTC + lon/15) instead.

Only rows outside the home city are listed.

| # | Coordinates | Place estimate | GMT+7 | Local estimate | What it adds |
|---|---|---|---|---|---|
| 2 | 20.84, 106.69 | Hai Phong, VN | 09-05 20:40 | 09-05 20:40 UTC+7 | Domestic, same zone |
| 3 | 38.90, −77.04 | Washington, DC | 09-06 05:26 | **09-05** 18:26 UTC−4 | Previous calendar day locally |
| 4 | 48.79, 29.12 | Vinnytsia region, UA (68 km) | 09-10 08:06 | 09-10 04:06 UTC+3 | Very early local hour |
| 5 | 38.90, −77.04 | Washington, DC | 09-15 22:40 | 09-15 11:40 UTC−4 | Late morning |
| 6 | −30.42, −131.57 | none (open ocean) | 09-16 21:15 | 05:28 solar (UTC−8.8) | No legal zone; anomaly |
| 7 | invalid | – | 09-18 23:40 | – | ERROR latitude |
| 8, 17–20 | 38.90, −77.04 | Washington, DC | 09-19 20:31–20:50 | 09-19 09:31–09:50 UTC−4 | Saturday morning, not evening |
| 10 | −37.81, 144.97 | Melbourne, AU | 09-25 03:56 | 09-25 06:56 UTC+10 | Early morning (DST starts Oct 4) |
| 12 | 1.36, 103.99 | Singapore Changi | 09-03 21:05 | 09-03 22:05 UTC+8 | Evening at the airport |
| 13 | 35.68, 139.65 | Tokyo, JP | 09-04 07:30 | 09-04 09:30 UTC+9 | Next morning; fits an overnight flight |

## Appendix 1C – Next steps for each `can't tell`

| # | Check | Points to fraud if … | Points to legit if … |
|---|---|---|---|
| 4 | Ask Thao. ASN of 173.166.164.121. Search device `D0:77…` across GeoTech. Delivery address. | the device or IP appears on other victims | Thao recognises it |
| 6 | Find how the location field is produced. Ask Thao. Search device `00:9D…`. ASN of 173.166.175.121. | it links to the cluster | Thao recognises it, or the location is a default value |
| 7 | Pull the raw latitude from the source. Ask Thao. Delivery address. | the corrected location is far from home or the device links to the cluster | the location is home and Thao recognises it |
| 9 | Pull the raw IP from source logs. Ask Thao about an iPhone app (UUID). Delivery address. | the raw IP is in 156.33.241–242.x | it is a Vietnamese residential IP and Thao confirms |
| 15 | Get Minh's company VPN egress list. ASN of 173.166.164.121. Check whether Netflix is a recurring merchant-initiated charge. Ask Minh. | the IP is a proxy range used by the ring and Minh denies the charge | the IP is on the VPN list, or the charge is his subscription |

Also: search all customers for `A8:20…`, `BC:3D…` and 156.33.241–242.x, and ask Lan about #17–19.
