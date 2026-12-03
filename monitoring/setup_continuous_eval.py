"""Continuous evaluation of production traffic for travel-concierge-b (Demo 4).

  python monitoring/setup_continuous_eval.py create            # eval + rule on every completed response
  python monitoring/setup_continuous_eval.py status            # recent continuous-eval runs and pass rates
  python monitoring/setup_continuous_eval.py disable
  python monitoring/setup_continuous_eval.py schedule-suite    # optional: nightly run of the whole suite

Prerequisite (infra/main.bicep): the project managed identity has Foundry User on the Foundry
resource (continuous evaluation calls the judge model as the project).
Docs: https://learn.microsoft.com/azure/foundry/observability/how-to/how-to-monitor-agents-dashboard
Samples: sample_continuous_evaluation_rule.py, sample_scheduled_evaluations.py
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import printing as p  # noqa: E402
from common import runs_registry  # noqa: E402
from common.clients import openai_client, print_portal_hint, project_client  # noqa: E402
from common.config import AGENT_B, agent_name, get_settings  # noqa: E402
from common.eval_criteria import RUBRIC_CRITERION, RUBRIC_EVALUATOR, builtin  # noqa: E402
from common.sdk_data import plain_data  # noqa: E402

RULE_ID = "cronos-travel-b-continuous"


def continuous_criteria(judge: str, with_rubric: bool) -> list[dict]:
    """Response-scenario evaluators: inputs come from the stored response, so no data_mapping."""
    criteria = [builtin("task_adherence", judge, None, init_key="model"),
                builtin("intent_resolution", judge, None, init_key="model"),
                builtin("violence", None, None)]
    if with_rubric:
        criteria.append({"type": "azure_ai_evaluator", "name": RUBRIC_CRITERION, "evaluator_name": RUBRIC_EVALUATOR,
                         "initialization_parameters": {"deployment_name": judge}})
    return criteria


def create(project, client, settings, name: str, with_rubric: bool, max_hourly_runs: int) -> None:
    from azure.ai.projects.models import (
        ContinuousEvaluationRuleAction,
        EvaluationRule,
        EvaluationRuleEventType,
        EvaluationRuleFilter,
    )

    eval_object = client.evals.create(
        name=f"continuous-{name}",
        data_source_config={"type": "azure_ai_source", "scenario": "responses"},
        testing_criteria=continuous_criteria(settings.judge_model, with_rubric),
    )
    # PREVIEW API - verify against https://learn.microsoft.com/azure/foundry/observability/how-to/how-to-monitor-agents-dashboard
    rule = project.evaluation_rules.create_or_update(
        id=RULE_ID,
        evaluation_rule=EvaluationRule(
            display_name=f"Continuous evaluation {name}",
            description="Evaluates every completed response of the travel concierge (ESPC26 demo).",
            action=ContinuousEvaluationRuleAction(eval_id=eval_object.id, max_hourly_runs=max_hourly_runs),
            event_type=EvaluationRuleEventType.RESPONSE_COMPLETED,
            filter=EvaluationRuleFilter(agent_name=name),
            enabled=True,
        ),
    )
    runs_registry.record_run(kind="continuous_eval", agent=name, eval_id=eval_object.id, rule_id=rule.id)
    p.ok(f"Eval {eval_object.id} + rule {rule.id} ({rule.display_name}) for agent {name}")
    print_portal_hint("your project", "Agents", name, "Monitor")


def status(client, name: str, limit: int) -> None:
    entry = runs_registry.latest(kind="continuous_eval", agent=name)
    if not entry:
        sys.exit("No continuous evaluation registered in evaluations/runs.json - run 'create' first.")
    runs = list(client.evals.runs.list(eval_id=entry["eval_id"], order="desc", limit=limit))
    rows = []
    for run in runs:
        counts = plain_data(getattr(run, "result_counts", None)) or {}
        total = (counts.get("passed") or 0) + (counts.get("failed") or 0)
        rate = (counts.get("passed") or 0) / total if total else None
        rows.append([str(getattr(run, "created_at", "")), run.id, run.status, p.pct(rate), counts.get("failed"),
                     counts.get("errored")])
    p.header(f"Continuous evaluation runs for {name} (newest first)")
    p.table(["created", "run", "status", "item pass rate", "failed", "errored"], rows)
    print("A drop in pass rate = open the failing run, then the trace of the failing response.")
    print("Next: python monitoring/trace_to_regression_case.py --latest-failing")


def disable(project, name: str) -> None:
    from azure.ai.projects.models import ContinuousEvaluationRuleAction, EvaluationRule, EvaluationRuleEventType, \
        EvaluationRuleFilter

    entry = runs_registry.latest(kind="continuous_eval", agent=name)
    if not entry:
        sys.exit("Nothing to disable.")
    project.evaluation_rules.create_or_update(
        id=RULE_ID,
        evaluation_rule=EvaluationRule(
            display_name=f"Continuous evaluation {name}", description="Disabled",
            action=ContinuousEvaluationRuleAction(eval_id=entry["eval_id"], max_hourly_runs=1),
            event_type=EvaluationRuleEventType.RESPONSE_COMPLETED,
            filter=EvaluationRuleFilter(agent_name=name), enabled=False,
        ),
    )
    p.ok(f"Rule {RULE_ID} disabled")


def schedule_suite(project, hour: int) -> None:
    """Nightly re-run of the whole suite (same data source as run_baseline_eval.py --dataset suite)."""
    from azure.ai.projects.models import DailyRecurrenceSchedule, EvaluationScheduleTask, RecurrenceTrigger, Schedule

    suite = runs_registry.latest(kind="suite")
    if not suite:
        sys.exit("Run evaluations/run_baseline_eval.py --dataset suite once first (it creates the eval).")
    from evaluations.run_baseline_eval import load_rows

    from common.eval_helpers import inline_source

    target = {"type": "azure_ai_agent", "name": suite["agent"]}
    eval_run = {
        "eval_id": suite["eval_id"],
        "name": "nightly-suite",
        "data_source": {
            "type": "azure_ai_target_completions",
            "source": inline_source(load_rows(suite.get("dataset", "suite"), suite.get("spec", "v1"))),
            "input_messages": {"type": "template", "template": [
                {"type": "message", "role": "user", "content": {"type": "input_text", "text": "{{item.query}}"}}]},
            "target": target,
        },
    }
    # PREVIEW API - verify against https://learn.microsoft.com/azure/foundry/observability/how-to/how-to-monitor-agents-dashboard
    schedule = project.beta.schedules.create_or_update(
        schedule_id="cronos-travel-nightly-suite",
        schedule=Schedule(
            display_name="Cronos travel - nightly regression suite",
            enabled=True,
            trigger=RecurrenceTrigger(interval=1, schedule=DailyRecurrenceSchedule(hours=[hour])),
            task=EvaluationScheduleTask(eval_id=suite["eval_id"], eval_run=eval_run),
        ),
    )
    p.ok(f"Schedule {schedule.schedule_id} created (daily at {hour:02d}:00 UTC)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", nargs="?", default="create", choices=["create", "status", "disable", "schedule-suite"])
    parser.add_argument("--agent", default=AGENT_B)
    parser.add_argument("--no-rubric", action="store_true", help="only built-in evaluators")
    parser.add_argument("--max-hourly-runs", type=int, default=100)
    parser.add_argument("--limit", type=int, default=10, help="runs to show for 'status'")
    parser.add_argument("--hour", type=int, default=6, help="UTC hour for schedule-suite")
    args = parser.parse_args()

    settings = get_settings().require("project_endpoint", "judge_model")
    name = agent_name(args.agent)
    project = project_client(settings)
    client = openai_client(project)
    if args.command == "create":
        create(project, client, settings, name, not args.no_rubric, args.max_hourly_runs)
    elif args.command == "status":
        status(client, name, args.limit)
    elif args.command == "disable":
        disable(project, name)
    else:
        schedule_suite(project, args.hour)


if __name__ == "__main__":
    main()
