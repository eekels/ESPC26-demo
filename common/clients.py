"""Client factories for Microsoft Foundry (azure-ai-projects 2.x + OpenAI-compatible APIs).

Azure SDK imports are local to the functions so that offline tests can import this module.
Docs: https://learn.microsoft.com/azure/foundry/agents/quickstarts/prompt-agent
"""

from __future__ import annotations

from typing import Any

from .config import Settings

PORTAL_URL = "https://ai.azure.com"
EVALUATIONS_PREVIEW_HEADERS = {"Foundry-Features": "Evaluations=V1Preview"}


def project_client(settings: Settings, allow_preview: bool = False) -> Any:
    """AIProjectClient on the project endpoint, authenticated with Entra ID (az login)."""
    from azure.ai.projects import AIProjectClient
    from azure.identity import DefaultAzureCredential

    settings.require("project_endpoint")
    kwargs: dict[str, Any] = {"endpoint": settings.project_endpoint, "credential": DefaultAzureCredential()}
    if allow_preview:
        # Preview features exposed through stable methods need this opt-in (azure-ai-projects >= 2.0.0).
        kwargs["allow_preview"] = True
    return AIProjectClient(**kwargs)


def openai_client(project: Any) -> Any:
    """Authenticated OpenAI client for Responses, Conversations and Evals on the project endpoint."""
    return project.get_openai_client()


def agent_reference(name: str, version: str | int | None = None) -> dict[str, Any]:
    """Body fragment that routes a Responses call to a Foundry agent (optionally a pinned version)."""
    reference: dict[str, Any] = {"type": "agent_reference", "name": name}
    if version not in (None, ""):
        reference["version"] = str(version)
    return reference


def evaluators_ops(project: Any) -> Any:
    """Evaluator catalog operations.

    Evaluator lifecycle APIs are GA on `.evaluators` since azure-ai-projects 2.8.0; the
    Learn pages still show `.beta.evaluators`, so support both.
    """
    ops = getattr(project, "evaluators", None)
    if ops is not None and hasattr(ops, "create_version"):
        return ops
    return project.beta.evaluators


def datasets_generation_ops(project: Any) -> Any:
    """Data generation jobs (traces -> dataset): `.datasets` since 2.8.0, `.beta.datasets` before."""
    ops = getattr(project, "datasets", None)
    if ops is not None and hasattr(ops, "begin_create_generation_job"):
        return ops
    return project.beta.datasets


def print_portal_hint(*steps: str) -> None:
    path = " > ".join(steps)
    print(f"Portal: {PORTAL_URL}  ->  {path}")
