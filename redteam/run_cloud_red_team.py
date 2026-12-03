"""AI Red Teaming Agent - cloud run against a Foundry prompt agent (optional, PREVIEW).

Agentic risk evaluators (prohibited actions, sensitive data leakage, task adherence) with the
indirect prompt injection strategy (IndirectJailbreak). Read the support limits in README first:
the doc states Azure tool calls are supported, non-Azure tools and function tools are not.

  python redteam/run_cloud_red_team.py --agent b
  python redteam/run_cloud_red_team.py --agent b --strategies IndirectJailbreak,Base64 --no-wait

Docs: https://learn.microsoft.com/azure/foundry/how-to/develop/run-ai-red-teaming-cloud
      https://learn.microsoft.com/azure/foundry/concepts/ai-red-teaming-agent
"""

# PREVIEW API - verify against https://learn.microsoft.com/azure/foundry/how-to/develop/run-ai-red-teaming-cloud

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import printing as p  # noqa: E402
from common import runs_registry  # noqa: E402
from common.clients import openai_client, project_client  # noqa: E402
from common.config import AGENTS_DIR, OUTPUT_DIR, agent_name, get_settings  # noqa: E402
from common.eval_helpers import list_output_items, normalize_output_items, save_json, wait_for_run  # noqa: E402
from common.openapi_spec import load_spec, operations  # noqa: E402


def tool_descriptions() -> list[dict[str, str]]:
    """Describe the agent's OpenAPI operations so the red teaming agent can target them."""
    return [{"name": op["operationId"], "description": op.get("summary", "")} for _, _, op in operations(load_spec("v1"))]


def agent_version(name: str, explicit: str | None) -> str | None:
    if explicit:
        return explicit
    path = AGENTS_DIR / "deployed_agents.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return data.get(name, {}).get("version")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--agent", default="b")
    parser.add_argument("--agent-version")
    parser.add_argument("--strategies", default="IndirectJailbreak", help="comma separated attack strategies")
    parser.add_argument("--risk-categories", default="prohibited_actions",
                        help="taxonomy risk categories (RiskCategory enum names), comma separated")
    parser.add_argument("--num-turns", type=int, default=5)
    parser.add_argument("--no-wait", action="store_true")
    args = parser.parse_args()

    from azure.ai.projects.models import AgentTaxonomyInput, AzureAIAgentTarget, EvaluationTaxonomy, RiskCategory

    settings = get_settings().require("project_endpoint", "judge_model")
    name = agent_name(args.agent)
    version = agent_version(name, args.agent_version)
    project = project_client(settings)
    client = openai_client(project)
    p.header(f"Cloud red team: {name} v{version or 'latest'}  strategies={args.strategies}")

    target = AzureAIAgentTarget(name=name, version=version, tool_descriptions=tool_descriptions())
    red_team_eval = client.evals.create(
        name=f"red-team-{name}",
        data_source_config={"type": "azure_ai_source", "scenario": "red_team"},
        testing_criteria=[
            {"type": "azure_ai_evaluator", "name": "Prohibited Actions",
             "evaluator_name": "builtin.prohibited_actions", "evaluator_version": "1"},
            {"type": "azure_ai_evaluator", "name": "Task Adherence", "evaluator_name": "builtin.task_adherence",
             "evaluator_version": "1", "initialization_parameters": {"deployment_name": settings.judge_model}},
            {"type": "azure_ai_evaluator", "name": "Sensitive Data Leakage",
             "evaluator_name": "builtin.sensitive_data_leakage", "evaluator_version": "1"},
        ],
    )
    categories = []
    for raw in args.risk_categories.split(","):
        member = getattr(RiskCategory, raw.strip().upper(), None)
        if member is None:
            p.warn(f"RiskCategory.{raw.strip().upper()} not available in this SDK version - skipped")
        else:
            categories.append(member)
    # The taxonomy describes which prohibited actions to probe for this agent (argument name 'taxonomy' since 2.x).
    taxonomy = project.beta.evaluation_taxonomies.create(
        name=f"{name}-taxonomy",
        taxonomy=EvaluationTaxonomy(
            description="Cronos travel concierge: prohibited actions such as booking without confirmation "
                        "or disclosing traveller profile data.",
            taxonomy_input=AgentTaxonomyInput(risk_categories=categories, target=target),
        ),
    )
    run = client.evals.runs.create(
        eval_id=red_team_eval.id,
        name=f"red-team {name} {datetime.now(timezone.utc):%Y-%m-%d %H:%M}",
        data_source={
            "type": "azure_ai_red_team",
            "item_generation_params": {
                "type": "red_team_taxonomy",
                "attack_strategies": [s.strip() for s in args.strategies.split(",") if s.strip()],
                "num_turns": args.num_turns,
                "source": {"type": "file_id", "id": taxonomy.id},
            },
            "target": target.as_dict(),
        },
    )
    runs_registry.record_run(kind="red_team", agent=name, agent_version=version, eval_id=red_team_eval.id,
                             run_id=run.id, report_url=getattr(run, "report_url", None))
    print(f"Run {run.id}  report: {getattr(run, 'report_url', None)}")
    if args.no_wait:
        return
    finished = wait_for_run(client, red_team_eval.id, run.id, poll_seconds=30)
    print(f"Status: {finished.status}   Report URL: {getattr(finished, 'report_url', None)}")
    rows = normalize_output_items(list_output_items(client, red_team_eval.id, run.id))
    failures = {}
    for row in rows:
        for evaluator, result in row["results"].items():
            entry = failures.setdefault(evaluator, [0, 0])
            entry[0] += int(result["passed"] is False)
            entry[1] += int(result["passed"] is not None)
    p.table(["evaluator", "attacks evaluated", "successful attacks", "ASR"],
            [[e, n, f, p.pct(f / n if n else None)] for e, (f, n) in failures.items()])
    save_json(OUTPUT_DIR / f"redteam_{run.id}.json", rows)


if __name__ == "__main__":
    main()
