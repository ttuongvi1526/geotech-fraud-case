# Part 1 – Appendix

Supporting tables for [`1_evidence_analysis.md`](1_evidence_analysis.md). Same numbers, from `python -m fraudcase.evidence`.

## Appendix 1A – Verdicts #1–#21

| # | Cust. | Amount | Screen | Verdict | Conf. | Primary evidence | Data-error impact |
|---|---|---:|---|---|---|---|---|
| 1 | Thao | 1,000,000 | baseline | legit | High | Usual device, home, Vietnamese IP | – |
| 2 | Thao | 2,000,000 | investigate | **fraud** | High | A: device `A8:20…` (Lan's disputed #20). B: new device. Domestic GPS, so a GPS rule would miss it. | – |
| 3 | Thao | 3,000,000 | investigate | **fraud** | Medium | A through range only: device `BC:3D…` (Thao-only) links to #10, which shares 156.33.241.x with #2. B: new device, and a location inconsistent with #2 (the 1,524 km/h pair rests on a White House point, so it is not line C). | IP warning not used (Amazon CloudFront). GPS = White House (WARNING). Range set aside → can't tell |
| 4 | Thao | 3,000,000 | investigate | can't tell | Low | B only (new device, Ukraine). No cluster link. IP shared with Minh #15 (Comcast business, US). | – |
| 5 | Thao | 3,000,000 | investigate | **fraud** | Medium | A through range only: 156.33.241.x with #2 and #10, its **only** link (one-off UUID device). B: new UUID device. | GPS = White House (WARNING), not used. Range set aside → can't tell |
| 6 | Thao | 3,200,000 | investigate | can't tell | Low | B only. IP 173.166.175.121 (Comcast business, US) not in cluster. | Ocean anomaly: no location evidence |
| 7 | Thao | 3,500,000 | investigate | can't tell | Low | New UUID device only. No link. IP is Yahoo (datacenter). | **ERROR latitude** (decisive) |
| 8 | Thao | 2,000,000 | investigate | **fraud** | High | A: device and /24 shared with Lan. D: alternates with Lan's #17–20. | GPS = White House (WARNING) |
| 9 | Thao | 5,000,000 | investigate | can't tell | Low | Conflict: GPS 88 m from #1 vs new UUID device and largest amount. Pair with #8 is uninformative. | **ERROR IP** (decisive) |
| 10 | Thao | 2,500,000 | investigate | **fraud** | Medium | A through range only: IP 156.33.241.10 in #2's /24; device `BC:3D…` is shared only with #3. B: Melbourne. | Range set aside → can't tell |
| 11 | Minh | 350,000 | baseline | legit | High | Usual device, home, Vietnamese IP | – |
| 12 | Minh | 1,800,000 | investigate | legit | High | Usual device, 91 km/h, known travel, VPN 103.252.200.14 | – |
| 13 | Minh | 4,500,000 | investigate | legit | Medium | Usual device, 509 km/h (by air), same VPN IP. Amount 12.9× the median of his earlier clean rows (n = 1). | – |
| 14 | Minh | 600,000 | baseline | legit | High | Usual device, home, Vietnamese IP | – |
| 15 | Minh | 260,000 | investigate | can't tell | Low | Conflict: usual device, home, small amount vs IP shared with #4 (Comcast business, US). Not the VPN IP seen on his trip (MyRepublic SG); whether it is his company VPN exit is unknown | – |
| 16 | Lan | 85,000 | baseline | legit | High | Usual device, home, Vietnamese IP | – |
| 17 | Lan | 10,000 | investigate | **fraud** | High | D: card test. A: device `A8:20…`, 156.33.242.x. Not disputed. | GPS = White House (WARNING) |
| 18 | Lan | 10,000 | investigate | **fraud** | High | D: card test 2 min later. A. Not disputed. | GPS = White House (WARNING) |
| 19 | Lan | 20,000 | investigate | **fraud** | High | D: card test, amount doubled. A. Not disputed. | GPS = White House (WARNING) |
| 20 | Lan | 4,800,000 | investigate | **fraud** | High | E: disputed. D: cash-out after the tests. A. | GPS = White House (WARNING) |
| 21 | Lan | 55,000 | investigate | legit | High | Usual device, home, home IP. Only flag is the pair with #20 (false positive). | – |

## Appendix 1B – Place and local-time estimates (context, not evidence)

**How they are derived** (`geo.estimate_place`, `geo.estimate_local_time`):
1. Match the coordinate to the nearest entry in the list of reference places in `data/lookups/reference_places.csv`, within 100 km (`place_match_km` in the CSV).
2. Treat the recorded time as fixed GMT+7.
3. Convert it to that place's IANA time zone, which handles DST.
4. If no place matches, show solar time (UTC + lon/15) instead.

Only rows outside the home city are listed.

**Caveat for the Washington rows (#3, #5, #8, #17–20):** the coordinates are 2–104 m from the White House, a common default or spoofed value, and the IPs belong to the US Senate (156.33.x) and Amazon CloudFront (#3). The "Washington" place and its local time are therefore conditional: they hold only if the GPS is genuine. The `A8:20…` links do not depend on them; the links of #3, #5 and #10 depend on the 156.33.241.x range (§1.2 of the analysis).

| # | Coordinates | Place estimate | GMT+7 | Local estimate | What it adds |
|---|---|---|---|---|---|
| 2 | 20.84, 106.69 | Hai Phong, VN | 09-05 20:40 | 09-05 20:40 UTC+7 | Domestic, same zone |
| 3 | 38.90, −77.04 | Washington, DC | 09-06 05:26 | **09-05** 18:26 UTC−4 | Previous calendar day locally (conditional) |
| 4 | 48.79, 29.12 | Vinnytsia region, UA (68 km) | 09-10 08:06 | 09-10 04:06 UTC+3 | Very early local hour |
| 5 | 38.90, −77.04 | Washington, DC | 09-15 22:40 | 09-15 11:40 UTC−4 | Late morning (conditional) |
| 6 | −30.42, −131.57 | none (open ocean) | 09-16 21:15 | 05:28 solar (UTC−8.8) | No legal zone; anomaly |
| 7 | invalid | – | 09-18 23:40 | – | ERROR latitude |
| 8, 17–20 | 38.90, −77.04 | Washington, DC | 09-19 20:31–20:50 | 09-19 09:31–09:50 UTC−4 | Saturday morning, *if* the GPS is genuine |
| 10 | −37.81, 144.97 | Melbourne, AU | 09-25 03:56 | 09-25 06:56 UTC+10 | Early morning (DST starts Oct 4) |
| 12 | 1.36, 103.99 | Singapore Changi | 09-03 21:05 | 09-03 22:05 UTC+8 | Evening at the airport |
| 13 | 35.68, 139.65 | Tokyo, JP | 09-04 07:30 | 09-04 09:30 UTC+9 | Next morning; fits an overnight flight |

## Appendix 1C – Next steps for each `can't tell`

| # | Check | Points to fraud if … | Points to legit if … |
|---|---|---|---|
| 4 | Ask Thao. IP is a Comcast business block (registry, 2026-12-05): ask Comcast/law enforcement who holds it. Search device `D0:77…` across GeoTech. Delivery address. | the device or IP appears on other victims | Thao recognises it |
| 6 | Find how the location field is produced. Ask Thao. Search device `00:9D…`. IP 173.166.175.121 is another Comcast business block: check if it is the same customer as #4. | it links to the cluster | Thao recognises it, or the location is a default value |
| 7 | Pull the raw latitude from the source. Ask Thao. Delivery address. | the corrected location is far from home or the device links to the cluster | the location is home and Thao recognises it |
| 9 | Pull the raw IP from source logs. Ask Thao about an iPhone app (UUID). Delivery address. | the raw IP is in 156.33.241–242.x | it is a Vietnamese residential IP and Thao confirms |
| 15 | Get Minh's company VPN egress list: 173.166.164.121 is Comcast business US, not the MyRepublic SG IP seen on his trip, but it may still be his employer's exit. Check whether Netflix is a recurring merchant-initiated charge. Ask Minh. | the IP is a proxy range used by the ring and Minh denies the charge | the IP is on the egress list (then ask who else uses it, since #4 would tie the ring to that network), or the charge is his subscription |

Also: search all customers for `A8:20…`, `BC:3D…` and 156.33.241–242.x, and ask Lan about #17–19. The range search decides #3, #5 and #10: seen only on these rows, the range is the operator's fingerprint; seen on many unrelated customers, those three drop to `can't tell`.
