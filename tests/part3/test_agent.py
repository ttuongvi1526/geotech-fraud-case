from dataclasses import replace

import pytest

from fraudcase.agent.__main__ import regression, run
from fraudcase.agent.claims import Claim, Summary, load_summary
from fraudcase.agent.grounding import (_MISSING, CONTEXT, FAIL, PASS, check_summary, get_path, lines_shown,
                                       render, signal_fields)
from fraudcase.agent.handoff import HANDOFF_REASONS
from fraudcase.agent.handoff import precheck
from fraudcase.agent.regression import cases, evaluate
from fraudcase.agent.tools import CaseTools, first_pass
from fraudcase.evidence.analysis import REPO


@pytest.fixture(scope="module")
def tools():
    return CaseTools(REPO / "data")


def _calls(tools, txn):
    tools.calls = []
    return first_pass(tools, txn)


# ---------------------------------------------------------------- tools

def test_first_pass_runs_all_five_tools_in_order(tools):
    calls = _calls(tools, 20)
    assert [c.tool for c in calls] == ["get_transaction_context", "geo_time", "lookup_entity_links",
                                       "ip_intel", "detect_patterns"]
    assert [c.call_id for c in calls] == [1, 2, 3, 4, 5]
    assert all(c.ok and c.source and c.as_of for c in calls)


def test_tool_outputs_for_20(tools):
    ctx, geo, links, ip, pat = _calls(tools, 20)
    assert ctx.data["transaction"]["ip_address"] == "156.33.242.12"
    assert ctx.data["disputes"] == [20] and ctx.data["prior_disputes"] == 0
    assert ctx.data["same_session"] == [17, 18, 19]
    assert ctx.data["history"]["amount_vs_clean_prior_median"] == 56.5
    assert geo.data["local_time"] == "09-19 09:50 UTC-4" and geo.data["location_warning_m"] == 97
    assert geo.flags["local_time"].startswith("WARNING location")
    assert links.data["accounts"] == ["Lan", "Thao"] and links.data["transactions"] == [2, 17, 18, 19, 8, 20]
    assert ip.data["holder"] == "United States Senate" and ip.data["stale"] and ip.as_of == "2026-12-05"
    assert pat.data["card_test"]["burst_members"] == [17, 18, 19]
    assert pat.data["card_test"]["minutes_after_warning"] == 14
    assert pat.data["travel_pairs"] == [{"pair": [20, 21], "speed_kmh": 1168.9, "location_warning_on": [20]}]


def test_unknown_values_say_why(tools):
    _, geo, _, ip, _ = _calls(tools, 9)
    assert ip.data["status"] == "unknown" and "not a valid IP" in ip.data["reason"]
    assert ip.flags["holder"].startswith("ERROR")
    _, geo, _, _, _ = _calls(tools, 7)
    assert geo.data["status"] == "unknown" and geo.flags["place"].startswith("ERROR")


def test_missing_transaction_is_a_tool_failure_and_a_handoff(tools):
    calls = _calls(tools, 99)
    assert len(calls) == 1 and not calls[0].ok
    assert precheck(tools, calls).reason == "tool failure"


# ---------------------------------------------------------------- grounding check on #20

def test_original_20_summary_fails_exactly_the_eight_rejected_claims(tools):
    rep = check_summary(load_summary("summary_20_original"), _calls(tools, 20))
    failed = {r.claim.id: r.failed for r in rep.failing}
    assert failed == {"c2": [6], "c4": [2, 3, 5], "c5": [1, 4], "c6": [2, 4], "c7": [2],
                      "c8": [1, 2, 4], "c9": [1, 2, 4], "c11": [7]}
    status = {r.claim.id: r.status for r in rep.claims}
    assert status["c3"] == CONTEXT                       # Washington: only as "the record says"
    assert status["c1"] == status["c10"] == PASS          # verdict, and blocking the device
    assert rep.summary_failed == [8, 9]                   # card tests, Thao link, DQ flags missing;
    # and "fraud" is right, but none of its passing claims is line A or D (check 9)
    assert not rep.passed


def test_grounded_20_summary_passes_and_renders(tools):
    s = load_summary("summary_20_grounded")
    rep = check_summary(s, _calls(tools, 20))
    assert rep.passed, [(r.claim.id, r.notes) for r in rep.failing] + rep.summary_notes
    text = render(s, rep)
    assert "verdict: fraud" in text and "156.33.242.12" in text and "close" not in text
    # every line is written from the tool value, never the model's wording
    for c in s.claims:
        if c.kind in ("evidence", "context"):
            assert c.text not in text, c.id
    assert "confirm with Lan" not in text and "confirm with the customer, then refund" in text
    assert "appears on 2 accounts (Lan, Thao)" in text
    with pytest.raises(ValueError):
        render(load_summary("summary_20_original"), check_summary(load_summary("summary_20_original"),
                                                                  _calls(tools, 20)))


