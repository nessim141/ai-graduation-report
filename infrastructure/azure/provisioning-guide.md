# Azure Portal provisioning guide

Provision Azure services manually in the Portal; application infrastructure is not deployed from Bicep or Terraform.

1. Confirm Azure for Students subscription quota, service availability, and pricing in France Central.
2. Confirm the existing Microsoft Foundry project has a deployed model and a configured report-analysis Agent. Record the project endpoint and agent name, then test access with the backend identity.
3. Create an Azure Storage Account with private `reports` and `presentations` containers.
4. Create Azure AI Search only when retrieval is implemented; check its ongoing capacity cost before starting the service.
5. Deploy an embedding model supported in the selected region.
6. Add Application Insights when application tracing is needed.
7. Add Key Vault for production secrets if required; use managed identity and role assignments.

Initially run Angular and FastAPI locally. Do not provision Container Apps or Static Web Apps just to complete the local prototype.
