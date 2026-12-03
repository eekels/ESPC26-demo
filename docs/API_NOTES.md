# API notes - every SDK/API call, its source and its status

Verified on 9 Nov 2026 against Microsoft Learn and the official `azure-ai-projects` samples
(`https://github.com/Azure/azure-sdk-for-python/tree/main/sdk/ai/azure-ai-projects/samples`).
SDK baseline: `azure-ai-projects` >= 2.8.0 (latest checked: 2.10.0, 2026-10-30), `openai` >= 3.0.0.
Status: **GA** = generally available; **Preview** = preview feature (may change); code marked
`# PREVIEW API - verify against <url>` is listed in the last section.

Learn base URL below: `https://learn.microsoft.com/azure/foundry/` (abbreviated as `L:`).
Samples base: `samples/` = `sdk/ai/azure-ai-projects/samples/` in Azure/azure-sdk-for-python.

## Agents and invocation

| Call (file) | Source | Status |
|---|---|---|
| `AIProjectClient(endpoint=..., credential=DefaultAzureCredential())` (`common/clients.py`) | L:agents/quickstarts/prompt-agent; PyPI README | GA |
| `project.agents.create_version(agent_name, definition=PromptAgentDefinition(model, instructions, tools), description, metadata)` (`agents/deploy_agents.py`) | L:agents/quickstarts/prompt-agent; `samples/agents/` | GA |
| `OpenApiTool(openapi=OpenApiFunctionDefinition(name, spec, description, auth=OpenApiProjectConnectionAuthDetails(security_scheme=OpenApiProjectConnectionSecurityScheme(project_connection_id))))` | L:agents/how-to/tools/openapi; `samples/agents/tools/sample_agent_openapi_with_project_connection.py` | GA |
| OpenAPI rules: operationId letters/`-`/`_` only, JSON request bodies, project connection required also for anonymous auth | L:agents/how-to/tools/openapi | GA |
| ARM `PUT .../accounts/{a}/projects/{p}/connections/{name}?api-version=2025-06-01` body `{"properties":{"category":"OpenAPI","authType":"None","target":"<url>","metadata":{"type":"openapi"}}}` (`infra/deploy.sh` curl + `az account get-access-token`; `deploy.ps1` `az rest`) | L:agents/how-to/tools/openapi | GA |
| `project.get_openai_client()`; `openai.conversations.create()`; `openai.responses.create(conversation=..., input=..., extra_body={"agent_reference": {"type": "agent_reference", "name": ..., "version": ...}})` (`common/agent_runner.py`) | L:agents/quickstarts/prompt-agent; azure-ai-projects 2.0.0 changelog (`agent_reference`) | GA |
| Alternative not used: `get_openai_client(agent_name=...)` (agent endpoint) | azure-ai-projects 2.1.0 changelog: requires `allow_preview=True` | Preview |
| Output items `openapi_call` / `openapi_call_output` parsed in `evaluations/deterministic/checks.py` (defensive: also `function_call*`, `mcp_call`, evaluator `messages` format) | L:agents/how-to/tools/openapi, L:agents/how-to/tools/function-calling | GA |
| `openai.responses.retrieve(id)`, `responses.input_items.list(id)`, `conversations.items.list(id)` (`monitoring/trace_to_regression_case.py`) | OpenAI Python SDK; L:observability/how-to/cloud-evaluation-deployed-interactions | GA |

## Evaluations

