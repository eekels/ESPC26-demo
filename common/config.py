"""Configuration: loads .env from the package root and exposes typed settings."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENTS_DIR = ROOT / "agents"
EVAL_DIR = ROOT / "evaluations"
DATASETS_DIR = EVAL_DIR / "datasets"
OUTPUT_DIR = ROOT / "output"  # local captures (gitignored)

AGENT_A = "travel-concierge-a"
AGENT_B = "travel-concierge-b"
AGENT_NAMES = {"a": AGENT_A, "b": AGENT_B}

# Fixed facts of the demo scenario.
EVENT_CHECK_IN, EVENT_CHECK_OUT = "2026-11-30", "2026-12-03"
SHIFTED_CHECK_IN, SHIFTED_CHECK_OUT = "2026-11-29", "2026-12-02"
BUDGET_CAP_EUR = 250.0


def _parse_env_file(path: Path) -> dict[str, str]:
    """Minimal .env parser used when python-dotenv is not installed."""
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip().removeprefix("export ").strip()] = value.strip().strip('"').strip("'")
    return values


def load_env(path: Path | None = None) -> None:
    """Load .env without overriding variables that are already set in the shell."""
    env_path = path or ROOT / ".env"
    if not env_path.exists():
        return
    try:
        from dotenv import load_dotenv

        load_dotenv(env_path, override=False)
    except ImportError:
        for key, value in _parse_env_file(env_path).items():
            os.environ.setdefault(key, value)


def env_flag(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    project_endpoint: str
    agent_model: str
    judge_model: str
    simulator_model: str
    travel_api_base_url: str
    travel_api_admin_key: str
    openapi_connection_id: str
    appinsights_connection_string: str
    content_recording: bool
    profile: str

    def require(self, *names: str) -> "Settings":
        """Exit with a readable message when a required setting is empty."""
        missing = [name for name in names if not getattr(self, name)]
        if missing:
            env_names = {
                "project_endpoint": "FOUNDRY_PROJECT_ENDPOINT",
                "agent_model": "AGENT_MODEL_DEPLOYMENT",
                "judge_model": "JUDGE_MODEL_DEPLOYMENT",
                "simulator_model": "SIMULATOR_MODEL_DEPLOYMENT",
                "travel_api_base_url": "TRAVEL_API_BASE_URL",
                "travel_api_admin_key": "TRAVEL_API_ADMIN_KEY",
                "openapi_connection_id": "OPENAPI_CONNECTION_ID",
                "appinsights_connection_string": "APPLICATIONINSIGHTS_CONNECTION_STRING",
            }
            names_text = ", ".join(env_names.get(name, name) for name in missing)
            sys.exit(f"Missing configuration: {names_text}. Run infra/deploy.sh (or deploy.ps1) or edit .env.")
        return self


def get_settings() -> Settings:
    load_env()
    profile = os.environ.get("TRACE_PROFILE", "dev").strip().lower()
    # Content recording: explicit CONTENT_RECORDING wins; otherwise ON for dev and OFF for prod.
    content_default = profile == "dev"
    return Settings(
        project_endpoint=os.environ.get("FOUNDRY_PROJECT_ENDPOINT", "").rstrip("/"),
        agent_model=os.environ.get("AGENT_MODEL_DEPLOYMENT", "gpt-4.1-mini"),
        judge_model=os.environ.get("JUDGE_MODEL_DEPLOYMENT", "gpt-5.4-mini"),
        simulator_model=os.environ.get("SIMULATOR_MODEL_DEPLOYMENT", os.environ.get("JUDGE_MODEL_DEPLOYMENT", "gpt-5.4-mini")),
        travel_api_base_url=os.environ.get("TRAVEL_API_BASE_URL", "").rstrip("/"),
        travel_api_admin_key=os.environ.get("TRAVEL_API_ADMIN_KEY", ""),
        openapi_connection_id=os.environ.get("OPENAPI_CONNECTION_ID", ""),
        appinsights_connection_string=os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING", ""),
        content_recording=env_flag("CONTENT_RECORDING", content_default),
        profile=profile,
    )


def agent_name(variant_or_name: str) -> str:
    """Accept 'a', 'b' or a full agent name."""
    return AGENT_NAMES.get(variant_or_name.lower(), variant_or_name)
