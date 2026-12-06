import pytest

from fraudcase.agent.__main__ import regression, run
from fraudcase.agent.claims import Claim, Summary, load_summary
from fraudcase.agent.grounding import _MISSING, CONTEXT, FAIL, PASS, check_summary, get_path, render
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
    assert failed == {"c2": [6], "c4": [3, 5], "c5": [1, 4], "c6": [2, 4], "c7": [2],
                      "c8": [1, 2, 4], "c9": [1, 2, 4], "c11": [7]}
    status = {r.claim.id: r.status for r in rep.claims}
    assert status["c3"] == CONTEXT                       # Washington: only as "the record says"
    assert status["c1"] == status["c10"] == PASS          # verdict, and blocking the device
    assert rep.summary_failed == [8]                      # card tests, Thao link, DQ flags missing
    assert not rep.passed


def test_grounded_20_summary_passes_and_renders(tools):
    s = load_summary("summary_20_grounded")
    rep = check_summary(s, _calls(tools, 20))
    assert rep.passed, [(r.claim.id, r.notes) for r in rep.failing] + rep.summary_notes
    text = render(s, rep)
    assert "verdict: fraud" in text and "156.33.242.12" in text and "close" not in text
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
    assert "Result: 8 of 11 claims fail, 1 moved to context, summary checks [8] fail" in text
    assert "[4] Rendered" in run(20, REPO / "data", "grounded")
    assert "21/21 cases behave as expected" in regression(REPO / "data")