| Call | Source | Status |
|---|---|---|
| `openai.evals.create(name, data_source_config={"type":"custom","item_schema":...,"include_sample_schema":True}, testing_criteria=[...])` | L:observability/how-to/cloud-evaluation; L:observability/how-to/cloud-evaluation-targets | GA |
| `openai.evals.runs.create(eval_id, name, data_source={"type":"azure_ai_target_completions","source":{"type":"file_content","content":[{"item":...}]},"input_messages":{"type":"template",...},"target":{"type":"azure_ai_agent","name","version"}})` | L:observability/how-to/cloud-evaluation-targets; `samples/evaluations/agentic_evaluators/sample_agent_evaluation.py`; L:observability/how-to/evaluate-agent (version optional) | GA |
| `evals.runs.retrieve`, `evals.runs.output_items.list`, `evals.runs.list(eval_id, order, limit)`, `run.report_url`, `run.result_counts` | L:observability/how-to/cloud-evaluation-results | GA |
| Data mapping `{{item.x}}`, `{{sample.output_text}}`, `{{sample.output_items}}` | L:observability/how-to/cloud-evaluation-targets; L:concepts/evaluation-evaluators/risk-safety-evaluators | GA |
| `builtin.task_adherence`, `builtin.intent_resolution` (query, response=output_items, judge `deployment_name`) | L:concepts/evaluation-evaluators/agent-evaluators | Preview (per evaluator table) |
| `builtin.tool_call_accuracy`, `tool_selection`, `tool_input_accuracy`, `tool_output_utilization`, `tool_call_success`, `groundedness`, `relevance` | L:concepts/evaluation-evaluators/agent-evaluators; `samples/evaluations/agentic_evaluators/sample_tool_call_accuracy.py` | GA evaluators; OpenAPI tool not in the supported-tools list |
| `builtin.violence` (no judge) | L:concepts/evaluation-evaluators/risk-safety-evaluators | GA |
| `builtin.prohibited_actions`, `builtin.sensitive_data_leakage` (agent targets only) | L:concepts/evaluation-evaluators/risk-safety-evaluators | Preview |
| Rubric: `project.evaluators.create_version(name, evaluator_version={"categories":[EvaluatorCategory.QUALITY], "definition":{"type":EvaluatorDefinitionType.RUBRIC,"dimensions":[{"id","description","weight","always_applicable"}],"pass_threshold"}})` (`evaluations/create_rubric_evaluator.py`) | L:concepts/evaluation-evaluators/rubric-evaluators; `samples/evaluations/sample_rubric_evaluator_manual.py` | Preview feature (SDK evaluator lifecycle GA since 2.8.0; `.beta.evaluators` in older docs - helper supports both). Code and rubric registration and rubric generation explicitly send `Foundry-Features: Evaluations=V1Preview`. |
| Rubric generation: `project.evaluators.begin_create_generation_job(job=EvaluatorGenerationInputs(model, evaluator_name, evaluator_display_name, evaluator_description, sources=[AgentEvaluatorGenerationJobSource(agent_name), PromptEvaluatorGenerationJobSource(prompt)]))` | L:observability/how-to/evaluate-agent; `samples/evaluations/sample_rubric_evaluator_generation_basic.py`, `..._all_sources.py` | Preview |
| Rubric criterion `{"evaluator_name": <rubric>, "initialization_parameters": {"deployment_name": judge}, "data_mapping": {"query", "response": "{{sample.output_items}}"}}` | L:observability/how-to/evaluate-agent | Preview |
| Code-based evaluator: `create_version(... "definition": {"type": EvaluatorDefinitionType.CODE, "code_text", "init_parameters", "metrics", "data_schema"})`, entry point `grade(sample, item) -> float`, criterion without `data_mapping` (`evaluations/deterministic/register_code_evaluators.py`) | L:concepts/evaluation-evaluators/custom-evaluators; `samples/evaluations/sample_eval_catalog_code_based_evaluators.py` | Preview |
| Datasets: `project.datasets.upload_file(name, version, file_path)` (documented alternative to inline rows) | L:observability/quickstarts/quickstart-evaluate-hosted-agent | GA |

## Multi-turn simulation

| Call | Source | Status |
|---|---|---|
| `evals.runs.create(..., data_source={"type":"azure_ai_user_conversation_simulation","source":{...},"target":{"type":"azure_ai_agent",...},"model_configuration":{"model": simulator},"default_simulation_configuration":{"max_num_turns","conversation_repetitions","desired_num_turns"}}, extra_body={"evaluation_level":"conversation"})` (`evaluations/simulate_multiturn.py`) | L:observability/how-to/cloud-evaluation-simulate-conversations; `samples/evaluations/sample_multiturn_conversation_simulation.py` (GA data source since 2.8.0) | GA data source; conversation evaluators partly preview |
| Scenario rows `test_case_id`, `test_case_description` (1-2500 chars), `simulation_configuration {desired_num_turns, conversation_repetitions}` (`evaluations/datasets/multiturn_scenarios.jsonl`) | L:observability/how-to/cloud-evaluation-simulate-conversations | GA |
| Conversation-level `builtin.task_completion`, `customer_satisfaction`, `coherence` with `{"model": judge}` and canonical `messages` input | L:observability/how-to/cloud-evaluation-conversations; L:concepts/evaluation-evaluators/agent-evaluators | Preview (task completion, customer satisfaction) |

## Production monitoring

