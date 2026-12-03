"""Cloud user simulation (Demo 3): a simulated traveller talks to Agent A and Agent B.

Same scenarios, same simulator, same evaluators for both agents; evaluated per conversation.

  python evaluations/simulate_multiturn.py                    # both agents, all 6 scenarios
  python evaluations/simulate_multiturn.py --scenarios amsterdam-5-turn --repetitions 3

Docs: https://learn.microsoft.com/azure/foundry/observability/how-to/cloud-evaluation-simulate-conversations
      https://learn.microsoft.com/azure/foundry/observability/how-to/cloud-evaluation-conversations
Sample: samples/evaluations/sample_multiturn_conversation_simulation.py
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import printing as p  # noqa: E402
from common import runs_registry  # noqa: E402
from common.clients import openai_client, project_client  # noqa: E402
from common.config import DATASETS_DIR, OUTPUT_DIR, agent_name, get_settings  # noqa: E402
from common.eval_criteria import builtin, rubric_criterion  # noqa: E402
from common.eval_helpers import (  # noqa: E402
    list_output_items, load_jsonl, normalize_output_items, pass_rates, save_json, wait_for_run)
from common.sdk_data import plain_data  # noqa: E402

CONVERSATION_SCHEMA = {
    "type": "object",
    "properties": {"messages": {"type": "array"}, "tool_definitions": {"type": "array"}},
}


def conversation_criteria(judge: str, rubric: bool, groundedness: bool) -> list[dict]:
    """Conversation-level evaluators; canonical inputs (messages) need no data_mapping."""
    criteria = [builtin(name, judge, None, init_key="model")
                for name in ("task_completion", "customer_satisfaction", "coherence")]
    if groundedness:
        criteria.append(builtin("groundedness", judge, None, init_key="model"))
    if rubric:
        # PREVIEW API - verify against https://learn.microsoft.com/azure/foundry/concepts/evaluation-evaluators/rubric-evaluators
        # (rubric evaluator applied to simulated conversations via the canonical 'messages' input)
        criteria.append(rubric_criterion(judge))
    return criteria


def start_run(client, eval_id: str, name: str, version: str | None, scenarios: list[dict], simulator: str,
              max_turns: int, repetitions: int, label: str):
    target = {"type": "azure_ai_agent", "name": name}
    if version:
        target["version"] = str(version)
    return client.evals.runs.create(
        eval_id=eval_id,
        name=f"simulation {name} {label}",
        data_source={
            "type": "azure_ai_user_conversation_simulation",
            "source": {
                "type": "inline_user_conversation_simulation",
                "test_cases": scenarios,
            },
            "target": target,
            "model_configuration": {"model": simulator},
            "default_simulation_configuration": {
                "max_num_turns": max_turns,
                "conversation_repetitions": repetitions,
                "desired_num_turns": 5,
            },
        },
        extra_body={"evaluation_level": "conversation"},
    )


def require_successful_run(run) -> None:
    if str(getattr(run, "status", "")).lower() not in {"failed", "canceled", "cancelled"}:
        return
    error = plain_data(getattr(run, "error", None))
    raise RuntimeError(f"Simulation run {getattr(run, 'id', '<unknown>')} failed: {error}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--agents", default="a,b")
    parser.add_argument("--scenarios", help="comma separated test_case_ids (default: all)")
    parser.add_argument("--repetitions", type=int, default=1, help="conversations per scenario")
    parser.add_argument("--max-turns", type=int, default=8)
    parser.add_argument("--no-rubric", action="store_true")
    parser.add_argument("--groundedness", action="store_true", help="add conversation-level groundedness")
    parser.add_argument("--label", default="sim")
    parser.add_argument("--no-wait", action="store_true")
    args = parser.parse_args()

    settings = get_settings().require("project_endpoint", "judge_model", "simulator_model")
    scenarios = load_jsonl(DATASETS_DIR / "multiturn_scenarios.jsonl")
    if args.scenarios:
        wanted = {s.strip() for s in args.scenarios.split(",")}
        scenarios = [s for s in scenarios if s["test_case_id"] in wanted]
    if not scenarios:
        parser.error("no scenarios matched --scenarios")
    agents = [agent_name(a.strip()) for a in args.agents.split(",") if a.strip()]
    if not agents:
        parser.error("--agents must contain at least one agent")

    p.header(f"User simulation: {len(scenarios)} scenarios x {args.repetitions} on {', '.join(agents)}")
    print(f"Simulator: {settings.simulator_model}   Judge: {settings.judge_model}")
    client = openai_client(project_client(settings))
    criteria = conversation_criteria(settings.judge_model, not args.no_rubric, args.groundedness)
    eval_object = client.evals.create(
        name="cronos-travel-multiturn-simulation",
        data_source_config={"type": "custom", "item_schema": CONVERSATION_SCHEMA, "include_sample_schema": False},
        testing_criteria=criteria,
    )
    runs = {}
    for name in agents:
        run = start_run(client, eval_object.id, name, None, scenarios, settings.simulator_model,
                        args.max_turns, args.repetitions, args.label)
        runs[name] = run
        runs_registry.record_run(kind="simulation", label=args.label, agent=name, eval_id=eval_object.id,
                                 run_id=run.id, report_url=getattr(run, "report_url", None))
        print(f"{name}: run {run.id}  report: {getattr(run, 'report_url', None)}")
    if args.no_wait:
        return

    results = {}
    for name, run in runs.items():
        p.section(f"Waiting for {name}")
        finished = wait_for_run(client, eval_object.id, run.id, poll_seconds=20)
        print(f"Report URL: {getattr(finished, 'report_url', None)}")
        require_successful_run(finished)
        rows = normalize_output_items(list_output_items(client, eval_object.id, run.id))
        if not rows:
            raise RuntimeError(f"Simulation run {run.id} completed without output items")
        results[name] = rows

    p.section("Pass rate per conversation-level evaluator")
    stats = {name: pass_rates(rows) for name, rows in results.items()}
    names = sorted({n for s in stats.values() for n in s})
    p.table(["evaluator"] + agents, [[n] + [p.pct((stats[a].get(n) or {}).get("pass_rate")) for a in agents]
                                     for n in names])
    path = OUTPUT_DIR / f"sim_{datetime.now(timezone.utc):%Y%m%d_%H%M%S}.json"
    save_json(path, results)
    print(f"\nSaved {path}.  Next: python evaluations/business_outcomes.py --simulation {path}")


if __name__ == "__main__":
    main()
