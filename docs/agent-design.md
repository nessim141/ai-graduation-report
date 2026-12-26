# LangGraph and Microsoft Foundry agent design

## Target architecture

LangGraph runs inside the FastAPI application for the initial implementation. It coordinates five logical application agents, each implemented as a typed graph node with a task-specific Microsoft Foundry chat deployment:

1. **Document Analyst:** `AZURE_FOUNDRY_DOCUMENT_ANALYSIS_DEPLOYMENT` (default `gpt-4.1-mini`)
2. **Research and Retrieval Agent:** `AZURE_FOUNDRY_RESEARCH_DEPLOYMENT` (default `openai--gpt-oss-120b`), grounded by Azure AI Search
3. **Presentation Architect:** `AZURE_FOUNDRY_ARCHITECT_DEPLOYMENT` (default `openai--gpt-oss-120b`)
4. **Slide Content and Visual Agent:** `AZURE_FOUNDRY_SLIDE_CONTENT_DEPLOYMENT` (default `openai--gpt-oss-120b`)
5. **Quality and Evaluation Agent:** `AZURE_FOUNDRY_QUALITY_DEPLOYMENT` (default `openai--gpt-oss-120b`)

Each value must match a chat deployment available to the configured Foundry project. Agents call the `ModelGateway` interface; the Azure OpenAI adapter owns SDK clients, authentication, retries, timeouts, error mapping and telemetry. `AZURE_FOUNDRY_CHAT_DEPLOYMENT` is used for the Foundry connectivity check.

A deterministic Section Prioritization Engine sits between report analysis and presentation planning; it is a workflow service, not an additional LLM agent. Azure AI Search is the retrieval store, and a compatible embedding deployment is separately configured from the chat deployment.

See [architecture.md](./architecture.md) for graph flow, typed state, approval checkpoints and component ownership, and [rag-design.md](./rag-design.md) for the Search index and evidence contract.

## Human review and output constraints

The graph creates a proposed outline before the first approval checkpoint. The user then accepts or changes section importance/treatment and can revise the outline. Changed decisions invalidate dependent planning output and require regeneration before approval. A second human checkpoint reviews generated slides before export.

The target presentation always contains exactly one slide and lasts exactly 1,200 seconds. Pydantic and deterministic validators enforce slide numbering, duration, source references and required fields. The user may change section importance but not the fixed duration in this version.

## Identity and data handling

Use Azure CLI credentials for Azure AI Search during development and the configured user-assigned managed identity in production. Foundry and PostgreSQL use development `.env` credentials locally and Key Vault secrets in production. Keep credentials server-side and grant least-privilege access to each service. Do not log full report text or credentials. Verify the selected model/service region and data-handling requirements before sending report content to Azure services.

## Implementation status

The backend uses the Foundry project model API rather than a pre-created prompt agent. Its chat adapter accepts the deployment selected by each graph role; the embeddings adapter uses `AZURE_FOUNDRY_EMBEDDING_DEPLOYMENT` and `AZURE_FOUNDRY_EMBEDDING_DIMENSIONS` (3,072 for `text-embedding-3-large`). The workflow also uses Azure AI Search, Blob Storage, Entra-authenticated PostgreSQL, structured logging and optional Application Insights instrumentation. Global Managed Compute hourly charges are a separate infrastructure concern; the application does not assume that deployment type scales to zero. Presentation export invokes a five-node LangGraph workflow; Azure-mode checkpoints use PostgreSQL, while local mode uses an in-memory checkpointer. Keep `rule_based` explicitly limited to offline development and tests; never silently fall back to it after an Azure/graph error.

The application still keeps the existing prototype API and synchronous request model. Durable background jobs, resumable user-interrupt checkpoints between outline and slide review, real-time job status, and a full Angular slide-review UI remain follow-up work. Cloud behavior requires the existing Azure resources, the expected Search index schema, correct Entra role assignments, and valid backend environment settings.
