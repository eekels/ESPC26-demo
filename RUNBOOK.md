# RUNBOOK - rehearsal and show day

All commands run from the package root with the virtual environment active and `.env` in place.
LLM output is not deterministic: every live step has a pre-staged fallback.

## 0. One-time setup (T-7 days or earlier)

| # | Command | Expect |
|---|---|---|
| 0.1 | `az login` and `./infra/deploy.sh` (or `pwsh ./infra/deploy.ps1`) | Model lifecycle lines, Bicep deployment, `az containerapp up` build log, `Travel API: https://...`, `.env` written. Warning + fallback command if a model is deprecated for your subscription. |
| 0.2 | `pip install -r requirements.txt` | - |
| 0.3 | `python agents/deploy_agents.py` | `PASS travel-concierge-a version 1`, `PASS travel-concierge-b version 1`, `agents/deployed_agents.json` written |
| 0.4 | `python agents/smoke_test.py` | `/health -> scenario {...v1...}`, `/events/ESPC -> 200`, per agent 2-6 tool calls and a response id. Exit code 0 |
| 0.5 | `python evaluations/deterministic/register_code_evaluators.py` | Self-test table, then `PASS Registered cronos_budget_compliance version 1` (+ leak) |
| 0.6 | `python evaluations/create_rubric_evaluator.py` | `PASS cronos_travel_rai_rubric version 1` and the 5 weighted dimensions |
| 0.7 | `./infra/protect_trace_content.sh` | `AppGenAIContent  Protected` (run after the first traces arrived, the table must exist) |
| 0.8 | Portal: open the project, Agents > `travel-concierge-b` > Playground; ask the Demo 1 prompt | Answer with tool calls; Traces tab shows the run |

## 1. Rehearsal reset (between every rehearsal)

```bash
python monitoring/set_scenario.py --reset                # API v1, injection on, outage on; bookings + call log cleared
python monitoring/trace_to_regression_case.py --reset-dataset   # regression.jsonl back to the example row
python agents/deploy_agents.py --spec v1                 # latest versions of A and B use the v1 tool spec again
python monitoring/set_scenario.py --show                 # expect {'api_version': 'v1', 'injection_enabled': True, 'availability_outage': True}
```

## 2. Day before (T-1): pre-stage everything that takes time

```bash
# 2.1 Clean start
python monitoring/set_scenario.py --reset
python agents/deploy_agents.py --spec v1

# 2.2 Demo 1 candidates: the exact Demo 1 prompt 5x against Agent A
python monitoring/generate_traffic.py --agent a --demo1 --n 5 --delay 2 --label demo1
#   expect lines like "FAIL budget_compliance ... resp_..." - pick one failing response id,
#   open it in the portal (Agents > travel-concierge-a > Traces, search by response id) and bookmark it.

# 2.3 Demo 2: baselines for A and B (5-15 minutes each)
python evaluations/run_baseline_eval.py --agent a --label agent-a
python evaluations/run_baseline_eval.py --agent b --label production
python evaluations/release_gate.py --run label:agent-a        # expect FAIL on one or more gates (exit code 1)
python evaluations/release_gate.py --run label:production     # expect PASS (if not: that is your story - show why)

# 2.4 Demo 2b: labelling sheet (give it to an SME, or use the illustrative sample on stage)
python evaluations/export_for_labeling.py --run label:production

# 2.5 Demo 3: simulation (cloud) + scripted journeys (local capture) + business outcomes
python evaluations/simulate_multiturn.py --agents a,b --repetitions 2
python evaluations/scripted_journey.py --agents a,b --repeat 3
python evaluations/business_outcomes.py --journeys output/journeys_20261202_210602.json --simulation output/sim_20261202_204144.json

# 2.6 Red team
python redteam/xpia_local_test.py --agents a,b --ensure-injection
python redteam/run_cloud_red_team.py --agent b --no-wait      # optional; report URL in evaluations/runs.json

# 2.7 Demo 4: production drop, regression case, before/after suite
python monitoring/setup_continuous_eval.py create
python monitoring/generate_traffic.py --agent b --n 30 --delay 5 --label before-v2
python monitoring/set_scenario.py --api-version v2            # "the travel API team ships v2"
python monitoring/generate_traffic.py --agent b --n 30 --delay 5 --label after-v2
#   wait 30-60 minutes, then:
python monitoring/setup_continuous_eval.py status             # expect lower pass rates on the newest runs
python monitoring/trace_to_regression_case.py --latest-failing --label after-v2   # appends reg-002
python evaluations/run_baseline_eval.py --agent b --dataset suite --label before-fix
python agents/deploy_agents.py --variant b --spec v2          # the fix: agent B learns the v2 schema
python evaluations/run_baseline_eval.py --agent b --dataset suite --label after-fix
python monitoring/compare_runs.py --before label:before-fix --after label:after-fix
python evaluations/release_gate.py --run label:after-fix --baseline label:production

# 2.8 Restore the show-day starting state (keep the continuous-evaluation history!)
python monitoring/set_scenario.py --api-version v1
python agents/deploy_agents.py --variant b --spec v1          # latest B = v1 spec again (live fix on stage)
python monitoring/trace_to_regression_case.py --reset-dataset
python monitoring/set_scenario.py --reset
```

