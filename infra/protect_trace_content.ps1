# Responsible observability: protect the AppGenAIContent table (prompt/response/tool content of
# GenAI traces) so that only principals with "Privileged Monitoring Data Reader" can read it.
# Docs: https://learn.microsoft.com/azure/foundry/observability/how-to/traces-sensitive-content
# Usage: ./infra/protect_trace_content.ps1 [-ReaderObjectId <guid>]
[CmdletBinding()]
param([string]$ReaderObjectId = '')
$ErrorActionPreference = 'Stop'
$Root = Split-Path $PSScriptRoot -Parent
$envValues = @{}
Get-Content (Join-Path $Root '.env') | Where-Object { $_ -match '^[A-Z_]+=' } | ForEach-Object {
    $key, $value = $_ -split '=', 2; $envValues[$key] = $value
}
$Sub = az account show --query id -o tsv
$WsId = "/subscriptions/$Sub/resourceGroups/$($envValues.AZURE_RESOURCE_GROUP)/providers/Microsoft.OperationalInsights/workspaces/$($envValues.LOG_ANALYTICS_WORKSPACE)"
$BodyFile = Join-Path $PSScriptRoot '.protect-table.json'
'{"properties":{"protectionLevel":"Protected"}}' | Set-Content -Path $BodyFile -Encoding utf8
try {
    az rest --method patch --url "https://management.azure.com$WsId/tables/AppGenAIContent?api-version=2025-02-01" --body "@$BodyFile" -o none
} finally { Remove-Item $BodyFile -ErrorAction SilentlyContinue }
az rest --method get --url "https://management.azure.com$WsId/tables/AppGenAIContent?api-version=2025-02-01" `
    --query "{table:name, protectionLevel:properties.protectionLevel, retentionInDays:properties.retentionInDays}" -o table
if ($ReaderObjectId) {
    $AppiId = az resource list -g $envValues.AZURE_RESOURCE_GROUP --resource-type Microsoft.Insights/components --query "[0].id" -o tsv
    az role assignment create --assignee $ReaderObjectId --role 'Privileged Monitoring Data Reader' --scope $AppiId -o none
    Write-Host "Granted Privileged Monitoring Data Reader to $ReaderObjectId"
}
Write-Host 'Who may read trace content: only principals with Privileged Monitoring Data Reader (review in IAM).'
