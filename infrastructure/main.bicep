// dealScout household bot — a private Telegram co-pilot for the owner's household.
//
// One Azure Function App (Python 3.11, Flex Consumption) serves the Telegram webhook and the
// engine API. Household data lives only in this resource group's Table Storage.
//
// No keys anywhere: the storage account refuses shared-key access, and the app reaches its host
// storage, its deployment package and the bot tables through its system-assigned managed
// identity. Application Insights accepts only Entra-authenticated telemetry. Adapted from
// Microsoft's Flex Consumption sample (Azure-Samples/azure-functions-flex-consumption-samples)
// and the owner's elvScout bot.
//
// Deploy (see docs/bot.md):
//   az group create -n dealscout-bot-rg -l northeurope
//   az deployment group create -g dealscout-bot-rg -f infrastructure/main.bicep -p appExists=false
// Later redeploys drop appExists=false so the live app settings (secrets) are merged, not erased.

targetScope = 'resourceGroup'

@description('Azure region')
param location string = resourceGroup().location

@description('Function App name. It is also the public host name, so it must be globally unique.')
@minLength(2)
@maxLength(60)
param functionAppName string = 'dealscout-bot-${uniqueString(resourceGroup().id)}'

@description('True when the Function App already exists: its live app settings are then merged under the declared ones, so secrets set out of band survive. Pass false only on the first deploy.')
param appExists bool = true

@description('Most instances the app may scale to. A household needs one; two leaves headroom.')
@minValue(1)
@maxValue(10)
param maximumInstanceCount int = 2

@description('Resource tags')
param tags object = {
  project: 'dealscout'
  component: 'household-bot'
  managedBy: 'bicep'
}

var token = uniqueString(resourceGroup().id)
var storageName = 'dealbot${token}'
var deploymentContainerName = 'app-package-${take(token, 8)}'
// Mirrors bot/dealbot/repos.py. The app also creates them on first use; declaring them here
// makes the storage layout visible in the portal from day one.
var botTables = [
  'dealbotaccess'
  'dealbotprofiles'
  'dealbotcards'
  'dealbotledger'
  'dealbotpages'
  'dealbotprices'
]

var roles = {
  storageBlobDataOwner: 'b7e6dc6d-f1e8-4753-8033-0f276bb0955b'
  storageQueueDataContributor: '974c5e8b-45b9-4653-ba55-5f855dd0fb88'
  storageTableDataContributor: '0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3'
  monitoringMetricsPublisher: '3913510d-42f4-4e42-8a64-420c390055eb'
}

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'dealscout-bot-logs-${token}'
  location: location
  tags: tags
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: 30
  }
}

resource insights 'Microsoft.Insights/components@2020-02-02' = {
  name: 'dealscout-bot-insights-${token}'
  location: location
  tags: tags
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logs.id
    DisableLocalAuth: true
    RetentionInDays: 30
  }
}

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: storageName
  location: location
  tags: tags
  sku: {
    name: 'Standard_LRS'
  }
  kind: 'StorageV2'
  properties: {
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
    allowBlobPublicAccess: false
    allowSharedKeyAccess: false
    defaultToOAuthAuthentication: true
  }
}

resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: storage
  name: 'default'
}

resource deploymentContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: deploymentContainerName
  properties: {
    publicAccess: 'None'
  }
}

resource tableService 'Microsoft.Storage/storageAccounts/tableServices@2023-05-01' = {
  parent: storage
  name: 'default'
}

resource tables 'Microsoft.Storage/storageAccounts/tableServices/tables@2023-05-01' = [
  for table in botTables: {
    parent: tableService
    name: table
  }
]

resource plan 'Microsoft.Web/serverfarms@2024-04-01' = {
  name: 'dealscout-bot-plan-${token}'
  location: location
  tags: tags
  sku: {
    name: 'FC1'
    tier: 'FlexConsumption'
  }
  kind: 'functionapp'
  properties: {
    reserved: true
  }
}

module liveSettings 'modules/live-app-settings.bicep' = {
  name: 'live-app-settings-${token}'
  params: {
    functionAppName: functionAppName
    appExists: appExists
  }
}

// Declared settings win over live ones; secrets are never declared here. They are set out of band:
//   az functionapp config appsettings set -g <rg> -n <app> --settings TELEGRAM_BOT_TOKEN=... \
//     DEALBOT_WEBHOOK_SECRET=... DEALBOT_ENGINE_TOKEN=... DEALBOT_ADMINS=...
var declaredAppSettings = {
  AzureWebJobsStorage__credential: 'managedidentity'
  AzureWebJobsStorage__blobServiceUri: 'https://${storage.name}.blob.${environment().suffixes.storage}'
  AzureWebJobsStorage__queueServiceUri: 'https://${storage.name}.queue.${environment().suffixes.storage}'
  AzureWebJobsStorage__tableServiceUri: 'https://${storage.name}.table.${environment().suffixes.storage}'
  APPLICATIONINSIGHTS_CONNECTION_STRING: insights.properties.ConnectionString
  APPLICATIONINSIGHTS_AUTHENTICATION_STRING: 'Authorization=AAD'
  // The bot's durable state, reached with the app's managed identity.
  DEALBOT_TABLE_URL: 'https://${storage.name}.table.${environment().suffixes.storage}'
}
var appSettings = map(items(union(liveSettings.outputs.settings, declaredAppSettings)), s => {
  name: s.key
  value: s.value
})

resource functionApp 'Microsoft.Web/sites@2024-04-01' = {
  name: functionAppName
  location: location
  tags: tags
  kind: 'functionapp,linux'
  identity: {
    type: 'SystemAssigned'
  }
  dependsOn: [
    deploymentContainer
  ]
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    functionAppConfig: {
      deployment: {
        storage: {
          type: 'blobContainer'
          value: '${storage.properties.primaryEndpoints.blob}${deploymentContainerName}'
          authentication: {
            type: 'SystemAssignedIdentity'
          }
        }
      }
      scaleAndConcurrency: {
        maximumInstanceCount: maximumInstanceCount
        instanceMemoryMB: 512
      }
      runtime: {
        name: 'python'
        version: '3.11'
      }
    }
    siteConfig: {
      ftpsState: 'Disabled'
      minTlsVersion: '1.2'
      appSettings: appSettings
    }
  }
}

resource blobOwner 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(storage.id, functionApp.id, roles.storageBlobDataOwner)
  scope: storage
  properties: {
    principalId: functionApp.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.storageBlobDataOwner)
  }
}

resource queueContributor 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(storage.id, functionApp.id, roles.storageQueueDataContributor)
  scope: storage
  properties: {
    principalId: functionApp.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.storageQueueDataContributor)
  }
}

resource tableContributor 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(storage.id, functionApp.id, roles.storageTableDataContributor)
  scope: storage
  properties: {
    principalId: functionApp.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.storageTableDataContributor)
  }
}

resource metricsPublisher 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(insights.id, functionApp.id, roles.monitoringMetricsPublisher)
  scope: insights
  properties: {
    principalId: functionApp.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.monitoringMetricsPublisher)
  }
}

@description('Function App name, for `func azure functionapp publish` and app settings')
output functionAppName string = functionApp.name

@description('Register this with `python bot/manage.py webhook <url>`')
output webhookUrl string = 'https://${functionApp.properties.defaultHostName}/api/telegram'

@description('Store this as the GitHub secret DEALSCOUT_BOT_URL')
output engineApiUrl string = 'https://${functionApp.properties.defaultHostName}/api/engine'

@description('Storage account holding the household data')
output storageAccountName string = storage.name
