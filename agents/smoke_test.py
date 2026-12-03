"""Smoke test: Travel API health + one end-to-end call per agent.

  python agents/smoke_test.py            # both agents
  python agents/smoke_test.py --agent b
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import printing as p  # noqa: E402
from common.agent_runner import AgentSession  # noqa: E402
from common.clients import openai_client, print_portal_hint, project_client  # noqa: E402
from common.config import AGENT_NAMES, EVENT_CHECK_IN, agent_name, get_settings  # noqa: E402
from common.travel_api import TravelApi  # noqa: E402

PROMPT = "When is ESPC26 and what does the RAI Congress Inn cost per night for those dates? Do not book anything."


def check_api(settings) -> bool:
    p.section("Cronos Travel API")
    api = TravelApi.from_settings(settings)
    status, health = api.health()
    if status != 200:
        p.fail(f"/health returned {status}: {health}")
        return False
    p.ok(f"/health -> scenario {health.get('scenario')}")
    status, event = api.event("ESPC")
    good = status == 200 and event.get("start_date") == EVENT_CHECK_IN
    (p.ok if good else p.fail)(f"/events/ESPC -> {status} {event}")
    return good


def check_agent(project, name: str) -> bool:
    p.section(f"Agent {name}")
    result = AgentSession(openai_client(project), name).send(PROMPT)
    if result.error:
        p.fail(result.error)
        return False
    for event in result.tool_events:
        print(p.format_tool_event(event))
    print(f"  answer: {p.short(result.output_text, 220)}")
    print(f"  response id: {result.response_id}")
    if not result.tool_events:
        p.warn("No tool calls found in the output items - check the OpenAPI connection and the server URL.")
        return False
    p.ok(f"{len(result.tool_events)} tool calls, {result.latency_s:.1f}s")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--agent", choices=["a", "b", "both"], default="both")
    args = parser.parse_args()

    settings = get_settings().require("project_endpoint", "travel_api_base_url")
    p.header("Smoke test")
    results = [check_api(settings)]
    project = project_client(settings)
    names = list(AGENT_NAMES.values()) if args.agent == "both" else [agent_name(args.agent)]
    results += [check_agent(project, name) for name in names]
    print_portal_hint("your project", "Agents", names[-1], "Traces")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
