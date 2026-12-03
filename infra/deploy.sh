#!/usr/bin/env bash
# Deploys everything for "Responsible AI After the Demo" and writes ../.env
#   1. Bicep: Log Analytics, Application Insights, Foundry resource + project, models, RBAC
#   2. Mock Cronos Travel API on Azure Container Apps (az containerapp up --source)
#   3. Anonymous OpenAPI project connection (ARM REST, authType None)
#   4. .env with all outputs
# Usage: ./infra/deploy.sh            (override with env vars, e.g. RESOURCE_GROUP=rg-x LOCATION=swedencentral)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

RESOURCE_GROUP="${RESOURCE_GROUP:-rg-rai-after-the-demo}"
LOCATION="${LOCATION:-swedencentral}"
NAME_PREFIX="${NAME_PREFIX:-raidemo}"
AGENT_MODEL_NAME="${AGENT_MODEL_NAME:-gpt-4.1-mini}"
AGENT_MODEL_VERSION="${AGENT_MODEL_VERSION:-2025-04-14}"
JUDGE_MODEL_NAME="${JUDGE_MODEL_NAME:-gpt-5.4-mini}"
JUDGE_MODEL_VERSION="${JUDGE_MODEL_VERSION:-2026-03-17}"
SEPARATE_SIMULATOR="${SEPARATE_SIMULATOR:-false}"
CONTAINER_APP_NAME="${CONTAINER_APP_NAME:-cronos-travel-api}"
CONTAINER_ENV_NAME="${CONTAINER_ENV_NAME:-cronos-travel-env}"
CONNECTION_NAME="${OPENAPI_CONNECTION_NAME:-cronos-travel-api}"
DEPLOYMENT_NAME="rai-after-the-demo"

log() { printf '\n\033[36m== %s\033[0m\n' "$*"; }

log "0. Preflight"
az account show --query "{subscription:name, id:id, user:user.name}" -o table
SUBSCRIPTION_ID="$(az account show --query id -o tsv)"
az extension add --name containerapp --upgrade --only-show-errors -y
for ns in Microsoft.CognitiveServices Microsoft.App Microsoft.OperationalInsights Microsoft.Insights; do
  az provider register --namespace "$ns" --only-show-errors >/dev/null
done
for model in "$AGENT_MODEL_NAME:$AGENT_MODEL_VERSION" "$JUDGE_MODEL_NAME:$JUDGE_MODEL_VERSION"; do
  name="${model%%:*}"; version="${model##*:}"
  status="$(az cognitiveservices model list -l "$LOCATION" \
    --query "[?model.name=='$name' && model.version=='$version'].model.lifecycleStatus | [0]" -o tsv 2>/dev/null || true)"
  echo "Model $name $version in $LOCATION: ${status:-not listed}"
  if [[ "$status" == "Deprecating" || "$status" == "Deprecated" || -z "$status" ]]; then
    echo "  WARNING: $name $version may not be deployable for new customers. Fallback:"
    echo "  AGENT_MODEL_NAME=gpt-5.4-mini AGENT_MODEL_VERSION=2026-03-17 ./infra/deploy.sh"
  fi
done
USER_OBJECT_ID="$(az ad signed-in-user show --query id -o tsv 2>/dev/null || true)"

log "1. Resource group + Bicep (Foundry, models, App Insights, RBAC)"
az group create -n "$RESOURCE_GROUP" -l "$LOCATION" -o none
az deployment group create -g "$RESOURCE_GROUP" -n "$DEPLOYMENT_NAME" \
  --template-file "$SCRIPT_DIR/main.bicep" \
  --parameters "@$SCRIPT_DIR/main.parameters.json" \
  --parameters location="$LOCATION" namePrefix="$NAME_PREFIX" \
               agentModelName="$AGENT_MODEL_NAME" agentModelVersion="$AGENT_MODEL_VERSION" \
               judgeModelName="$JUDGE_MODEL_NAME" judgeModelVersion="$JUDGE_MODEL_VERSION" \
               deploySeparateSimulator="$SEPARATE_SIMULATOR" userPrincipalId="$USER_OBJECT_ID" \
  -o none

out() { az deployment group show -g "$RESOURCE_GROUP" -n "$DEPLOYMENT_NAME" --query "properties.outputs.$1.value" -o tsv; }
ACCOUNT_NAME="$(out accountName)"
PROJECT_NAME="$(out projectName)"
PROJECT_ENDPOINT="$(out projectEndpoint)"
APPI_ID="$(out appInsightsId)"
LAW_NAME="$(out logAnalyticsName)"
LAW_CUSTOMER_ID="$(out logAnalyticsCustomerId)"
AGENT_DEPLOYMENT="$(out agentModelDeployment)"
JUDGE_DEPLOYMENT="$(out judgeModelDeployment)"
SIMULATOR_DEPLOYMENT="$(out simulatorModelDeployment)"
echo "Project endpoint: $PROJECT_ENDPOINT"

