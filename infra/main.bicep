targetScope = 'subscription'

@minLength(1)
@maxLength(32)
param environmentName string
@description('Recipient-selected region supporting Search Basic, semantic ranking and the embedding deployment. Availability and quota must be checked before deployment.')
param location string
@description('Object ID of the recipient user who configures and runs the demo; not an application/client ID.')
@minLength(36)
@maxLength(36)
param presenterPrincipalId string
param resourceGroupName string = 'rg-archive-${environmentName}'
param searchName string = 'srch-${uniqueString(subscription().id, environmentName)}'
param storageName string = 'starc${uniqueString(subscription().id, environmentName)}'
param foundryName string = 'ai-archive-${uniqueString(subscription().id, environmentName)}'
param embeddingDeploymentName string = 'archive-embeddings'
@description('Small regional pay-per-token default. Confirm the selected SKU is supported for this model, subscription and region; no quota availability is implied.')
param embeddingSku string = 'Standard'
@description('Quota allocation units, not a spending cap. Confirm model/SKU capacity availability before deployment.')
@minValue(1)
param embeddingCapacity int = 1

var tags = {
  'azd-env-name': environmentName
}

resource demoResourceGroup 'Microsoft.Resources/resourceGroups@2023-07-01' = {
  name: resourceGroupName
  location: location
  tags: tags
}

module resources './modules/resources.bicep' = {
  name: '${environmentName}-resources'
  scope: demoResourceGroup
  params: {
    location: location
    tags: tags
    searchName: searchName
    storageName: storageName
    foundryName: foundryName
    embeddingDeploymentName: embeddingDeploymentName
    embeddingSku: embeddingSku
    embeddingCapacity: embeddingCapacity
    presenterPrincipalId: presenterPrincipalId
  }
}

output AZURE_ENV_NAME string = environmentName
output AZURE_SUBSCRIPTION_ID string = subscription().subscriptionId
output AZURE_TENANT_ID string = tenant().tenantId
output AZURE_RESOURCE_GROUP string = demoResourceGroup.name
output AZURE_SEARCH_SERVICE_NAME string = searchName
output AZURE_STORAGE_ACCOUNT_NAME string = storageName
output AZURE_FOUNDRY_NAME string = foundryName
output AZURE_OPENAI_EMBEDDING_DEPLOYMENT string = embeddingDeploymentName
