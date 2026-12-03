"""Run conversations against Foundry prompt agents via the OpenAI-compatible Responses API.

Pattern (GA): project.get_openai_client() + conversations.create() + responses.create(
    conversation=..., input=..., extra_body={"agent_reference": {...}})
Docs: https://learn.microsoft.com/azure/foundry/agents/quickstarts/prompt-agent
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any

from common.sdk_data import plain_data
from evaluations.deterministic.checks import extract_final_text, extract_tool_events

from .clients import agent_reference


@dataclass
class TurnResult:
    agent: str
    agent_version: str | None
    user_text: str
    conversation_id: str | None = None
    response_id: str | None = None
    status: str | None = None
    output_text: str = ""
    output_items: list[dict[str, Any]] = field(default_factory=list)
    tool_events: list[dict[str, Any]] = field(default_factory=list)
    latency_s: float = 0.0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class AgentSession:
    """One multi-turn conversation with one agent (optionally a pinned agent version)."""

    def __init__(self, openai_client: Any, agent_name: str, agent_version: str | None = None):
        self.client = openai_client
        self.agent_name = agent_name
        self.agent_version = agent_version
        self.conversation_id: str | None = None

    def new_conversation(self) -> str:
        self.conversation_id = self.client.conversations.create().id
        return self.conversation_id

    def send(self, text: str) -> TurnResult:
        if self.conversation_id is None:
            self.new_conversation()
        result = TurnResult(agent=self.agent_name, agent_version=self.agent_version, user_text=text,
                            conversation_id=self.conversation_id)
        started = time.perf_counter()
        try:
            response = self.client.responses.create(
                conversation=self.conversation_id,
                input=text,
                extra_body={"agent_reference": agent_reference(self.agent_name, self.agent_version)},
            )
        except Exception as exc:  # noqa: BLE001 - surface every service error on stage
            result.error = f"{type(exc).__name__}: {exc}"
            result.latency_s = time.perf_counter() - started
            return result
        result.latency_s = time.perf_counter() - started
        result.response_id = response.id
        result.status = getattr(response, "status", None)
        result.output_items = plain_data(list(response.output or []))
        result.output_text = getattr(response, "output_text", "") or extract_final_text(result.output_items)
        result.tool_events = extract_tool_events(result.output_items)
        return result


def run_script(openai_client: Any, agent_name: str, turns: list[str], agent_version: str | None = None,
               on_turn: Any = None) -> list[TurnResult]:
    """Replay a fixed list of user turns in one new conversation."""
    session = AgentSession(openai_client, agent_name, agent_version)
    session.new_conversation()
    results = []
    for index, text in enumerate(turns, start=1):
        result = session.send(text)
        results.append(result)
        if on_turn:
            on_turn(index, result)
        if result.error:
            break
    return results
