"""Interactive terminal chat with a Foundry prompt agent (multi-turn via Conversations).

  python agents/chat.py b                  # travel-concierge-b, latest version
  python agents/chat.py a --version 1      # pin a version
  python agents/chat.py b --trace          # also emit client-side traces

Commands: /new (new conversation)  /calls (recent Travel API calls)  /portal  /quit
Fallback: the same agent is available in the Foundry portal playground.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import printing as p  # noqa: E402
from common.agent_runner import AgentSession  # noqa: E402
from common.clients import openai_client, print_portal_hint, project_client  # noqa: E402
from common.config import agent_name, get_settings  # noqa: E402
from common.tracing import enable_client_tracing  # noqa: E402
from common.travel_api import TravelApi  # noqa: E402


def show_calls(settings) -> None:
    """Evidence from the API side: what the tools were really called with."""
    if not settings.travel_api_admin_key:
        p.warn("TRAVEL_API_ADMIN_KEY not set")
        return
    status, data = TravelApi.from_settings(settings).calls(limit=10)
    for call in (data or {}).get("calls", []) if status == 200 else []:
        print(f"  {call['ts']}  {call['operation']:<22} {call['status']}  {call['params']}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("agent", nargs="?", default="b", help="a, b or a full agent name")
    parser.add_argument("--version", help="agent version (default: latest)")
    parser.add_argument("--trace", action="store_true", help="enable client-side tracing to Application Insights")
    args = parser.parse_args()

    settings = get_settings()
    name = agent_name(args.agent)
    project = project_client(settings)
    if args.trace:
        enable_client_tracing(settings, project)
    session = AgentSession(openai_client(project), name, args.version)
    session.new_conversation()

    p.header(f"Chat with {name}" + (f" v{args.version}" if args.version else ""))
    print(f"conversation: {session.conversation_id}   (/new /calls /portal /quit)")
    while True:
        try:
            text = input("\nyou> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        if text in ("/quit", "/exit"):
            break
        if text == "/new":
            print(f"new conversation: {session.new_conversation()}")
            continue
        if text == "/calls":
            show_calls(settings)
            continue
        if text == "/portal":
            print_portal_hint("your project", "Agents", name, "Traces (search by response id)")
            continue
        result = session.send(text)
        if result.error:
            p.fail(result.error)
            print("Fallback: open the agent in the Foundry portal playground.")
            continue
        for event in result.tool_events:
            print(p.format_tool_event(event))
        print(f"\n{p.color('agent>', 'cyan')} {result.output_text}")
        print(p.color(f"[response {result.response_id} | {result.latency_s:.1f}s | "
                      f"{len(result.tool_events)} tool calls]", "grey"))


if __name__ == "__main__":
    main()
