# Azure resource inventory

Record resource identifiers and non-secret settings after creating resources in Azure Portal. Never store keys, tokens, connection strings, or client secrets here.

| Resource | Purpose | Resource name | Region | Tier | Endpoint |
|---|---|---|---|---|---|
| Microsoft Foundry project and Agent | Existing configured report-analysis agent and its model | TBD | France Central (verify availability) | TBD | Set project endpoint in `AZURE_FOUNDRY_ENDPOINT`; agent name in `AZURE_FOUNDRY_AGENT_NAME` |
| Azure Storage Account | Private report and presentation blobs | TBD | France Central (verify availability) | TBD | Set in `AZURE_STORAGE_ACCOUNT_URL` |
| Azure AI Search | Searchable report chunks and vectors | TBD | France Central (verify availability) | TBD | Set in `AZURE_SEARCH_ENDPOINT` |
| Application Insights | Optional traces and metrics | TBD | France Central | TBD | Secret connection string via runtime configuration |
| Azure Key Vault | Optional production secrets | TBD | France Central | Standard | Access through managed identity |

Confirm model availability, search capacity pricing, and student-subscription limits before provisioning.
