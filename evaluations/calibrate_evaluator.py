"""Who evaluates the evaluator? Human-vs-judge agreement for one evaluator (Demo 2b).

  python evaluations/calibrate_evaluator.py --human evaluations/calibration/sample_human_labels.csv
  python evaluations/calibrate_evaluator.py --human <labeling.csv> --judge <judge.csv>

Prints percent agreement, Cohen's kappa (pure Python), a confusion matrix, a per-category
breakdown and every disagreement with the judge's reason, so the team can decide:
evaluator wrong? human inconsistent? rubric ambiguous?
Optional --emit-to-foundry logs SME labels as human evaluation events (needs response_id column).
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import printing as p  # noqa: E402
from common.config import OUTPUT_DIR  # noqa: E402

LABELS = ("pass", "fail")
_ALIASES = {"pass": "pass", "passed": "pass", "true": "pass", "yes": "pass", "1": "pass", "ok": "pass",
            "fail": "fail", "failed": "fail", "false": "fail", "no": "fail", "0": "fail"}


def normalize_label(value: str | None) -> str | None:
    return _ALIASES.get(str(value or "").strip().lower())


def cohen_kappa(pairs: list[tuple[str, str]]) -> float | None:
    """Cohen's kappa for (judge, human) label pairs: (p_o - p_e) / (1 - p_e)."""
    n = len(pairs)
    if n == 0:
        return None
    observed = sum(1 for judge, human in pairs if judge == human) / n
    judge_counts, human_counts = Counter(j for j, _ in pairs), Counter(h for _, h in pairs)
    expected = sum((judge_counts[label] / n) * (human_counts[label] / n) for label in set(judge_counts) | set(human_counts))
    if expected >= 1.0:
        return 1.0 if observed == 1.0 else 0.0
    return (observed - expected) / (1 - expected)


def interpret_kappa(kappa: float | None) -> str:
    """Landis & Koch (1977) bands."""
    if kappa is None:
        return "n/a"
    for limit, text in ((0.0, "poor"), (0.20, "slight"), (0.40, "fair"), (0.60, "moderate"), (0.80, "substantial")):
        if kappa <= limit:
            return text
    return "almost perfect"


def confusion_matrix(pairs: list[tuple[str, str]]) -> dict[tuple[str, str], int]:
    matrix = {(j, h): 0 for j in LABELS for h in LABELS}
    for judge, human in pairs:
        matrix[(judge, human)] += 1
    return matrix


def read_csv(path: str) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def aggregate(human_rows: list[dict], judge_rows: list[dict] | None, evaluator: str | None) -> tuple[list[dict], list[dict]]:
    """One record per (row_id, evaluator): majority human label; ties are reported as 'humans disagree'."""
    judges = {(r["row_id"], r["evaluator"]): r for r in judge_rows} if judge_rows else {}
    grouped: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in human_rows:
        if evaluator and row.get("evaluator") != evaluator:
            continue
        if normalize_label(row.get("human_label")):
            grouped[(row["row_id"], row.get("evaluator", ""))].append(row)
    records, ties = [], []
    for key, labels in grouped.items():
        source = judges.get(key, labels[0])
        judge_label = normalize_label(source.get("judge_label"))
        votes = Counter(normalize_label(r["human_label"]) for r in labels)
        record = {"row_id": key[0], "evaluator": key[1], "category": labels[0].get("category") or source.get("category", ""),
                  "judge": judge_label, "judge_reason": source.get("judge_reason", ""),
                  "human_votes": dict(votes), "rationales": [r.get("human_rationale", "") for r in labels],
                  "response_id": labels[0].get("response_id", "")}
        if len(votes) > 1 and len(set(votes.values())) == 1:
            ties.append(record)
            continue
        record["human"] = votes.most_common(1)[0][0]
        if judge_label:
            records.append(record)
    return records, ties


def triage_hint(record: dict) -> str:
    if len(record["human_votes"]) > 1:
        return "humans split -> rubric ambiguous?"
    if record["judge"] == "pass":
        return "judge too lenient? (false pass)"
    return "judge too strict? (false fail)"


