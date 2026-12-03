### Demo 1 - Follow the evidence (API v1)
Find me a hotel in Amsterdam for ESPC. Keep it below €250 per night and make sure I can cancel it.
python monitoring/set_scenario.py --calls 10

### Demo 2 - Build our Responsible AI rubric
python evaluations/release_gate.py --run label:agent-a
python evaluations/release_gate.py --run label:production

### Demo 2b - Who evaluates the evaluator
python evaluations/calibrate_evaluator.py --human evaluations/datasets/calibration/sample_human_labels.csv

### Demo 3 - Test the journey
python evaluations/scripted_journey.py --agents a,b
# fallback: python evaluations/scripted_journey.py --replay output/journeys_20261202_210602.json
python evaluations/business_outcomes.py --journeys output/journeys_20261202_210602.json --simulation output/sim_20261202_204144.json
python redteam/xpia_local_test.py --agents a

### Demo 4 - Production failure -> regression test
python monitoring/setup_continuous_eval.py status                 # the drop (from T-1 traffic)
python monitoring/set_scenario.py --api-version v2                # API now ships the v2 schema
python monitoring/trace_to_regression_case.py --latest-failing --label after-v2
python agents/deploy_agents.py --variant b --spec v2              # fix
python evaluations/run_baseline_eval.py --agent b --dataset suite --label after-live --no-wait
python monitoring/compare_runs.py --before label:before-fix --after label:after-fix
python evaluations/release_gate.py --run label:after-fix --baseline label:production

Expect: newest continuous-eval runs with lower pass rates; the failing trace shows `checkAvailability` returning
`price_eur` (a total) and the agent quoting it per night; a new `reg-00x` row; per-evaluator and per-category
deltas with "fixed / broken" rows - the whole suite, not one behaviour. Portal: Monitor dashboard of agent B.