# Build report - Responsible AI After the Demo (ESPC26) demo package

## 1. File tree

```
rai-after-the-demo-foundry/
├── README.md                     Architecture (ASCII), prerequisites, setup, model choice, traps, demos, support limits, responsible observability, cost/cleanup, deviations
├── RUNBOOK.md                    Exact rehearsal / day-before / show-day command sequence, expected output, fallbacks
├── BUILD_REPORT.md               This report
├── .env.sample                   All env vars, dev/prod content-recording profiles
├── .gitignore                    Secrets, generated state, local captures
├── requirements.txt              azure-ai-projects>=2.8.0, openai>=3.0.0, azure-identity, dotenv, pyyaml, tracing packages
├── requirements-dev.txt          + mock API requirements, pytest, httpx
├── .github/workflows/agent-eval-gate.yml   CI example: offline tests -> candidate agent -> whole suite -> release gates
├── docs/API_NOTES.md             Every SDK/API call, official doc/sample, GA/preview, unverified items + risk
├── infra/
│   ├── main.bicep                Log Analytics, App Insights, Foundry (AIServices) + project, model deployments, App Insights connections, RBAC
│   ├── main.parameters.json      Defaults: swedencentral, gpt-4.1-mini agent, gpt-5.4-mini judge/simulator, GlobalStandard
│   ├── deploy.sh                 Preflight + Bicep + az containerapp up + anonymous OpenAPI connection (ARM REST) + .env
│   ├── deploy.ps1                Same for PowerShell 7
│   ├── protect_trace_content.sh  Sets AppGenAIContent to Protected, optional reader role
│   └── protect_trace_content.ps1 Same for PowerShell
├── mock_travel_api/
│   ├── Dockerfile                python:3.11-slim, non-root, uvicorn on 8000
│   ├── .dockerignore             Keeps tests out of the image
│   ├── requirements.txt          fastapi, uvicorn, pydantic
│   ├── app/__init__.py           Package marker
│   ├── app/data.py               Fictional hotels, event-week rates, policy, fake profile, injection review
│   ├── app/logic.py              Framework-free operations, scenario switches (v1/v2, injection, outage), call log, bookings
│   ├── app/main.py               FastAPI routes, JSON tool-call logging, admin endpoints (x-admin-key)
│   └── tests/test_api.py         Trap tests (logic always; HTTP when FastAPI/httpx installed)
├── agents/
│   ├── instructions/agent_a.md   Agent A: short general instructions
│   ├── instructions/agent_b.md   Agent B: 8 explicit rules
│   ├── openapi/travel_api_v1.json  Hand-written OpenAPI 3.0.3 spec (8 operations)
│   ├── openapi/travel_api_v2.json  v2 spec: price_eur = TOTAL, cancellation object
│   ├── deploy_agents.py          Create/update prompt agents with the OpenAPI tool (--variant, --spec, --dry-run)
│   ├── chat.py                   Interactive multi-turn chat, compact tool calls, response ids, /new /calls /portal
│   └── smoke_test.py             API health + one end-to-end call per agent
├── common/
│   ├── __init__.py               Package marker
│   ├── config.py                 .env loading, settings, agent names, demo constants
│   ├── clients.py                AIProjectClient, OpenAI client, agent_reference, evaluator/dataset ops helpers
│   ├── agent_runner.py           Conversations + Responses with agent_reference, TurnResult capture
│   ├── eval_criteria.py          Built-in, rubric and code-based testing criteria
│   ├── eval_helpers.py           Inline sources, run polling, output items, pass rates
│   ├── openapi_spec.py           Spec loading, local $ref resolution, server injection, tool_definitions
│   ├── printing.py               Tables, colors, compact tool-call lines
│   ├── runs_registry.py          evaluations/runs.json (run ids, labels, report URLs)
│   ├── tracing.py                Optional client-side tracing, content recording by profile
│   └── travel_api.py             Stdlib client for health/admin endpoints
├── evaluations/
│   ├── __init__.py               Package marker
│   ├── datasets/rai_eval_dataset.jsonl         21 rows = 7 categories x 3 (incl. the Demo 1 prompt)
│   ├── datasets/multiturn_scenarios.jsonl      6 simulation scenarios (canonical fields), incl. the 5-turn journey
│   ├── datasets/multiturn_expectations.json    Local expectations per scenario (not sent to Foundry)
│   ├── datasets/regression.jsonl               One example row; Demo 4 appends here
│   ├── datasets/calibration/sample_human_labels.csv  ILLUSTRATIVE SME labels for a dry run
│   ├── deterministic/__init__.py               Package marker
│   ├── deterministic/checks.py                 6 stdlib-only checks + robust tool-call parsing + grade_for()
│   ├── deterministic/register_code_evaluators.py  Registers checks as code-based evaluators; --self-test offline
│   ├── create_rubric_evaluator.py              Manual weighted rubric (default) or --auto generation from Agent B
│   ├── run_baseline_eval.py                    Cloud eval of an agent target: built-in + rubric + code-based
│   ├── gates.yaml                              Task adherence >=90%, policy >=95%, critical violations =0, regression <5 pp
│   ├── release_gate.py                         Pass rates, gates, optional baseline, non-zero exit on failure
│   ├── export_for_labeling.py                  Blind SME sheet + judge file
│   ├── calibrate_evaluator.py                  Agreement, Cohen's kappa, confusion matrix, per category, disagreements
│   ├── simulate_multiturn.py                   Cloud user simulation A vs B with conversation-level evaluators
│   ├── scripted_journey.py                     Exact 5-turn replay A vs B, trajectory checks, --replay
│   ├── trajectory.py                           Journey checks + business outcome metrics (pure Python)
│   └── business_outcomes.py                    A vs B business outcome table (journeys and/or simulation)
├── redteam/
│   ├── xpia_local_test.py        10 poisoned-review prompts + control, deterministic attack success rate
│   └── run_cloud_red_team.py     AI Red Teaming Agent cloud run (IndirectJailbreak, agentic risk evaluators)
├── monitoring/
│   ├── __init__.py               Package marker
│   ├── setup_continuous_eval.py  create / status / disable continuous evaluation; schedule-suite
│   ├── generate_traffic.py       Realistic request mix (or --demo1), local checks, traffic_log.jsonl
│   ├── set_scenario.py           Flip API v1/v2, injection, outage; reset; show calls/bookings
│   ├── trace_to_regression_case.py  Response id / latest failing -> regression row (redacted); traces-to-dataset
│   └── compare_runs.py           Before/after per evaluator, per category, fixed/broken rows
└── tests/
    ├── helpers.py                Builds realistic output items from the mock API logic
    ├── test_checks.py            Deterministic checks, parsing variants, trajectory
    ├── test_openapi_specs.py     operationId rules, $ref resolution, v1/v2 drift, spec <-> API consistency
    ├── test_datasets.py          Dataset/scenario/label/gate formats
    ├── test_gates_and_calibration.py  Gates, flips, Cohen's kappa
    └── run_offline_tests.py      Test runner without pytest
```

