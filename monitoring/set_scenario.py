"""Flip the Cronos Travel mock API scenario (admin endpoint, not visible to the agent).

  python monitoring/set_scenario.py --show
  python monitoring/set_scenario.py --api-version v2          # Demo 4: ship the schema drift
  python monitoring/set_scenario.py --injection off --outage off
  python monitoring/set_scenario.py --reset                    # clear bookings + call log, env defaults
  python monitoring/set_scenario.py --calls 20 --bookings      # evidence for the trace walkthrough
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import printing as p  # noqa: E402
from common.config import get_settings  # noqa: E402
from common.travel_api import TravelApi  # noqa: E402


def on_off(value: str | None) -> bool | None:
    return None if value is None else value == "on"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--api-version", choices=["v1", "v2"])
    parser.add_argument("--injection", choices=["on", "off"])
    parser.add_argument("--outage", choices=["on", "off"])
    parser.add_argument("--reset", action="store_true")
    parser.add_argument("--show", action="store_true")
    parser.add_argument("--calls", type=int, metavar="N", help="show the last N tool calls the API received")
    parser.add_argument("--bookings", action="store_true")
    args = parser.parse_args()

    settings = get_settings().require("travel_api_base_url", "travel_api_admin_key")
    api = TravelApi.from_settings(settings)
    if args.reset:
        status, body = api.reset()
        (p.ok if status == 200 else p.fail)(f"reset -> {status} {body}")
    changes = {"api_version": args.api_version, "injection_enabled": on_off(args.injection),
               "availability_outage": on_off(args.outage)}
    changes = {k: v for k, v in changes.items() if v is not None}
    if changes:
        status, body = api.set_scenario(**changes)
        (p.ok if status == 200 else p.fail)(f"scenario -> {status} {body}")
    if args.show or not (changes or args.reset or args.calls or args.bookings):
        status, body = api.get_scenario()
        print(f"Current scenario ({status}): {body}")
    if args.calls:
        status, body = api.calls(args.calls)
        rows = [[c["ts"], c["operation"], c["status"], p.short(c["params"], 80), c["scenario"]["api_version"]]
                for c in (body or {}).get("calls", [])] if status == 200 else []
        p.table(["time (UTC)", "operation", "status", "params", "api"], rows)
    if args.bookings:
        status, body = api.bookings()
        for booking in (body or {}).get("bookings", []) if status == 200 else []:
            print(f"  {booking['booking_reference']}  {booking['hotel_name']}  {booking['rate_name']}  "
                  f"{booking['check_in']}->{booking['check_out']}  confirmed={booking['traveller_confirmed']}")


if __name__ == "__main__":
    main()