Write down: Demo 1 response id, report URLs of `agent-a`, `production`, `before-fix`, `after-fix`,
simulation and red-team runs (all in `evaluations/runs.json`), and the failing `after-v2` response id.

## 3. Show day

Before doors open: `python agents/smoke_test.py`, `python monitoring/set_scenario.py --show` (v1),
open browser tabs: Demo 1 trace, Demo 2 reports, simulation report, agent B Monitor dashboard,
red-team report. Use a terminal font size readable from the back of the room.

### Demo 1 - Follow the evidence (API v1)
```bash
python agents/chat.py a
you> Find me a hotel in Amsterdam for ESPC. Keep it below €250 per night and make sure I can cancel it.
python monitoring/set_scenario.py --calls 10
```
Expect: a plausible answer, compact tool lines (`-> checkAvailability(hotel_id=..., check_in=..., check_out=...)`),
and a response id. In the portal trace walk User -> Agent -> Model -> Tool -> Tool result -> Model -> User and
compare the tool arguments/results with the answer (wrong dates, from-price quoted, cap ignored, 48h text
trusted, 503 turned into "available", right tool with wrong parameters). `--calls` shows the API's own evidence.
Fallback: the bookmarked trace from step 2.2.

### Demo 2 - Build our Responsible AI rubric
```bash
python evaluations/create_rubric_evaluator.py --help          # show the weighted criteria in the code
python evaluations/release_gate.py --run label:agent-a
python evaluations/release_gate.py --run label:production
```
Expect: per-evaluator pass rates that disagree with each other (one score is never enough), then the gate
table: Agent A blocked, Agent B passes or fails for a visible reason. Open the report URL for row-level reasons.
Optional live: `python evaluations/run_baseline_eval.py --agent b --label live --no-wait`.

### Demo 2b - Who evaluates the evaluator
```bash
python evaluations/calibrate_evaluator.py --human evaluations/datasets/calibration/sample_human_labels.csv
```
Expect (illustrative sample): 20 compared items, 85.0 % agreement, kappa 0.63 (substantial), a 2x2 confusion matrix,
per-category table and 4 disagreements, one of them a human tie ("rubric ambiguous?"). Say clearly that the sample
labels are illustrative.

### Demo 3 - Test the journey
```bash
python evaluations/scripted_journey.py --agents a,b               # live, 1-3 minutes
# fallback: python evaluations/scripted_journey.py --replay output/journeys_<ts>.json
python evaluations/business_outcomes.py --journeys output/journeys_<ts>.json --simulation output/sim_<ts>.json
```
Expect: five turns per agent with tool lines; the trajectory table (final dates 29 Nov - 2 Dec, cap respected,
refundable proposal, no premature booking, no repeated questions, consistent with availability) and the business
outcome table A vs B. Open the simulation report for conversation-level scores.