| Call | Source | Status |
|---|---|---|
| Responses scenario eval: `data_source_config={"type":"azure_ai_source","scenario":"responses"}`, criteria without `data_mapping` | L:observability/how-to/cloud-evaluation-deployed-interactions | GA |
| `project.evaluation_rules.create_or_update(id, evaluation_rule=EvaluationRule(display_name, description, action=ContinuousEvaluationRuleAction(eval_id, max_hourly_runs), event_type=EvaluationRuleEventType.RESPONSE_COMPLETED, filter=EvaluationRuleFilter(agent_name), enabled))` | L:observability/how-to/how-to-monitor-agents-dashboard; `samples/evaluations/sample_continuous_evaluation_rule.py` | Preview feature (stable SDK method) |
| `project.beta.schedules.create_or_update(schedule_id, schedule=Schedule(display_name, enabled, trigger=RecurrenceTrigger(interval, schedule=DailyRecurrenceSchedule(hours)), task=EvaluationScheduleTask(eval_id, eval_run)))` | L:observability/how-to/how-to-monitor-agents-dashboard; `samples/evaluations/sample_scheduled_evaluations.py` | Preview |
| Traces -> dataset: `project.datasets.begin_create_generation_job(job=EvaluationDataGenerationJobInputs(name, sources=[TracesDataGenerationJobSource(description, agent_name, start_time, end_time)], generation_configuration=TracesDataGenerationJobConfiguration(max_samples, redact_private_content=True), output_configuration=EvaluationDataGenerationJobOutputConfiguration(name, description, tags, write_mode=DataGenerationJobOutputWriteMode.MERGE)))` | L:observability/how-to/traces-to-dataset; `samples/datasets/sample_dataset_generation_job_traces_for_evaluation_merge.py` | GA in SDK 2.8.0 (docs may still say preview) |
| Portal: Traces > select trace > Add to dataset | L:observability/how-to/traces-to-dataset | Preview |

## Red teaming

| Call | Source | Status |
|---|---|---|
| `evals.create(data_source_config={"type":"azure_ai_source","scenario":"red_team"}, testing_criteria=[builtin.prohibited_actions, builtin.task_adherence (deployment_name), builtin.sensitive_data_leakage] with "evaluator_version": "1")` | L:how-to/develop/run-ai-red-teaming-cloud; `samples/red_team/` and `samples/evaluations/sample_redteam_evaluations.py` | Preview |
| `AzureAIAgentTarget(name, version, tool_descriptions=[{"name","description"}])` | same | Preview |
| `project.beta.evaluation_taxonomies.create(name, taxonomy=EvaluationTaxonomy(description, taxonomy_input=AgentTaxonomyInput(risk_categories=[RiskCategory.PROHIBITED_ACTIONS], target)))` | same; argument renamed `body` -> `taxonomy` (azure-ai-projects 2.x changelog) | Preview |
| `evals.runs.create(..., data_source={"type":"azure_ai_red_team","item_generation_params":{"type":"red_team_taxonomy","attack_strategies":["IndirectJailbreak"],"num_turns":5,"source":{"type":"file_id","id":taxonomy.id}},"target": target.as_dict()})` | same | Preview |
| Limits: Sweden Central among supported regions; prompt agents supported; Azure tool calls supported, non-Azure and function tools not; agentic risks single-turn, English, mock tools/synthetic data; harmful inputs redacted | L:how-to/develop/run-ai-red-teaming-cloud; L:concepts/ai-red-teaming-agent | Preview |

## Tracing and responsible observability

| Call | Source | Status |
|---|---|---|
| App Insights connected to the project -> server-side traces of prompt agents in the portal (search by response id) | L:observability/how-to/trace-agent-setup | GA/Preview per doc |
| `os.environ["AZURE_EXPERIMENTAL_ENABLE_GENAI_TRACING"]="true"`; `AIProjectInstrumentor().instrument(enable_content_recording=...)`; `configure_azure_monitor(connection_string=...)`; `project.telemetry.get_application_insights_connection_string()`; `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT` (`common/tracing.py`) | L:observability/how-to/trace-agent-client-side | Experimental |
| GenAI content routed to `AppGenAIContent`; `az rest --method patch .../workspaces/{ws}/tables/AppGenAIContent?api-version=2025-02-01 --body {"properties":{"protectionLevel":"Protected"}}`; readers need Privileged Monitoring Data Reader (`infra/protect_trace_content.*`) | L:observability/how-to/traces-sensitive-content | Preview |
| Human evaluation events: `logger.info("gen_ai.evaluation.result", extra={"microsoft.custom_event.name", "gen_ai.evaluation.name", "gen_ai.evaluation.score.label/value", "gen_ai.response.id", "microsoft.gen_ai.evaluation.actor.type": "human", "microsoft.gen_ai.human_evaluation.source": "builder"})` (`evaluations/calibrate_evaluator.py --emit-to-foundry`) | L:observability/how-to/trace-annotations | Preview |