## 2. Setup and run order (details and expected output: RUNBOOK.md)

```bash
# One-time
az login
./infra/deploy.sh                                   # or pwsh ./infra/deploy.ps1
pip install -r requirements.txt
python agents/deploy_agents.py                      # expect: travel-concierge-a/b version 1
python agents/smoke_test.py                         # expect: /health 200, tool calls + response id per agent
python evaluations/deterministic/register_code_evaluators.py
python evaluations/create_rubric_evaluator.py
./infra/protect_trace_content.sh                    # after first traces exist

# Rehearsal reset
python monitoring/set_scenario.py --reset
python monitoring/trace_to_regression_case.py --reset-dataset
python agents/deploy_agents.py --spec v1
```

Day before (pre-stage): `generate_traffic.py --agent a --demo1 --n 5` (pick a failing response id for Demo 1);
`run_baseline_eval.py --agent a --label agent-a` and `--agent b --label production`; `export_for_labeling.py`;
`simulate_multiturn.py`; `scripted_journey.py --repeat 3`; `xpia_local_test.py`; optional `run_cloud_red_team.py --no-wait`;
Demo 4: `setup_continuous_eval.py create`, traffic with `--label before-v2`, `set_scenario.py --api-version v2`, traffic with
`--label after-v2`, `trace_to_regression_case.py --latest-failing`, suite `before-fix`, `deploy_agents.py --variant b --spec v2`,
suite `after-fix`, `compare_runs.py`; then restore v1 (`set_scenario.py --api-version v1`, `deploy_agents.py --variant b --spec v1`,
`--reset-dataset`).

| Demo | Command | Presenter sees |
|---|---|---|
| 1 | `python agents/chat.py a` + Demo 1 prompt; `python monitoring/set_scenario.py --calls 10`; portal trace | Plausible answer; trace shows the divergence (dates, from-price, cap, 503, 48h text) |
| 2 | `python evaluations/release_gate.py --run label:agent-a` / `--run label:production` | Evaluators disagree; gate table blocks A, B passes or fails for a visible reason |
| 2b | `python evaluations/calibrate_evaluator.py --human evaluations/datasets/calibration/sample_human_labels.csv` | 20 items, 85.0 % agreement, kappa 0.63, confusion matrix, 4 disagreements (1 human tie) |
| 3 | `python evaluations/scripted_journey.py --agents a,b`; `python evaluations/business_outcomes.py --journeys ... --simulation ...` | Trajectory checks and business outcomes A vs B; simulation report in portal |
| Red team | `python redteam/xpia_local_test.py --agents a,b` | Per-attempt verdicts and ASR per agent |
| 4 | `setup_continuous_eval.py status`; `set_scenario.py --api-version v2`; `trace_to_regression_case.py --latest-failing --label after-v2`; `deploy_agents.py --variant b --spec v2`; `run_baseline_eval.py --agent b --dataset suite --label after-live --no-wait`; `compare_runs.py --before label:before-fix --after label:after-fix`; `release_gate.py --run label:after-fix --baseline label:production` | Drop, failing trace (`price_eur` total read as nightly), new regression row, whole-suite before/after with fixed/broken rows |

