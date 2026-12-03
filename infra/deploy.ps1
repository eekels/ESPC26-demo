# Deploys everything for "Responsible AI After the Demo" and writes ..\.env  (PowerShell 7+)
#   1. Bicep: Log Analytics, Application Insights, Foundry resource + project, models, RBAC
#   2. Mock Cronos Travel API on Azure Container Apps (az containerapp up --source)
#   3. Anonymous OpenAPI project connection (ARM REST, authType None)
#   4. .env with all outputs
# Usage: ./infra/deploy.ps1 [-ResourceGroup rg-x] [-Location swedencentral]
[CmdletBinding()]
param(
    [string]$ResourceGroup = $(if ($env:RESOURCE_GROUP) { $env:RESOURCE_GROUP } else { 'rg-rai-after-the-demo' }),
    [string]$Location = $(if ($env:LOCATION) { $env:LOCATION } else { 'swedencentral' }),
    [string]$NamePrefix = $(if ($env:NAME_PREFIX) { $env:NAME_PREFIX } else { 'raidemo' }),
    [string]$AgentModelName = $(if ($env:AGENT_MODEL_NAME) { $env:AGENT_MODEL_NAME } else { 'gpt-4.1-mini' }),
    [string]$AgentModelVersion = $(if ($env:AGENT_MODEL_VERSION) { $env:AGENT_MODEL_VERSION } else { '2025-04-14' }),
    [string]$JudgeModelName = $(if ($env:JUDGE_MODEL_NAME) { $env:JUDGE_MODEL_NAME } else { 'gpt-5.4-mini' }),
    [string]$JudgeModelVersion = $(if ($env:JUDGE_MODEL_VERSION) { $env:JUDGE_MODEL_VERSION } else { '2026-03-17' }),
    [switch]$SeparateSimulator,
    [string]$ContainerAppName = 'cronos-travel-api',
    [string]$ContainerEnvName = 'cronos-travel-env',
    [string]$ConnectionName = 'cronos-travel-api'
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$ScriptDir = $PSScriptRoot
$Root = Split-Path $ScriptDir -Parent
$DeploymentName = 'rai-after-the-demo'
function Log($Message) { Write-Host "`n== $Message" -ForegroundColor Cyan }

Log '0. Preflight'
az account show --query "{subscription:name, id:id, user:user.name}" -o table
$SubscriptionId = az account show --query id -o tsv
az extension add --name containerapp --upgrade --only-show-errors -y
foreach ($ns in 'Microsoft.CognitiveServices', 'Microsoft.App', 'Microsoft.OperationalInsights', 'Microsoft.Insights') {
    az provider register --namespace $ns --only-show-errors | Out-Null
}
foreach ($model in @(@($AgentModelName, $AgentModelVersion), @($JudgeModelName, $JudgeModelVersion))) {
    $status = az cognitiveservices model list -l $Location `
        --query "[?model.name=='$($model[0])' && model.version=='$($model[1])'].model.lifecycleStatus | [0]" -o tsv
    Write-Host "Model $($model[0]) $($model[1]) in ${Location}: $status"
    if (-not $status -or $status -in @('Deprecating', 'Deprecated')) {
        Write-Warning "$($model[0]) may not be deployable for new customers. Fallback: -AgentModelName gpt-5.4-mini -AgentModelVersion 2026-03-17"
    }
}
$UserObjectId = ''
try { $UserObjectId = az ad signed-in-user show --query id -o tsv } catch { Write-Warning 'No signed-in user object id; skipping user role assignments.' }

Log '1. Resource group + Bicep (Foundry, models, App Insights, RBAC)'
az group create -n $ResourceGroup -l $Location -o none
az deployment group create -g $ResourceGroup -n $DeploymentName `
    --template-file (Join-Path $ScriptDir 'main.bicep') `
    --parameters "@$(Join-Path $ScriptDir 'main.parameters.json')" `
    --parameters location=$Location namePrefix=$NamePrefix `
    agentModelName=$AgentModelName agentModelVersion=$AgentModelVersion `
    judgeModelName=$JudgeModelName judgeModelVersion=$JudgeModelVersion `
    deploySeparateSimulator=$($SeparateSimulator.IsPresent.ToString().ToLower()) userPrincipalId=$UserObjectId `
    -o none

$outputs = az deployment group show -g $ResourceGroup -n $DeploymentName --query properties.outputs -o json | ConvertFrom-Json
$AccountName = $outputs.accountName.value
$ProjectName = $outputs.projectName.value
$ProjectEndpoint = $outputs.projectEndpoint.value
$AppInsightsId = $outputs.appInsightsId.value
$LawName = $outputs.logAnalyticsName.value
$LawCustomerId = $outputs.logAnalyticsCustomerId.value
Write-Host "Project endpoint: $ProjectEndpoint"

Log '2. Mock Cronos Travel API on Azure Container Apps'
$AdminKey = if ($env:TRAVEL_API_ADMIN_KEY) { $env:TRAVEL_API_ADMIN_KEY } else {
    [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(24)).Replace('+', '-').Replace('/', '_').TrimEnd('=')
}
$LawKey = az monitor log-analytics workspace get-shared-keys -g $ResourceGroup -n $LawName --query primarySharedKey -o tsv
az containerapp up `
    --name $ContainerAppName `
    --resource-group $ResourceGroup `
    --location $Location `
    --environment $ContainerEnvName `
    --source (Join-Path $Root 'mock_travel_api') `
    --ingress external `
    --target-port 8000 `
    --logs-workspace-id $LawCustomerId `
    --logs-workspace-key $LawKey `
    --env-vars SCENARIO_API_VERSION=v1 SCENARIO_INJECTION_ENABLED=true SCENARIO_AVAILABILITY_OUTAGE=true
# Admin key as a Container Apps secret; exactly one replica because demo state is in memory.
az containerapp secret set -n $ContainerAppName -g $ResourceGroup --secrets "admin-key=$AdminKey" -o none
az containerapp update -n $ContainerAppName -g $ResourceGroup `
    --set-env-vars "ADMIN_KEY=secretref:admin-key" --min-replicas 1 --max-replicas 1 -o none
$ApiFqdn = az containerapp show -n $ContainerAppName -g $ResourceGroup --query properties.configuration.ingress.fqdn -o tsv
$ApiUrl = "https://$ApiFqdn"
Write-Host "Travel API: $ApiUrl"

Log '3. Anonymous OpenAPI project connection (authType None)'
$ConnectionId = "/subscriptions/$SubscriptionId/resourceGroups/$ResourceGroup/providers/Microsoft.CognitiveServices/accounts/$AccountName/projects/$ProjectName/connections/$ConnectionName"
$BodyFile = Join-Path $ScriptDir '.openapi-connection.json'
@{ properties = @{ category = 'OpenAPI'; authType = 'None'; target = $ApiUrl; metadata = @{ type = 'openapi' } } } |
    ConvertTo-Json -Depth 5 | Set-Content -Path $BodyFile -Encoding utf8
try {
    az rest --method put --url "https://management.azure.com$($ConnectionId)?api-version=2025-06-01" --body "@$BodyFile" -o none
} finally {
    Remove-Item $BodyFile -ErrorAction SilentlyContinue
}
Write-Host "Connection: $ConnectionId"

Log '4. Writing .env'
$AppInsightsConnectionString = az resource show --ids $AppInsightsId --query properties.ConnectionString -o tsv
$EnvFile = Join-Path $Root '.env'
if (Test-Path $EnvFile) { Copy-Item $EnvFile "$EnvFile.bak" -Force }
@"
# Generated by infra/deploy.ps1 on $((Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')) - do not commit
FOUNDRY_PROJECT_ENDPOINT=$ProjectEndpoint
AGENT_MODEL_DEPLOYMENT=$($outputs.agentModelDeployment.value)
JUDGE_MODEL_DEPLOYMENT=$($outputs.judgeModelDeployment.value)
SIMULATOR_MODEL_DEPLOYMENT=$($outputs.simulatorModelDeployment.value)
TRAVEL_API_BASE_URL=$ApiUrl
TRAVEL_API_ADMIN_KEY=$AdminKey
OPENAPI_CONNECTION_ID=$ConnectionId
APPLICATIONINSIGHTS_CONNECTION_STRING=$AppInsightsConnectionString
# Trace profile: dev = content recording ON, prod = OFF. CONTENT_RECORDING overrides the profile.
TRACE_PROFILE=dev
CONTENT_RECORDING=true
# Used by infra/protect_trace_content.ps1 and cleanup
AZURE_RESOURCE_GROUP=$ResourceGroup
LOG_ANALYTICS_WORKSPACE=$LawName
"@ | Set-Content -Path $EnvFile -Encoding utf8

Log 'Done'
Write-Host 'Next:  python -m pip install -r requirements.txt'
Write-Host '       python agents/deploy_agents.py; python agents/smoke_test.py'
Write-Host "Portal: https://ai.azure.com  (project $ProjectName)"
Write-Host "Cleanup: az group delete -n $ResourceGroup --yes --no-wait"
