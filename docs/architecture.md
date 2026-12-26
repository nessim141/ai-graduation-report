# AI Graduation Presentation Generator Architecture

**Status:** Architecture baseline v1.0  
**Runtime target:** Angular locally, FastAPI and LangGraph locally, with Azure AI services  
**Presentation constraint:** Exactly 1 slide and exactly 1,200 seconds (20 minutes)

## Decisions

| Area | Decision |
|---|---|
| Frontend | Angular and TypeScript |
| API and application services | Python and FastAPI |
| Workflow orchestration | LangGraph running in the FastAPI application for the initial implementation |
| AI platform | Microsoft Foundry |
| Specialized agents | Five logical LangGraph nodes routed to task-specific chat deployments |
| Retrieval | Azure AI Search, with hybrid keyword and vector retrieval from the first RAG milestone |
| Embeddings | A compatible embedding deployment, separate from the chat deployment |
| Source and generated files | Azure Blob Storage when Azure storage is configured |
| Initial application database | SQLite; move to PostgreSQL for a cloud deployment |
| Presentation export | Deterministic Python PowerPoint generation; editable slides, diagrams and speaker notes |
| Human control | Users review and change section importance after seeing the proposed plan, then approve it before slide generation |

The five agents are application-level roles, not five Foundry agent deployments. LangGraph owns routing, shared typed state, retries and resumable human approval. `ModelGateway` owns provider communication; Azure AI Search supplies evidence retrieval. These are separate responsibilities.

## Component responsibilities

### Angular frontend

- Authenticate the user and call the FastAPI API with the user's access token.
- Present upload and processing status, report analysis, a one-slide outline, section importance/treatment controls, a slide editor and export actions.
- Show why a section was prioritized, its evidence/page references and whether the recommendation was changed by the user.
- Allow the user to edit importance, treatment, mandatory inclusion, outline order and slide details.
- Never receive Foundry, Search, Blob Storage or embedding credentials.

### FastAPI application

- Enforce authentication, ownership, validation, upload limits and API contracts.
- Persist projects, documents, workflow status, analysis, section decisions, plans, generated slides and approvals.
- Coordinate application services and invoke/resume LangGraph runs; keep business and persistence rules out of agent prompts.
- Expose job/workflow status for long-running indexing and generation work.
- Map integration failures to explicit API errors and record trace/correlation identifiers.

### LangGraph workflow

- Own a typed, versioned state for one presentation workflow.
- Execute the specialized nodes in order and route based on validation results and user decisions.
- Pause at human approval boundaries and resume from a durable checkpoint using the same workflow/thread identifier.
- Bound retries and retain failure details; do not silently replace a failed AI result with a rule-based result.
- Call services through interfaces rather than embedding Azure resource-management or database code in agents.

### Specialized agents and workflow services

| Role | Responsibility | Main input | Main output |
|---|---|---|---|
| 1. Document Analyst | Interpret extracted report content; identify project context, objectives, methods, technology, implementation, results, limitations and evidence-backed claims. | Structured sections with page and hierarchy metadata | Validated report analysis and claims linked to source sections |
| Section Prioritization Engine (workflow service, not a sixth agent) | Score sections against objectives, technical contribution, methodology, results/evidence and context; classify importance and recommend dedicated/supporting/condensed/excluded treatment. Preserve parent-child relationships and explain each recommendation. | Report analysis and section tree | Editable section recommendations, score explanations and user-override markers |
| 2. Research and Retrieval Agent | Retrieve relevant source passages for outline topics or slide batches. It supplies evidence and insufficiency signals; it does not choose slide importance or invent report facts. | Slide topics and document/project scope | Evidence passages with page, section, chunk ID and retrieval metadata |
| 3. Presentation Architect | Build a coherent academic-defense narrative and allocate the report's important content to exactly 1 slide and 1,200 seconds. Identify source sections and visual/layout needs. | Analysis, section decisions and the approved duration | Draft slide outline with objectives, section links and per-slide timing |
| 4. Slide Content and Visual Agent | Draft concise slide text, speaker notes, citations and structured diagram specifications using retrieved evidence. | Approved outline and evidence | Typed slide content, notes, diagram specs and source references |
| 5. Quality and Evaluation Agent | Evaluate coverage, repetition, structure and claim-to-evidence support; request bounded revisions or route to human review. | Generated slides and retrieved evidence | Typed findings, deterministic validation results and revision requests |

All model-produced data must be parsed into Pydantic contracts. Deterministic validators enforce exact slide count, total duration, valid source IDs, project/document scope and citation integrity. A model score alone is not proof of factual correctness.

### Azure and local infrastructure adapters

- **ModelGateway:** the interface used for every model request; the Azure OpenAI adapter owns SDK clients, environment-based secret/Entra authentication, configured retries and timeouts, structured provider errors and telemetry.
- **Embedding adapter:** generate vectors for indexing and query embedding using the separately configured `text-embedding-3-large` deployment at 3,072 dimensions. Do not assume the chat deployment provides embeddings.
- **Azure AI Search adapter:** create/update the report index and execute hybrid retrieval with mandatory project/document filters.
- **Blob Storage adapter:** keep original uploads and generated PPTX files outside the application database; use private containers and authorized downloads.
- **Repository adapter:** SQLite for the initial prototype and PostgreSQL for a cloud deployment. The relational store remains authoritative for workflow and user-edited data.
- **PowerPoint renderer:** deterministic rendering of approved slide data and diagram specifications; it does not make model calls.
- **Telemetry adapter:** correlate API, graph, model, retrieval and export activity without logging credentials or full report text by default.

