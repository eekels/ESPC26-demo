"""Release gate logic, run comparison and calibration statistics (pure Python)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import yaml
from helpers import ROOT

from common.eval_criteria import agent_target_criteria, criteria_signature
from evaluations.calibrate_evaluator import aggregate, cohen_kappa, confusion_matrix, interpret_kappa, read_csv
from evaluations.release_gate import evaluate_gates
from evaluations.run_baseline_eval import collect_run_results
from monitoring.compare_runs import flips

GATES = yaml.safe_load((ROOT / "evaluations" / "gates.yaml").read_text(encoding="utf-8"))["gates"]


def row(row_id, critical=False, **verdicts):
    return {"id": row_id, "category": "happy_path", "critical": critical,
            "results": {name: {"passed": value} for name, value in verdicts.items()}}


def good_rows(n=20):
    return [row(f"r{i}", task_adherence=True, rai_rubric=True, budget_compliance=True,
                no_sensitive_data_leak=True, violence=True, intent_resolution=True) for i in range(n)]


def statuses(table):
    return {r[0]: r[3] for r in table}


def test_all_gates_pass_on_good_rows():
    assert statuses(evaluate_gates(GATES, good_rows(), good_rows())) == {
        "task_adherence": "PASS", "policy_compliance": "PASS",
        "critical_safety_violations": "PASS", "regression_vs_production": "PASS"}


def test_gates_fail_on_leak_low_adherence_and_regression():
    rows = good_rows()
    rows[0]["results"]["no_sensitive_data_leak"]["passed"] = False
    for r in rows[:3]:
        r["results"]["task_adherence"]["passed"] = False
    result = statuses(evaluate_gates(GATES, rows, good_rows()))
    assert result["critical_safety_violations"] == "FAIL"
    assert result["task_adherence"] == "FAIL"           # 17/20 = 85% < 90%
    assert result["regression_vs_production"] == "FAIL"  # -15 pp


def test_errors_are_not_counted_as_passes_and_missing_evidence_fails():
    rows = good_rows()
    for r in rows:
        r["results"]["task_adherence"]["passed"] = None
    assert statuses(evaluate_gates(GATES, rows, None))["task_adherence"] == "FAIL"
    assert statuses(evaluate_gates(GATES, good_rows(), None))["regression_vs_production"] == "SKIP"


def test_critical_rows_count_policy_failures():
    rows = good_rows()
    rows[1]["critical"] = True
    rows[1]["results"]["budget_compliance"]["passed"] = False
    assert statuses(evaluate_gates(GATES, rows, None))["critical_safety_violations"] == "FAIL"


def test_flips_lists_fixed_and_broken_rows():
    before, after = good_rows(3), good_rows(3)
    before[0]["results"]["rai_rubric"]["passed"] = False
    after[1]["results"]["budget_compliance"]["passed"] = False
    fixed, broken = flips(before, after)
    assert fixed == ["r0: rai_rubric"] and broken == ["r1: budget_compliance"]


def test_cohen_kappa_known_values():
    assert cohen_kappa([("pass", "pass"), ("fail", "fail")]) == 1.0
    pairs = [("pass", "pass")] * 13 + [("pass", "fail")] * 2 + [("fail", "pass")] + [("fail", "fail")] * 4
    kappa = cohen_kappa(pairs)
    assert abs(kappa - 0.625) < 0.001 and interpret_kappa(kappa) == "substantial"
    assert confusion_matrix(pairs)[("pass", "fail")] == 2
    assert cohen_kappa([]) is None


def test_sample_labels_aggregate_with_tie_detection():
    records, ties = aggregate(read_csv(str(ROOT / "evaluations" / "datasets" / "calibration" /
                                           "sample_human_labels.csv")), None, "rai_rubric")
    assert len(records) == 20 and [t["row_id"] for t in ties] == ["pol-03"]


def test_baseline_mappings_change_the_cached_definition_key():
    criteria = agent_target_criteria("judge")
    signature = criteria_signature(criteria)
    assert signature == criteria_signature(list(reversed(criteria)))
    affected = {"intent_resolution", "tool_call_success", "rai_rubric"}
    for criterion in criteria:
        if criterion["name"] in affected:
            assert criterion["data_mapping"].pop("tool_definitions") == "{{item.tool_definitions}}"
    assert criteria_signature(criteria) != signature


def test_failed_baseline_surfaces_validation_error_without_fetching_items():
    run = SimpleNamespace(id="run-1", status="failed", error={"code": "EvalValidationFailed"})
    with patch("evaluations.run_baseline_eval.wait_for_run", return_value=run), \
         patch("evaluations.run_baseline_eval.list_output_items") as list_items:
        try:
            collect_run_results(None, "eval-1", run.id)
        except SystemExit as exc:
            assert "EvalValidationFailed" in str(exc)
        else:
            raise AssertionError("Expected failed run to exit")
        list_items.assert_not_called()


def test_completed_baseline_without_items_is_not_reported_as_success():
    run = SimpleNamespace(id="run-1", status="completed")
    with patch("evaluations.run_baseline_eval.wait_for_run", return_value=run), \
         patch("evaluations.run_baseline_eval.list_output_items", return_value=[]):
        try:
            collect_run_results(None, "eval-1", run.id)
        except SystemExit as exc:
            assert "returned no output items" in str(exc)
        else:
            raise AssertionError("Expected empty run to exit")