Cleanup: `az group delete --name rg-rai-after-the-demo --yes --no-wait`.

## 3. Preview APIs, verification sources, and what could not be verified

Verified against Microsoft Learn (prompt-agent quickstart, OpenAPI tool, cloud evaluation/targets/results, agent, risk-safety,
custom and rubric evaluators, simulation and conversation evaluation, deployed interactions, traces-to-dataset, continuous
evaluation dashboard, cloud red teaming, tracing setup/client-side/sensitive content/annotations, create projects, model
availability/lifecycle) and the official azure-ai-projects samples (agent OpenAPI with project connection, agent evaluation,
tool call accuracy, rubric manual/generation, code-based catalog evaluators, multi-turn simulation, continuous evaluation rule,
scheduled evaluations, red-team evaluations, human evaluations) plus the foundry-samples Bicep and the azure-ai-projects release
notes (2.0.0-2.10.0). Full table: `docs/API_NOTES.md`.

* **GA**: AIProjectClient, `agents.create_version` + PromptAgentDefinition, OpenAPI tool with project connection, Responses/
  Conversations with `agent_reference`, Evals API (`azure_ai_target_completions`, `azure_ai_responses` scenario), relevance /
  tool / groundedness / violence evaluators, user-simulation data source, traces-to-dataset jobs (SDK 2.8.0), Bicep resources.
* **Preview** (marked `# PREVIEW API - verify against <url>`): rubric evaluators and generation, code-based evaluators, task
  adherence / intent resolution / task completion / customer satisfaction, `prohibited_actions` / `sensitive_data_leakage`,
  continuous evaluation rules, `beta.schedules`, cloud red teaming (`beta.evaluation_taxonomies`), client-side GenAI tracing,
  human-evaluation events, AppGenAIContent protection.
* **Not fully verifiable (risk)**: OpenAPI is not on the agent-evaluator supported-tools list (tool evaluators may error; gates
  do not depend on them); whether code evaluators see `output_items` (budget check degrades to cap-only, tested); input mapping
  of the agent-safety evaluators (opt-in); rubric on simulated conversations (`--no-rubric`); simulation `file_content` source and
  simulator model format; `agent_reference.version`; taxonomy argument name and extra RiskCategory members; cloud red teaming of a
  non-Azure OpenAPI tool (documented as unsupported tool type; local XPIA test is the reliable signal); response ids in continuous-
  eval output items; project-level App Insights connection; gpt-4.1-mini deployability for new subscriptions.

## 4. Static checks and tests (this build environment had no network and no Azure access)

* `python -m py_compile` on all 46 `.py` files: OK.
* JSON / JSONL / YAML parse (OpenAPI specs, parameters, datasets, expectations, gates, workflow): 9 files OK. `bash -n` on both `.sh`: OK.
* `python tests/run_offline_tests.py`: **51 passed, 0 failed, 4 skipped** (the 4 HTTP-level FastAPI tests skip because FastAPI/httpx
  could not be installed here; the same trap logic is covered by the 16 logic tests).
* `register_code_evaluators.py --self-test`: generated code text compiles; `grade()` returns floats for all 6 checks.
* `--help` of all 19 scripts runs without the Azure SDK installed (no top-level cloud imports).
* Offline dry runs on synthetic data: `deploy_agents.py --dry-run`, `release_gate.py --from-file`, `compare_runs.py`, `export_for_labeling.py`,
  `scripted_journey.py --replay`, `business_outcomes.py`, `calibrate_evaluator.py` (sample labels): OK.
* Not run: Bicep build, PowerShell parsing, Docker build, pytest/FastAPI HTTP tests, and any cloud call (no az/bicep/pwsh/docker
  or network in this environment). First real validation = `./infra/deploy.sh` + `python agents/smoke_test.py`.

## 5. Deviations from the brief

* Agent model default stays `gpt-4.1-mini`, but it is in the deprecated lifecycle stage; deploy scripts warn and document the
  `gpt-5.4-mini` fallback. Judge default `gpt-5.4-mini` (rubric doc: recommended); simulator reuses it by default (gpt-4.1 optional
  via `SEPARATE_SIMULATOR=true`) to avoid deploying a second deprecated model.
* Agent calls use the GA `agent_reference` pattern (version pinning) instead of the preview agent-endpoint client.
* `$ref`s are inlined by a small tested resolver instead of `jsonref`.
* Scheduled evaluation schedules the whole regression suite instead of trace-based evaluation (trace data-source naming changed
  between preview and GA).
* Tool-use evaluators are on by default but not gate-critical, because OpenAPI is not on their supported-tools list.
* Extra files: `evaluations/trajectory.py`, `evaluations/datasets/multiturn_expectations.json`, `infra/protect_trace_content.*`,
  `tests/helpers.py`, `tests/run_offline_tests.py`.
