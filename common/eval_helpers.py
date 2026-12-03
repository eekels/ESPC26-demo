"""Helpers around the OpenAI-compatible Evals API on the Foundry project endpoint.

Docs: https://learn.microsoft.com/azure/foundry/observability/how-to/cloud-evaluation
      https://learn.microsoft.com/azure/foundry/observability/how-to/cloud-evaluation-results
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Iterable

from .sdk_data import plain_data

TERMINAL_STATES = {"completed", "failed", "canceled", "cancelled"}


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def append_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    with open(path, "a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def inline_source(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Inline dataset rows: {"type": "file_content", "content": [{"item": row}, ...]}."""
    return {"type": "file_content", "content": [{"item": row} for row in rows]}


def wait_for_run(client: Any, eval_id: str, run_id: str, poll_seconds: int = 15,
                 timeout_seconds: int = 3600) -> Any:
    """Poll evals.runs.retrieve until the run reaches a terminal state."""
    started = time.time()
    last = None
    while True:
        run = client.evals.runs.retrieve(run_id=run_id, eval_id=eval_id)
        counts = plain_data(getattr(run, "result_counts", None)) or {}
        status_line = f"  status={run.status}  counts={counts}"
        if status_line != last:
            print(status_line, flush=True)
            last = status_line
        if run.status in TERMINAL_STATES:
            return run
        if time.time() - started > timeout_seconds:
            print("  Timed out waiting; the run continues in the cloud.")
            return run
        time.sleep(poll_seconds)


def list_output_items(client: Any, eval_id: str, run_id: str) -> list[dict[str, Any]]:
    """All output items of a run as plain dicts (the SDK pager follows next pages)."""
    return [plain_data(item) for item in client.evals.runs.output_items.list(run_id=run_id, eval_id=eval_id)]


def _result_passed(result: dict[str, Any]) -> bool | None:
    """True/False, or None when the evaluator errored or was not applicable."""
    if result.get("error") or str(result.get("status", "")).lower() in {"error", "failed_to_evaluate"}:
        return None
    if isinstance(result.get("passed"), bool):
        return result["passed"]
    label = str(result.get("label", "")).lower()
    if label in {"pass", "passed", "true"}:
        return True
    if label in {"fail", "failed", "false"}:
        return False
    return None


def _nested_reason(result: dict[str, Any]) -> str | None:
    sample = result.get("sample")
    return sample.get("reason") if isinstance(sample, dict) else None


def normalize_output_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per dataset item: {id, category, critical, item, results{name: {...}}, output_text}."""
    rows = []
    for raw in items:
        item = raw.get("datasource_item") or {}
        if isinstance(item.get("item"), dict):
            item = item["item"]
        results = {}
        for result in raw.get("results") or []:
            name = result.get("name") or result.get("metric") or "unknown"
            results[name] = {
                "passed": _result_passed(result),
                "score": result.get("score"),
                "label": result.get("label"),
                "reason": result.get("reason") or _nested_reason(result),
                "error": result.get("error"),
            }
        sample = raw.get("sample") or {}
        rows.append({
            "output_item_id": raw.get("id"),
            "id": item.get("id") or str(raw.get("datasource_item_id")),
            "category": item.get("category", "uncategorized"),
            "critical": bool(item.get("critical")),
            "item": item,
            "results": results,
            "output_text": sample.get("output_text") if isinstance(sample, dict) else None,
            "sample": sample,
        })
    return rows


def pass_rates(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per evaluator: passed / evaluated / errors / pass_rate (errors excluded from the denominator)."""
    stats: dict[str, dict[str, Any]] = {}
    for row in rows:
        for name, result in row["results"].items():
            entry = stats.setdefault(name, {"passed": 0, "evaluated": 0, "errors": 0})
            if result["passed"] is None:
                entry["errors"] += 1
            else:
                entry["evaluated"] += 1
                entry["passed"] += int(result["passed"])
    for entry in stats.values():
        entry["pass_rate"] = entry["passed"] / entry["evaluated"] if entry["evaluated"] else None
    return stats


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False, default=str)
