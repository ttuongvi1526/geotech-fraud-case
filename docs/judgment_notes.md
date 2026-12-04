# Judgment notes – Part 1

This file records the positions I took in Part 1 and where they differ from the first AI-assisted draft. `docs/part1_analysis.md` and the code in `src/fraudcase/` follow these positions.

## Summary of changes from the AI draft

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

## 1. Baseline screening

A transaction is a `baseline_candidate` only if all of these hold:
- it uses the customer's usual device;
- it is within 50 km of the home city;
- it has no data error or warning;
- it has no impossible-travel flag;
- it shares no device, IP or IP /24 with another customer;
- its amount is below 3× the customer's median and is not the customer's largest.

Everything else is `needs_investigation`.

This is a **workload-reduction step, not a safety verdict.** A fraudster who copies the victim's device ID, location and spending pattern will pass it. A baseline row still has to be read together with velocity, amount and customer reports before anyone calls it legit. In this data the baseline rows are #1, #11, #14 and #16. I reviewed them and agree they are legit. The screen makes that review short; it does not replace it.

## 2. Data error in #9 (`156.33.341.9`)

The value breaks IPv4 rules (octet 341 > 255), so it is an ERROR. Once a value is classed as an ERROR, it is removed from every piece of evidence. I do not read a partial meaning into it, such as "it starts with 156.33 like the ring". Doing that would mean trusting a value I have just declared untrustworthy.

The code enforces this:
- `ip_prefix24`, `ip_customers` and `ip24_customers` are empty for #9;
- the SQL queries exclude rows listed in `dq_errors`.

Without a valid IP, #9 stays **`can't tell`** because the remaining signals conflict:
- GPS is 88 m from Thao's own #1, which points to legit;
- the device is new (UUID) and the amount, 5,000,000 VND, is her largest, which points to fraud.

Next step: pull the original IP from the source system log, and ask Thao about #9 directly.

## 3. Ocean coordinate (#6) and MAC/UUID formats

- **#6 (−30.42, −131.57)** is inside the valid lat/lon range but lies in the open South Pacific. I call it a *location anomaly*. It could be a recording error, a default value, or spoofing, and the data cannot tell these apart. The first thing to check is how the location field is produced (device GPS, IP geocoding or merchant address). The range check in code does not detect this case; I found it by inspection.
- **MAC and UUID** device IDs are mixed in one column. One phone can show up as a MAC address in one channel and as an app-generated UUID in another. "New device" is therefore weaker evidence when considered alone, for every row. I only use it alongside other signals.

## 4. Isolated transactions #4 and #6 → `can't tell`

Thao's complaint is non-specific ("a huge amount"). Neither #4 nor #6 links directly to the attack infrastructure:
- devices `A8:20:66:58:8D:41` and `BC:3D:85:22:19:BC`;
- IP ranges `156.33.241.x` and `156.33.242.x`.

What remains is "new device, abroad", which is a profile deviation, not proof. Calling them fraud would mean using her general complaint as specific evidence, and that reasoning is circular. #4's IP is shared with Minh's #15, not with the cluster.

## 5. Minh's #15 and the card freeze on Sep 12

- **#15 stays `can't tell`, without a lean.** Its device, GPS and amount are normal. Its IP `173.166.164.121` is the same as on Thao's #4, and it is not the VPN IP Minh used while travelling (`103.252.200.14`). Device and GPS can both be imitated, so a clean profile does not cancel an unexplained shared IP.
- **The freeze:** GeoTech's data has no log of which rule fired, so I cannot say for certain why the card was frozen. What I can judge is the response. A hard freeze without a verification call is too blunt for a customer the bank already knows travels and uses a VPN. Meanwhile Thao's account kept being charged through Sep 25. The process lacks a verification step (call or OTP) between "flag" and "freeze", and it focused on the wrong account.

## 6. Cross-check hypothesis on Thao, and the confidence scale

- **Cross-check hypothesis.** The shared device `A8:20…` first appears on *Thao's* account (#2, Sep 5, GPS in Hai Phong, 89 km from Lan's city), and her complaint does not name specific transactions. In principle this fits a story in which Thao is involved. I do not make it the main hypothesis: she reported the problem herself and lost the most money (12.5M VND fraud plus 14.7M unresolved). It stays on the list of things an investigator should rule out, not something I assert.
- **Confidence scale.** `High` / `Medium` / `Low` measure how far independent lines of evidence agree. They are not statistical probabilities. The data has no labelled outcomes, so a number like "85%" would suggest a precision I don't have.

## 7. Location and local time are context, not evidence

Coordinates are matched to a small hand-built list of reference places (within 100 km), and GMT+7 is converted to that place's legal time zone (Appendix B of `part1_analysis.md`). This corrects misleading readings: the Washington session happened on a Saturday morning around 09:30 local time, not at 20:30. It also shows that Minh's Changi-evening to Tokyo-morning sequence fits an overnight flight.

I keep it as context only, for three reasons:
- the source of the location field is unknown (#6 shows it can be implausible);
- people shop at any hour, so time of day is weak evidence;
- the list of places is built from this dataset and would not cover a new location.

The code enforces this: the place and time columns never feed into `screening_reasons`, and a test checks it.
