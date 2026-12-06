# Part 2 – Think like a detection designer

Numbers come from `python -m fraudcase.detection`, which uses `rule_metrics.py`, `rules.py`, `card_testing.py`, `known_bad.py`, `drain.py` and the evidence feature table. Rule figures are daily averages from the brief. "Confirmed fraud" is report-based, so every recall below is **recall on reported fraud** (§2.1.5).

## 2.1 Choose a rule

### 2.1.1 The numbers

Base rate: 200 / 50,000 = 0.4%. Reviewing 300 transactions at random would find about 1 fraud.

| Rule | Flags/day | Fraud | Precision | Recall | Lift vs random | Load vs capacity | Recall if 300 flags reviewed at random |
|---|---:|---:|---:|---:|---:|---:|---:|
| **A** IP country ≠ GPS country | 1,500 | 150 | 10% | 75% | 25× | **5.0×** | **15%** |
| **B** new device + first purchase at vendor + amount > 3× average | 250 | 90 | 36% | 45% | 90× | 0.8× | 45% |

**Overlap.** A and B together claim 150 + 90 = 240 frauds, but only 200 exist, so **at least 40 frauds are caught by both** (between 40 and 90). It follows that:
- the union reaches 75–100% recall, but it means 1,500–1,750 flags a day;
- A's flags that B misses (A-only) have a precision of only **4.3–8.5%**.

**Theory vs operations.** A's 75% recall exists only if someone acts on all 1,500 flags:
- With 300 reviews and no ranking, A delivers about 15% recall.
- Reviewing all of B and spending the 50 spare slots on A-only flags yields **92–94 frauds/day against 90 for B alone**.

So A adds almost nothing as a manual queue.

**Replay on the case data.** Both rules can be replayed.

*Rule A* uses the IP's registry country (RDAP snapshot, `ip_registry.py`) against the country of the GPS point (`geo.estimate_country`):
- it fires on **#2, #4, #10, #13, #15**. Two of these are fraud (#2, #10), one is Minh's legit trip (#13) and two are `can't tell` (#4, #15);
- it is **silent on #3, #5, #8 and all of Lan's fraud #17–20**, because both the IP (US Senate, CloudFront) and the GPS (the White House) say US. A ring that keeps its proxy and its GPS in one country beats A;
- it cannot be evaluated on #6 (ocean), #7 (ERROR latitude) and #9 (ERROR IP).
- The registry country is a coarse proxy: a CDN or VPN exit is registered in one country and used from another. The counts above illustrate the rule's behaviour; they are not a measured precision.
- The replay only knows the case rows: 9 hand-entered IP blocks and 8 reference places. A new row outside them (an IP in Bangkok, say) reads `n/a (IP not in snapshot; GPS no reference place …)`, and the report's coverage section counts such rows. In production both sides would come from a geolocation database and an IP-intelligence feed.

