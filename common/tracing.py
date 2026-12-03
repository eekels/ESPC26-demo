"""Optional client-side tracing (OpenTelemetry -> Application Insights).

Server-side traces of prompt agents appear in the portal automatically once Application
Insights is connected to the project; this adds client-side spans around your own calls.
Docs: https://learn.microsoft.com/azure/foundry/observability/how-to/trace-agent-client-side
Content recording is OFF for the prod profile and ON for dev (CONTENT_RECORDING overrides).
"""

from __future__ import annotations

import os
from typing import Any

from .config import Settings


def enable_client_tracing(settings: Settings, project: Any | None = None) -> bool:
    """Instrument the SDK before any OpenAI client is created. Returns True when tracing is active."""
    # Experimental GenAI tracing must be enabled before the instrumentor is imported.
    os.environ["AZURE_EXPERIMENTAL_ENABLE_GENAI_TRACING"] = "true"
    os.environ["OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT"] = "true" if settings.content_recording else "false"
    try:
        from azure.ai.projects.telemetry import AIProjectInstrumentor
        from azure.monitor.opentelemetry import configure_azure_monitor
    except ImportError as exc:
        print(f"Client-side tracing disabled (missing package: {exc.name}).")
        return False

    connection_string = settings.appinsights_connection_string
    if not connection_string and project is not None:
        connection_string = project.telemetry.get_application_insights_connection_string()
    if not connection_string:
        print("Client-side tracing disabled (no APPLICATIONINSIGHTS_CONNECTION_STRING).")
        return False

    # PREVIEW API - verify against https://learn.microsoft.com/azure/foundry/observability/how-to/trace-agent-client-side
    configure_azure_monitor(connection_string=connection_string)
    AIProjectInstrumentor().instrument(enable_content_recording=settings.content_recording)
    mode = "WITH message content" if settings.content_recording else "WITHOUT message content"
    print(f"Client-side tracing ON ({settings.profile} profile, {mode}).")
    return True