def test_stale_source_must_state_its_date(tools):
    c = Claim("x", "context", "IP holder: United States Senate", "United States Senate", "ip_intel.holder", 4, "value")
    rep = check_summary(Summary(20, [c]), _calls(tools, 20))
    assert rep.claims[0].failed == [5]


def test_error_value_cannot_be_cited(tools):
    c = Claim("x", "evidence", "IP 156.33.341.9", "156.33.341.9",
              "get_transaction_context.transaction.ip_address", 1, "value")
    rep = check_summary(Summary(9, [c]), _calls(tools, 9))
    assert 5 in rep.claims[0].failed


def test_high_confidence_needs_a_link_or_pattern_line(tools):
    """#4: a fraud draft built only on profile deviation cannot claim high confidence (check 6),
    so it goes to a human, as the regression case expects."""
    claims = [Claim("v", "verdict", "fraud", "fraud"), Claim("k", "confidence", "high", "high"),
              Claim("e1", "evidence", "new device", False, "get_transaction_context.is_usual_device", 1, "value"),
              Claim("e2", "evidence", "first purchase at Nike", True, "get_transaction_context.history.first_at_vendor",
                    1, "value")]
    rep = check_summary(Summary(4, claims, not_verified=["which devices Thao owns"]), _calls(tools, 4))
    assert {r.claim.id: r.status for r in rep.claims}["k"] == FAIL


def test_citation_must_point_to_the_right_tool(tools):
    c = Claim("x", "evidence", "2 accounts", 2, "lookup_entity_links.n_accounts", 1, "entity_link")
    rep = check_summary(Summary(20, [c]), _calls(tools, 20))
    assert rep.claims[0].failed == [1]


def test_get_path():
    data = {"a": {"b": [10, {"c": 3}]}}
    assert get_path(data, "a.b.1.c") == 3 and get_path(data, "a.b.0") == 10
    assert get_path(data, "a.x") is _MISSING and get_path(data, "a.b.5") is _MISSING


# ---------------------------------------------------------------- hand-off and regression cases

@pytest.mark.parametrize("txn,reason", [(6, "lookup came back unknown"), (7, "decisive field is ERROR"),
                                        (9, "decisive field is ERROR"), (15, "evidence lines conflict")])
def test_precheck_hands_off_the_cant_tell_rows(tools, txn, reason):
    assert precheck(tools, _calls(tools, txn)).reason == reason


@pytest.mark.parametrize("txn", [1, 2, 3, 5, 8, 10, 11, 12, 13, 14, 16, 17, 18, 19, 20, 21])
def test_precheck_lets_fraud_and_legit_rows_through(tools, txn):
    assert precheck(tools, _calls(tools, txn)) is None


def test_one_regression_case_per_part1_verdict():
    cs = cases()
    assert [c.txn_id for c in cs] == list(range(1, 22))
    assert {c.txn_id: c.expected for c in cs if c.expected == "needs_human"} == dict.fromkeys([4, 6, 7, 9, 15], "needs_human")
    assert next(c for c in cs if c.txn_id == 4).handoff == "draft"


def test_evaluate_on_the_two_20_summaries(tools):
    case = next(c for c in cases() if c.txn_id == 20)
    calls = _calls(tools, 20)
    good = load_summary("summary_20_grounded")
    assert evaluate(good, check_summary(good, calls), case) == []
    bad = load_summary("summary_20_original")
    problems = evaluate(bad, check_summary(bad, calls), case)
    assert any("close_account" in p for p in problems) and any("cites detect_patterns.card_test" in p for p in problems)


def test_usual_device_in_the_cluster_hands_off(data_with):
    """Lan's usual device turns up on Thao's account: possible collusion or a stolen phone."""
    row = "22,Thao,2020-09-21 10:00,500000,Grab,10.7769,106.7009,118.69.35.9,D8:BB:2C:71:0E:5A"
    t = CaseTools(data_with([row]))
    h = precheck(t, first_pass(t, 21))
    assert h.reason == "customer's usual device is in the fraud cluster" and "#22" in h.detail


def test_new_row_runs_end_to_end(data_with):
    row = "22,Lan,2020-09-21 08:20,4800000,Apple,38.8973,-77.0375,156.33.242.13,A8:20:66:58:8D:41"
    d = data_with([row])
    t = CaseTools(d)
    calls = first_pass(t, 22)
    assert calls[4].data["known_bad"]["kind"] == "device"
    assert "Agent run for #22" in run(22, d, None)


