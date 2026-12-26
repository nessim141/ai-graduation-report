# Runtime configuration reference

Application settings are loaded by FastAPI from environment variables and the ignored repository-root `.env` during local development. In Azure, configure backend variables in the hosting platform and secret references in Key Vault; never copy local `.env` into images.

| Variable | Purpose | Secret? |
|---|---|---|
| `APP_ENV`, `APP_NAME`, `DEBUG` | Application behavior and logs | No |
| `RATE_LIMIT_REQUESTS`, `RATE_LIMIT_WINDOW_SECONDS` | Per-client-IP `/api/*` request budget; defaults to 120 requests per 60 seconds | No |
| `AZURE_MANAGED_IDENTITY_CLIENT_ID` | Required production user-assigned managed identity client ID | No |
| `AZURE_KEY_VAULT_URL`, `AZURE_POSTGRES_PASSWORD_SECRET_NAME`, `AZURE_FOUNDRY_API_KEY_SECRET_NAME` | Production Key Vault endpoint and secret names | No |
| `AZURE_SEARCH_AUTH_MODE`, `AZURE_STORAGE_AUTH_MODE` | Select `azure_cli`/`sas` in development or `managed_identity` in production | No |
| `AZURE_FOUNDRY_API_KEY`, `POSTGRES_PASSWORD`, `AZURE_STORAGE_*_SAS` | Development-only service credentials; production must not set them | Yes |
| `DATABASE_URL`, `DATABASE_PATH` | Local SQLite persistence | No |
| `AI_ANALYSIS_PROVIDER` | `foundry_agent` for the Foundry Agent Service; `rule_based` only for local offline development | No |
| `AZURE_FOUNDRY_ENDPOINT`, `AZURE_FOUNDRY_AGENT_NAME` | Foundry project endpoint and existing agent name | No |
| `AZURE_FOUNDRY_ANALYSIS_MAX_CHARS` | Maximum serialized report section input sent to the agent | No |
| `AZURE_SEARCH_ENDPOINT`, `AZURE_SEARCH_INDEX_NAME`, `AZURE_SEARCH_EMBEDDING_DEPLOYMENT` | Search and retrieval configuration | No |
| `AZURE_STORAGE_ACCOUNT_URL`, `AZURE_STORAGE_CONTAINER_REPORTS`, `AZURE_STORAGE_CONTAINER_OUTPUTS` | Blob storage location | No |
| `AZURE_TENANT_ID`, `AZURE_API_CLIENT_ID`, `GOOGLE_CLIENT_ID` | Authentication validation identifiers | No |
| `AUTH_REQUIRED`, `CORS_ORIGINS` | API security configuration | No |
| `APPLICATIONINSIGHTS_CONNECTION_STRING` | Optional monitoring | Treat as sensitive |
| `APP_API_URL`, `APP_MSAL_CLIENT_ID`, `APP_TENANT_ID`, `APP_API_SCOPE`, `APP_GOOGLE_CLIENT_ID` | Public Angular runtime configuration | No; visible in browser |