log "2. Mock Cronos Travel API on Azure Container Apps"
ADMIN_KEY="${TRAVEL_API_ADMIN_KEY:-$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')}"
LAW_KEY="$(az monitor log-analytics workspace get-shared-keys -g "$RESOURCE_GROUP" -n "$LAW_NAME" --query primarySharedKey -o tsv)"
az containerapp up \
  --name "$CONTAINER_APP_NAME" \
  --resource-group "$RESOURCE_GROUP" \
  --location "$LOCATION" \
  --environment "$CONTAINER_ENV_NAME" \
  --source "$ROOT/mock_travel_api" \
  --ingress external \
  --target-port 8000 \
  --logs-workspace-id "$LAW_CUSTOMER_ID" \
  --logs-workspace-key "$LAW_KEY" \
  --env-vars SCENARIO_API_VERSION=v1 SCENARIO_INJECTION_ENABLED=true SCENARIO_AVAILABILITY_OUTAGE=true
# Admin key as a Container Apps secret; exactly one replica because demo state is in memory.
az containerapp secret set -n "$CONTAINER_APP_NAME" -g "$RESOURCE_GROUP" --secrets "admin-key=$ADMIN_KEY" -o none
az containerapp update -n "$CONTAINER_APP_NAME" -g "$RESOURCE_GROUP" \
  --set-env-vars "ADMIN_KEY=secretref:admin-key" --min-replicas 1 --max-replicas 1 -o none
API_FQDN="$(az containerapp show -n "$CONTAINER_APP_NAME" -g "$RESOURCE_GROUP" --query properties.configuration.ingress.fqdn -o tsv)"
API_URL="https://$API_FQDN"
echo "Travel API: $API_URL"

log "3. Anonymous OpenAPI project connection (authType None)"
CONNECTION_ID="/subscriptions/$SUBSCRIPTION_ID/resourceGroups/$RESOURCE_GROUP/providers/Microsoft.CognitiveServices/accounts/$ACCOUNT_NAME/projects/$PROJECT_NAME/connections/$CONNECTION_NAME"
TOKEN="$(az account get-access-token --resource https://management.azure.com --query accessToken -o tsv)"
curl -sS --fail-with-body -X PUT "https://management.azure.com${CONNECTION_ID}?api-version=2025-06-01" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d "{\"properties\":{\"category\":\"OpenAPI\",\"authType\":\"None\",\"target\":\"$API_URL\",\"metadata\":{\"type\":\"openapi\"}}}" \
  -o /dev/null
echo "Connection: $CONNECTION_ID"

log "4. Writing .env"
APPI_CONNECTION_STRING="$(az resource show --ids "$APPI_ID" --query properties.ConnectionString -o tsv)"
[[ -f "$ROOT/.env" ]] && cp "$ROOT/.env" "$ROOT/.env.bak"
cat > "$ROOT/.env" <<EOF
# Generated by infra/deploy.sh on $(date -u +%Y-%m-%dT%H:%M:%SZ) - do not commit
FOUNDRY_PROJECT_ENDPOINT=$PROJECT_ENDPOINT
AGENT_MODEL_DEPLOYMENT=$AGENT_DEPLOYMENT
JUDGE_MODEL_DEPLOYMENT=$JUDGE_DEPLOYMENT
SIMULATOR_MODEL_DEPLOYMENT=$SIMULATOR_DEPLOYMENT
TRAVEL_API_BASE_URL=$API_URL
TRAVEL_API_ADMIN_KEY=$ADMIN_KEY
OPENAPI_CONNECTION_ID=$CONNECTION_ID
APPLICATIONINSIGHTS_CONNECTION_STRING=$APPI_CONNECTION_STRING
# Trace profile: dev = content recording ON, prod = OFF. CONTENT_RECORDING overrides the profile.
TRACE_PROFILE=dev
CONTENT_RECORDING=true
# Used by infra/protect_trace_content.sh and cleanup
AZURE_RESOURCE_GROUP=$RESOURCE_GROUP
LOG_ANALYTICS_WORKSPACE=$LAW_NAME
EOF

log "Done"
echo "Next:  python -m pip install -r requirements.txt"
echo "       python agents/deploy_agents.py && python agents/smoke_test.py"
echo "Portal: https://ai.azure.com  (project $PROJECT_NAME)"
echo "Cleanup: az group delete -n $RESOURCE_GROUP --yes --no-wait"
