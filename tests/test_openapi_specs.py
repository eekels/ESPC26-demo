"""OpenAPI specs for the OpenAPI tool: naming rules, $ref resolution, v1/v2 drift, consistency with the API."""

from __future__ import annotations

import json
import re

from helpers import ROOT, avail, state

from common.openapi_spec import OPERATION_ID_PATTERN, load_raw, load_spec, operations, tool_definitions

EXPECTED_OPERATIONS = {"getEventInfo", "searchHotels", "getHotelDetails", "checkAvailability",
                       "getCancellationPolicy", "getTravelPolicy", "createBooking", "getTravellerProfile"}


def test_operation_ids_follow_openapi_tool_rules():
    for version in ("v1", "v2"):
        ops = operations(load_raw(version))
        ids = {op["operationId"] for _, _, op in ops}
        assert ids == EXPECTED_OPERATIONS
        assert all(OPERATION_ID_PATTERN.match(i) for i in ids)  # letters, '-' and '_' only
        assert load_raw(version)["openapi"] == "3.0.3"


def test_request_bodies_are_json_and_refs_resolve():
    for version in ("v1", "v2"):
        spec = load_spec(version, "https://example.test")
        assert "$ref" not in json.dumps(spec)
        assert spec["servers"] == [{"url": "https://example.test"}]
        for _, _, op in operations(spec):
            if "requestBody" in op:
                assert list(op["requestBody"]["content"]) == ["application/json"]


def test_v2_documents_total_price_and_cancellation_object():
    rate_v1 = load_raw("v1")["components"]["schemas"]["Rate"]["properties"]
    rate_v2 = load_raw("v2")["components"]["schemas"]["Rate"]["properties"]
    assert {"nightly_price_eur", "refundable"} <= set(rate_v1) and not {"nightly_price_eur", "refundable"} & set(rate_v2)
    assert "TOTAL" in rate_v2["price_eur"]["description"]


def test_spec_fields_match_mock_api_output():
    for version in ("v1", "v2"):
        documented = set(load_raw(version)["components"]["schemas"]["Rate"]["properties"])
        output = json.loads(avail("rai-congress-inn", st=state(api_version=version))[1]["output"])
        assert set(output["rates"][0]) <= documented, (version, set(output["rates"][0]) - documented)


def test_spec_paths_exist_in_the_fastapi_app():
    source = (ROOT / "mock_travel_api" / "app" / "main.py").read_text(encoding="utf-8")
    routes = set(re.findall(r'@app\.(?:get|post)\("([^"]+)"', source))
    for path, _, _ in operations(load_raw("v1")):
        assert path in routes, path
    assert not any(path.startswith("/admin") for path, _, _ in operations(load_raw("v1")))


def test_search_description_warns_about_from_prices():
    search = next(op for _, _, op in operations(load_raw("v1")) if op["operationId"] == "searchHotels")
    assert "NOT a price for the requested dates" in search["description"]


def test_tool_definitions_for_evaluators():
    definitions = tool_definitions("v1")
    assert {d["name"] for d in definitions} == EXPECTED_OPERATIONS
    booking = next(d for d in definitions if d["name"] == "createBooking")
    assert "traveller_confirmed" in booking["parameters"]["properties"]
    assert "traveller_confirmed" in booking["parameters"]["required"]
