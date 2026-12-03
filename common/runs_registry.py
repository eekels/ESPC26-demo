"""Remembers evaluation runs in evaluations/runs.json so later scripts can find them."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from .config import EVAL_DIR

RUNS_FILE = EVAL_DIR / "runs.json"


def load_runs() -> list[dict[str, Any]]:
    if not RUNS_FILE.exists():
        return []
    with open(RUNS_FILE, encoding="utf-8") as handle:
        return json.load(handle)


def record_run(**fields: Any) -> dict[str, Any]:
    entry = {"recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **fields}
    runs = load_runs()
    runs.append(entry)
    with open(RUNS_FILE, "w", encoding="utf-8") as handle:
        json.dump(runs, handle, indent=2)
    return entry


def find_run(run_id: str) -> dict[str, Any] | None:
    return next((run for run in reversed(load_runs()) if run.get("run_id") == run_id), None)


def latest(kind: str | None = None, agent: str | None = None, label: str | None = None) -> dict[str, Any] | None:
    for run in reversed(load_runs()):
        if kind and run.get("kind") != kind:
            continue
        if agent and run.get("agent") != agent:
            continue
        if label and run.get("label") != label:
            continue
        return run
    return None


def resolve(run_ref: str | None, kind: str | None = None, agent: str | None = None) -> dict[str, Any] | None:
    """'latest' (or None) -> newest matching run; 'label:<x>' -> newest run with that label; else a run id."""
    if run_ref in (None, "", "latest"):
        return latest(kind=kind, agent=agent)
    if run_ref.startswith("label:"):
        return latest(kind=kind, agent=agent, label=run_ref.split(":", 1)[1])
    return find_run(run_ref) or {"run_id": run_ref}
