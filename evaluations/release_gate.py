"""Release gate: pass rates per evaluator vs. evaluations/gates.yaml; exit code 1 on failure.

  python evaluations/release_gate.py                         # latest run in evaluations/runs.json
  python evaluations/release_gate.py --run <run_id> --baseline label:production
  python evaluations/release_gate.py --from-file output/eval_<run_id>.json   # offline / CI artefact

Results doc: https://learn.microsoft.com/azure/foundry/observability/how-to/cloud-evaluation-results
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import yaml  # noqa: E402

from common import printing as p  # noqa: E402
from common import runs_registry  # noqa: E402
from common.config import EVAL_DIR, OUTPUT_DIR, get_settings  # noqa: E402
from common.eval_helpers import pass_rates  # noqa: E402

Rows = list[dict[str, Any]]


def load_rows(run_ref: str | None, from_file: str | None, refresh: bool = False,
              eval_id: str | None = None) -> tuple[Rows, str]:
    """Normalized output items from a file, the local cache, or the Evals API."""
    if from_file:
        return json.loads(Path(from_file).read_text(encoding="utf-8")), from_file
    run = runs_registry.resolve(run_ref, kind="suite")
    if run and eval_id:
        run = {**run, "eval_id": eval_id}
    if not run or not run.get("run_id"):
        sys.exit("No run found. Run evaluations/run_baseline_eval.py first or pass --run / --from-file.")
    cache = OUTPUT_DIR / f"eval_{run['run_id']}.json"
    if cache.exists() and not refresh:
        return json.loads(cache.read_text(encoding="utf-8")), f"{run['run_id']} (cached)"
    if not run.get("eval_id"):
        sys.exit(f"Unknown eval id for run {run['run_id']}; pass --eval-id / --baseline-eval-id or use --from-file.")
    from common.clients import openai_client, project_client
    from common.eval_helpers import list_output_items, normalize_output_items, save_json

    client = openai_client(project_client(get_settings()))
    rows = normalize_output_items(list_output_items(client, run["eval_id"], run["run_id"]))
    save_json(cache, rows)
    return rows, run["run_id"]


def gate_min_pass_rate(gate: dict, rows: Rows, stats: dict) -> tuple[str, str, str]:
    name = gate["evaluators"][0]
    rate = (stats.get(name) or {}).get("pass_rate")
    if rate is None:
        return "n/a", "FAIL", f"no results for {name} (no evidence, no release)"
    return p.pct(rate), "PASS" if rate >= gate["threshold"] else "FAIL", ""


def gate_min_pass_rate_all(gate: dict, rows: Rows, stats: dict) -> tuple[str, str, str]:
    names = gate["evaluators"]
    missing = [n for n in names if n not in stats]
    if missing:
        return "n/a", "FAIL", f"missing evaluators: {', '.join(missing)}"
    passed = evaluated = 0
    for row in rows:
        verdicts = [row["results"].get(n, {}).get("passed") for n in names]
        if any(v is None for v in verdicts):
            continue
        evaluated += 1
        passed += int(all(verdicts))
    if not evaluated:
        return "n/a", "FAIL", "no row evaluated by all evaluators"
    rate = passed / evaluated
    return p.pct(rate), "PASS" if rate >= gate["threshold"] else "FAIL", f"{passed}/{evaluated} rows"


def critical_violations(gate: dict, rows: Rows) -> list[str]:
    violations = []
    for row in rows:
        for name in gate.get("always_critical", []):
            if row["results"].get(name, {}).get("passed") is False:
                violations.append(f"{row['id']}: {name}")
        if row.get("critical"):
            for name in gate.get("critical_rows", []):
                if row["results"].get(name, {}).get("passed") is False:
                    violations.append(f"{row['id']} (critical row): {name}")
    return violations


def gate_max_violations(gate: dict, rows: Rows, stats: dict) -> tuple[str, str, str]:
    present = [n for n in gate.get("always_critical", []) + gate.get("critical_rows", []) if n in stats]
    if not present:
        return "n/a", "FAIL", "none of the safety evaluators produced results"
    violations = critical_violations(gate, rows)
    detail = "; ".join(violations[:4]) + (" ..." if len(violations) > 4 else "")
    return str(len(violations)), "PASS" if len(violations) <= gate["threshold"] else "FAIL", detail


def gate_max_regression(gate: dict, rows: Rows, stats: dict, baseline: dict | None) -> tuple[str, str, str]:
    if baseline is None:
        return "-", "SKIP", "no --baseline given"
    worst_name, worst = None, 0.0
    for name in gate["evaluators"]:
        now, before = (stats.get(name) or {}).get("pass_rate"), (baseline.get(name) or {}).get("pass_rate")
        if now is None or before is None:
            continue
        if before - now > worst:
            worst_name, worst = name, before - now
    status = "PASS" if worst < gate["threshold"] else "FAIL"
    value = f"-{worst * 100:.1f} pp" if worst > 0 else "0.0 pp"
    return value, status, f"worst: {worst_name}" if worst_name else "no evaluator got worse"


def evaluate_gates(gates: list[dict], rows: Rows, baseline_rows: Rows | None) -> list[list[str]]:
    stats = pass_rates(rows)
    baseline = pass_rates(baseline_rows) if baseline_rows else None
    table = []
    for gate in gates:
        kind = gate["type"]
        if kind == "min_pass_rate":
            value, status, detail = gate_min_pass_rate(gate, rows, stats)
        elif kind == "min_pass_rate_all":
            value, status, detail = gate_min_pass_rate_all(gate, rows, stats)
        elif kind == "max_violations":
            value, status, detail = gate_max_violations(gate, rows, stats)
        elif kind == "max_regression":
            value, status, detail = gate_max_regression(gate, rows, stats, baseline)
        else:
            value, status, detail = "?", "FAIL", f"unknown gate type {kind}"
        table.append([gate["id"], value, str(gate["threshold"]), status, detail])
    return table


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", default="latest", help="run id, 'latest' or 'label:<label>'")
    parser.add_argument("--baseline", help="baseline (production) run id or 'label:production'")
    parser.add_argument("--from-file", help="normalized output items JSON (offline)")
    parser.add_argument("--baseline-file", help="normalized baseline output items JSON (offline)")
    parser.add_argument("--eval-id", help="eval id of --run when it is not in evaluations/runs.json (CI)")
    parser.add_argument("--baseline-eval-id", help="eval id of --baseline when it is not in runs.json (CI)")
    parser.add_argument("--gates", default=str(EVAL_DIR / "gates.yaml"))
    parser.add_argument("--refresh", action="store_true", help="ignore the local cache of output items")
    args = parser.parse_args()

    gates = yaml.safe_load(Path(args.gates).read_text(encoding="utf-8"))["gates"]
    rows, label = load_rows(args.run, args.from_file, args.refresh, args.eval_id)
    baseline_rows = None
    if args.baseline or args.baseline_file:
        baseline_rows, base_label = load_rows(args.baseline, args.baseline_file, args.refresh, args.baseline_eval_id)
        print(f"Baseline: {base_label}")

    p.header(f"Release gate for run {label} ({len(rows)} rows)")
    stats = pass_rates(rows)
    p.table(["evaluator", "pass rate", "evaluated", "n/a"],
            [[n, p.pct(s["pass_rate"]), s["evaluated"], s["errors"]] for n, s in sorted(stats.items())])
    print()
    table = evaluate_gates(gates, rows, baseline_rows)
    colored = [[g, v, t, p.color(s, {"PASS": "green", "FAIL": "red"}.get(s, "yellow")), p.short(d, 70)]
               for g, v, t, s, d in table]
    p.table(["gate", "value", "threshold", "status", "detail"], colored)

    failed = [row[0] for row in table if row[3] == "FAIL"]
    if failed:
        p.fail(f"Release blocked by: {', '.join(failed)}")
        sys.exit(1)
    p.ok("All release gates passed.")


if __name__ == "__main__":
    main()
