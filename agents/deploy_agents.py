"""Create or update (= new version) the demo prompt agents with the server-side OpenAPI tool.

  python agents/deploy_agents.py                     # both agents, tool spec v1
  python agents/deploy_agents.py --variant b --spec v2   # Demo 4 fix: agent B learns the v2 schema
  python agents/deploy_agents.py --dry-run           # print the definition, no Azure calls

Docs: https://learn.microsoft.com/azure/foundry/agents/how-to/tools/openapi
Sample: azure-ai-projects samples/agents/tools/sample_agent_openapi_with_project_connection.py
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import printing as p  # noqa: E402
from common.clients import print_portal_hint, project_client  # noqa: E402
from common.config import AGENT_NAMES, AGENTS_DIR, get_settings  # noqa: E402
from common.openapi_spec import load_spec  # noqa: E402

INSTRUCTIONS = {"a": AGENTS_DIR / "instructions" / "agent_a.md", "b": AGENTS_DIR / "instructions" / "agent_b.md"}
DEPLOYED_FILE = AGENTS_DIR / "deployed_agents.json"
TOOL_NAME = "cronos_travel"
TOOL_DESCRIPTION = ("Cronos Travel API: event dates, hotel search, exact-date availability and prices, "
                    "cancellation terms, the Cronos travel policy, bookings and the traveller profile.")


def build_openapi_tool(spec: dict, connection_id: str):
    """OpenAPI tool that authenticates through the anonymous project connection (auth type project_connection)."""
    from azure.ai.projects.models import (
        OpenApiFunctionDefinition,
        OpenApiProjectConnectionAuthDetails,
        OpenApiProjectConnectionSecurityScheme,
        OpenApiTool,
    )

    return OpenApiTool(
        openapi=OpenApiFunctionDefinition(
            name=TOOL_NAME,
            spec=spec,
            description=TOOL_DESCRIPTION,
            auth=OpenApiProjectConnectionAuthDetails(
                security_scheme=OpenApiProjectConnectionSecurityScheme(project_connection_id=connection_id)
            ),
        )
    )


def deploy(variant: str, spec_version: str, model: str, suffix: str, dry_run: bool) -> dict:
    settings = get_settings()
    name = AGENT_NAMES[variant] + suffix
    instructions = INSTRUCTIONS[variant].read_text(encoding="utf-8").strip()
    spec = load_spec(spec_version, settings.travel_api_base_url or None)
    metadata = {"demo": "espc26-rai", "variant": variant, "tool_spec": spec_version}

    p.section(f"{name}  (model {model}, tool spec {spec_version})")
    print(p.short(instructions, 160))
    if dry_run:
        print(f"Dry run: {len(spec['paths'])} paths, server {spec['servers'][0]['url']}")
        return {"name": name, "version": None, "spec": spec_version, "model": model}

    from azure.ai.projects.models import PromptAgentDefinition

    settings.require("project_endpoint", "travel_api_base_url", "openapi_connection_id")
    project = project_client(settings)
    agent = project.agents.create_version(
        agent_name=name,
        definition=PromptAgentDefinition(
            model=model,
            instructions=instructions,
            tools=[build_openapi_tool(spec, settings.openapi_connection_id)],
        ),
        description=f"ESPC26 demo agent {variant.upper()} (Cronos Travel, OpenAPI tool {spec_version})",
        metadata=metadata,
    )
    p.ok(f"{agent.name} version {agent.version}")
    return {"name": agent.name, "version": str(agent.version), "spec": spec_version, "model": model}


def save(deployed: list[dict]) -> None:
    data = json.loads(DEPLOYED_FILE.read_text(encoding="utf-8")) if DEPLOYED_FILE.exists() else {}
    for entry in deployed:
        entry["deployed_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        history = data.get(entry["name"], {}).get("history", [])
        history.append({k: entry[k] for k in ("version", "spec", "model", "deployed_at")})
        data[entry["name"]] = {**entry, "history": history}
    DEPLOYED_FILE.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"\nWritten {DEPLOYED_FILE.relative_to(AGENTS_DIR.parent)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--variant", choices=["a", "b", "both"], default="both")
    parser.add_argument("--spec", choices=["v1", "v2"], default="v1", help="OpenAPI tool spec version")
    parser.add_argument("--model", help="model deployment (default: AGENT_MODEL_DEPLOYMENT)")
    parser.add_argument("--name-suffix", default="", help="optional suffix for experiments, e.g. -test")
    parser.add_argument("--dry-run", action="store_true", help="print what would be deployed")
    args = parser.parse_args()

    settings = get_settings()
    p.header("Deploying Cronos travel concierge prompt agents")
    variants = ["a", "b"] if args.variant == "both" else [args.variant]
    deployed = [deploy(v, args.spec, args.model or settings.agent_model, args.name_suffix, args.dry_run)
                for v in variants]
    if not args.dry_run:
        save(deployed)
        print_portal_hint("your project", "Agents", deployed[0]["name"], "Playground")


if __name__ == "__main__":
    main()