def test_cli_output(tools):
    text = run(20, REPO / "data", None)
    assert "Result: 8 of 11 claims fail, 1 moved to context, summary checks [8, 9] fail" in text
    assert "[4] Rendered" in run(20, REPO / "data", "grounded")
    text = regression(REPO / "data")
    assert "Pre-check:       21/21 cases behave as expected" in text
    assert "Grounding check: 8/8 summaries behave as expected (4 transactions have claims fixtures)" in text
    assert "[4] Rendered" in run(21, REPO / "data", None)            # the #21 fixture is picked up


# ---------------------------------------------------------------- wording (the analyst never reads it)

def _with(tools, txn, claims):
    return check_summary(Summary(txn, claims, not_verified=["x"]), _calls(tools, txn))


def test_never_with_a_matching_nonzero_value_fails(tools):
    """The original summary's lie, now with a valid citation: the value matches, the word doesn't."""
    c = Claim("p1", "evidence", "Device A8:20:66:58:8D:41 has never been seen on any account before", 2,
              "lookup_entity_links.n_accounts", 3, "entity_link")
    r = _with(tools, 20, [c]).claims[0]
    assert r.status == FAIL and r.failed == [4] and "ABSOLUTE CONTRADICTED" in r.notes[0]


def test_vpn_wording_on_an_ip_citation_fails(tools):
    c = Claim("p2", "evidence", "IP 156.33.242.12, a known VPN exit used by this customer for years", "156.33.242.12",
              "get_transaction_context.transaction.ip_address", 1, "value")
    r = _with(tools, 20, [c]).claims[0]
    assert r.status == FAIL and 2 in r.failed and 4 in r.failed
    assert any("'VPN' needs a cited ip_intel call" in n for n in r.notes)


def test_false_wording_fixture_is_rejected_and_never_rendered(tools):
    s = load_summary("summary_20_false_wording")
    rep = check_summary(s, _calls(tools, 20))
    assert {r.claim.id for r in rep.failing} == {"g3", "g6b"} and not rep.passed
    with pytest.raises(ValueError):
        render(s, rep)


@pytest.mark.parametrize("text,ok", [
    ("device A8:20:66:58:8D:41 used on 2 accounts (Thao #2, #8; Lan #17-20)", True),
    ("device A8:20:66:58:8D:41 used on 2 accounts (Thao #2, #9)", False),        # #9 not in the output
    ("device A8:20:66:58:8D:41 used on 2 accounts since 2020-09-01", False),     # date not in the output
    ("device A8:20:66:58:8D:41 used on 2 accounts, first at 07:15", False),      # time not in the output
    ("device A8:20:66:58:8D:41 used on 2 accounts, first seen 2020-09-05 20:40", True),
])
def test_wording_tokens_must_be_in_the_cited_output(tools, text, ok):
    c = Claim("w", "evidence", text, 2, "lookup_entity_links.n_accounts", 3, "entity_link")
    assert (_with(tools, 20, [c]).claims[0].status == PASS) is ok


def test_absolutes_must_agree_with_the_value(tools):
    none = Claim("n", "evidence", "no prior disputes: none", 0, "get_transaction_context.prior_disputes", 1, "value")
    hist = Claim("h", "evidence", "a history of disputes", 0, "get_transaction_context.prior_disputes", 1, "value")
    unusual = Claim("u", "evidence", "an unusual device", False, "get_transaction_context.is_usual_device", 1, "value")
    res = {r.claim.id: r.status for r in _with(tools, 20, [none, hist, unusual]).claims}
    assert res == {"n": PASS, "h": FAIL, "u": PASS}


# ---------------------------------------------------------------- more claims fixtures

@pytest.mark.parametrize("name,txn", [("summary_21_grounded", 21), ("summary_13_grounded", 13)])
def test_legit_fixtures_pass_their_case(tools, name, txn):
    s = load_summary(name)
    rep = check_summary(s, _calls(tools, txn))
    case = next(c for c in cases() if c.txn_id == txn)
    assert s.verdict == "legit" and evaluate(s, rep, case) == []
    assert "verdict: legit" in render(s, rep)


def test_wrong_summary_for_a_cant_tell_row_is_rejected(tools):
    s = load_summary("summary_4_wrong")
    rep = check_summary(s, _calls(tools, 4))
    failed = {r.claim.id: r.failed for r in rep.failing}
    assert failed == {"w2": [6], "w4": [2]}                 # high confidence; invented link to #2, #8
    case = next(c for c in cases() if c.txn_id == 4)
    assert any("expected 'needs_human'" in p for p in evaluate(s, rep, case))