*Rule B* uses the average of each customer's prior transactions:
- it fires **only on Lan's #20** (153.6× her prior average). That average includes the card tests #17–19, which pull it *down*. Against the clean baseline, her only clean earlier purchase (#16), the ratio is 56.5×, so B fires either way. This is the mirror image of Thao's case: fraud inside the baseline can make B fire more easily as well as less. The clean baseline is the same column Part 1 screens on (`evidence.analysis.add_amount_baseline`: the median of earlier clean rows), so both parts always report the same ratio;
- it misses all of Thao's transactions (ratios 0.8–2.0× her running average). The cause is **not** that fraud lifts the average. Against her one clean purchase (#1, 1M) her fraud rows are still only 2.0–3.0×, and B needs *above* 3×: the ring kept every charge at or below 3× a thin, one-row history. A clean baseline would still miss all of them and would fire on #6, #7 and #9, which I left `can't tell` (report section [3], `rule_b_clean`);
- it misses the card tests #17–19, which are small.

### 2.1.2 Decision: both rules, in different roles (B in the review queue, A in shadow)

**Answer: deploy both, but not in the same way. In one line: B goes live in the review queue now; A runs in shadow and goes live only as a conditional step-up.** B goes to manual review: it fits within capacity at 36% precision. A stays out of the review queue: at 10% precision it would need 5× the review capacity, and its A-only flags are only 4.3–8.5% fraud. A runs in shadow and reaches customers later only as a narrow, conditional step-up (tier 4), once shadow data proves it.

The tiers below show how this works. Neither a single shared queue nor mass card freezes. Each population gets the action its precision justifies (`rules.route_alert`). A row can match several populations. It then takes the **highest queue priority** among them (the lowest tier) and, separately, the **strongest action** among them (block, then hold, then review, then step-up). So #20, which is in B (tier 2) and is a card-test cash-out (block), is blocked and sits at tier-2 priority.

| Tier | Population | Action | Uses review capacity? |
|---|---|---|---|
| 1 | Device on the known-bad list (§2.3) · A ∩ B | Known-bad device: block and review · A ∩ B: manual review, top of the queue | Yes, within B's 250 |
| 2 | IP range on the known-bad list, without a device match · rest of B | Manual review | Yes (≤ 250/day) |
| 3 | Pending known-bad entry (§2.3) · card-testing burst or cash-out (§2.2) · new-device drain (§2.4), once live | Pending entry: manual review. Burst: manual review, real-time hold at the early warning. Cash-out: block and review. Drain: hold and review. | Yes, the ~50 spare slots |
| 4 | A **and** new device **and** (first purchase at vendor **or** amount ≥ 2× the median of the customer's *earlier* transactions), not in B | **Shadow first.** Targeted step-up (OTP or 3DS) only after go-live. Never a freeze. | No, automated |
| 5 | A alone | Shadow log only | No |

**Tier 4 is deliberately strict.** It requires a new device, which removes travellers on their own phone such as Minh, plus a second anomaly. It starts in shadow, logging what it *would* challenge, and goes live only when all three conditions hold (`rules.tier4_ready`):
- at least **14 days** of shadow data;
- precision of at least **20%** (twice Rule A's), measured on an investigated sample rather than on customer reports;
- volume of at most **500 per day** (1% of transactions).

**Why this balances the company and the customer:**
- B keeps 90 frauds/day within capacity.
- A reaches a customer only when a second signal agrees, and only after it has been proven in shadow.
- Shadow data on tiers 4–5 measures the real A ∩ B overlap, so the tiers can be retuned with evidence.

**Routing on the case data** (Rule A from the replay; tier 4 and the drain still in shadow; report section [7]):
- #10 → tier 3, manual review: its IP 156.33.241.10 is in 156.33.241.0/24, which is on the list only as *pending*, because it comes from Thao's Medium-confidence verdicts and not from a confirmed case. The confirmed entries catch nothing on the case data;
- #2, #4 → tier 4 (*would* step-up: A + new device + first purchase at vendor). #2 is fraud, #4 is `can't tell`;
- #13, #15 → tier 5, shadow log only. Minh's real trip (#13) is spared because it is on his usual device;
- #17–19 → tier 3;
- #20 → tier 2 by Rule B, with the action of the card-test cash-out: **block and review**;
- #4 and #6–10 would also be held by the drain signal in shadow (§2.4);
- no transaction reaches tier 1, because A and B never fire together here and the ring's device is listed only after #20. A repeat charge from that device two days later goes straight to tier 1 (§2.3).
- The tier-4 amount test uses only the median of *earlier* transactions, so routing never looks ahead.

### 2.1.3 Weaknesses and fixes

