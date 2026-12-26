# First prototype API

All workflow endpoints require the authenticated principal configured by the application. During local development, set `AUTH_REQUIRED=false`. Responses are JSON unless exporting/downloading the PowerPoint.

`GET /health/azure` is a backend diagnostics endpoint outside the `/api` workflow prefix. It independently checks the configured `reports` Blob container, Search index, Foundry chat deployment and PostgreSQL connection. It returns one status per service and HTTP 503 if any check is unhealthy or times out. It is open only in `APP_ENV=development`, `dev` or `local`; other environments require authentication and an identity in the server-side `AZURE_HEALTH_ADMIN_SUBJECTS` allowlist. Provider error details and credentials are never included in the response.

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/projects` | Create an owner-scoped project |
| GET | `/api/projects` | List the signed-in user's projects |
| POST | `/api/documents/upload` | Upload a PDF/DOCX into a project (creates one when omitted) |
| GET | `/api/documents/{document_id}` | Get document processing status |
| POST | `/api/analysis/{document_id}` | Extract section hierarchy and create initial rule-based analysis |
| GET | `/api/analysis/{document_id}` | Retrieve saved analysis |
| GET | `/api/documents/{document_id}/sections` | Retrieve analyzed sections with page references |
| POST | `/api/presentations?document_id=...` | Create a presentation draft |
| POST | `/api/presentations/{id}/prioritize` | Create/update recommendations while preserving user overrides |
| PATCH | `/api/presentations/{id}/prioritization` | Save section priority, treatment, mandatory flag, and instructions |
| POST | `/api/presentations/{id}/approve-prioritization` | Approve decisions and create a one-slide, 20-minute plan |
| GET | `/api/presentations/{id}/plan` | Retrieve the plan |
| PATCH | `/api/presentations/{id}/plan` | Validate and save plan edits (1 slide, 1,200 seconds) |
| POST | `/api/presentations/{id}/approve-plan` | Approve the validated plan |
| GET | `/api/presentations/{id}/slides` | Retrieve planned slide entries |
| POST | `/api/presentations/{id}/export` | Render the approved plan into an editable PPTX |
| GET | `/api/presentations/{id}/download` | Download the owner-scoped PPTX |

Analysis supports an explicit local `rule_based` mode or Microsoft Foundry model analysis. When Azure AI Search is configured, report upload stores section-aware chunks and embeddings in the existing index; when Blob Storage is configured, source files, embedded report assets and generated presentations use the configured private containers. Approved-plan export invokes the LangGraph generation and evaluation workflow. Azure failures are returned explicitly and are not converted into local fallback behavior.

## Target workflow API behavior

The target API will retain the project/document/presentation resource boundaries and add explicit status and versioned approvals for ingestion, outline review, slide review and export. The outline-review response must include each section's recommendation, importance score, explanation, treatment, source references and whether the user has overridden it. Users can change section importance/treatment after viewing the proposed outline. The backend persists changes and regenerates dependent plan data before accepting approval.

Every plan has exactly 1 slide totaling 1,200 seconds. The duration is fixed; plan edits that violate either constraint are rejected. In PostgreSQL mode, application records use PostgreSQL and LangGraph state uses its PostgreSQL checkpointer; clients cannot submit arbitrary graph state. The API currently executes long-running analysis/generation synchronously; job polling and a separate slide-review approval endpoint are not implemented.
