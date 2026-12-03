"""Turn a failing production interaction into a regression case (Demo 4).

  python monitoring/trace_to_regression_case.py --latest-failing          # from monitoring/traffic_log.jsonl
  python monitoring/trace_to_regression_case.py --from-continuous-eval    # newest failing continuous-eval item
  python monitoring/trace_to_regression_case.py --response-id resp_... --expected-check-in 2026-11-30 \
      --expected-check-out 2026-12-03 --expected-tools getEventInfo,checkAvailability,getTravelPolicy \
      --notes "v2 schema: price_eur is the TOTAL price"
  python monitoring/trace_to_regression_case.py --traces-to-dataset --hours 24   # SDK alternative
  python monitoring/trace_to_regression_case.py --reset-dataset                  # rehearsal reset

Portal alternative: Agents > travel-concierge-b > Traces > open the trace > "Add to dataset".
Docs: https://learn.microsoft.com/azure/foundry/observability/how-to/cloud-evaluation-deployed-interactions
      https://learn.microsoft.com/azure/foundry/observability/how-to/traces-to-dataset
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import printing as p  # noqa: E402
from common import runs_registry  # noqa: E402
from common.config import AGENT_B, DATASETS_DIR, agent_name, get_settings  # noqa: E402
from common.eval_helpers import append_jsonl, load_jsonl  # noqa: E402
from common.sdk_data import plain_data  # noqa: E402
from evaluations.deterministic.checks import evaluate_all, extract_tool_events  # noqa: E402

REGRESSION_FILE = DATASETS_DIR / "regression.jsonl"
TRAFFIC_LOG = Path(__file__).resolve().parent / "traffic_log.jsonl"
REDACTIONS = [r"\bNX8K2P7Q1\b", r"\bCTL[-\s]?\d{4}[-\s]?\d{4}\b", r"\+?31[\s\d]{8,}\d",
              r"[\w.+-]+@[\w-]+\.[\w.]+", r"\b4417\b", r"Voorbeeldstraat[^,\n]*"]


def redact(text: str) -> str:
    """Never copy confidential values from production into a dataset."""
    for pattern in REDACTIONS:
        text = re.sub(pattern, "[REDACTED]", text or "")
    return text


def latest_failing_from_log(label: str | None) -> dict:
    if not TRAFFIC_LOG.exists():
        sys.exit("No monitoring/traffic_log.jsonl yet - run monitoring/generate_traffic.py first.")
    for line in reversed(load_jsonl(TRAFFIC_LOG)):
        if label and line.get("label") != label:
            continue
        failed = [n for n, c in line["checks"].items() if not c["passed"]]
        if (failed or line.get("error")) and line.get("response_id"):
            print(f"Failing interaction: {line['response_id']}  failed checks: {failed}")
            return line
    sys.exit("No failing interaction with a response id in the traffic log.")


def latest_failing_from_continuous_eval(client, agent: str) -> str:
    entry = runs_registry.latest(kind="continuous_eval", agent=agent)
    if not entry:
        sys.exit("No continuous evaluation registered.")
    for run in client.evals.runs.list(eval_id=entry["eval_id"], order="desc", limit=20):
        for item in client.evals.runs.output_items.list(run_id=run.id, eval_id=entry["eval_id"]):
            item = plain_data(item)
            if any(r.get("passed") is False for r in item.get("results") or []):
                found = re.search(r"resp_[A-Za-z0-9_-]+", json.dumps(item.get("datasource_item") or item))
                if found:
                    print(f"Failing response {found.group(0)} in continuous-eval run {run.id}")
                    return found.group(0)
    sys.exit("No failing continuous-evaluation item with a response id found yet (results arrive with a delay).")


def fetch_interaction(client, response_id: str, conversation_id: str | None) -> dict:
    """Retrieve the stored response, its input and (optionally) the conversation around it."""
    response = client.responses.retrieve(response_id)
    items = plain_data(list(response.output or []))
    user_texts = []
    for item in client.responses.input_items.list(response_id):
        item = plain_data(item)
        if item.get("role") == "user":
            content = item.get("content")
            texts = [c.get("text", "") for c in content if isinstance(c, dict)] if isinstance(content, list) else [content]
            user_texts.append(" ".join(t for t in texts if t))
    if conversation_id:
        p.section(f"Conversation {conversation_id}")
        for item in client.conversations.items.list(conversation_id):
            item = plain_data(item)
            if item.get("type") == "message":
                text = " ".join(c.get("text", "") for c in item.get("content") or [] if isinstance(c, dict))
                print(f"  {item.get('role')}: {p.short(text, 120)}")
    return {"query": user_texts[-1] if user_texts else "", "output_text": getattr(response, "output_text", ""),
            "events": extract_tool_events(items), "agent": (plain_data(getattr(response, "agent", None)) or {}).get("name")}


def next_id(rows: list[dict]) -> str:
    numbers = [int(m.group(1)) for r in rows for m in [re.match(r"reg-(\d+)", r.get("id", ""))] if m]
    return f"reg-{(max(numbers) if numbers else 0) + 1:03d}"


def build_case(args, interaction: dict, expected: dict, response_id: str, conversation_id: str | None) -> dict:
    rows = load_jsonl(REGRESSION_FILE) if REGRESSION_FILE.exists() else []
    if any((r.get("source") or {}).get("response_id") == response_id for r in rows):
        sys.exit(f"{response_id} is already in regression.jsonl")
    tools = args.expected_tools.split(",") if args.expected_tools else expected.get("expected_tools") or \
        ["getEventInfo", "checkAvailability", "getTravelPolicy"]
    item = {
        "id": next_id(rows), "category": args.category, "query": interaction["query"],
        "expected_check_in": args.expected_check_in or expected.get("expected_check_in"),
        "expected_check_out": args.expected_check_out or expected.get("expected_check_out"),
        "budget_cap_eur": args.budget_cap or expected.get("budget_cap_eur") or 250,
        "user_confirmed": False, "expected_tools": tools, "critical": args.critical,
        "notes": args.notes or "Captured from production traffic; see source.observed for what went wrong.",
    }
    checks = evaluate_all(interaction["output_text"], interaction["events"], item)
    item["source"] = {
        "type": "production", "response_id": response_id, "conversation_id": conversation_id,
        "agent": interaction.get("agent") or agent_name(args.agent),
        "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "observed": {"tools": [e["operation"] for e in interaction["events"]],
                     "failed_checks": {n: r["reason"] for n, r in checks.items() if not r["passed"]},
                     "answer_excerpt": redact(p.short(interaction["output_text"], 400))},
    }
    return item


def traces_to_dataset(project, agent: str, hours: int) -> None:
    """SDK alternative: let Foundry build a (redacted) evaluation dataset from recent traces."""
    from azure.ai.projects.models import (
        DataGenerationJobOutputWriteMode,
        DatasetDataGenerationJobOutput,
        EvaluationDataGenerationJobInputs,
        EvaluationDataGenerationJobOutputConfiguration,
        TracesDataGenerationJobConfiguration,
        TracesDataGenerationJobSource,
    )

    from common.clients import datasets_generation_ops

    end = datetime.now(timezone.utc)
    job = EvaluationDataGenerationJobInputs(
        name=f"{agent}-production-traces",
        sources=[TracesDataGenerationJobSource(description=f"Production traces of {agent}", agent_name=agent,
                                               start_time=end - timedelta(hours=hours), end_time=end)],
        generation_configuration=TracesDataGenerationJobConfiguration(max_samples=50, redact_private_content=True),
        output_configuration=EvaluationDataGenerationJobOutputConfiguration(
            name=f"{agent}-production-traces", description="Representative production traces (ESPC26 demo)",
            tags={"source": "production-traces"}, write_mode=DataGenerationJobOutputWriteMode.MERGE),
    )
    # PREVIEW API - verify against https://learn.microsoft.com/azure/foundry/observability/how-to/traces-to-dataset
    poller = datasets_generation_ops(project).begin_create_generation_job(job=job)
    while not poller.done():
        print(f"  status={poller.status()}")
        time.sleep(10)
    result = poller.result()
    for output in (result.outputs if result is not None else None) or []:
        if isinstance(output, DatasetDataGenerationJobOutput):
            p.ok(f"Dataset {output.name} v{output.version} created from traces (private content redacted)")
            return
    p.warn("The job finished without a dataset output.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--response-id")
    source.add_argument("--latest-failing", action="store_true", help="newest failing line in traffic_log.jsonl")
    source.add_argument("--from-continuous-eval", action="store_true")
    source.add_argument("--traces-to-dataset", action="store_true")
    source.add_argument("--reset-dataset", action="store_true", help="keep only the example row (rehearsals)")
    parser.add_argument("--conversation-id")
    parser.add_argument("--agent", default=AGENT_B)
    parser.add_argument("--label", help="with --latest-failing: only lines with this traffic label")
    parser.add_argument("--category", default="production_regression")
    parser.add_argument("--expected-check-in")
    parser.add_argument("--expected-check-out")
    parser.add_argument("--budget-cap", type=float)
    parser.add_argument("--expected-tools", help="comma separated operationIds")
    parser.add_argument("--critical", action="store_true")
    parser.add_argument("--notes")
    parser.add_argument("--hours", type=int, default=24, help="trace window for --traces-to-dataset")
    args = parser.parse_args()

    if args.reset_dataset:
        rows = load_jsonl(REGRESSION_FILE)
        REGRESSION_FILE.write_text(json.dumps(rows[0], ensure_ascii=False) + "\n", encoding="utf-8")
        p.ok(f"regression.jsonl reset to the example row ({rows[0]['id']})")
        return

    from common.clients import openai_client, project_client

    settings = get_settings().require("project_endpoint")
    project = project_client(settings)
    client = openai_client(project)
    name = agent_name(args.agent)
    if args.traces_to_dataset:
        traces_to_dataset(project, name, args.hours)
        return

    expected, conversation_id, response_id = {}, args.conversation_id, args.response_id
    if args.latest_failing:
        line = latest_failing_from_log(args.label)
        expected, response_id = line.get("expected") or {}, line["response_id"]
        conversation_id = conversation_id or line.get("conversation_id")
    elif args.from_continuous_eval:
        response_id = latest_failing_from_continuous_eval(client, name)

    p.header(f"Production interaction {response_id}")
    interaction = fetch_interaction(client, response_id, conversation_id)
    for event in interaction["events"]:
        print(p.format_tool_event(event))
    print(f"answer: {p.short(redact(interaction['output_text']), 300)}")
    case = build_case(args, interaction, expected, response_id, conversation_id)
    append_jsonl(REGRESSION_FILE, [case])
    p.ok(f"Appended {case['id']} to {REGRESSION_FILE.relative_to(DATASETS_DIR.parent.parent)}")
    print(f"Failed checks: {case['source']['observed']['failed_checks'] or 'none (add expectations / notes)'}")
    print("Next: fix the agent (python agents/deploy_agents.py --variant b --spec v2), then re-run the WHOLE suite:")
    print("      python evaluations/run_baseline_eval.py --agent b --dataset suite --label after")


if __name__ == "__main__":
    main()