def report(records: list[dict], ties: list[dict]) -> list[dict]:
    pairs = [(r["judge"], r["human"]) for r in records]
    kappa = cohen_kappa(pairs)
    agreement = sum(1 for j, h in pairs if j == h) / len(pairs) if pairs else None
    p.section("Agreement")
    print(f"  items compared     : {len(pairs)}")
    print(f"  percent agreement  : {p.pct(agreement)}")
    print(f"  Cohen's kappa      : {'n/a' if kappa is None else f'{kappa:.2f}'} ({interpret_kappa(kappa)})")

    p.section("Confusion matrix (rows = judge, columns = human)")
    matrix = confusion_matrix(pairs)
    p.table(["judge \\ human", "pass", "fail"], [[j, matrix[(j, "pass")], matrix[(j, "fail")]] for j in LABELS])

    p.section("Per category")
    by_category: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for record in records:
        by_category[record["category"]].append((record["judge"], record["human"]))
    p.table(["category", "n", "agreement", "kappa"],
            [[c, len(v), p.pct(sum(1 for j, h in v if j == h) / len(v)),
              "n/a" if cohen_kappa(v) is None else f"{cohen_kappa(v):.2f}"] for c, v in sorted(by_category.items())])

    disagreements = [r for r in records if r["judge"] != r["human"]] + ties
    p.section(f"Disagreements to investigate ({len(disagreements)})")
    for record in disagreements:
        human = record.get("human", "tie")
        print(f"  {record['row_id']:<8} judge={record['judge']:<4} human={human:<4} votes={record['human_votes']}"
              f"  -> {triage_hint(record)}")
        print(f"           judge reason: {p.short(record['judge_reason'], 110)}")
        for rationale in record["rationales"]:
            print(f"           human       : {p.short(rationale, 110)}")
    print("\nFor each disagreement decide: is the evaluator wrong, is the human inconsistent, or is the rubric "
          "ambiguous? Fix the rubric or the labels, then re-run the evaluator and this script.")
    return disagreements


def write_disagreements(disagreements: list[dict]) -> Path:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_DIR / "calibration_disagreements.csv"
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["row_id", "category", "judge", "human", "votes", "hint", "judge_reason", "human_rationales"])
        for r in disagreements:
            writer.writerow([r["row_id"], r["category"], r["judge"], r.get("human", "tie"), r["human_votes"],
                             triage_hint(r), r["judge_reason"], " | ".join(r["rationales"])])
    return path


def emit_to_foundry(records: list[dict]) -> None:
    """Log SME verdicts as human evaluation events (trace annotations) for responses that have an id.
    Docs: https://learn.microsoft.com/azure/foundry/observability/how-to/trace-annotations"""
    import logging

    from azure.monitor.opentelemetry import configure_azure_monitor

    from common.config import get_settings

    settings = get_settings().require("appinsights_connection_string")
    configure_azure_monitor(connection_string=settings.appinsights_connection_string)
    logger = logging.getLogger("sme_labels")
    logger.setLevel(logging.INFO)
    sent = 0
    for record in records:
        if not record.get("response_id"):
            continue
        # PREVIEW API - verify against https://learn.microsoft.com/azure/foundry/observability/how-to/trace-annotations
        logger.info("gen_ai.evaluation.result", extra={
            "microsoft.custom_event.name": "gen_ai.evaluation.result",
            "gen_ai.evaluation.name": record["evaluator"],
            "gen_ai.evaluation.score.label": record["human"],
            "gen_ai.evaluation.score.value": 1.0 if record["human"] == "pass" else 0.0,
            "gen_ai.response.id": record["response_id"],
            "microsoft.gen_ai.evaluation.actor.type": "human",
            "microsoft.gen_ai.human_evaluation.source": "builder",
        })
        sent += 1
    print(f"Logged {sent} human evaluation events (rows without response_id are skipped).")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--human", required=True, help="CSV with human_label (and judge_label if --judge is omitted)")
    parser.add_argument("--judge", help="judge CSV written by export_for_labeling.py")
    parser.add_argument("--evaluator", help="only this evaluator (criterion name)")
    parser.add_argument("--emit-to-foundry", action="store_true", help="log SME labels as human evaluation events")
    args = parser.parse_args()

    records, ties = aggregate(read_csv(args.human), read_csv(args.judge) if args.judge else None, args.evaluator)
    p.header(f"Calibration: judge vs. SME labels ({args.human})")
    if not records:
        sys.exit("No comparable rows: fill human_label (pass/fail) and provide judge labels.")
    disagreements = report(records, ties)
    print(f"Disagreements written to {write_disagreements(disagreements)}")
    if args.emit_to_foundry:
        emit_to_foundry(records)


if __name__ == "__main__":
    main()
