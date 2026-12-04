# Part 1 – Read the evidence

> Working draft. All numbers come from `python -m fraudcase.analyze` (→ `output/part1_features.csv`) and `python -m fraudcase.run_sql`. Raw files in `data/` are never modified.

## 0. How I approached it

1. **Question the data first.** Each field gets one of three labels: *valid*, *ERROR* (cannot be true, so it is never used as evidence) or *WARNING* (possible but odd). A data error is a recording problem, not a fraud signal.
2. **Per-customer travel.** Haversine distance and implied speed from the customer's *previous transaction with a valid location*. Straight-line distance gives a **lower bound** on the speed needed.
3. **Cross-account links.** Shared device (SQL), shared exact IP, shared IP /16 prefix.
4. **Only then verdicts.** I weight evidence by how hard it is to fake or how often it happens by coincidence: device shared across accounts > exact IP > IP prefix > GPS > hour of day.

**Key rule I applied throughout:** an impossible speed flags a *pair* of transactions. It shows they were not made by the same person in the same place. It does **not** show which one is fraud. Three rows are flagged IMPOSSIBLE (#3, #9, #21), and #21 is almost certainly legitimate.

## 1. Data-quality findings

| Row | Field | Finding | Severity | Effect on verdict |
|---|---|---|---|---|
| #7 | latitude −92.25 | Outside [−90, 90]. Swapping lat/lon does not help (lon would be −92 and lat −12.6, which is open ocean). | ERROR | Location unusable, so no distance or speed. The verdict drops from "probably fraud" to **can't tell (lean fraud)**. |
| #9 | IP 156.33.**341**.9 | Octet > 255. | ERROR | IP unusable. This error is exactly what makes #9 a *can't tell* (see below). |
| #3 | IP 13.32.32.0 | Ends in .0. Valid in large subnets, odd for a client. | WARNING | None. I did not rely on it. |
| #6 | GPS −30.42, −131.57 | Inside the valid range, but in the open South Pacific with no land nearby. The range check **cannot** catch this; I found it by hand. | Plausibility | GPS treated as unreliable or spoofed. The verdict rests on other signals. |
| #5, #7, #9 | device_id | UUID format (iOS-style vendor ID) while other rows use MAC addresses. Both formats are valid. | Note | One phone can appear as a MAC address in one channel and a UUID in another, so "new device" is a weaker signal for UUID rows. This matters most for #9. |
| all | time_gmt7 | Recorded in GMT+7 wherever the purchase happened. | Note | Any "unusual hour" claim needs converting first. #17–20 (20:31–20:50 GMT+7) were made around **09:30 in the morning** in Washington (EDT, UTC−4), not in the evening. |
| several | lat/lon | The same point repeats to six decimals (Minh ×3 in HCMC, Lan ×2 in Hanoi, #17–20 ×4). | Note | The location looks geocoded or snapped to a point rather than raw GPS. I therefore **rejected** "identical coordinates mean GPS spoofing" as a signal. |

`approx_local_time` in the output is *solar* time (UTC + lon/15). It is good enough to tell morning from evening, but it is not legal time-zone time (it ignores DST and borders).

## 2. Verdicts

Confidence is my subjective probability that the verdict is right.

| # | Cust | Verdict | Conf. | Evidence I rely on most |
|---|---|---|---|---|
| 1 | Thao | **legit** | 90% | Usual device, home city, Vietnamese IP. The only row that matches her profile. |
| 2 | Thao | **fraud** | 85% | Device `A8:20…` is the device behind Lan's disputed #20 and Thao's #8. IP is in the 156.33.x pool. GPS (Hai Phong, Vietnam) and speed (15 km/h) look *normal*, so a GPS rule alone would miss it. |
| 3 | Thao | **fraud** | 85% | New device `BC:3D…`, reused in #10 with a 156.33.x IP. 1,524 km/h from #2, which is impossible. The pair says one of #2/#3 is not Thao, and both are linked to the ring. |
| 4 | Thao | **fraud** | 65% | New device, Ukraine GPS, 3M (same amount as #3 and #5). **No** device or 156.33 link to the ring. Its exact IP is shared with Minh's #15. Thao's general complaint is the main support. |
| 5 | Thao | **fraud** | 85% | Washington coordinates 75 m from #3. IP 156.33.241.8. New device. |
| 6 | Thao | **fraud** | 65% | New device. IP 173.166.175.x (same /16 as #4). GPS in the middle of the ocean, so it is unreliable. |
| 7 | Thao | **can't tell** (lean fraud) | 55% fraud | Latitude error removes location. No device or IP link. What remains is a new UUID device and the largest luxury purchase so far. |
| 8 | Thao | **fraud** | 95% | Same device as Lan #17–20, used **in between** Lan's charges (20:31, 20:33, 20:36, *20:42 Thao*, 20:50), 11.5 m apart, IP 156.33.242.x. One operator was switching between two victims' accounts. |
| 9 | Thao | **can't tell** | ~50/50 | *For legit:* GPS 88 m from her #1 in District 1. *Against:* largest amount (5M), new device (UUID, so a weaker signal), and the corrupted IP still starts with 156.33 like the ring pool (reading a broken value is a guess). The IMPOSSIBLE flag from #8 says nothing about #9, because #8 is already fraud. |
| 10 | Thao | **fraud** | 85% | Device `BC:3D…` from #3. IP 156.33.241.10. Melbourne, about 07:00 local time (AEST). |
| 11 | Minh | **legit** | 95% | Usual device, home, Vietnamese IP. |
| 12 | Minh | **legit** | 85% | Usual device. Singapore Changi is 1,089 km away in 12 h. IP 103.252.200.14 fits "company VPN". |
| 13 | Minh | **legit** | 80% | Usual device. Tokyo from Singapore at 509 km/h is plausible by air. Same VPN IP as #12, which is consistent: a VPN does not move with you. |
| 14 | Minh | **legit** | 90% | Home, usual device, Vietnamese IP. |
| 15 | Minh | **can't tell** (lean legit) | 70% legit | Home GPS, usual device, Netflix-sized amount (260k), no complaint. **But** the exact IP 173.166.164.121 also appears on Thao's fraud #4, and it is *not* the VPN IP he used while travelling (103.252.200.14). |
| 16 | Lan | **legit** | 95% | Home, usual device, Vietnamese IP. |
| 17–19 | Lan | **fraud** | 90% | Card testing: 10k, 10k, 20k on Steam within 5 minutes, then 4.8M at Apple 14 minutes later. Same device and IP pool as #20 and Thao's fraud. **Lan did not dispute these.** |
| 20 | Lan | **fraud** | 95% | Disputed. Device shared with Thao #8. Washington coordinates. |
| 21 | Lan | **legit** | 90% | Home, usual device, home IP. Its IMPOSSIBLE flag (1,169 km/h from #20) is a **false positive** caused by #20 being fraud. |

**Totals.** Fraud: 2, 3, 4, 5, 6, 8, 10, 17, 18, 19, 20 (11 rows). Can't tell: 7, 9, 15. Legit: 7 rows.
For Thao, between 18.7M and 27.2M VND of her 28.2M total is likely fraud, depending on how #7 (3.5M) and #9 (5M) resolve.

## 3. Connections

| Link | Customers | Strength | Why |
|---|---|---|---|
| Device `A8:20:66:58:8D:41` on 6 rows (SQL output) | Thao (#2, #8) ↔ Lan (#17–20) | **Strong** | A device ID is hard to share by coincidence. On Sep 19 it switched between the two accounts within 19 minutes at the same spot. |
| IP pool 156.33.241.x / 242.x, near-sequential | Thao (#2, 5, 8, 10) ↔ Lan (#17–20) | **Strong when combined with the device**, medium alone | A shared proxy or VPN pool can be used by unrelated people. Here it lines up with the device link. |
| Device `BC:3D…` | Thao #3 ↔ #10 | Strong (within one account) | Ties #3 into the same cluster. |
| Exact IP 173.166.164.121 | Thao #4 ↔ Minh #15 | **Weak–medium** | One single match. Public VPN, NAT and carrier IPs are shared by many innocent users. Every other signal on Minh's #15 is clean. It still needs explaining, because it is not his observed VPN IP. |
| 173.166.0.0/16 | Thao #6 ↔ #4 / Minh #15 | Weak | A /16 covers 65k addresses. |
| Hai Phong (#2 GPS) is 89 km from Hanoi (Lan's home) | Thao ↔ Lan | Very weak, lead only | If the #2 GPS is genuine, the operator may be in northern Vietnam and using US proxies. It is equally possible that GPS was spoofed. **I can't tell** which location is real. |
| Same month, round amounts | all | Not evidence | Selection effect: GeoTech pulled these three *because* they were flagged in the same month. |

**Conclusion.** Thao and Lan are victims of the **same operator** (strong). Minh is linked by **one IP only**. The most likely reading is shared infrastructure (a VPN or hosting exit), not account takeover, but I can't rule it out without the IP's owner and Minh's company VPN egress list.

### Was the bank right to freeze Minh's card?

**No, not as a hard freeze. A softer step was justified.**
- *Assumption:* the freeze on Sep 12 was triggered by #15 (same date, and its IP probably geolocates outside Vietnam while GPS says HCMC). The data does not say which rule fired.
- An IP-vs-GPS mismatch is *expected* for a customer the bank knows uses a company VPN. His travel (#12, #13) is physically consistent and uses his usual device.
- The one real signal, an IP shared with Thao #4, probably wasn't known on Sep 12, since Thao reported later. So the freeze was not based on it.
- Proportionate response: step-up verification or a call to Minh, plus a check of whether 173.166.164.121 is his company's VPN exit.
- The bigger failure is elsewhere. The account actually being taken over (Thao) kept being charged until Sep 25, and Lan's was charged on Sep 19. The rule froze the traveller and missed the ring.

## 4. What would change my mind / next steps

- **Ask Thao about #1, #7 and #9 one by one.** Her complaint does not name transactions, so "confirmed fraud" here is my inference.
- **Ask Lan about #17–19.** Customer disputes undercount fraud: she reported 1 of 5 fraudulent rows.
- Run IP geolocation and ASN lookups on 156.33.x, 173.166.164.121 and 103.252.200.14 (not possible offline).
- Ask Minh or his employer for the VPN egress IPs. If 173.166.164.121 is on the list, the Minh link is coincidence. If not, review Minh's account.
- Pull the source system's raw value for #7 latitude and #9 IP (maybe a typo of 156.33.241.9?) instead of guessing.
- Search all GeoTech customers for device `A8:20…`, `BC:3D…` and the 156.33.241–242.x pool. There are likely more victims.

## 5. Contestable calls (where a reviewer could reasonably disagree)

1. **#4 and #6 as fraud at 65%.** They are not tied to the ring by device or IP. Someone could call them *can't tell*. I leaned fraud because of the new device, the foreign location and Thao's complaint.
2. **#9 at 50/50.** If you trust GPS more than device novelty, it is legit. If you read the broken IP as 156.33.241.9, it is fraud.
3. **Using a corrupted value at all.** I mention the 156.33 prefix of #9 but don't let it decide the verdict.
4. **The speed thresholds** (150 / 1000 km/h) are assumptions. A 509 km/h hop (#13) is plausible only with a direct flight.
5. **Minh #15 "lean legit".** A stricter analyst would say the shared IP with confirmed fraud outweighs a clean device and GPS, since both of those can be spoofed.
