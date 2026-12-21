@description('Azure region')
param location string = resourceGroup().location

@description('Globally unique Container Registry name')
param registryName string

@description('Container Apps environment name')
param environmentName string = 'graduation-env'

resource registry 'Microsoft.ContainerRegistry/registries@2023-11-01' = {
  name: registryName
  location: location
  sku: {
    name: 'Basic'
  }
  properties: {
    adminUserEnabled: false
  }
}

resource environment 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: environmentName
  location: location
  properties: {}
}

output registryLoginServer string = registry.properties.loginServer
output environmentId string = environment.id
