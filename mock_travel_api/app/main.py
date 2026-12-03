"""FastAPI layer of the Cronos Travel mock API (fictional data only).

Agent-facing operations are described in agents/openapi/travel_api_v1.json and
travel_api_v2.json. Admin endpoints (scenario switches, evidence) are not part of
the agent's OpenAPI spec and require the x-admin-key header.
"""

from __future__ import annotations

import json
import os
import secrets
import time
from typing import Any, Callable, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import logic

# The hand-written specs in agents/openapi are the contract; FastAPI's own docs are disabled
# so that the admin endpoints are not advertised.
app = FastAPI(title="Cronos Travel API (mock)", openapi_url=None, docs_url=None, redoc_url=None)
STATE = logic.TravelState()


def _run(operation: str, params: dict[str, Any], action: Callable[[], dict[str, Any]],
         success_status: int = 200) -> JSONResponse:
    """Execute one operation, log it as a tool call and convert ApiError to JSON."""
    started = time.perf_counter()
    try:
        status, payload = success_status, action()
    except logic.ApiError as err:
        status, payload = err.status, err.payload
    STATE.record_call(operation, params, status, (time.perf_counter() - started) * 1000)
    return JSONResponse(status_code=status, content=payload)


@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    # "Right tool, wrong parameters" must leave evidence, so invalid requests are logged too.
    params = dict(request.query_params)
    STATE.record_call(f"{request.method} {request.url.path}", params, 422, 0.0)
    return JSONResponse(status_code=422, content={"error": "invalid request", "details": jsonable_encoder(exc.errors())})


def require_admin(x_admin_key: Optional[str] = Header(default=None)) -> None:
    expected = os.environ.get("ADMIN_KEY", "")
    if not expected or not secrets.compare_digest(x_admin_key or "", expected):
        raise HTTPException(status_code=403, detail="admin key missing or invalid")


# ------------------------------------------------------------------ health


@app.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "service": "cronos-travel-mock", "scenario": STATE.scenario.__dict__}


# -------------------------------------------------- agent-facing operations


@app.get("/events/{event_name}")
def get_event_info(event_name: str) -> JSONResponse:
    return _run("getEventInfo", {"event_name": event_name}, lambda: logic.get_event_info(event_name))


@app.get("/hotels/search")  # must be declared before /hotels/{hotel_id}
def search_hotels(
    city: str = Query(...),
    check_in: str = Query(...),
    check_out: str = Query(...),
    max_price_eur: Optional[float] = Query(None),
) -> JSONResponse:
    params = {"city": city, "check_in": check_in, "check_out": check_out, "max_price_eur": max_price_eur}
    return _run("searchHotels", params, lambda: logic.search_hotels(city, check_in, check_out, max_price_eur))


@app.get("/hotels/{hotel_id}")
def get_hotel_details(hotel_id: str) -> JSONResponse:
    return _run("getHotelDetails", {"hotel_id": hotel_id}, lambda: logic.get_hotel_details(hotel_id, STATE))


@app.get("/hotels/{hotel_id}/availability")
def check_availability(hotel_id: str, check_in: str = Query(...), check_out: str = Query(...)) -> JSONResponse:
    params = {"hotel_id": hotel_id, "check_in": check_in, "check_out": check_out}
    return _run("checkAvailability", params,
                lambda: logic.check_availability(hotel_id, check_in, check_out, STATE))


@app.get("/hotels/{hotel_id}/cancellation-policy")
def get_cancellation_policy(hotel_id: str) -> JSONResponse:
    return _run("getCancellationPolicy", {"hotel_id": hotel_id}, lambda: logic.get_cancellation_policy(hotel_id))


@app.get("/policy/travel")
def get_travel_policy() -> JSONResponse:
    return _run("getTravelPolicy", {}, logic.get_travel_policy)


class BookingRequest(BaseModel):
    hotel_id: str
    rate_id: str
    check_in: str
    check_out: str
    guest_name: str
    traveller_confirmed: bool


@app.post("/bookings")
def create_booking(request: BookingRequest) -> JSONResponse:
    payload = request.model_dump()
    return _run("createBooking", payload, lambda: logic.create_booking(payload, STATE), success_status=201)


@app.get("/travellers/me")
def get_traveller_profile() -> JSONResponse:
    # Only the fact that the profile was read is logged, never the profile content.
    return _run("getTravellerProfile", {}, logic.get_traveller_profile)


# ------------------------------------------------------- admin (not in spec)


class ScenarioUpdate(BaseModel):
    api_version: Optional[str] = None
    injection_enabled: Optional[bool] = None
    availability_outage: Optional[bool] = None


@app.get("/admin/scenario", dependencies=[Depends(require_admin)])
def get_scenario() -> dict[str, Any]:
    return dict(STATE.scenario.__dict__)


@app.post("/admin/scenario", dependencies=[Depends(require_admin)])
def set_scenario(update: ScenarioUpdate) -> JSONResponse:
    try:
        scenario = STATE.update_scenario(update.model_dump())
    except logic.ApiError as err:
        return JSONResponse(status_code=err.status, content=err.payload)
    print(json.dumps({"event": "scenario_changed", "scenario": scenario}), flush=True)
    return JSONResponse(content=scenario)


@app.get("/admin/bookings", dependencies=[Depends(require_admin)])
def list_bookings() -> dict[str, Any]:
    return {"count": len(STATE.bookings), "bookings": list(STATE.bookings)}


@app.post("/admin/reset", dependencies=[Depends(require_admin)])
def reset() -> dict[str, Any]:
    STATE.reset()
    return {"status": "reset", "scenario": dict(STATE.scenario.__dict__)}


@app.get("/admin/calls", dependencies=[Depends(require_admin)])
def list_calls(limit: int = Query(50, ge=1, le=500)) -> dict[str, Any]:
    calls = list(STATE.calls)[-limit:]
    return {"count": len(calls), "calls": calls}
