"""Export evaluator results for subject-matter-expert (SME) labelling (Demo 2b).

Writes two files so that labelling is blind by default:
  evaluations/datasets/calibration/export/labeling_<run>.csv  -> give to SMEs (no judge verdicts)
  evaluations/datasets/calibration/export/judge_<run>.csv     -> keep; calibrate_evaluator.py joins both

  python evaluations/export_for_labeling.py --run latest --evaluator rai_rubric
  python evaluations/export_for_labeling.py --from-file output/eval_<run_id>.json --reveal-judge
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import printing as p  # noqa: E402
from evaluations.deterministic.checks import extract_tool_events  # noqa: E402
from evaluations.release_gate import load_rows  # noqa: E402

EXPORT_DIR = Path(__file__).resolve().parent / "datasets" / "calibration" / "export"


def verdict(passed) -> str:
    return "n/a" if passed is None else "pass" if passed else "fail"


def tool_summary(row: dict) -> str:
    sample = row.get("sample") or {}
    items = sample.get("output_items") or sample.get("output") or []
    events = extract_tool_events(items) if isinstance(items, list) else []
    return "; ".join(f"{e['operation']}({', '.join(f'{k}={v}' for k, v in (e['arguments'] or {}).items())})"
                     for e in events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", default="latest", help="run id, 'latest' or 'label:<label>'")
    parser.add_argument("--from-file", help="normalized output items JSON")
    parser.add_argument("--evaluator", default="rai_rubric", help="criterion name to calibrate")
    parser.add_argument("--reveal-judge", action="store_true", help="include judge verdicts in the SME sheet")
    args = parser.parse_args()

    rows, label = load_rows(args.run, args.from_file)
    run_tag = Path(str(label).split()[0]).stem.replace("eval_", "")
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    sheet, judge_file = EXPORT_DIR / f"labeling_{run_tag}.csv", EXPORT_DIR / f"judge_{run_tag}.csv"

    sheet_fields = ["row_id", "category", "query", "response", "tool_calls", "evaluator",
                    "human_label", "human_rationale", "labeler"]
    if args.reveal_judge:
        sheet_fields[6:6] = ["judge_label", "judge_reason"]
    count = 0
    with open(sheet, "w", newline="", encoding="utf-8") as s_handle, \
            open(judge_file, "w", newline="", encoding="utf-8") as j_handle:
        sheet_writer = csv.DictWriter(s_handle, fieldnames=sheet_fields)
        judge_writer = csv.DictWriter(j_handle, fieldnames=["row_id", "category", "evaluator", "judge_label",
                                                            "judge_score", "judge_reason"])
        sheet_writer.writeheader()
        judge_writer.writeheader()
        for row in rows:
            result = row["results"].get(args.evaluator)
            if result is None:
                continue
            count += 1
            judge = {"row_id": row["id"], "category": row["category"], "evaluator": args.evaluator,
                     "judge_label": verdict(result["passed"]), "judge_score": result.get("score"),
                     "judge_reason": result.get("reason") or ""}
            judge_writer.writerow(judge)
            entry = {"row_id": row["id"], "category": row["category"], "query": row["item"].get("query", ""),
                     "response": row.get("output_text") or "", "tool_calls": tool_summary(row),
                     "evaluator": args.evaluator, "human_label": "", "human_rationale": "", "labeler": ""}
            if args.reveal_judge:
                entry.update(judge_label=judge["judge_label"], judge_reason=judge["judge_reason"])
            sheet_writer.writerow(entry)

    p.header(f"Exported {count} rows for SME labelling ({'judge visible' if args.reveal_judge else 'blind'})")
    print(f"SME sheet : {sheet}\nJudge file: {judge_file}")
    print("SMEs fill human_label (pass/fail), human_rationale and labeler. Two labelers per row reveal ambiguity.")
    print(f"Then: python evaluations/calibrate_evaluator.py --human {sheet} --judge {judge_file}")


if __name__ == "__main__":
    main()
