# AI Graduation Presentation Generator

MVP for converting PDF/DOCX graduation reports into an editable 20-slide PowerPoint presentation.

## Technology

- Angular 20
- Python 3.12
- FastAPI
- PyMuPDF
- python-docx
- python-pptx
- SQLite for persistent local projects and workflow state
- Microsoft Foundry, Azure AI Search, Blob Storage, PostgreSQL and Application Insights adapters

## Local setup

1. Use Ubuntu WSL and install Node.js 22 with npm.
2. From the repository root, create your private settings file once:
   `cp .env.example .env`
3. Prepare the backend virtual environment:
   ```bash
   cd backend
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
   For backend tests, also install `pip install -r requirements-dev.txt`.
4. In a backend terminal from `backend/`, start FastAPI:
   `source .venv/bin/activate && uvicorn app.main:app --reload --port 8000`
5. In a second terminal from the repository root, install frontend dependencies and start Angular:
   ```bash
   cd frontend/graduation-ui
   npm install
   npm start
   ```

The Angular start/build scripts read public frontend settings from the repository-root `.env` and generate an ignored runtime config file. The same browser-visible values can be supplied as `APP_*` environment variables to the frontend container.

Open `http://localhost:4200`.

## First prototype workflow

1. Create a project and upload one PDF or DOCX report.
2. Analyze it to extract its sections and page references.
3. Review the initial heuristic priority and treatment suggestions; these are not AI assessments.
4. Change priorities, treatment, mandatory flags, or section-specific instructions, then approve prioritization.
5. Review the proposed 20-slide plan, edit its content, and keep its duration at exactly 1,200 seconds.
6. Approve the plan. Project data, user overrides, and slide plans persist in local SQLite using `DATABASE_URL`.

The backend connects to the already-provisioned Azure resources using server-side environment configuration; it does not provision infrastructure or a Search index. `docker-compose.yml` passes the root `.env` only to FastAPI and forwards only public `APP_*` values to the Angular container.

For fully local development, set `AI_ANALYSIS_PROVIDER=rule_based`, `SEARCH_BACKEND=local`, `STORAGE_BACKEND=local` and `DATABASE_BACKEND=sqlite`. To use the existing Azure services locally, set `APP_ENV=development`, provide the Foundry key and PostgreSQL credentials in backend `.env`, use container-scoped Blob SAS tokens, and set `AZURE_SEARCH_AUTH_MODE=azure_cli` after running `az login`. Production uses `APP_ENV=production` with the `id-graduation-ai-backend` user-assigned managed identity configured through `AZURE_MANAGED_IDENTITY_CLIENT_ID`; PostgreSQL and Foundry secrets are retrieved from the existing Key Vault `kvault-graduation-ai`. Production does not fall back to developer credentials. Nothing secret belongs in Angular's `APP_*` settings. The existing Search index must have the expected fields and a 3,072-dimensional `content_vector`; the backend only reads/verifies its schema. See [the Azure integration guide](./docs/backend-azure-integration.md) for role assignments and configuration.

On upload, FastAPI stores the original report in the `reports` Blob container, extracted embedded images in `extracted-assets`, and indexes section-aware chunks using `text-embedding-3-large` at 3,072 dimensions. All chat and embedding requests pass through the `ModelGateway` interface and its Azure OpenAI adapter. The approved presentation export runs five goal-specific LangGraph agents with task-specific Foundry deployments: `gpt-4.1-mini` for document analysis and `openai--gpt-oss-120b` for evidence research, presentation architecture, slide writing, and initial quality review. Configure each role with its `AZURE_FOUNDRY_*_DEPLOYMENT` setting and ensure the deployment name matches Foundry. The evidence researcher uses hybrid Search and can only select citations returned for that slide; generated claims are validated before the PPTX is written to the `presentations` Blob container. PostgreSQL mode persists application metadata and LangGraph checkpoints. The API remains synchronous; background jobs and a separate generated-slide review screen are not included. Database application/checkpoint table creation requires the separate migration role and `python -m app.scripts.migrate_postgres`; see [docs/backend-azure-integration.md](./docs/backend-azure-integration.md), [docs/architecture.md](./docs/architecture.md) and [docs/rag-design.md](./docs/rag-design.md).

Local/Azure database, search and file-storage modes are explicitly selected with `DATABASE_BACKEND`, `SEARCH_BACKEND` and `STORAGE_BACKEND`; a selected Azure integration that is misconfigured fails clearly instead of falling back to local services. `AI_ANALYSIS_PROVIDER=rule_based` is an explicit local/offline option and does not call Foundry.

Run backend tests from `backend/` with `source .venv/bin/activate && pytest tests`. Run frontend runtime-configuration tests from `frontend/graduation-ui/` with `npm test`.

## Authentication

Local development uses `AUTH_REQUIRED=false` in `.env`. Set up login client IDs in the `APP_*` variables in `.env`; frontend runtime settings are public browser configuration, not secrets.

Azure infrastructure is provisioned manually through the Portal for now. See [infrastructure/azure](./infrastructure/azure/) for the inventory and setup guidance. Do not deploy Container Apps or Static Web Apps during the local prototype milestone.

When moving the application to Azure:

1. Register an API app in Microsoft Entra ID.
2. Register a separate SPA app for Angular.
3. Expose an API scope named `access_as_user`.
4. Grant the SPA app permission to call the API scope.
5. Set `AUTH_REQUIRED=true`, `AZURE_TENANT_ID`, `AZURE_API_CLIENT_ID`, and `CORS_ORIGINS` in backend runtime configuration.
6. Set `APP_API_URL`, `APP_MSAL_CLIENT_ID`, `APP_TENANT_ID`, `APP_API_SCOPE`, and `APP_GOOGLE_CLIENT_ID` in frontend runtime configuration.
7. Use managed identity for Azure service access. Store any unavoidable production secrets in Azure Key Vault; do not put production secrets in `.env`, frontend settings, Docker build args, or images.
8. Do not expose the backend publicly unless HTTPS and authentication are enabled.

### Google sign-in

1. Create a Google OAuth 2.0 **Web application** client in Google Cloud Console.
2. Add the deployed frontend origin (for example `https://your-app.azurecontainerapps.io`) to **Authorized JavaScript origins**. Add `http://localhost:4200` for local testing.
3. Configure the public client ID as `APP_GOOGLE_CLIENT_ID` in frontend runtime configuration and `GOOGLE_CLIENT_ID` in backend runtime configuration.
4. Google Identity Services signs users in in the browser. The backend verifies the signed Google ID token, issuer, audience and verified email before accepting API requests.
5. Keep `AUTH_REQUIRED=true` for a deployment. Do not put a Google client secret in the frontend; this flow uses a public client ID only.