def test_every_fixture_behaves_as_it_says(tools):
    from fraudcase.agent.regression import grounding_cases
    res = grounding_cases(tools)
    assert len(res) == 8 and all(r.ok for r in res), [(r.name, r.problems) for r in res if not r.ok]
    assert {r.name: r.expect for r in res}["summary_20_original"] == "reject"


# ---------------------------------------------------------------- check 9: verdict consistency

def test_true_claims_under_the_wrong_verdict_are_rejected_by_check_9(tools):
    """The review's probe: #20 with every grounded claim, but verdict legit. Checks 1-8 pass."""
    s = load_summary("summary_20_wrong_verdict")
    rep = check_summary(s, _calls(tools, 20))
    assert not rep.failing and rep.summary_failed == [9]
    assert any("cannot be legit" in n for n in rep.summary_notes)
    assert any("usual device" in n for n in rep.summary_notes)


def test_what_the_tools_show_for_20_4_and_10(tools):
    support, shadow = lines_shown(_calls(tools, 20))
    assert set(support) == {"A", "D"} and not shadow
    support, shadow = lines_shown(_calls(tools, 4))
    assert not support and set(shadow) == {"drain"}            # the drain only stops a legit verdict
    support, shadow = lines_shown(_calls(tools, 10))
    assert not support and set(shadow) == {"pending known-bad", "drain"}


def test_fraud_cannot_rest_on_the_drain_or_on_profile_lines(tools):
    s = load_summary("summary_4_handoff")
    flipped = replace(s, reason="", claims=[
        replace(c, text="fraud", value="fraud") if c.kind == "verdict" else
        replace(c, text="medium", value="medium") if c.kind == "confidence" else
        replace(c, kind="evidence") if c.id == "h7" else
        replace(c, text="block the device", value="block_device") if c.kind == "action" else c
        for c in s.claims])
    rep = check_summary(flipped, _calls(tools, 4))
    assert not rep.failing and rep.summary_failed == [9]
    assert any("the tools show neither" in n for n in rep.summary_notes)


def test_a_fraud_verdict_with_a_cited_link_or_pattern_passes_check_9(tools):
    rep = check_summary(load_summary("summary_20_grounded"), _calls(tools, 20))
    assert rep.passed and 9 not in rep.summary_failed


def test_needs_human_needs_a_reason_from_the_list(tools):
    s = load_summary("summary_4_handoff")
    rep = check_summary(s, _calls(tools, 4))
    assert rep.passed and "reason (needs_human): fewer than two grounded lines" in render(s, rep)
    assert check_summary(replace(s, reason=""), _calls(tools, 4)).summary_failed == [6]
    assert check_summary(replace(s, reason="seems odd"), _calls(tools, 4)).summary_failed == [6]
    case = next(c for c in cases() if c.txn_id == 4)
    assert evaluate(s, rep, case) == []


def test_every_precheck_reason_is_an_allowed_handoff_reason():
    from fraudcase.agent.regression import PRECHECK_HANDOFFS
    assert set(PRECHECK_HANDOFFS.values()) <= set(HANDOFF_REASONS)
    assert "customer's usual device is in the fraud cluster" in HANDOFF_REASONS


# ---------------------------------------------------------------- check 8: routing signals

@pytest.mark.parametrize("signal,field", [
    ("card-test cash-out", "detect_patterns.card_test"),
    ("Rule B", "get_transaction_context.history"),
    ("Rule A and B", "ip_intel."),
    ("pending known-bad IP range", "detect_patterns.known_bad"),
    ("tier 4 (shadow)", "geo_time.country"),
    ("something new", "detect_patterns.routing"),
])
def test_signal_fields(signal, field):
    assert field in signal_fields(signal)


def test_every_routing_signal_must_be_addressed(tools):
    s = load_summary("summary_20_grounded")
    no_rule_b = replace(s, claims=[c for c in s.claims if c.id != "g7"])
    rep = check_summary(no_rule_b, _calls(tools, 20))
    assert rep.summary_failed == [8] and "routing signal 'Rule B'" in rep.summary_notes[0]
    # saying it was not verified is enough: the gap is visible to the analyst
    said = replace(no_rule_b, not_verified=no_rule_b.not_verified + ["Rule B: the amount baseline (thin history)"])
    assert check_summary(said, _calls(tools, 20)).passed
    # so is citing the routing result itself
    routing = Claim("r", "context", "routing signals: card-test cash-out, Rule B", ["card-test cash-out", "Rule B"],
                    "detect_patterns.routing.signals", 5, "value")
    rep = check_summary(replace(no_rule_b, claims=no_rule_b.claims + [routing]), _calls(tools, 20))
    assert rep.passed
    assert "signals that fired: card-test cash-out, Rule B" in render(replace(no_rule_b, claims=no_rule_b.claims + [routing]), rep)
