# geotech-fraud-case

Intern case study: account takeover at GeoTech (September 2020).

## The case in brief

In September 2020, Thao found many card transactions she did not make and asked GeoTech for help. GeoTech pulled 21 transactions from her and from two other customers its system flagged that month:
- **Minh**, a traveller whose card the bank froze;
- **Lan**, who disputed one charge (#20).

The data contains deliberate traps: invalid values, spoofed-looking locations and misleading labels. The task has three parts:
1. **Read the evidence.** Give a verdict per transaction, map how the cases connect, and judge the card freeze.
2. **Design detection.** Choose between two rules under limited review capacity, and add one new signal.
3. **Design an AI agent.** Review an AI-written case summary, then design an agent that investigates disputes with tools, grounding checks and hand-offs to a human. The brief asks for a design; the parts that need no model (tools, hand-off triggers, grounding check, regression cases) are also built as code.

**Start with [`WRITEUP.md`](WRITEUP.md)** (3 pages). It links to the detailed documents below.

| Case part | Command | Write-up |
|---|---|---|
| Part 1 – Read the evidence | `fraudcase.evidence`, `fraudcase.evidence.sql_links` | [`docs/1_evidence_analysis.md`](docs/1_evidence_analysis.md), appendix [`docs/1_appendix.md`](docs/1_appendix.md) |
| Part 2 – Detection design | `fraudcase.detection` | [`docs/2_detection_design.md`](docs/2_detection_design.md) |
| Part 3 – AI investigation agent | `fraudcase.agent` (no model needed) | [`docs/3_agent_design.md`](docs/3_agent_design.md) |
| Own judgment and AI use (Parts 1–2) | – | [`docs/judgment_notes.md`](docs/judgment_notes.md) |

## Repository structure

Code, tests and docs are grouped by case part, so Part 1 and Part 2 files sit together.

```text
geotech-fraud-case/
├── WRITEUP.md                        the answers in 3 pages, linking to docs/
├── data/                             raw input, never modified
│   ├── customers.csv
│   ├── transactions.csv
│   └── lookups/                      reference data, one line per entry (edit to cover new rows)
│       ├── ip_registry.csv           IP blocks: holder, kind, country, VPN / hosting flags, source, date
│       ├── reference_places.csv      places with time zone and country
│       ├── default_coordinates.csv   default or spoofed points (White House, country centroids)
│       └── known_bad.csv             known-bad devices and IP ranges: status, source case, dates
├── src/fraudcase/
│   ├── __init__.py
│   ├── evidence/                     Part 1 (python -m fraudcase.evidence)
│   │   ├── __main__.py
│   │   ├── analysis.py               feature table, screening, evidence report
│   │   ├── data_quality.py           field validation: ERROR (excluded) vs WARNING, row-key check
│   │   ├── geo.py                    distance, implied speed, place, country and local time
│   │   ├── lookups.py                ip_intel(ip, as_of) and geo_country(lat, lon) over data/lookups
│   │   ├── ip_registry.py            IP holder snapshot (RDAP, dated), context only
│   │   ├── verdicts.py               Part 1 verdicts as data, for Parts 2-3 to measure against
│   │   ├── sql_links.py              shared device / IP queries on in-memory SQLite
│   │   └── sql/
│   │       ├── shared_devices.sql    devices used by more than one customer
│   │       └── shared_ips.sql        exact IPs used by more than one customer
│   ├── detection/                    Part 2 (python -m fraudcase.detection)
│   │   ├── __main__.py
│   │   ├── report.py                 rule metrics, replays, card testing, drain, known-bad, routing, money
│   │   ├── rule_metrics.py           precision, recall, lift, A-B overlap bounds
│   │   ├── rules.py                  Rule A and B replay, routing (priority and strongest action), tier-4 go-live
│   │   ├── card_testing.py           card testing: early warning + cash-out; cross-account and 24 h variants
│   │   ├── known_bad.py              known-bad devices and IP ranges, loaded from data/lookups/known_bad.csv
│   │   └── drain.py                  7-day new-device spend and device count vs clean history
│   └── agent/                        Part 3 (python -m fraudcase.agent 20)
│       ├── __main__.py
│       ├── tools.py                  the five read-only tools over the Part 1-2 modules
│       ├── handoff.py                hand-off triggers checked before drafting
│       ├── claims.py                 claim schema
│       ├── grounding.py              the eight grounding checks (values and wording), rendering
│       ├── templates.py              the analyst's text, written from tool values, never the model's wording
│       ├── regression.py             one case per Part 1 verdict, evaluate(summary), fixture cases
│       ├── mutations.py              mutation test of the grounding check
│       └── fixtures/                 summaries written as claims: #20 (4), #21, #13, #4 (2)
├── tests/
│   ├── conftest.py                   copy data/ and append rows, as for a new transaction
│   ├── part1/
│   │   ├── test_data_quality.py
│   │   ├── test_evidence.py          geo, screening, local time, SQL
│   │   └── test_lookups.py
│   ├── part2/
│   │   ├── test_rule_metrics.py
│   │   ├── test_rules.py
│   │   ├── test_card_testing.py
│   │   ├── test_known_bad.py
│   │   └── test_drain.py
│   └── part3/
│       └── test_agent.py
├── docs/
│   ├── 1_evidence_analysis.md        Part 1: method, data quality, verdicts, connections, freeze
│   ├── 1_appendix.md                 Part 1: verdict table, local-time table, next steps per can't tell
│   ├── 2_detection_design.md         Part 2: rule choice, tiers, card-testing signal
│   ├── 3_agent_design.md             Part 3: summary review, agent flow, tools, grounding (as run), prompt, tests
│   └── judgment_notes.md             my decisions, trade-offs, where I overrode AI
├── output/                           generated by fraudcase.evidence (git-ignored)
├── pytest.ini                        sets pythonpath=src
└── requirements.txt                  pandas, pytest, tzdata
```

Part 2 builds on Part 1's feature table (`evidence.analysis.build`). Part 3's tools wrap the Part 1–2 modules; only the model itself is not built.

## Setup

Python 3.10 or newer.

```powershell
pip install -r requirements.txt
$env:PYTHONPATH = "src"
```

`tzdata` supplies time-zone data for `zoneinfo`, which Windows needs. SQL runs on SQLite from the standard library. In bash, use `export PYTHONPATH=src`.

## Part 1 – Evidence

```powershell
python -m fraudcase.evidence
```

Writes the full feature table to `output/evidence_features.csv` and prints eight sections:
1. data errors;
2. impossible-travel pairs;
3. device and IP links;
4. `needs_investigation` rows with reasons;
5. `baseline_candidate` rows;
6. place and local time outside the home city (context only);
7. IP holders from a dated registry snapshot (context only);
8. lookup coverage: how many rows the IP and place lookups in `data/lookups/` can judge.

## Part 1 – SQL links

```powershell
python -m fraudcase.evidence.sql_links                  # all queries
python -m fraudcase.evidence.sql_links shared_devices   # one query
```

A `dq_errors` table, built from the same validation rules as the Python code, keeps invalid values from creating links.

## Part 2 – Detection

```powershell
python -m fraudcase.detection
```

Prints nine sections:
1. Rule A vs Rule B metrics and overlap bounds;
2. Rule A replayed on the case data (IP registry country vs GPS country);
3. Rule B replayed on the case data, with the clean-baseline check;
4. card-testing bursts, with the early-warning point and any cash-out, plus the cross-account and 24-hour variants (shadow);
5. new-device drain (shadow): where it first trips and what a hold would stop;
6. the known-bad list (confirmed and pending entries, any range refused as noise), its matches and the weekly check per entry;
7. routing for the case data: the queue priority and the strongest action among the signals that fired, naming every signal;
8. what each signal catches, by count and by fraud VND per flag;
9. lookup coverage for Rule A.

## Part 3 – Agent (no model, no API key)

```powershell
python -m fraudcase.agent 20                       # tools, pre-check, grounding check on the original #20 summary
python -m fraudcase.agent 20 --summary grounded    # the corrected summary: passes, rendered for the analyst
python -m fraudcase.agent 9                        # a can't-tell row: handed to a human at the pre-check
python -m fraudcase.agent 21                       # a legit row with its claims fixture: passes, rendered
python -m fraudcase.agent --regression             # pre-check on every verdict + grounding check on every fixture
python -m fraudcase.agent --mutations              # change the #20 summary one element at a time: all rejected
```

Runs the five read-only tools, the hand-off triggers and, when a summary is given, the grounding check on its claims. A JSON file of claims (`--summary path.json`, same shape as `src/fraudcase/agent/fixtures/`) stands in for the model's draft. The analyst's text is written from the tool values by templates; the model's wording is checked against the values but never shown.

## Tests

```powershell
python -m pytest
```

| File | Covers |
|---|---|
| `part1/test_data_quality.py` | validation rules, duplicate ids; ERROR values never produce distance, speed or links |
| `part1/test_evidence.py` | distance and speed, screening, place and local time, SQL queries, White House coordinate warning, IP holders, new rows with a bad time, an unlisted home city, a bad or comma-formatted amount, a duplicate or blank id, or an unknown customer |
| `part1/test_lookups.py` | `ip_intel` and `geo_country` interfaces, stale-source flag, unknown values never fire Rule A, a new IP / place / default coordinate added as one CSV line, a data folder without lookups |
| `part2/test_rule_metrics.py` | metrics, overlap bounds, input validation |
| `part2/test_rules.py` | Rule A and B replay, tier routing (prior-only median), #20 blocked at tier-2 priority (strongest action, highest priority), tier-4 go-live criteria, one clean baseline (median) shared by Parts 1 and 2 |
| `part2/test_card_testing.py` | bursts, early warning vs cash-out, separate bursts, timing edges, bad data (including ERROR device ids and duplicate ids), empty input, cross-account and 24-hour variants |
| `part2/test_known_bad.py` | a repeat charge from the ring's device routes to tier 1, a range alone to tier 2, a pending entry to review only, the seed read from CSV with only #20 confirmed, a noisy range refused at load, bad CSV rows rejected, no hindsight, expiry, invalid values, weekly effectiveness |
| `part2/test_drain.py` | trips at #4 and holds 19.2M, silent on Minh and Lan, no look-ahead, minimum history, invalid rows, shadow vs live routing, signal value by money |
| `part3/test_agent.py` | tool outputs, the original #20 summary fails exactly 8 claims, the corrected one passes and renders without the model's wording, false wording with correct values is rejected, absolutes must agree with the value, #21 and #13 fixtures pass, a wrong #4 summary is rejected and the hand-off #4 summary passes, true claims under the wrong verdict are rejected (check 9), a needs_human summary needs a listed reason, every routing signal must be addressed, hand-off triggers on #6, #7, #9, #15 and none on fraud or legit rows, a new row end to end |
| `part3/test_mutations.py` | 44 single-element changes to a passing summary, every one rejected: wording changes by the wording check, verdict flips (#20, #21, #13) only by the verdict checks, a dropped routing-signal line by completeness |

## Running on new transactions

Copy `data/`, append the row(s) to `transactions.csv` (same columns, times in GMT+7), then point every command at the copy:

```powershell
Copy-Item -Recurse data data_new
# edit data_new\transactions.csv
python -m fraudcase.evidence --data data_new --out output/evidence_features_new.csv
python -m fraudcase.evidence.sql_links --data data_new
python -m fraudcase.detection --data data_new
python -m fraudcase.agent 22 --data data_new
```

Things to know:
- `transactions.csv` has no trailing newline, so start the new row on its own line.
- Invalid values (including a bad time or amount, a malformed device id) are reported as data errors and excluded, rather than crashing the run.
- A missing, non-integer or duplicated `transaction_id`, or a customer not in `customers.csv`, is a row-key error: the row is reported but never links and never enters the speed check.
- Amounts may be written with thousands separators (`4,800,000`).
- An IP or a place outside `data_new\lookups\` comes back `unknown` with the reason, and Rule A does not judge the row. To cover it, add one line per CSV and rerun (example: a row in Bangkok on a new IP):

```powershell
Add-Content data_new\lookups\ip_registry.csv "1.46.0.0/16,<holder from an RDAP lookup>,residential ISP,TH,false,false,RDAP (APNIC),2026-12-06"
Add-Content data_new\lookups\reference_places.csv '"Bangkok, TH",13.7563,100.5018,Asia/Bangkok,TH'
python -m fraudcase.detection --data data_new
```
- A new default or spoofed coordinate is one line in `data_new\lookups\default_coordinates.csv` (name, latitude, longitude, radius in metres, note).
- A new customer whose home city is not in `evidence.analysis.HOME_COORDS` is screened with the reason "home city … not in HOME_COORDS". Add the city's coordinates there to get a distance from home.
- A place not in `reference_places.csv` gets solar time instead of a time-zone conversion.
