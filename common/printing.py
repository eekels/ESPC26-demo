"""Readable console output for on-stage use (colors only when attached to a terminal)."""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Iterable, Sequence

_COLORS = {"green": "32", "red": "31", "yellow": "33", "cyan": "36", "grey": "90", "bold": "1"}


def _use_color() -> bool:
    return sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def color(text: str, name: str) -> str:
    if not _use_color() or name not in _COLORS:
        return text
    return f"\033[{_COLORS[name]}m{text}\033[0m"


def header(title: str) -> None:
    line = "=" * max(60, len(title) + 4)
    print(f"\n{color(line, 'cyan')}\n  {color(title, 'bold')}\n{color(line, 'cyan')}")


def section(title: str) -> None:
    print(f"\n{color('--', 'cyan')} {color(title, 'bold')}")


def ok(message: str) -> None:
    print(f"{color('PASS', 'green')}  {message}")


def fail(message: str) -> None:
    print(f"{color('FAIL', 'red')}  {message}")


def warn(message: str) -> None:
    print(f"{color('WARN', 'yellow')}  {message}")


def info(message: str) -> None:
    print(f"{color('INFO', 'grey')}  {message}")


def mark(passed: bool | None) -> str:
    if passed is None:
        return color("n/a", "grey")
    return color("PASS", "green") if passed else color("FAIL", "red")


def pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def short(text: Any, limit: int = 100) -> str:
    value = " ".join(str(text or "").split())
    return value if len(value) <= limit else value[: limit - 3] + "..."


def table(headers: Sequence[str], rows: Iterable[Sequence[Any]]) -> None:
    """Print an aligned plain-text table (ANSI color codes are ignored for width)."""
    rows = [[str(cell) for cell in row] for row in rows]

    def visible(cell: str) -> int:
        import re

        return len(re.sub(r"\033\[[0-9;]*m", "", cell))

    widths = [visible(h) for h in headers]
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], visible(cell))

    def fmt(row: Sequence[str]) -> str:
        return "  ".join(cell + " " * (widths[i] - visible(cell)) for i, cell in enumerate(row))

    print(color(fmt(list(headers)), "bold"))
    print("  ".join("-" * width for width in widths))
    for row in rows:
        print(fmt(row))


def format_tool_event(event: dict[str, Any]) -> str:
    """One line per tool call: name(args) -> status + a hint of the output."""
    args = event.get("arguments") or {}
    arg_text = ", ".join(f"{key}={value}" for key, value in args.items()) if isinstance(args, dict) else str(args)
    output = event.get("output")
    status = event.get("http_status") or event.get("status") or ""
    error = output.get("error") if isinstance(output, dict) else None
    outcome = color(f"error: {error}", "red") if error else color(str(status or "ok"), "green")
    return f"  -> {event.get('operation')}({short(arg_text, 90)})  {outcome}"


def print_json(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