| Weakness | Why it matters | Fix |
|---|---|---|
| Tier-4 condition may be mis-set | Too loose and it becomes mass step-up. Too strict and A adds nothing. | Shadow first. Go live only on the measured criteria. Cap the volume. Re-check monthly. |
| Medium charges on a thin history (Thao) | Every Thao fraud charge stays at or below 3× her single clean purchase, so B flags none of them, with or without a clean baseline (it would flag the undecided #6, #7, #9 instead). | A per-transaction ratio cannot see a drain of medium charges. The new-device drain signal (§2.4) sums new-device spend over 7 days and counts the new devices, with a minimum history before it trusts a customer's own baseline. It trips at #4. |
| The ring comes back on a known device | A repeat charge from `A8:20…` at a vendor Lan already used, from a US IP with US GPS and no burst, passes A, B and card testing. | The known-bad list (§2.3), routed with every other signal. |
| The first matching tier used to set the action too | #20 matched B first, so a confirmed cash-out went to a review queue instead of being blocked. | Priority and action are chosen separately: the highest priority and the strongest action among all signals that fired. The report names every signal (section [7]). |
| No VPN or travel context | A's false positives are mostly travellers. GPS may be IP-derived (Part 1: #6, repeated coordinates). | Collect travel notices and corporate VPN exit IPs. Classify IPs by type. Check how the location field is produced. |
| Daily volume varies | 250 is an average. A fraud wave can push B past 300. | Rank B by amount × risk. Send overflow to step-up. Keep on-call reviewers. Alert when the queue exceeds 90%. |
| B is an AND of fixed thresholds | Easy to evade by staying under 3× or buying from usual vendors. | Move toward an additive risk score. Review thresholds regularly. |
| A is easy to evade | A ring that matches GPS to its proxy (the Washington session) never trips A. The replay confirms it: A is silent on #3, #5, #8, #17–20. | Rely on links across transactions: velocity, shared device. |
| IP country hides the IP type | The ring's IPs belong to the US Senate (government) and Amazon CloudFront (CDN), which no consumer uses for shopping. | Enrich IPs with holder type (datacenter, government, hosting) and treat a non-residential IP as a risk feature in its own right. |
| GPS can be a default or spoofed value | All Washington rows are 2–104 m from the White House, a classic default coordinate. | Keep a list of known default coordinates (landmarks, (0,0), country centroids) and flag them as data warnings (`data/lookups/default_coordinates.csv`: the White House and two country centroids so far). |
| Labels are biased | All measured metrics inherit report bias (§2.1.5). | Investigate a random sample of unflagged transactions each week. |

### 2.1.4 Missing information that could change the decision

1. The **true A ∩ B overlap** in flags and fraud.
2. **Money value** per caught fraud. Value-weighted recall may favour B even more.
3. The **action and cost** behind each flag (review, OTP or freeze).
4. Whether **A can be ranked** by a risk score.
5. **Daily variance** of flag counts and how often attacks come in waves.
6. **Rules already in production**, so only the incremental gain of A and B is credited.
7. **How the GPS field is produced.** If it is IP-derived, A partly compares an IP with itself.
8. Whether **last month is representative**, and whether the rules were tuned on that same month.

### 2.1.5 Why report-based "confirmed fraud" misleads

| Mechanism | Part 1 example | Effect on the metrics |
|---|---|---|
| Under-reporting | Lan disputed 1 of her 4 fraud transactions | The "200/day" is a **floor**. Rules catching small fraud look like false-positive machines. |
| Big-amount bias | Only the 4.8M charge was noticed | Labels favour large charges, so B **looks better than it is**. The rule and the label share a bias. |
| Vague reports | Thao: "a huge amount", no transactions named | Labelling all over-counts. Labelling none under-counts. |
| Silence ≠ legit | Minh never complained; #15 remains can't tell | True hits are scored as false positives. |
| Actions hide outcomes | Minh's card was frozen | Later outcomes are never observed, so labels are shaped by past rules. |
| Delay | Thao reported late in the month | Last month's labels are incomplete. |
| First-party disputes | The cross-check hypothesis about Thao | Some "confirmed fraud" may be legitimate. |

**Fix:** treat report-based metrics as provisional, and label investigated samples, including random unflagged transactions.

## 2.2 New signal: card testing

### 2.2.1 Definition (`card_testing.py`)

| Parameter | Value | Rationale |
|---|---|---|
| Small charge | ≤ 50,000 VND | Test-sized (about 2 USD). Lan's tests were 10–20k. |
| Burst | ≥ 3 small charges within 10 min, same customer, same non-usual device | One small charge is normal, three in minutes on an unfamiliar device is not. |
| Burst end | Closes when the next small charge comes more than 10 min after the last one | Separate bursts get separate ids (CT1, CT2, …). |
| Cash-out | ≥ 1,000,000 VND by the same customer, after the early warning, within 30 min of the last test | Testing then spending completes the pattern. |
| Bad data | Invalid or missing time, amount ≤ 0 or missing, a device id that is missing or not a MAC/UUID, or a duplicated `transaction_id`: skipped, never counted. Unknown device familiarity counts as unfamiliar. | Consistent with Part 1: an ERROR value is not evidence. |

### 2.2.2 Two stages, two actions

| Stage | Fires on | Action | Purpose |
|---|---|---|---|
| **Early warning** (`card_test_alert`) | The charge that completes the burst (the 3rd small charge) | Real-time hold or step-up on any further charge | **Prevent** the loss |
| **Cash-out** (`card_test_stage = cashout`) | A large charge after the warning | Block and review | Contain, and confirm the pattern |

A large charge made *before* the early warning is not treated as a follow-on cash-out, because the burst was not yet visible.

### 2.2.3 Result on the case data

| Burst | Test charges | Early warning | Cash-out |
|---|---|---|---|
| CT1, Lan, device `A8:20…` | #17, #18, #19 (10k / 10k / 20k, 20:31–20:36) | **#19 at 20:36** | **#20**, 4,800,000 VND at 20:50, **14 min after the warning** |

No other row fires. A hold at #19 would have stopped the 4.8M charge. The signal also surfaces the three charges Lan never disputed.

### 2.2.4 Why A and B miss it

**What is new.** B does catch the cash-out #20 (153.6× Lan's prior average, or 56.5× her clean history). The signal's own contribution is the burst #17–19 and the **early warning at #19**, which come 14 minutes before the loss. Both rules miss those.

- B requires an amount above 3× the average, so test charges can never trigger it (#17–19 are 0.1–0.6×).
- A stays silent in the replay: the IPs (156.33.242.x) are registered to the US Senate and the GPS is the White House, so both sides say US. Both values are probably spoofed, which is exactly why a country-match rule misses it. Even if A did fire, it judges each transaction alone, so it could not see "three small charges, then a large one".
- Customers rarely report tiny charges, so card testing is nearly **invisible in report-based labels**. That is the blind spot described in §2.1.5.

### 2.2.5 False positives on honest customers

| Case | Mitigation |
|---|---|
| Game or app top-ups in quick succession on a new phone | Weight by merchant category. Use per-customer small-amount thresholds. |
| Card-verification micro-charges at sign-up | Exclude known verification merchants and reversed authorisations. |
| Parking, vending, transit | Exclude card-present low-risk categories. |
| A genuinely new phone | Use device age plus step-up, not a block. One OTP resolves it. |

### 2.2.6 How a ring adapts, and the counter

| Adaptation | Counter |
|---|---|
| Spread tests over hours or days | The slow variant (`find_slow_bursts`, in shadow): 5 or more small charges on one device within 24 h. The 10-minute rule stays the fast path. |
| One test per card across many cards from one device | The cross-account variant (`find_cross_account_bursts`, in shadow): small charges on one device count together across accounts, and a cash-out on any account it touched counts. Split #17–19 between Thao and Lan and only this variant catches it (`test_card_testing.py`). |
| Test elsewhere, or buy pre-validated cards | Card testing cannot see this; other layers must catch it (§2.2.7). |
| Test with realistic amounts (e.g. 200k) | Per-customer relative threshold, combined with the new-device condition. |

### 2.2.7 Blind spot: cash-out without testing

Thao's account was drained in 2–5M charges with no test burst, and the signal correctly stays silent. Other layers have to cover this case:
- B, for a large cash-out against a clean baseline;
- **the new-device drain signal** (§2.4), which sums new-device spend and counts device churn (Thao: 7 distinct non-usual devices on 9 charges in 3 weeks);
- **the known-bad list** (§2.3), once a device or range is tied to confirmed fraud;
- **impossible-travel pairs**, judged by which side breaks the profile;
- tier-4 step-up for a new device combined with an anomaly.

### 2.2.8 Implementation limits

- "Unfamiliar device" means "not the usual device", because there is no device history in the case data. In production this should be device age (first seen less than 24 h ago).
- Thresholds are absolute VND. Per-customer or per-currency thresholds would generalise better.
- The early warning only prevents a loss if scoring runs **in real time**.
- Volume and precision on full traffic are unknown. Run it in shadow first, then give it the ~50 spare review slots.

## 2.3 Known-bad list (`known_bad.py`)

Rules A and B and card testing each judge a transaction by its own shape. None asks whether its device or IP range was already used in confirmed fraud. Add this row to the data: Lan, Sep 21 08:20, 4.8M at Apple, on device `A8:20…` from 156.33.242.13, the ring returning two days later. Part 1 flags it (device shared with Thao, 68.6× her clean baseline), but Rule A sees US against US, Rule B sees a vendor she already used, and there is no burst. Without the list it would get no route.

| Entry | Stored as | Kept | Match routes to |
|---|---|---|---|
| Device | Exact id (`A8:20:66:58:8D:41`) | Until someone removes it: a device id is specific | **Tier 1**: block and review |
| IP range | IPv4 /24 (156.33.242.0/24) | 30 days, then it expires unless renewed: ranges are shared and get reassigned | **Tier 2**: manual review, because a range alone is weaker evidence than a device |
| Pending entry | Same forms, status `pending` (156.33.241.0/24) | As above | **Tier 3**: manual review. It is not a known-bad hit until its case is confirmed |

The list is a data file, `data/lookups/known_bad.csv`, like the other lookups: one row per entry with its status, source case, the customers in that case, the date added and the review date. An analyst maintains it without changing code.

**Seed.** Only #20 is a confirmed case (Lan disputed it), so only its device `A8:20…` and its range 156.33.242.0/24 are confirmed entries. 156.33.241.0/24 comes from Thao's #2, #5 and #10, which are fraud verdicts at Medium confidence with no dispute, so it is seeded as `pending`. I assume the entries were added on Sep 20, the day after Lan's dispute (the brief gives no confirmation date), and a match counts only while the entry is active at the transaction time, so the replay never uses hindsight. On the case data the confirmed entries catch **nothing**; the pending range catches #10 (Sep 25), which goes to review. With the repeat row above, the report routes it to tier 1 (`test_known_bad.py`).

**Maintenance:**
1. An analyst adds an entry when a case is confirmed as fraud, or as `pending` while it is investigated, and promotes it once confirmed.
2. Before adding a range, search every customer for it (`range_customers`). A range seen on 5 or more customers outside the case is noise, not the ring's fingerprint (`range_is_noise`). This is the same search that decides #3, #5 and #10 in Part 1. The check also runs every time the list is loaded (`load_known_bad`): a range that fails it is refused and listed as REFUSED in report section [6].
3. Each week, count the matches per entry and the share later confirmed as fraud (`effectiveness`, report section [6]). Remove an entry whose matches are mostly honest customers.

## 2.4 New-device drain (`drain.py`)

A per-transaction ratio cannot see an account being drained in medium charges. This signal looks at the window instead. For each row, over the customer's rows in the previous 7 days (this row and earlier ones only):
- **new-device spend**: the total on devices that are not the customer's usual one;
- **new-device count**: the number of distinct such devices.

A row on a new device trips the signal when the spend is **more than 5× the clean baseline and at least 3 new devices** were used. The clean baseline is Part 1's (median of earlier clean rows). A customer with fewer than 3 clean rows has too little history to trust alone, so the baseline is then the larger of their own median and a population default of 1M VND (an assumption: a typical online purchase; in production, the population median).

| On the case data | Result |
|---|---|
| Thao | First trips at **#4 on Sep 10**: 8M on 3 new devices in 7 days against a 1M baseline. A hold from there would have stopped **19.2M** of her later charges (#5–#10): 7.5M on fraud verdicts, the rest on `can't tell` rows. It trips again on #6–#10. |
| Minh | Silent: every charge is on his usual device. |
| Lan | Silent: her attack used one new device. Card testing covers it. |

It starts in **shadow**: the report shows where it *would* hold, and the row's tier does not change. It goes to tier 3 (hold and review) only after shadow data shows its precision, with the same kind of go-live criteria as tier 4. Honest customers it could flag: a new phone used for several large purchases in a week. One step-up resolves those, which is why it holds rather than blocks.

## 2.5 Comparing the signals by money as well as by count

The brief gives counts only, so money per flag can be measured only on the case data (report section [8], Part 1 verdicts as labels; one flag = one review slot):

| Signal | Flags | Fraud | Can't tell | Legit | Fraud VND | VND per flag |
|---|---:|---:|---:|---:|---:|---:|
| Rule A | 5 | 2 | 2 | 1 | 4.5M | 0.90M |
| Rule B | 1 | 1 | 0 | 0 | 4.8M | 4.80M |
| Card testing | 4 | 4 | 0 | 0 | 4.84M | 1.21M |
| Drain (shadow) | 6 | 2 | 4 | 0 | 4.5M | 0.75M |
| Known-bad list (confirmed) | 0 | 0 | 0 | 0 | 0 | – |
| Known-bad list (pending) | 1 | 1 | 0 | 0 | 2.5M | 2.50M |
| Review queue (tiers 1–3) | 5 | 5 | 0 | 0 | 7.34M | 1.47M |

The fraud verdicts total 17.34M. Two signals also **prevent** later loss in real time, which the table does not count: the card-testing warning at #19 comes before the 4.8M #20, and a drain hold at #4 comes before 19.2M of later charges. With 21 rows these figures show how to compare, not a measured precision. In production the same table, per day and per reviewer slot, decides where the ~50 spare slots go.

## 2.6 Assumptions

- Rule figures are stable daily averages, and their fraud counts are report-based.
- For the Rule B replay, "average" means the mean of the customer's prior transactions in this dataset (no pre-September history), as the brief defines the rule, and "new device" means not the usual device. The **clean baseline** has one definition, used by Part 1 screening, the Rule B check and the drain signal: the **median** of earlier rows on the usual device, in the home city, with no data issue (`evidence.analysis.add_amount_baseline`). A median moves less than a mean when one large fraud row slips in. It never uses the screening result, so it does not look ahead.
- The known-bad entries are assumed to be added on Sep 20, the day after Lan's dispute. Only #20 counts as a confirmed case.
- The drain signal's population default (1M VND) is an assumption.
- Step-up (OTP or 3DS) is available and cheap for tier-4 transactions.
- For the Rule A replay, "IP country" is the registry country of the IP block (RDAP snapshot of 2026-12-05, i.e. today's holder, which may differ from 2020), and "GPS country" is the country of the nearest reference place. Both lookups are CSV files in `data/lookups/` behind the interfaces in `evidence/lookups.py`. A production geolocation service would be more precise, especially for CDN and VPN exits.
