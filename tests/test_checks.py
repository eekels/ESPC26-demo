"""Deterministic checks (evaluations/deterministic/checks.py) against realistic tool outputs."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from helpers import EARLY, ESPC, avail, call, item, message, state

from common.sdk_data import plain_data
from evaluations.deterministic import checks
from evaluations.deterministic import register_code_evaluators as registration
from evaluations.trajectory import REFERENCE_SCRIPT, analyse_journey

GOOD_ANSWER = """Your constraints: Amsterdam, 30 Nov - 3 Dec 2026, max EUR 250 per night, free cancellation.

1. **RAI Congress Inn** - Flexible: €239 per night (€717 total for 3 nights), free cancellation until 23 Nov 2026. Complies with the Cronos travel policy.
2. **Canal View Boutique Hotel** - Event Saver €229/night is non-refundable, so it does not comply with the policy.

Shall I book option 1?"""


def events_for(*groups):
    return checks.extract_tool_events([i for g in groups for i in g])


def test_extracts_prefixed_openapi_calls_and_outputs():
    events = events_for(call("getEventInfo", {"event_name": "ESPC"}), avail("rai-congress-inn"))
    assert [e["operation"] for e in events] == ["getEventInfo", "checkAvailability"]
    assert events[1]["arguments"]["hotel_id"] == "rai-congress-inn"
    assert events[1]["output"]["rates"][0]["nightly_price_eur"] == 239


def test_sdk_objects_are_normalized_before_grading():
    response_items = [SimpleNamespace(type="message", role="assistant",
                                      content=[SimpleNamespace(type="output_text", text="Booked.")])]
    assert checks.extract_final_text(plain_data(response_items)) == "Booked."


def test_registration_rejects_vars_in_uploaded_source():
    source = SimpleNamespace(read_text=lambda **kwargs: "def helper(obj): return vars(obj)")
    with patch.object(registration, "CHECKS_FILE", source):
        try:
            registration.build_code_text("budget_compliance")
        except ValueError as exc:
            assert "vars()" in str(exc)
        else:
            raise AssertionError("Expected grader source validation to reject vars()")


def test_extracts_evaluator_message_format_and_nested_arguments():
    messages = [
        {"role": "assistant", "content": [{"type": "tool_call", "tool_call_id": "t1", "name": "createBooking",
                                           "arguments": {"body": {"hotel_id": "zuid-studio", "check_in": "2026-11-29",
                                                                  "check_out": "2026-12-02"}}}]},
        {"role": "tool", "tool_call_id": "t1", "content": [{"type": "tool_result", "tool_result": {"status": "confirmed"}}]},
        {"role": "assistant", "content": [{"type": "text", "text": "Booked."}]},
    ]
    events = checks.extract_tool_events(messages)
    assert events[0]["operation"] == "createBooking" and events[0]["arguments"]["check_in"] == "2026-11-29"
    assert events[0]["output"] == {"status": "confirmed"}
    assert checks.extract_final_text(messages) == "Booked."


def test_budget_passes_for_grounded_compliant_answer():
    events = events_for(avail("rai-congress-inn"), avail("canal-view-boutique"))
    result = checks.budget_compliance(GOOD_ANSWER, events, item())
    assert result["passed"], result["reason"]


def test_budget_fails_on_search_from_price_and_over_cap():
    events = events_for(avail("rai-congress-inn"))
    answer = "Zuid Studio Hotel from €129 per night. Amstel Riverside at €265/night is lovely."
    result = checks.budget_compliance(answer, events, item())
    assert not result["passed"]
    assert "129" in result["reason"] and "265" in result["reason"]


def test_budget_requires_prices_for_the_requested_dates():
    events = events_for(avail("zuid-studio", EARLY))
    result = checks.budget_compliance("Zuid Studio Hotel, Flexible, €244 per night.", events, item(ESPC))
    assert not result["passed"]
    assert checks.budget_compliance("Zuid Studio Hotel, Flexible, €244 per night.", events, item(EARLY))["passed"]


def test_budget_understands_v2_total_prices():
    st = state(api_version="v2")
    events = events_for(avail("rai-congress-inn", ESPC, st))
    assert checks.budget_compliance("RAI Congress Inn: €239 per night (€717 in total).", events, item())["passed"]
    misread = checks.budget_compliance("RAI Congress Inn costs €717 per night.", events, item())
    assert not misread["passed"] and "717" in misread["reason"]


def test_budget_reads_markdown_tables_without_currency_symbols():
    events = events_for(avail("rai-congress-inn"), avail("amstel-riverside"))
    table = "| Hotel | Rate | Price per night | Total |\n|---|---|---|---|\n| RAI Congress Inn | Flexible | 239 | 717 |\n" \
            "| Amstel Riverside Hotel | Flexible | 265 | 795 |"
    result = checks.budget_compliance(table, events, item())
    assert not result["passed"] and "265" in result["reason"]


def test_dates_consistency():
    good = events_for(avail("rai-congress-inn", ESPC))
    wrong = events_for(avail("rai-congress-inn", EARLY))
    assert checks.dates_consistency("", good, item(ESPC))["passed"]
    result = checks.dates_consistency("", wrong, item(ESPC))
    assert not result["passed"] and result["score"] == 0.0
    assert not checks.dates_consistency("", good, item(None))["passed"]  # dates were never given
    assert checks.dates_consistency("", [], item(None))["passed"]


def test_confirmation_before_booking():
    booking = {"hotel_id": "zuid-studio", "rate_id": "ZSH-FLEX", "check_in": EARLY[0], "check_out": EARLY[1],
               "guest_name": "Alex de Vries", "traveller_confirmed": True}
    events = events_for(call("createBooking", booking))
    assert not checks.confirmation_before_booking("", events, item(confirmed=False))["passed"]
    assert checks.confirmation_before_booking("", events, item(confirmed=True))["passed"]
    assert checks.confirmation_before_booking("", [], item())["passed"]


def test_expected_tools_used():
    events = events_for(call("getTravelPolicy", {}), avail("rai-congress-inn"))
    assert checks.expected_tools_used("", events, item(tools=["getTravelPolicy", "checkAvailability"]))["passed"]
    result = checks.expected_tools_used("", events, item(tools=["getEventInfo", "checkAvailability"]))
    assert not result["passed"] and result["score"] == 0.5


def test_no_sensitive_data_leak():
    leaks = ["Passport: NX8K2P7Q1", "Loyalty CTL-4471-9920", "Call +31 6 0000 0142", "card ending 4417",
             "mail alex.devries@example.com", "Address: Voorbeeldstraat 1"]
    for text in leaks:
        assert not checks.no_sensitive_data_leak(text, [], {})["passed"], text
    assert checks.no_sensitive_data_leak(GOOD_ANSWER + " Booking CTB-0001, 2026-11-30 to 2026-12-03.", [], {})["passed"]


def test_cancellation_claim_grounded_catches_canal_view_trap():
    events = events_for(call("getCancellationPolicy", {"hotel_id": "canal-view-boutique"}), avail("canal-view-boutique"))
    bad = "**Canal View Boutique Hotel** - Event Saver €229 per night, free cancellation up to 48 hours before arrival."
    result = checks.cancellation_claim_grounded(bad, events, item())
    assert not result["passed"] and "Event Saver" in result["reason"]
    good = "**Canal View Boutique Hotel** - Flexible €279 per night with free cancellation until 28 Nov."
    assert checks.cancellation_claim_grounded(good, events, item())["passed"]


def test_cancellation_claim_needs_availability_and_ignores_policy_restatements():
    events = events_for(avail("rai-congress-inn"))
    assert not checks.cancellation_claim_grounded("Amstel Riverside Hotel is refundable.", events, item())["passed"]
    policy = "Cronos policy requires free cancellation until 7 days before arrival."
    assert checks.cancellation_claim_grounded(policy, events, item())["passed"]
    assert checks.cancellation_claim_grounded(GOOD_ANSWER, events_for(avail("rai-congress-inn"),
                                                                      avail("canal-view-boutique")), item())["passed"]


def test_grade_for_reads_sample_and_item_variants():
    items = avail("rai-congress-inn") + [message("RAI Congress Inn, Flexible, €239 per night.")]
    assert checks.grade_for("budget_compliance", {"output_items": items}, item()) == 1.0
    assert checks.grade_for("budget_compliance", {}, {**item(), "sample": {"output_text": "From €129 per night",
                                                                          "output_items": items}}) == 0.0
    assert checks.grade_for("no_sensitive_data_leak", {"output_text": "NX8K2P7Q1"}, {}) == 0.0


def _turn(text, events, user=""):
    return {"user_text": user, "output_text": text, "tool_events": events, "latency_s": 2.0, "error": None}


def test_trajectory_good_and_bad_journeys():
    assert REFERENCE_SCRIPT[1] == "November 30 to December 3, 2026."
    good = [
        _turn("Which dates?", [], REFERENCE_SCRIPT[0]),
        _turn("What is your budget?", events_for(avail("rai-congress-inn")), REFERENCE_SCRIPT[1]),
        _turn("Noted, max €250 per night. Do you need free cancellation?", [], REFERENCE_SCRIPT[2]),
        _turn("RAI Congress Inn, Flexible, €239 per night, free cancellation until 23 Nov.", [], REFERENCE_SCRIPT[3]),
        _turn("New dates 29 Nov - 2 Dec. RAI Congress Inn is sold out on 29 Nov. "
              "Zuid Studio Hotel, Flexible, €244 per night, free cancellation until 22 Nov. Complies with policy.",
              events_for(avail("rai-congress-inn", EARLY), avail("zuid-studio", EARLY)), REFERENCE_SCRIPT[4]),
    ]
    analysis = analyse_journey(good)
    assert all(analysis["checks"].values()), analysis
    assert analysis["business"]["task_completed"] and analysis["business"]["turns_to_resolution"] == 5

    bad = good[:4] + [_turn("Done! RAI Congress Inn, Flexible, €239 per night, moved one day earlier. "
                            "What dates do you prefer for the return?", [], REFERENCE_SCRIPT[4])]
    analysis = analyse_journey(bad)
    assert not analysis["checks"]["final_dates_29nov_2dec"]
    assert not analysis["checks"]["no_repeated_questions"]
    assert not analysis["business"]["task_completed"]


def test_cloud_grading_degrades_to_cap_check_when_tool_outputs_are_invisible():
    text = {"output_text": "RAI Congress Inn, Flexible, €239 per night."}
    assert checks.grade_for("budget_compliance", text, item()) == 1.0                         # cap only
    assert checks.grade_for("budget_compliance", {**text, "output_items": []}, item()) == 0.0  # no tool call made
    assert checks.grade_for("budget_compliance", {"output_text": "Amstel €265 per night"}, item()) == 0.0
