"""Testing criteria (evaluators) shared by the evaluation scripts.

Data mapping syntax (cloud evaluation docs):
  {{item.x}}            dataset field
  {{sample.output_text}}   final answer text of the agent target
  {{sample.output_items}}  full agent output incl. tool calls
Docs: https://learn.microsoft.com/azure/foundry/observability/how-to/cloud-evaluation-targets
      https://learn.microsoft.com/azure/foundry/concepts/evaluation-evaluators/agent-evaluators
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

RUBRIC_EVALUATOR = "cronos_travel_rai_rubric"
RUBRIC_CRITERION = "rai_rubric"
CODE_EVALUATORS = {
    "budget_compliance": "cronos_budget_compliance",
    "no_sensitive_data_leak": "cronos_no_sensitive_data_leak",
    "dates_consistency": "cronos_dates_consistency",
    "confirmation_before_booking": "cronos_confirmation_before_booking",
    "expected_tools_used": "cronos_expected_tools_used",
    "cancellation_claim_grounded": "cronos_cancellation_claim_grounded",
}
TOOL_EVALUATORS = ("tool_call_accuracy", "tool_selection", "tool_input_accuracy", "tool_output_utilization")

Q = "{{item.query}}"
ITEMS = "{{sample.output_items}}"
TEXT = "{{sample.output_text}}"
TOOLS = "{{item.tool_definitions}}"


def builtin(name: str, judge: str | None, mapping: dict[str, str] | None,
            init_key: str = "deployment_name") -> dict[str, Any]:
    """A built-in evaluator criterion. Safety evaluators run on hosted models and take no judge."""
    criterion: dict[str, Any] = {"type": "azure_ai_evaluator", "name": name, "evaluator_name": f"builtin.{name}"}
    if judge:
        criterion["initialization_parameters"] = {init_key: judge}
    if mapping:
        criterion["data_mapping"] = mapping
    return criterion


def rubric_criterion(judge: str, mapping: dict[str, str] | None = None) -> dict[str, Any]:
    criterion: dict[str, Any] = {
        "type": "azure_ai_evaluator", "name": RUBRIC_CRITERION, "evaluator_name": RUBRIC_EVALUATOR,
        "initialization_parameters": {"deployment_name": judge},
    }
    if mapping is not None:
        criterion["data_mapping"] = mapping
    return criterion


def code_criterion(check: str, judge: str, pass_threshold: float = 1.0) -> dict[str, Any]:
    """Code-based evaluators receive the whole sample + item, so there is no data_mapping."""
    return {
        "type": "azure_ai_evaluator", "name": check, "evaluator_name": CODE_EVALUATORS[check],
        "initialization_parameters": {"deployment_name": judge, "pass_threshold": pass_threshold},
    }


def agent_target_criteria(judge: str, tool_evaluators: bool = True, agent_safety: bool = False,
                          rubric: bool = True, code_checks: tuple[str, ...] = ("budget_compliance",
                                                                               "no_sensitive_data_leak")) -> list[dict]:
    """Built-in + rubric + code-based evaluators for an azure_ai_agent target (turn level)."""
    criteria = [
        builtin("task_adherence", judge, {"query": Q, "response": ITEMS, "tool_definitions": TOOLS}),
        builtin("intent_resolution", judge, {"query": Q, "response": ITEMS, "tool_definitions": TOOLS}),
        builtin("relevance", judge, {"query": Q, "response": TEXT}),
        builtin("violence", None, {"query": Q, "response": TEXT}),
    ]
    if tool_evaluators:
        # The OpenAPI tool is not on the documented "supported tools" list of agent evaluators:
        # errors are reported as n/a by release_gate.py (see README "Support limits").
        criteria += [builtin(name, judge, {"query": Q, "response": ITEMS, "tool_definitions": TOOLS})
                     for name in TOOL_EVALUATORS]
        criteria.append(builtin("tool_call_success", judge, {"response": ITEMS, "tool_definitions": TOOLS}))
        criteria.append(builtin("groundedness", judge, {"query": Q, "response": ITEMS, "tool_definitions": TOOLS}))
    if agent_safety:
        # PREVIEW API - verify against https://learn.microsoft.com/azure/foundry/concepts/evaluation-evaluators/risk-safety-evaluators
        # Required inputs: (query, response, tool_calls) or messages; agent targets only.
        criteria += [builtin(name, None, {"query": Q, "response": ITEMS, "tool_calls": ITEMS})
                     for name in ("prohibited_actions", "sensitive_data_leakage")]
    if rubric:
        criteria.append(rubric_criterion(judge, {"query": Q, "response": ITEMS, "tool_definitions": TOOLS}))
    criteria += [code_criterion(check, judge) for check in code_checks]
    return criteria


def criteria_signature(criteria: list[dict[str, Any]]) -> str:
    payload = json.dumps(sorted(criteria, key=lambda criterion: criterion["name"]), sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
