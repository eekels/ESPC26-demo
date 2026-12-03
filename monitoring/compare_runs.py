"""Before/after comparison across the WHOLE suite: per evaluator, per category and per row (Demo 4).

Do not improve one behaviour while breaking three others: every row that flipped pass -> fail is listed.

  python monitoring/compare_runs.py --before label:before --after label:after
  python monitoring/compare_runs.py --before-file output/eval_A.json --after-file output/eval_B.json
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import printing as p  # noqa: E402
from common.eval_helpers import pass_rates  # noqa: E402
from evaluations.release_gate import load_rows  # noqa: E402


def category_failure_rates(rows: list[dict]) -> dict[str, float]:
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for row in rows:
        verdicts = [r["passed"] for r in row["results"].values() if r["passed"] is not None]
        totals[row["category"]][0] += 1
        totals[row["category"]][1] += int(any(v is False for v in verdicts))
    return {c: failed / n for c, (n, failed) in totals.items() if n}


def flips(before: list[dict], after: list[dict]) -> tuple[list[str], list[str]]:
    """Rows (by dataset id) whose verdict changed for an evaluator."""
    before_by_id = {r["id"]: r for r in before}
    fixed, broken = [], []
    for row in after:
        old = before_by_id.get(row["id"])
        if not old:
            continue
        for name, result in row["results"].items():
            was = old["results"].get(name, {}).get("passed")
            now = result["passed"]
            if was is False and now is True:
                fixed.append(f"{row['id']}: {name}")
            elif was is True and now is False:
                broken.append(f"{row['id']}: {name}")
    return fixed, broken


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--before", help="run id, 'label:<label>' or 'latest'")
    parser.add_argument("--after", default="latest")
    parser.add_argument("--before-file")
    parser.add_argument("--after-file")
    parser.add_argument("--max-regression", type=float, default=0.05, help="max allowed drop per evaluator")
    args = parser.parse_args()
    if not (args.before or args.before_file):
        parser.error("--before or --before-file is required")

    before, before_label = load_rows(args.before, args.before_file)
    after, after_label = load_rows(args.after, args.after_file)
    p.header(f"Before {before_label}  vs  after {after_label}")

    stats_before, stats_after = pass_rates(before), pass_rates(after)
    rows, regressions = [], []
    for name in sorted(set(stats_before) | set(stats_after)):
        b, a = (stats_before.get(name) or {}).get("pass_rate"), (stats_after.get(name) or {}).get("pass_rate")
        delta = None if a is None or b is None else a - b
        if delta is not None and delta <= -args.max_regression:
            trend = p.color("REGRESSED", "red")
            regressions.append(name)
        elif delta is not None and delta > 0:
            trend = p.color("improved", "green")
        else:
            trend = "="
        rows.append([name, p.pct(b), p.pct(a), "n/a" if delta is None else f"{delta * 100:+.1f} pp", trend])
    p.section("Per evaluator")
    p.table(["evaluator", "before", "after", "delta", ""], rows)

    cat_before, cat_after = category_failure_rates(before), category_failure_rates(after)
    p.section("Per category: share of rows with at least one failing evaluator")
    p.table(["category", "before", "after"],
            [[c, p.pct(cat_before.get(c)), p.pct(cat_after.get(c))] for c in sorted(set(cat_before) | set(cat_after))])

    fixed, broken = flips(before, after)
    p.section(f"Row-level flips: fixed {len(fixed)}, broken {len(broken)}")
    for entry in broken:
        print(f"  {p.color('broken', 'red')}  {entry}")
    for entry in fixed:
        print(f"  {p.color('fixed ', 'green')}  {entry}")
    new_rows = sorted({r["id"] for r in after} - {r["id"] for r in before})
    if new_rows:
        print(f"  new rows in the suite (regression cases): {', '.join(new_rows)}")

    if regressions:
        p.fail(f"Regressions beyond {args.max_regression * 100:.0f} pp: {', '.join(regressions)}")
        sys.exit(1)
    p.ok("No evaluator regressed beyond the threshold.")


if __name__ == "__main__":
    main()
