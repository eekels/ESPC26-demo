#!/usr/bin/env bash
# Responsible observability: protect the AppGenAIContent table (prompt/response/tool content of
# GenAI traces) so that only principals with "Privileged Monitoring Data Reader" can read it.
# Docs: https://learn.microsoft.com/azure/foundry/observability/how-to/traces-sensitive-content
# Usage: ./infra/protect_trace_content.sh [reader-object-id]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
set -a; source "$ROOT/.env"; set +a
SUB="$(az account show --query id -o tsv)"
WS_ID="/subscriptions/$SUB/resourceGroups/$AZURE_RESOURCE_GROUP/providers/Microsoft.OperationalInsights/workspaces/$LOG_ANALYTICS_WORKSPACE"

echo "Protecting AppGenAIContent in $LOG_ANALYTICS_WORKSPACE"
az rest --method patch \
  --url "https://management.azure.com$WS_ID/tables/AppGenAIContent?api-version=2025-02-01" \
  --body '{"properties":{"protectionLevel":"Protected"}}' -o none
az rest --method get --url "https://management.azure.com$WS_ID/tables/AppGenAIContent?api-version=2025-02-01" \
  --query "{table:name, protectionLevel:properties.protectionLevel, retentionInDays:properties.retentionInDays}" -o table

if [[ -n "${1:-}" ]]; then
  APPI_ID="$(az resource list -g "$AZURE_RESOURCE_GROUP" --resource-type Microsoft.Insights/components --query "[0].id" -o tsv)"
  az role assignment create --assignee "$1" --role "Privileged Monitoring Data Reader" --scope "$APPI_ID" -o none
  echo "Granted Privileged Monitoring Data Reader to $1 on $APPI_ID"
fi
echo "Who may read trace content: only principals with Privileged Monitoring Data Reader (review in IAM)."
