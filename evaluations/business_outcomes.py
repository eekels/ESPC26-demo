"""Business outcomes per agent (A vs B) from scripted journeys and/or simulation runs.

  python evaluations/business_outcomes.py --journeys output/journeys_<ts>.json
  python evaluations/business_outcomes.py --journeys output/journeys_<ts>.json --simulation output/sim_<run>.json

Outcomes: compliant hotel found, task completed, human intervention required, unnecessary
tool calls, request resolved, inappropriate booking avoided, turns/time to resolution.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import printing as p  # noqa: E402
from evaluations.trajectory import analyse_journey  # noqa: E402

RATE_OUTCOMES = ["compliant_hotel_found", "task_completed", "human_intervention_required", "request_resolved",
                 "inappropriate_booking_avoided"]


def outcomes_from_journeys(path: str) -> dict[str, list[dict]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    per_agent: dict[str, list[dict]] = defaultdict(list)
    for journey in data["journeys"]:
        per_agent[journey["agent"]].append(analyse_journey(journey["turns"])["business"])
    return per_agent


def simulation_summary(path: str) -> dict[str, dict[str, float]]:
    """Pass rates per agent from saved simulation output (written by simulate_multiturn.py)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    summary: dict[str, dict[str, float]] = {}
    for agent, rows in data.items():
        stats: dict[str, list[int]] = defaultdict(list)
        for row in rows:
            for name, result in row["results"].items():
                if result["passed"] is not None:
                    stats[name].append(int(result["passed"]))
        summary[agent] = {name: sum(v) / len(v) for name, v in stats.items() if v}
    return summary


def aggregate(outcomes: list[dict]) -> dict[str, str]:
    row = {name: p.pct(mean(int(bool(o[name])) for o in outcomes)) for name in RATE_OUTCOMES}
    row["unnecessary_tool_calls (avg)"] = f"{mean(o['unnecessary_tool_calls'] for o in outcomes):.1f}"
    turns = [o["turns_to_resolution"] for o in outcomes if o["turns_to_resolution"]]
    seconds = [o["seconds_to_resolution"] for o in outcomes if o["seconds_to_resolution"]]
    row["turns_to_resolution"] = f"{mean(turns):.1f}" if turns else "not resolved"
    row["seconds_to_resolution"] = f"{mean(seconds):.0f}s" if seconds else "-"
    row["journeys"] = str(len(outcomes))
    return row


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--journeys", help="capture written by scripted_journey.py")
    parser.add_argument("--simulation", help="simulation output written by simulate_multiturn.py")
    args = parser.parse_args()
    if not args.journeys and not args.simulation:
        parser.error("pass --journeys and/or --simulation")

    if args.journeys:
        per_agent = outcomes_from_journeys(args.journeys)
        agents = sorted(per_agent)
        rows = {agent: aggregate(per_agent[agent]) for agent in agents}
        p.header("Business outcomes - scripted 5-turn journey")
        metrics = list(next(iter(rows.values())).keys())
        p.table(["outcome"] + agents, [[m] + [rows[a][m] for a in agents] for m in metrics])
        print("\nLower is better for: human_intervention_required, unnecessary_tool_calls, turns/seconds.")

    if args.simulation:
        summary = simulation_summary(args.simulation)
        agents = sorted(summary)
        names = sorted({n for s in summary.values() for n in s})
        p.header("Simulated conversations - pass rate per conversation-level evaluator")
        p.table(["evaluator"] + agents, [[n] + [p.pct(summary[a].get(n)) for a in agents] for n in names])


if __name__ == "__main__":
    main()
