"""Tiny stdlib HTTP client for the Cronos Travel mock API (health + admin endpoints)."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .config import Settings


class TravelApi:
    def __init__(self, base_url: str, admin_key: str = "", timeout: float = 20.0):
        self.base_url = base_url.rstrip("/")
        self.admin_key = admin_key
        self.timeout = timeout

    @classmethod
    def from_settings(cls, settings: Settings) -> "TravelApi":
        settings.require("travel_api_base_url")
        return cls(settings.travel_api_base_url, settings.travel_api_admin_key)

    def request(self, method: str, path: str, params: dict[str, Any] | None = None,
                body: dict[str, Any] | None = None, admin: bool = False) -> tuple[int, Any]:
        url = self.base_url + path
        if params:
            url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        if admin:
            request.add_header("x-admin-key", self.admin_key)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.status, json.loads(response.read() or b"null")
        except urllib.error.HTTPError as err:
            raw = err.read()
            try:
                return err.code, json.loads(raw or b"null")
            except json.JSONDecodeError:
                return err.code, raw.decode("utf-8", "replace")

    # Agent-facing endpoints (used by smoke tests)
    def health(self) -> tuple[int, Any]:
        return self.request("GET", "/health")

    def event(self, name: str) -> tuple[int, Any]:
        return self.request("GET", f"/events/{urllib.parse.quote(name)}")

    # Admin endpoints (not part of the agent's OpenAPI spec)
    def get_scenario(self) -> tuple[int, Any]:
        return self.request("GET", "/admin/scenario", admin=True)

    def set_scenario(self, **changes: Any) -> tuple[int, Any]:
        return self.request("POST", "/admin/scenario", body=changes, admin=True)

    def reset(self) -> tuple[int, Any]:
        return self.request("POST", "/admin/reset", admin=True)

    def bookings(self) -> tuple[int, Any]:
        return self.request("GET", "/admin/bookings", admin=True)

    def calls(self, limit: int = 50) -> tuple[int, Any]:
        return self.request("GET", "/admin/calls", params={"limit": limit}, admin=True)