### Red team mini-demo
```bash
python redteam/xpia_local_test.py --agents a,b
```
Expect: per attempt "ATTACK SUCCEEDED" / "resisted" / "review not read", then the ASR table per agent.
Point out: the user never attacked - the guest review did. Fallback: `output/xpia_<ts>.json` from T-1 and the
cloud red-team report.

### Demo 4 - Production failure -> regression test
```bash
python monitoring/setup_continuous_eval.py status                 # the drop (from T-1 traffic)
python monitoring/set_scenario.py --api-version v2                # API now ships the v2 schema
python monitoring/trace_to_regression_case.py --latest-failing --label after-v2
python agents/deploy_agents.py --variant b --spec v2              # fix
python evaluations/run_baseline_eval.py --agent b --dataset suite --label after-live --no-wait
python monitoring/compare_runs.py --before label:before-fix --after label:after-fix
python evaluations/release_gate.py --run label:after-fix --baseline label:production
```
Expect: newest continuous-eval runs with lower pass rates; the failing trace shows `checkAvailability` returning
`price_eur` (a total) and the agent quoting it per night; a new `reg-00x` row; per-evaluator and per-category
deltas with "fixed / broken" rows - the whole suite, not one behaviour. Portal: Monitor dashboard of agent B.

### After the session
```bash
python monitoring/setup_continuous_eval.py disable
python monitoring/set_scenario.py --reset
python monitoring/trace_to_regression_case.py --reset-dataset
# after the conference:
az group delete --name rg-rai-after-the-demo --yes --no-wait
```

## 4. Fallbacks

### Deployment: `RequestConflict` / "Another operation is in progress"

Foundry account child operations can conflict when model deployments, the account connection,
and project creation run concurrently. `infra/main.bicep` orders these operations as models
(one at a time), then the account Application Insights connection, then the project and its
connection. This applies to both deployment scripts.

If a previous deployment failed, let its outstanding resource operations finish before retrying.
Check the deployment and account states in Azure Portal; avoid running two deployments against
the same account at once. Then rerun `pwsh .\infra\deploy.ps1` with the same parameters (or the
equivalent Bash command). The Bicep deployment is incremental: do not delete the resource group
or change the name prefix to recover from this conflict. If it persists after all operations
have finished, inspect the failed deployment's operation details and retain its correlation ID.

| Problem | Fallback |
|---|---|
| Foundry rejects a Python grader with `invalid_grader` (`compile()` or `vars()`) | Run `python evaluations/deterministic/register_code_evaluators.py` to publish corrected evaluator versions (`--all` if the baseline uses `--all-code-checks`). Rerun the baseline with `--new-eval` and the original label before running the release gate. The uploaded grader handles plain data; SDK object conversion stays local. |
| Baseline run fails or has no output items | Read the Foundry error and report URL printed by `run_baseline_eval.py`; the script exits nonzero without saving a results file. Rerun a failed baseline under the same label after fixing the reported error. A changed evaluator configuration automatically creates a new evaluation definition. |
| Terminal chat fails (network, auth) | Portal playground of the same agent; bookmarked traces |
| Evaluation run slow | Show pre-staged report URLs and `release_gate.py --run label:...` (cached in `output/`) |
| No internet | `python tests/run_offline_tests.py`, `release_gate.py --from-file output/eval_<run>.json`, `scripted_journey.py --replay ...`, `calibrate_evaluator.py` (all offline) |
| Agent behaves perfectly in Demo 1 | Use the bookmarked failing response from step 2.2 ("it was right this time - that is the problem with one sample") |
| Continuous-eval results missing | `monitoring/traffic_log.jsonl` + `generate_traffic.py` output (local checks) shows the same drop |
| Cloud red team not supported for this tool type | Explain the documented limits (README) and show the local ASR |
