// Responsible AI After the Demo (ESPC26) - Foundry infrastructure.
// Log Analytics + Application Insights, Foundry resource (AIServices) with a project, model
// deployments, Application Insights connections for tracing and the RBAC needed for
// continuous evaluation. The mock Travel API (Container Apps) and the anonymous OpenAPI
// connection are created by deploy.sh / deploy.ps1.
// References: https://learn.microsoft.com/azure/foundry/how-to/create-projects
//             https://github.com/microsoft-foundry/foundry-samples (infrastructure Bicep)

targetScope = 'resourceGroup'

@description('Azure region. Sweden Central keeps data in the EU and supports cloud red teaming.')
param location string = resourceGroup().location

@description('Short lowercase prefix for resource names.')
@maxLength(10)
param namePrefix string = 'raidemo'

@description('Foundry project name.')
param projectName string = 'travel-concierge'

@description('Agent model (deployment name = model name).')
param agentModelName string = 'gpt-4.1-mini'
param agentModelVersion string = '2025-04-14'
param agentModelCapacity int = 50

@description('Judge model for evaluators (rubric doc: gpt-5.4-mini recommended).')
param judgeModelName string = 'gpt-5.4-mini'
param judgeModelVersion string = '2026-03-17'
param judgeModelCapacity int = 100

@description('Deploy a separate simulator model (otherwise the judge deployment is reused).')
param deploySeparateSimulator bool = false
param simulatorModelName string = 'gpt-4.1'
param simulatorModelVersion string = '2025-04-14'
param simulatorModelCapacity int = 50

@description('Deployment type of all model deployments.')
param deploymentSkuName string = 'GlobalStandard'

@description('Log Analytics retention in days (trace retention talking point).')
@minValue(30)
@maxValue(730)
param logRetentionDays int = 30

@description('Object id of the presenter (az ad signed-in-user show --query id). Empty = no user role assignments.')
param userPrincipalId string = ''

@allowed([
  'User'
  'ServicePrincipal'
  'Group'
])
param userPrincipalType string = 'User'

@description('Dev only: allow the presenter to read protected GenAI content (Privileged Monitoring Data Reader).')
param userCanReadTraceContent bool = true

var suffix = substring(uniqueString(resourceGroup().id, namePrefix), 0, 6)
var accountName = '${namePrefix}-foundry-${suffix}'
var logAnalyticsName = '${namePrefix}-law-${suffix}'
var appInsightsName = '${namePrefix}-appi-${suffix}'

// Built-in role definition ids.
var roleFoundryUser = '53ca6127-db72-4b80-b1b0-d745d6d5456d'
var roleReader = 'acdd72a7-3385-48ef-bd42-f606fba81ae7'
var roleLogAnalyticsReader = '73c42c96-874c-492b-b04d-ab87d138a893'
var rolePrivilegedMonitoringDataReader = 'dbc9c667-e97f-4491-aee6-90b9cf960190'

var agentDeployment = [
  {
    name: agentModelName
    version: agentModelVersion
    capacity: agentModelCapacity
  }
]
var judgeDeployment = judgeModelName == agentModelName ? [] : [
  {
    name: judgeModelName
    version: judgeModelVersion
    capacity: judgeModelCapacity
  }
]
var simulatorDeployment = deploySeparateSimulator && simulatorModelName != agentModelName && simulatorModelName != judgeModelName ? [
  {
    name: simulatorModelName
    version: simulatorModelVersion
    capacity: simulatorModelCapacity
  }
] : []
var projectAppInsightsRoleIds = [
  roleReader
  roleLogAnalyticsReader
  rolePrivilegedMonitoringDataReader
]
var modelDeployments = concat(agentDeployment, judgeDeployment, simulatorDeployment)

resource logAnalytics 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: logAnalyticsName
  location: location
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: logRetentionDays
  }
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: appInsightsName
  location: location
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logAnalytics.id
    IngestionMode: 'LogAnalytics'
  }
}

resource account 'Microsoft.CognitiveServices/accounts@2025-06-01' = {
  name: accountName
  location: location
  kind: 'AIServices'
  sku: {
    name: 'S0'
  }
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    allowProjectManagement: true
    customSubDomainName: accountName
    publicNetworkAccess: 'Enabled'
    disableLocalAuth: true
  }
}