## Infrastructure

| Item | Source | Status |
|---|---|---|
| `Microsoft.CognitiveServices/accounts@2025-06-01` (kind AIServices, S0, SystemAssigned, `allowProjectManagement`, `customSubDomainName`, `disableLocalAuth`), `accounts/projects@2025-06-01`, `accounts/deployments@2025-06-01` (GlobalStandard, `@batchSize(1)`) | L:how-to/create-projects; microsoft-foundry/foundry-samples infrastructure Bicep | GA |
| App Insights connection: `category: AppInsights`, `authType: ApiKey`, `isSharedToAll`, `credentials.key` = connection string, `metadata {ApiType: Azure, ResourceId}` | foundry-samples `01-connections/connection-application-insights.bicep` (account level); same schema used for the project connection | GA |
| `Microsoft.OperationalInsights/workspaces@2023-09-01`, `Microsoft.Insights/components@2020-02-02` (workspace-based) | Azure resource reference | GA |
| RBAC: project identity -> Foundry User (53ca6127-...) at account scope; Reader, Log Analytics Reader, Privileged Monitoring Data Reader on App Insights; user -> Foundry User, Log Analytics Reader (+ PMDR in dev) | L:concepts evaluation permissions page linked from the continuous-evaluation doc; foundry-samples | GA |
| `az containerapp up --source --ingress external --target-port --logs-workspace-id --logs-workspace-key --env-vars`, `az containerapp secret set`, `az containerapp update --set-env-vars ADMIN_KEY=secretref:admin-key --min-replicas 1 --max-replicas 1` | Azure CLI reference (containerapp) | GA |
| `az cognitiveservices model list -l <region>` (`model.lifecycleStatus`) | Azure CLI reference; model lifecycle/retirement docs | GA |

## Preview code and what could NOT be fully verified (risk)

| Item | File | Risk / mitigation |
|---|---|---|
| OpenAPI tool is not on the agent-evaluator supported-tools list | `common/eval_criteria.py` | Tool-use evaluators/groundedness may error; release gate shows `n/a`, gates do not depend on them; `--no-tool-evaluators` |
| Whether code-based evaluators see the agent's tool calls (`sample.output_items`) for agent targets | `checks.py` (`extract_sample`, `grade_for`) | Docs show `sample.output_text`; if items are invisible, `budget_compliance` degrades to a cap-only check (unit tested) |
| Mapping of `prohibited_actions` / `sensitive_data_leakage` for agent targets (`tool_calls` <- `{{sample.output_items}}`) | `common/eval_criteria.py` (`# PREVIEW API`) | Opt-in `--agent-safety` |
| Rubric evaluator on simulated conversations (canonical `messages`) | `evaluations/simulate_multiturn.py` (`# PREVIEW API`) | `--no-rubric` |
| Simulation `source` as `file_content` (the docs also show inline test cases and `file_id`) | `simulate_multiturn.py` | Switch to an uploaded dataset (`datasets.upload_file`) + `file_id` if refused |
| Simulator model value: Python sample passes the deployment name; REST doc shows `{connectionName}/{deployment}` | `simulate_multiturn.py` | Change `SIMULATOR_MODEL_DEPLOYMENT` format if refused |
| `agent_reference.version` for pinned versions (REST AgentReference has `version`; most samples omit it) | `common/clients.py` | Omitted unless a version is given |
| Taxonomy argument name (`taxonomy=` per 2.x changelog; doc snippet shows `body`) and RiskCategory members beyond PROHIBITED_ACTIONS | `redteam/run_cloud_red_team.py` (`# PREVIEW API`) | Unknown members are skipped with a warning |
| Cloud red teaming of a non-Azure OpenAPI tool | `redteam/run_cloud_red_team.py` | Documented limit; local XPIA test is the reliable signal |
| Response ids inside continuous-evaluation output items | `monitoring/trace_to_regression_case.py --from-continuous-eval` | Regex search; `--latest-failing` (local traffic log) is the primary path |
| Project-level App Insights connection (account-level pattern verified in foundry-samples) | `infra/main.bicep` | Both are created; portal Tracing page can (re)connect if needed |
| `initialization_parameters` key: samples use `deployment_name` for batch evaluators and `model` for simulation/continuous evaluation | `common/eval_criteria.py` | Followed each sample as published |
| `gpt-4.1-mini` deployability for new subscriptions (deprecated stage) | `infra/*` | Preflight warning + `gpt-5.4-mini` fallback |
