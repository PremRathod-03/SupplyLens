targetScope = 'resourceGroup'
param location string = resourceGroup().location
param environmentId string
param backendImage string
param frontendImage string
@secure()
param databaseUrlSecret string
@secure()
param neo4jPassword string
@secure()
param viewerToken string
@secure()
param analystToken string
@secure()
param operatorToken string
param postgresHost string
param postgresDb string
param postgresUser string
param neo4jHost string

resource backend 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'supplylens-api'
  location: location
  properties: {
    managedEnvironmentId: environmentId
    configuration: {
      ingress: { external: false, targetPort: 8000, transport: 'auto' }
      secrets: [
        { name: 'db-password', value: databaseUrlSecret }
        { name: 'neo-password', value: neo4jPassword }
        { name: 'viewer', value: viewerToken }
        { name: 'analyst', value: analystToken }
        { name: 'operator', value: operatorToken }
      ]
    }
    template: {
      containers: [{
        name: 'api'
        image: backendImage
        resources: { cpu: json('0.5'), memory: '1Gi' }
        env: [
          { name: 'APP_ENV', value: 'production' }
          { name: 'AUTH_ENABLED', value: 'true' }
          { name: 'POSTGRES_HOST', value: postgresHost }
          { name: 'POSTGRES_DB', value: postgresDb }
          { name: 'POSTGRES_USER', value: postgresUser }
          { name: 'POSTGRES_PASSWORD', secretRef: 'db-password' }
          { name: 'NEO4J_HOST', value: neo4jHost }
          { name: 'NEO4J_PASSWORD', secretRef: 'neo-password' }
          { name: 'VIEWER_TOKEN', secretRef: 'viewer' }
          { name: 'ANALYST_TOKEN', secretRef: 'analyst' }
          { name: 'OPERATOR_TOKEN', secretRef: 'operator' }
        ]
        probes: [{ type: 'Liveness', httpGet: { path: '/api/v1/health/live', port: 8000 } }]
      }]
      scale: { minReplicas: 1, maxReplicas: 1 }
    }
  }
}

resource frontend 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'supplylens-ui'
  location: location
  properties: {
    managedEnvironmentId: environmentId
    configuration: { ingress: { external: false, targetPort: 8080, transport: 'auto' } }
    template: {
      containers: [{
        name: 'ui'
        image: frontendImage
        resources: { cpu: json('0.25'), memory: '0.5Gi' }
        env: [{ name: 'BACKEND_HOST', value: 'supplylens-api' }]
      }]
      scale: { minReplicas: 1, maxReplicas: 1 }
    }
  }
}
