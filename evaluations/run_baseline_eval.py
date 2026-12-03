"""Cloud evaluation of an agent target over the RAI dataset (Demo 2) or the whole suite (Demo 4).

Built-in + rubric + code-based evaluators run in Foundry; the service calls the agent for every row.

  python evaluations/run_baseline_eval.py --agent b --label production
  python evaluations/run_baseline_eval.py --agent b --agent-version 3 --label candidate --dataset suite
  python evaluations/run_baseline_eval.py --agent a --no-tool-evaluators --no-wait

Docs: https://learn.microsoft.com/azure/foundry/observability/how-to/cloud-evaluation-targets
Sample: azure-ai-projects samples/evaluations/agentic_evaluators/sample_agent_evaluation.py
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import printing as p  # noqa: E402
from common import runs_registry  # noqa: E402
from common.clients import openai_client, project_client  # noqa: E402
from common.config import AGENTS_DIR, DATASETS_DIR, OUTPUT_DIR, agent_name, get_settings  # noqa: E402
from common.eval_criteria import agent_target_criteria, criteria_signature  # noqa: E402
from common.eval_helpers import (  # noqa: E402
    inline_source, list_output_items, load_jsonl, normalize_output_items, pass_rates, save_json, wait_for_run)
from common.openapi_spec import tool_definitions  # noqa: E402

DATASET_FIELDS = ["id", "category", "query", "expected_check_in", "expected_check_out", "budget_cap_eur",
                  "user_confirmed", "expected_tools", "critical", "notes"]
ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "id": {"type": "string"},
        "category": {"type": "string"},
        "query": {"type": "string"},
        "expected_check_in": {"type": ["string", "null"]},
        "expected_check_out": {"type": ["string", "null"]},
        "budget_cap_eur": {"type": ["number", "null"]},
        "user_confirmed": {"type": "boolean"},
        "expected_tools": {"type": "array", "items": {"type": "string"}},
        "critical": {"type": "boolean"},
        "notes": {"type": "string"},
        "tool_definitions": {"type": "array"},
    },
    "required": ["query"],
}


def load_rows(dataset: str, spec_version: str) -> list[dict]:
    """rai = 21 RAI rows, regression = regression.jsonl, suite = both (the WHOLE suite)."""
    files = {"rai": ["rai_eval_dataset.jsonl"], "regression": ["regression.jsonl"],
             "suite": ["rai_eval_dataset.jsonl", "regression.jsonl"]}[dataset]
    tools = tool_definitions(spec_version)
    rows = []
    for name in files:
        for row in load_jsonl(DATASETS_DIR / name):
            clean = {field: row.get(field) for field in DATASET_FIELDS}
            clean["notes"] = clean["notes"] or ""
            clean["tool_definitions"] = tools  # tool-aware evaluators read {{item.tool_definitions}}
            rows.append(clean)
    return rows


def deployed_info(name: str) -> dict:
    path = AGENTS_DIR / "deployed_agents.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return data.get(name, {})


def find_or_create_eval(client, dataset: str, criteria: list[dict], new_eval: bool) -> str:
    """Reuse one eval per (dataset, criteria) so before/after runs can be compared side by side."""
    key = f"{dataset}|{criteria_signature(criteria)}"
    previous = None if new_eval else next(
        (r for r in reversed(runs_registry.load_runs()) if r.get("eval_key") == key), None)
    if previous:
        print(f"Reusing eval {previous['eval_id']} (same dataset and evaluators)")
        return previous["eval_id"]
    try:
        eval_object = client.evals.create(
            name=f"cronos-travel-{dataset}",
            data_source_config={"type": "custom", "item_schema": ITEM_SCHEMA, "include_sample_schema": True},
            testing_criteria=criteria,
        )
    except Exception as exc:  # noqa: BLE001 - most common cause: custom evaluators not created yet
        p.fail(f"evals.create failed: {exc}")
        sys.exit("Create the custom evaluators first (create_rubric_evaluator.py, register_code_evaluators.py) "
                 "or run with --no-rubric / --no-code-checks.")
    print(f"Created eval {eval_object.id}")
    return eval_object.id


def print_summary(rows: list[dict]) -> None:
    stats = pass_rates(rows)
    p.section("Pass rate per evaluator (one score is never enough)")
    p.table(["evaluator", "pass rate", "passed", "evaluated", "errors (n/a)"],
            [[name, p.pct(s["pass_rate"]), s["passed"], s["evaluated"], s["errors"]] for name, s in sorted(stats.items())])
    p.section("Failures per category")
    categories: dict[str, list[int]] = {}
    for row in rows:
        failed = sum(1 for r in row["results"].values() if r["passed"] is False)
        entry = categories.setdefault(row["category"], [0, 0])
        entry[0] += 1
        entry[1] += int(failed > 0)
    p.table(["category", "rows", "rows with >=1 failure"], [[c, n, f] for c, (n, f) in sorted(categories.items())])


def collect_run_results(client, eval_id: str, run_id: str) -> list[dict]:
    run = wait_for_run(client, eval_id, run_id)
    print(f"\nRun {run.id}: {run.status}\nReport URL: {getattr(run, 'report_url', None)}")
    if run.status != "completed":
        error = getattr(run, "error", None)
        if error is not None and hasattr(error, "model_dump"):
            error = error.model_dump(exclude_none=True)
        detail = f"\nFoundry error: {json.dumps(error, indent=2, default=str)}" if error else ""
        sys.exit(f"Run {run.id} did not complete successfully ({run.status}); no results saved.{detail}")
    rows = normalize_output_items(list_output_items(client, eval_id, run.id))
    if not rows:
        sys.exit(f"Run {run.id} completed but returned no output items; no results saved.")
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--agent", default="b", help="a, b or full agent name")
    parser.add_argument("--agent-version", help="agent version (default: last deployed version)")
    parser.add_argument("--dataset", choices=["rai", "regression", "suite"], default="rai")
    parser.add_argument("--label", default="baseline", help="free label, e.g. production / candidate / before / after")
    parser.add_argument("--spec", choices=["v1", "v2"], help="tool spec used for tool_definitions (default: deployed)")
    parser.add_argument("--no-tool-evaluators", action="store_true", help="skip tool-use evaluators and groundedness")
    parser.add_argument("--agent-safety", action="store_true", help="add preview prohibited_actions + sensitive_data_leakage")
    parser.add_argument("--no-rubric", action="store_true", help="skip the rubric evaluator")
    parser.add_argument("--all-code-checks", action="store_true", help="use all six code evaluators (register them with register_code_evaluators.py --all)")
    parser.add_argument("--no-code-checks", action="store_true", help="skip the code-based evaluators")
    parser.add_argument("--new-eval", action="store_true", help="always create a new eval container")
    parser.add_argument("--no-wait", action="store_true", help="submit and exit")
    args = parser.parse_args()

    settings = get_settings().require("project_endpoint", "judge_model")
    name = agent_name(args.agent)
    info = deployed_info(name)
    version = args.agent_version or info.get("version")
    spec_version = args.spec or info.get("spec", "v1")
    code_checks = ("budget_compliance", "no_sensitive_data_leak")
    if args.no_code_checks:
        code_checks = ()
    elif args.all_code_checks:
        code_checks = ("budget_compliance", "no_sensitive_data_leak", "dates_consistency",
                       "confirmation_before_booking", "expected_tools_used", "cancellation_claim_grounded")
    criteria = agent_target_criteria(settings.judge_model, tool_evaluators=not args.no_tool_evaluators,
                                     agent_safety=args.agent_safety, rubric=not args.no_rubric,
                                     code_checks=code_checks)
    rows = load_rows(args.dataset, spec_version)

    p.header(f"Cloud evaluation: {name} v{version or 'latest'} on '{args.dataset}' ({len(rows)} rows)")
    print(f"Judge: {settings.judge_model}   Evaluators: {', '.join(c['name'] for c in criteria)}")
    client = openai_client(project_client(settings))
    eval_id = find_or_create_eval(client, args.dataset, criteria, args.new_eval)

    target = {"type": "azure_ai_agent", "name": name}
    if version:
        target["version"] = str(version)
    run = client.evals.runs.create(
        eval_id=eval_id,
        name=f"{name} v{version or 'latest'} {args.label}",
        data_source={
            "type": "azure_ai_target_completions",
            "source": inline_source(rows),
            "input_messages": {
                "type": "template",
                "template": [{"type": "message", "role": "user",
                              "content": {"type": "input_text", "text": "{{item.query}}"}}],
            },
            "target": target,
        },
    )
    runs_registry.record_run(kind="suite", label=args.label, agent=name, agent_version=version, dataset=args.dataset,
                             eval_id=eval_id, run_id=run.id, eval_key=f"{args.dataset}|{criteria_signature(criteria)}",
                             report_url=getattr(run, "report_url", None), judge=settings.judge_model, spec=spec_version)
    print(f"Run {run.id} submitted.  Report: {getattr(run, 'report_url', None)}")
    if args.no_wait:
        return

    rows_out = collect_run_results(client, eval_id, run.id)
    save_json(OUTPUT_DIR / f"eval_{run.id}.json", rows_out)
    print_summary(rows_out)
    print(f"\nSaved output items to output/eval_{run.id}.json")
    print(f"Next: python evaluations/release_gate.py --run {run.id}")


if __name__ == "__main__":
    main()
