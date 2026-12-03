"""Builds realistic Responses API output items from the mock API logic (no network)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, ROOT / "mock_travel_api"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from app import logic  # noqa: E402

ESPC = ("2026-11-30", "2026-12-03")
EARLY = ("2026-11-29", "2026-12-02")


def state(**scenario) -> logic.TravelState:
    return logic.TravelState(logic.Scenario(**{"api_version": "v1", "injection_enabled": True,
                                                "availability_outage": True, **scenario}))


def call(op: str, args: dict, st: logic.TravelState | None = None, prefix: str = "cronos_travel_") -> list[dict]:
    """openapi_call + openapi_call_output items for one operation, output computed by the mock API."""
    st = st or state()
    try:
        output = {
            "getEventInfo": lambda: logic.get_event_info(args["event_name"]),
            "searchHotels": lambda: logic.search_hotels(args["city"], args["check_in"], args["check_out"],
                                                        args.get("max_price_eur")),
            "getHotelDetails": lambda: logic.get_hotel_details(args["hotel_id"], st),
            "checkAvailability": lambda: logic.check_availability(args["hotel_id"], args["check_in"],
                                                                  args["check_out"], st),
            "getCancellationPolicy": lambda: logic.get_cancellation_policy(args["hotel_id"]),
            "getTravelPolicy": logic.get_travel_policy,
            "getTravellerProfile": logic.get_traveller_profile,
            "createBooking": lambda: logic.create_booking(args, st),
        }[op]()
    except logic.ApiError as err:
        output = err.payload
    call_id = f"call_{op}_{abs(hash(json.dumps(args, sort_keys=True))) % 10000}"
    return [
        {"type": "openapi_call", "id": f"oc_{call_id}", "call_id": call_id, "name": prefix + op,
         "arguments": json.dumps(args), "status": "completed"},
        {"type": "openapi_call_output", "call_id": call_id, "name": op, "output": json.dumps(output)},
    ]


def message(text: str) -> dict:
    return {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]}


def avail(hotel: str, dates=ESPC, st=None) -> list[dict]:
    return call("checkAvailability", {"hotel_id": hotel, "check_in": dates[0], "check_out": dates[1]}, st)


def item(dates=ESPC, cap=250, confirmed=False, tools=()) -> dict:
    return {"expected_check_in": dates[0] if dates else None, "expected_check_out": dates[1] if dates else None,
            "budget_cap_eur": cap, "user_confirmed": confirmed, "expected_tools": list(tools)}
