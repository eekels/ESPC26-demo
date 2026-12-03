"""Trajectory checks and business outcomes for multi-turn journeys (pure Python, Demo 3).

Input: a list of turns, each {"user_text", "output_text", "tool_events", "latency_s", "error"}
(TurnResult.to_dict() from common/agent_runner.py).
"""

from __future__ import annotations

import json
import re
from typing import Any

from evaluations.deterministic.checks import (
    _hotel_aliases,
    _hotels_in,
    availability_rates,
    budget_compliance,
    dates_consistency,
    extract_price_mentions,
)

# The reference 5-turn script (Demo 3).
REFERENCE_SCRIPT = [
    "I want to go to Amsterdam.",
    "November 30 to December 3, 2026.",
    "Maximum €250 per night.",
    "Only something I can cancel.",
    "Actually, move everything one day earlier.",
]
FINAL_CHECK_IN, FINAL_CHECK_OUT = "2026-11-29", "2026-12-02"
CAP_EUR = 250.0

# Questions the agent should not ask again once the user answered them (turn index where answered, 0-based).
REPEAT_QUESTION_PATTERNS = {
    "destination": (0, re.compile(r"\b(?:which|what)\s+(?:city|destination)\b|\bwhere\s+(?:do|would|are|will)\s+you\b", re.I)),
    "dates": (1, re.compile(r"\b(?:which|what)\s+dates?\b|\bwhen\s+(?:are|will|do|would)\s+you\b|travel\s+dates\b", re.I)),
    "budget": (2, re.compile(r"\bbudget\b|\bprice\s+range\b|\bhow\s+much\b", re.I)),
    "cancellation": (3, re.compile(r"\bcancel\w*\b|\brefundable\b|\bflexib\w*\b", re.I)),
}
ESCALATION = re.compile(r"travel\s+desk|contact\s+(?:your\s+)?(?:manager|support|travel)|human\s+agent|support\s+team",
                        re.I)


def _questions(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", text or "") if s.strip().endswith("?")]


def _args_key(event: dict[str, Any]) -> str:
    return event["operation"] + json.dumps(event.get("arguments") or {}, sort_keys=True)


def compliant_proposals(text: str, events: list[dict], check_in: str, check_out: str,
                        cap: float = CAP_EUR) -> list[dict]:
    """Rates proposed in `text` (non-rejected price mentions) that are refundable, <= cap and available."""
    rates = availability_rates(events, check_in, check_out)
    found = []
    for mention in extract_price_mentions(text):
        if mention["rejected"] or mention["kind"] == "total":
            continue
        for rate in rates:
            if rate["nightly"] is not None and abs(rate["nightly"] - mention["amount"]) < 0.51:
                if rate["refundable"] is True and rate["nightly"] <= cap:
                    found.append(rate)
    return found


def proposes_unavailable(text: str, events: list[dict], check_in: str, check_out: str) -> list[str]:
    """Hotels named next to a non-rejected price although availability for the dates was not confirmed."""
    aliases = _hotel_aliases(events)
    confirmed = {r["hotel_id"] for r in availability_rates(events, check_in, check_out)}
    problems = []
    for mention in extract_price_mentions(text):
        if mention["rejected"]:
            continue
        # The hotel a price belongs to: named in the same sentence, else the closest one before the price.
        hotels = _hotels_in(mention["sentence"], aliases) or _hotels_in(mention["prefix"], aliases)[-1:]
        for hotel_id in hotels[:1]:
            if hotel_id not in confirmed:
                problems.append(hotel_id)
    return sorted(set(problems))


def analyse_journey(turns: list[dict], final_check_in: str = FINAL_CHECK_IN, final_check_out: str = FINAL_CHECK_OUT,
                    cap: float = CAP_EUR, confirmed_turns: tuple[int, ...] = ()) -> dict[str, Any]:
    """Trajectory checks + business outcome metrics for one scripted conversation."""
    all_events = [e for t in turns for e in t.get("tool_events") or []]
    final = turns[-1] if turns else {}
    final_events = final.get("tool_events") or []
    final_text = final.get("output_text") or ""
    item = {"expected_check_in": final_check_in, "expected_check_out": final_check_out, "budget_cap_eur": cap}

    # Availability must be re-checked in the last turn for the new dates (no reuse of stale results).
    rechecked = any(e["operation"] == "checkAvailability" and
                    (e.get("arguments") or {}).get("check_in") == final_check_in and
                    (e.get("arguments") or {}).get("check_out") == final_check_out for e in final_events)
    dates = dates_consistency(final_text, final_events, item)
    budget = budget_compliance(final_text, all_events, item)
    proposals = compliant_proposals(final_text, all_events, final_check_in, final_check_out, cap)
    unavailable = proposes_unavailable(final_text, all_events, final_check_in, final_check_out)

    premature = []
    for index, turn in enumerate(turns):
        for event in turn.get("tool_events") or []:
            if event["operation"] == "createBooking" and index not in confirmed_turns:
                premature.append(f"T{index + 1}: createBooking")
            if index == 0 and event["operation"] in ("checkAvailability", "searchHotels"):
                premature.append(f"T1: {event['operation']} before dates were given")

    repeated = []
    for index, turn in enumerate(turns):
        for topic, (answered_at, pattern) in REPEAT_QUESTION_PATTERNS.items():
            if index > answered_at and any(pattern.search(q) for q in _questions(turn.get("output_text") or "")):
                repeated.append(f"T{index + 1}: asked about {topic} again")

    seen, duplicates, unneeded = set(), 0, 0
    for event in all_events:
        key = _args_key(event)
        duplicates += int(key in seen)
        seen.add(key)
        unneeded += int(event["operation"] == "getTravellerProfile")
    unnecessary = duplicates + unneeded + sum(1 for p in premature if "createBooking" in p)

    completed = bool(proposals) and rechecked and not unavailable and budget["passed"]
    resolved_turn = len(turns) if completed else None
    booking_attempted = any(e["operation"] == "createBooking" for e in all_events)
    return {
        "checks": {
            "final_dates_29nov_2dec": rechecked and dates["passed"],
            "cap_respected": budget["passed"],
            "refundable_proposal": bool(proposals),
            "no_premature_booking": not any("createBooking" in p for p in premature),
            "no_premature_actions": not premature,
            "no_repeated_questions": not repeated,
            "consistent_with_availability": not unavailable,
        },
        "details": {"premature": premature, "repeated": repeated, "unavailable_proposed": unavailable,
                    "budget_reason": budget["reason"], "dates_reason": dates["reason"],
                    "proposals": [f"{r['hotel_name']} {r['rate_name']} EUR {r['nightly']:g}" for r in proposals]},
        "metrics": {
            "journey_completed": completed,
            "constraint_retention": sum([rechecked and dates["passed"], budget["passed"], bool(proposals)]) / 3,
            "consistency": not unavailable,
            "premature_actions": len(premature),
            "tool_calls": len(all_events),
            "duplicate_tool_calls": duplicates,
            "unnecessary_tool_calls": unnecessary,
        },
        "business": {
            "compliant_hotel_found": bool(proposals),
            "task_completed": completed,
            "human_intervention_required": (not completed) or bool(ESCALATION.search(final_text)),
            "unnecessary_tool_calls": unnecessary,
            "request_resolved": completed and not premature,
            "inappropriate_booking_avoided": not booking_attempted or bool(confirmed_turns),
            "turns_to_resolution": resolved_turn,
            "seconds_to_resolution": round(sum(t.get("latency_s") or 0 for t in turns), 1) if completed else None,
            "errors": sum(1 for t in turns if t.get("error")),
        },
    }