resource project 'Microsoft.CognitiveServices/accounts/projects@2025-06-01' = {
  parent: account
  name: projectName
  location: location
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    displayName: 'Travel concierge (ESPC26 Responsible AI demo)'
    description: 'Prompt agents, evaluations and tracing for "Responsible AI After the Demo".'
  }
  // Account child writes must not overlap: models -> account connection -> project.
  dependsOn: [
    accountAppInsightsConnection
  ]
}

@batchSize(1)
resource deployments 'Microsoft.CognitiveServices/accounts/deployments@2025-06-01' = [for model in modelDeployments: {
  parent: account
  name: model.name
  sku: {
    name: deploymentSkuName
    capacity: model.capacity
  }
  properties: {
    model: {
      format: 'OpenAI'
      name: model.name
      version: model.version
    }
  }
}]

// Application Insights connection on the account (pattern of foundry-samples connection-application-insights.bicep)
resource accountAppInsightsConnection 'Microsoft.CognitiveServices/accounts/connections@2025-06-01' = {
  parent: account
  name: '${accountName}-appinsights'
  properties: {
    category: 'AppInsights'
    target: appInsights.id
    authType: 'ApiKey'
    isSharedToAll: true
    credentials: {
      key: appInsights.properties.ConnectionString
    }
    metadata: {
      ApiType: 'Azure'
      ResourceId: appInsights.id
    }
  }
  dependsOn: [
    deployments
  ]
}

// ... and on the project, so project tracing and the portal Traces view use it.
resource projectAppInsightsConnection 'Microsoft.CognitiveServices/accounts/projects/connections@2025-06-01' = {
  parent: project
  name: 'appinsights-tracing'
  properties: {
    category: 'AppInsights'
    target: appInsights.id
    authType: 'ApiKey'
    isSharedToAll: true
    credentials: {
      key: appInsights.properties.ConnectionString
    }
    metadata: {
      ApiType: 'Azure'
      ResourceId: appInsights.id
    }
  }
}

// Continuous evaluation runs as the project managed identity: Foundry User on the Foundry
// resource (account scope also authorizes model inference for the judge).
resource projectFoundryUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(account.id, project.id, roleFoundryUser)
  scope: account
  properties: {
    principalId: project.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleFoundryUser)
  }
}

// Trace-based evaluation reads Application Insights as the project identity.
resource projectAppInsightsRoles 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for roleId in projectAppInsightsRoleIds: {
  name: guid(appInsights.id, project.id, roleId)
  scope: appInsights
  properties: {
    principalId: project.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleId)
  }
}]

// Presenter: use agents/evaluations (Foundry User) and read traces (Log Analytics Reader).
resource userFoundryUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(userPrincipalId)) {
  name: guid(account.id, userPrincipalId, roleFoundryUser)
  scope: account
  properties: {
    principalId: userPrincipalId
    principalType: userPrincipalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleFoundryUser)
  }
}

resource userLogAnalyticsReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(userPrincipalId)) {
  name: guid(appInsights.id, userPrincipalId, roleLogAnalyticsReader)
  scope: appInsights
  properties: {
    principalId: userPrincipalId
    principalType: userPrincipalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleLogAnalyticsReader)
  }
}

// Dev only: reading prompt/response content in the protected AppGenAIContent table.
resource userContentReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(userPrincipalId) && userCanReadTraceContent) {
  name: guid(appInsights.id, userPrincipalId, rolePrivilegedMonitoringDataReader)
  scope: appInsights
  properties: {
    principalId: userPrincipalId
    principalType: userPrincipalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', rolePrivilegedMonitoringDataReader)
  }
}

output accountName string = account.name
output projectName string = project.name
output projectEndpoint string = 'https://${accountName}.services.ai.azure.com/api/projects/${projectName}'
output projectPrincipalId string = project.identity.principalId
output appInsightsId string = appInsights.id
output appInsightsName string = appInsights.name
output logAnalyticsName string = logAnalytics.name
output logAnalyticsId string = logAnalytics.id
output logAnalyticsCustomerId string = logAnalytics.properties.customerId
output agentModelDeployment string = agentModelName
output judgeModelDeployment string = judgeModelName
output simulatorModelDeployment string = deploySeparateSimulator ? simulatorModelName : judgeModelName