## Workflow and approval boundaries

```text
Upload report
  -> validate and store original
  -> extract text, hierarchy and page locations
  -> chunk and index evidence in Azure AI Search
  -> Agent 1: document analysis
  -> Section Prioritization Engine
  -> Agent 3: draft one-slide / 1,200-second outline
  -> HUMAN REVIEW: user accepts or changes section importance/treatment
       -> if changed: persist overrides and regenerate the outline deterministically
       -> if accepted: freeze the approved section decisions and outline
  -> Agent 2: retrieve evidence for approved slide topics
  -> Agent 4: draft slide content, notes and diagram specifications
  -> Agent 5 + deterministic validators
       -> bounded revision route when correctable issues remain
       -> human review route when evidence is insufficient or retry limit is reached
  -> HUMAN REVIEW: user edits and approves generated slides
  -> deterministic PowerPoint export and output validation
```

The first user checkpoint is deliberately after the proposed outline: the user can see what the system plans to present and then accept or change the importance/treatment of report sections. Any change invalidates the dependent outline and must be reflected in a regenerated plan before approval. The second checkpoint is for reviewing generated slide content before export.

The user cannot change the target duration in this version. Every generated or edited plan must contain one numbered slide with a duration of 1,200 seconds. Validation failure blocks approval/export and returns a clear error.

For long-running work, FastAPI should create a job and return its identifier; Angular can poll job status initially. A resumable LangGraph checkpoint must retain the graph state and approval status, but application records remain the source of truth for user-owned data.

## State and persistence boundaries

The graph state should contain identifiers and workflow data needed to resume, not credentials or duplicate authoritative records:

- IDs: `project_id`, `document_id`, `presentation_id`, `job_id`, and graph thread ID.
- Extraction: section tree, page ranges, processing warnings.
- Analysis: project context, objectives, claims and evidence references.
- Prioritization: recommendations, user edits, approval status and revision number.
- Planning: one-slide outline, approval status and plan revision.
- Generation: evidence references, slide drafts and diagram specifications.
- Quality: deterministic validation errors, evaluator findings and bounded retry count.
- Human review: pending approval type, user feedback and decision.
- Export: output object ID, status and validation result.

Persist report files and PPTX artifacts in Blob Storage; persist normalized user/application state in SQLite/PostgreSQL; persist searchable evidence chunks and vectors in Azure AI Search; use LangGraph's checkpointer for resumable execution state. Each store has a distinct purpose.

## API responsibilities

Keep the current project/document/presentation APIs and evolve them around explicit workflow state. The target API should support:

- Uploading a report and starting an ingestion/indexing job.
- Reading document and job status, analysis and section recommendations.
- Creating/revising an outline and updating section importance/treatment.
- Approving the section decisions and outline as one versioned checkpoint.
- Reading/updating generated slides and their source references.
- Approving slides and requesting deterministic PPTX export/download.

Do not expose an endpoint that accepts arbitrary graph state from the browser. The backend should validate a user action, persist it, and then resume the correct graph thread.

## Security and operations

- Scope every record and Search query to the authenticated owner/project/document. Apply Search filters server-side; never trust a client-supplied filter as authorization.
- Use private Blob containers and short-lived authorized download access where needed.
- Prefer managed identity and least-privilege data-plane roles for Foundry, Search and Storage.
- Keep secrets in server-side configuration/Key Vault as appropriate; `.env` is local-only and ignored by Git.
- Set upload limits and validate actual file content as well as file extension.
- Avoid logging source report contents, access tokens, prompts containing report text, or generated sensitive content.
- Treat scanned-document OCR, PostgreSQL, cloud hosting and production job infrastructure as later additions, not prerequisites for the local first RAG milestone.

## Delivery sequence

1. Replace the transitional single-agent analysis integration with a local FastAPI-hosted LangGraph graph and a Foundry chat adapter that routes each role to its configured deployment.
2. Add Blob Storage and reliable PDF/DOCX extraction with page-preserving section hierarchy.
3. Add section-aware chunking, an embedding adapter and Azure AI Search indexing/retrieval with isolation tests.
4. Add Document Analyst and the explainable prioritization service; persist user edits.
5. Add the Presentation Architect and the reviewable, fixed one-slide/20-minute outline checkpoint.
6. Add evidence-grounded slide generation, quality evaluation and bounded conditional revisions.
7. Add slide review, deterministic editable PowerPoint rendering and output validation.
8. Add cloud deployment, PostgreSQL, managed identity, durable job processing and observability when the local end-to-end milestone is proven.

## Current implementation boundary

The backend supports SQLite/local-file mode and configurable Azure integrations: Foundry model chat and embeddings, Azure AI Search hybrid retrieval/indexing, Blob Storage for reports/assets/PPTX, Entra-authenticated PostgreSQL metadata, PostgreSQL LangGraph checkpoints, and optional Application Insights tracing. Presentation export uses the five-node LangGraph generation/evaluation workflow after plan approval. Azure resources and Search indexes are never provisioned by application code.

The existing API still performs processing synchronously. Separate durable job processing, pausing for independent user approval between generated slides and final export, and a complete slide-editor/review UX are not included. Cloud verification requires the user's Azure identity, role assignments, valid environment settings, and a pre-existing Search index whose vector field matches the configured 3,072 dimensions.
