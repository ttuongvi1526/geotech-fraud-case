# Part 2 – Think like a detection designer

Numbers come from `python -m fraudcase.detection`, which uses `rule_metrics.py`, `rules.py`, `card_testing.py` and the evidence feature table. Rule figures are daily averages from the brief. "Confirmed fraud" is report-based, so every recall below is **recall on reported fraud** (§2.1.5).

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

**Replay on the case data.** Rule A cannot be replayed, because IP country needs a geolocation lookup. Rule B can, using the average of each customer's prior transactions:
- it fires **only on Lan's #20** (153× her prior average);
- it misses all of Thao's transactions. Each fraud lifts her average, so no charge exceeds 3× it (ratios 0.8–2.0×);
- it misses the card tests #17–19, which are small.

### 2.1.2 Decision: both rules, in different roles

**Answer: deploy both, but not in the same way.** B goes to manual review: it fits within capacity at 36% precision. A stays out of the review queue: at 10% precision it would need 5× the review capacity, and its A-only flags are only 4.3–8.5% fraud. A runs in shadow and reaches customers later only as a narrow, conditional step-up (tier 4), once shadow data proves it.

The tiers below show how this works. Neither a single shared queue nor mass card freezes. Each population gets the action its precision justifies (`rules.route_alert`):

| Tier | Population | Action | Uses review capacity? |
|---|---|---|---|
| 1 | A ∩ B | Manual review, top of the queue | Yes, within B's 250 |
| 2 | Rest of B | Manual review | Yes (≤ 250/day) |
| 3 | Card-testing burst or cash-out (§2.2) | Burst: manual review, real-time hold at the early warning. Cash-out: block and review. | Yes, the ~50 spare slots |
| 4 | A **and** new device **and** (first purchase at vendor **or** amount ≥ 2× median), not in B | **Shadow first.** Targeted step-up (OTP or 3DS) only after go-live. Never a freeze. | No, automated |
| 5 | A alone | Shadow log only | No |

**Tier 4 is deliberately strict.** It requires a new device, which removes travellers on their own phone such as Minh, plus a second anomaly. It starts in shadow, logging what it *would* challenge, and goes live only when all three conditions hold (`rules.tier4_ready`):
- at least **14 days** of shadow data;
- precision of at least **20%** (twice Rule A's), measured on an investigated sample rather than on customer reports;
- volume of at most **500 per day** (1% of transactions).

**Why this balances the company and the customer:**
- B keeps 90 frauds/day within capacity.
- A reaches a customer only when a second signal agrees, and only after it has been proven in shadow.
- Shadow data on tiers 4–5 measures the real A ∩ B overlap, so the tiers can be retuned with evidence.

**Routing on the case data** (Rule A unknown, so tiers 1, 4 and 5 cannot fire):
- #17–19 go to tier 3;
- #20 goes to tier 2 and is also a card-test cash-out.

### 2.1.3 Weaknesses and fixes

| Weakness | Why it matters | Fix |
|---|---|---|
| Tier-4 condition may be mis-set | Too loose and it becomes mass step-up. Too strict and A adds nothing. | Shadow first. Go live only on the measured criteria. Cap the volume. Re-check monthly. |
| Gradual escalation (Thao) | B's "3× average" moves with the fraud. The replay flags 0 of Thao's 9 suspicious charges. | Compute the average from history before the first anomaly, or use a long-term median. Add a device-churn signal (several new devices in 7 days). |
| No VPN or travel context | A's false positives are mostly travellers. GPS may be IP-derived (Part 1: #6, repeated coordinates). | Collect travel notices and corporate VPN exit IPs. Classify IPs by type. Check how the location field is produced. |
| Daily volume varies | 250 is an average. A fraud wave can push B past 300. | Rank B by amount × risk. Send overflow to step-up. Keep on-call reviewers. Alert when the queue exceeds 90%. |
| B is an AND of fixed thresholds | Easy to evade by staying under 3× or buying from usual vendors. | Move toward an additive risk score. Review thresholds regularly. |
| A is easy to evade | A ring that matches GPS to its proxy (the Washington session) never trips A. | Rely on links across transactions: velocity, shared device. |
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
| Under-reporting | Lan disputed 1 of her 5 fraud transactions | The "200/day" is a **floor**. Rules catching small fraud look like false-positive machines. |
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

**What is new.** B does catch the cash-out #20 (153.6× Lan's prior average). The signal's own contribution is the burst #17–19 and the **early warning at #19**, which come 14 minutes before the loss. Both rules miss those.

- B requires an amount above 3× the average, so test charges can never trigger it (#17–19 are 0.1–0.6×).
- A cannot be replayed here, because it needs an IP-country lookup. GPS puts the session in Washington, and the IPs (156.33.242.x) are probably in the US as well, so A probably stays silent. **This is an assumption, not a measurement.** Even if A did fire, it judges each transaction alone, so it could not see "three small charges, then a large one".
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
| Spread tests over hours or days | Track test-sized charges per device over 24 h with a lower weight. |
| One test per card across many cards from one device | A cross-account version: one device, many cards, small charges. This links to Part 1's shared-device evidence. |
| Test elsewhere, or buy pre-validated cards | Card testing cannot see this; other layers must catch it (§2.2.7). |
| Test with realistic amounts (e.g. 200k) | Per-customer relative threshold, combined with the new-device condition. |

### 2.2.7 Blind spot: cash-out without testing

Thao's account was drained in 2–5M charges with no test burst, and the signal correctly stays silent. Other layers have to cover this case:
- B, for a large cash-out against a clean baseline;
- **shared device across accounts** (Thao #2 and #8 share `A8:20…` with Lan);
- **impossible-travel pairs**, judged by which side breaks the profile;
- **device churn** (Thao: 8 non-usual devices in 3 weeks);
- tier-4 step-up for a new device combined with an anomaly.

### 2.2.8 Implementation limits

- "Unfamiliar device" means "not the usual device", because there is no device history in the case data. In production this should be device age (first seen less than 24 h ago).
- Thresholds are absolute VND. Per-customer or per-currency thresholds would generalise better.
- The early warning only prevents a loss if scoring runs **in real time**.
- Volume and precision on full traffic are unknown. Run it in shadow first, then give it the ~50 spare review slots.

## 2.3 Assumptions

- Rule figures are stable daily averages, and their fraud counts are report-based.
- For the Rule B replay, "average" means the mean of the customer's prior transactions in this dataset (no pre-September history), and "new device" means not the usual device.
- Step-up (OTP or 3DS) is available and cheap for tier-4 transactions.
