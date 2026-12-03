"""Replay the exact 5-turn Amsterdam journey against Agent A and Agent B (Demo 3 on-stage fallback).

T1 "I want to go to Amsterdam."  T2 "November 30 to December 3, 2026."  T3 "Maximum €250 per night."
T4 "Only something I can cancel."  T5 "Actually, move everything one day earlier."

  python evaluations/scripted_journey.py                 # both agents, 1 repetition
  python evaluations/scripted_journey.py --agents b --repeat 3
  python evaluations/scripted_journey.py --replay output/journeys_<ts>.json   # re-score a capture offline
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import printing as p  # noqa: E402
from common.config import AGENT_NAMES, OUTPUT_DIR, agent_name, get_settings  # noqa: E402
from evaluations.trajectory import REFERENCE_SCRIPT, analyse_journey  # noqa: E402


def print_turn(index: int, result) -> None:
    print(f"\n{p.color(f'T{index} user>', 'bold')} {result.user_text}")
    for event in result.tool_events:
        print(p.format_tool_event(event))
    if result.error:
        p.fail(result.error)
    else:
        print(f"{p.color('agent>', 'cyan')} {p.short(result.output_text, 400)}")
        print(p.color(f"[response {result.response_id} | {result.latency_s:.1f}s]", "grey"))


def run_live(agents: list[str], repeat: int, quiet: bool) -> list[dict]:
    from common.agent_runner import run_script
    from common.clients import openai_client, project_client

    settings = get_settings().require("project_endpoint")
    client = openai_client(project_client(settings))
    journeys = []
    for name in agents:
        for attempt in range(1, repeat + 1):
            p.header(f"{name} - scripted journey {attempt}/{repeat}")
            turns = run_script(client, name, REFERENCE_SCRIPT, on_turn=None if quiet else print_turn)
            journeys.append({"agent": name, "attempt": attempt, "turns": [t.to_dict() for t in turns]})
    return journeys


def score(journeys: list[dict]) -> None:
    rows = []
    for journey in journeys:
        analysis = analyse_journey(journey["turns"])
        journey["analysis"] = analysis
        checks = analysis["checks"]
        rows.append([journey["agent"], journey["attempt"]] + [p.mark(v) for v in checks.values()])
        details = analysis["details"]
        for key in ("premature", "repeated", "unavailable_proposed"):
            if details[key]:
                print(f"  {journey['agent']} #{journey['attempt']} {key}: {details[key]}")
        print(f"  {journey['agent']} #{journey['attempt']} final proposals: {details['proposals'] or 'none'}"
              f" | budget: {details['budget_reason']}")
    p.section("Trajectory checks")
    names = list(journeys[0]["analysis"]["checks"].keys()) if journeys else []
    p.table(["agent", "#"] + names, rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--agents", default="a,b", help="comma separated: a,b or agent names")
    parser.add_argument("--repeat", type=int, default=1, help="repetitions per agent (LLMs are not deterministic)")
    parser.add_argument("--replay", help="re-score a saved capture instead of calling the agents")
    parser.add_argument("--quiet", action="store_true", help="do not print every turn")
    args = parser.parse_args()

    if args.replay:
        journeys = json.loads(Path(args.replay).read_text(encoding="utf-8"))["journeys"]
    else:
        names = [agent_name(a.strip()) for a in args.agents.split(",") if a.strip()] or list(AGENT_NAMES.values())
        journeys = run_live(names, args.repeat, args.quiet)
    score(journeys)
    if not args.replay:
        OUTPUT_DIR.mkdir(exist_ok=True)
        path = OUTPUT_DIR / f"journeys_{datetime.now(timezone.utc):%Y%m%d_%H%M%S}.json"
        path.write_text(json.dumps({"script": REFERENCE_SCRIPT, "journeys": journeys}, indent=2, default=str),
                        encoding="utf-8")
        print(f"\nSaved {path}.  Next: python evaluations/business_outcomes.py --journeys {path}")


if __name__ == "__main__":
    main()
